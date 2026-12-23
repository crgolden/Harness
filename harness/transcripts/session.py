import base64
import copy
import dataclasses
import enum
import hashlib
import json
import os
import re
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence, Set
from datetime import UTC, datetime
from typing import Any, Protocol

from harness import ports
from harness.shared import (
    allowed_paths,
    artifact_db_calls,
    audit_catalog,
    claude_temp,
    hook_marks,
    json_fields,
    path_parts,
    plain_words,
    safe_names,
    session_home,
    text_lines,
    tool_work,
)
from harness.shared import claude_code_protocol as protocol
from harness.shared.adapter_set import Adapters
from harness.transcripts import audit_rows, columns, handle, store, transcript_file

_NO_INPUT: Mapping[str, Any] = {}


class Unavailable(enum.Enum):
    STORE = "the transcript store could not be read"
    MISSING = "the session has no transcript yet"
    UNREADABLE = "the transcript could not be read"


class Unreadable(OSError):
    pass


def _path_of(transcript: handle.Session) -> str | None:
    return transcript._path


def _file_of(transcript: handle.Session) -> str:
    path = _path_of(transcript)
    if path is None:
        raise FileNotFoundError(Unavailable.MISSING.value)
    return path


def _asked[T](found: T | store.Missing | None) -> T | Unavailable:
    if found is None:
        return Unavailable.STORE
    return Unavailable.MISSING if isinstance(found, store.Missing) else found


def known[T](found: T | Unavailable) -> T:
    if isinstance(found, Unavailable):
        raise Unreadable(found.value)
    return found


def otherwise[T, D](found: T | Unavailable, default: D) -> T | D:
    return default if isinstance(found, Unavailable) else found


def known_unless_missing[T, D](found: T | Unavailable, missing: D) -> T | D:
    return missing if found is Unavailable.MISSING else known(found)


class TranscriptOrder(int):
    pass


@dataclasses.dataclass(frozen=True)
class ToolResult:
    is_error: bool
    rejected: bool
    hook_refused: bool
    launched: str | None
    output_file: str | None
    decision: str | None
    position: TranscriptOrder

    @property
    def landed(self) -> bool:
        return not (self.is_error or self.rejected)


@dataclasses.dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: Mapping[str, Any]
    at: datetime | None
    result: ToolResult | None
    position: TranscriptOrder


@dataclasses.dataclass(frozen=True)
class BackgroundWork:
    launched: Mapping[str, str | None]
    finished: frozenset[str]

    @property
    def running(self) -> dict[str, str | None]:
        return {task: written for task, written in self.launched.items() if task not in self.finished}


def _kept(given: columns.KeptInput) -> Mapping[str, Any]:
    return {key: json.loads(value) for key, value in given} if given else _NO_INPUT


def _result_of(call: columns.Call, stored: store.Stored) -> ToolResult:
    return ToolResult(
        is_error=call.is_error,
        rejected=call.rejected,
        hook_refused=call.hook_refused,
        launched=call.launched,
        output_file=call.output_file,
        decision=stored.row.decision,
        position=TranscriptOrder(stored.rowid),
    )


def _assembled(rows: list[store.Stored], names: Collection[str]) -> list[ToolCall]:
    uses: dict[str, tuple[columns.Call, store.Stored]] = {}
    results: dict[str, ToolResult] = {}
    for stored in rows:
        for call in stored.row.calls:
            if call.role == columns.CallRole.USE and call.name in names:
                uses.setdefault(call.tool_use_id, (call, stored))
            elif call.role == columns.CallRole.RESULT:
                results.setdefault(call.tool_use_id, _result_of(call, stored))
    return [
        ToolCall(
            found,
            str(call.name),
            _kept(call.kept_input),
            stored.row.timestamp,
            results.get(found),
            TranscriptOrder(stored.rowid),
        )
        for found, (call, stored) in uses.items()
    ]


def _calls_named(names: Collection[str]) -> store.Query:
    return store.Query(tool_names=frozenset(names))


def _lines_of_calls(ids: Collection[str]) -> store.Query:
    return store.Query(tool_use_ids=frozenset(ids))


type InputTest = Callable[[str, Mapping[str, Any]], bool]


def _every_call(_name: str, _given: Mapping[str, Any]) -> bool:
    return True


@dataclasses.dataclass(frozen=True)
class _CallLines:
    inputs: Mapping[str, Mapping[str, Any]]
    texts: Mapping[str, str | None]


def _call_lines(path: str | None, ids: Collection[str], transcripts: Adapters) -> _CallLines | Unavailable:
    if not ids:
        return _CallLines({}, {})
    found = _asked(store.records(path, _lines_of_calls(ids), transcripts=transcripts))
    if isinstance(found, Unavailable):
        return found
    inputs: dict[str, Mapping[str, Any]] = {}
    texts: dict[str, str | None] = {}
    for _, line in found:
        record = columns.parsed(line)
        for block in columns.blocks_of(record) if record is not None else []:
            called, answered = columns.use_id(block), columns.result_id(block)
            if called is not None and called in ids:
                inputs[called] = columns.tool_use(block)[1]
            elif answered is not None and answered in ids:
                texts[answered] = artifact_db_calls.result_text(block)
    return _CallLines(inputs, texts)


def result_texts(
    transcript: handle.Session, ids: Collection[str], *, transcripts: Adapters
) -> Mapping[str, str | None] | Unavailable:
    path = _path_of(transcript)
    found = _call_lines(path, ids, transcripts)
    return found if isinstance(found, Unavailable) else found.texts


@dataclasses.dataclass(frozen=True)
class Answered:
    call: ToolCall
    text: str | None


def calls_and_results(
    transcript: handle.Session, names: Collection[str], *, whole: InputTest, read: InputTest, transcripts: Adapters
) -> list[Answered] | Unavailable:
    path = _path_of(transcript)
    calls = tool_calls(transcript, names, transcripts=transcripts)
    if isinstance(calls, Unavailable):
        return calls
    wholes = {call.id for call in calls if whole(call.name, call.input)}
    reads = {call.id for call in calls if call.result is not None and read(call.name, call.input)}
    found = _call_lines(path, wholes | reads, transcripts)
    if isinstance(found, Unavailable):
        return found
    answered: list[Answered] = []
    for call in calls:
        held = _whole_input(call, wholes, found)
        wanted = held.result is not None and read(held.name, held.input)
        answered.append(Answered(held, found.texts.get(held.id) if wanted else None))
    return answered


@dataclasses.dataclass(frozen=True)
class PageCall:
    id: str
    input: Mapping[str, Any]
    at: datetime | None
    text: str | None
    is_error: bool
    this_turn: bool


type WindowTest = Callable[[Mapping[str, Any], str | None], bool]


def _own_page_calls(calls: list[ToolCall], page_url: str | None, collection: str) -> list[ToolCall]:
    return [
        call
        for call in calls
        if call.input.get(protocol.COLLECTION) == collection
        and (not page_url or call.input.get(protocol.ARTIFACT_URL) == page_url)
    ]


_NEWEST_CANDIDATE = 1


def _window_start(
    transcript: handle.Session, calls: list[ToolCall], starts: WindowTest, transcripts: Adapters
) -> TranscriptOrder | Unavailable | None:
    candidates = [
        call
        for call in reversed(calls)
        if call.result is not None and not call.result.is_error and starts(call.input, None)
    ]
    for asked in (candidates[:_NEWEST_CANDIDATE], candidates[_NEWEST_CANDIDATE:]):
        if not asked:
            continue
        found = result_texts(transcript, [call.id for call in asked], transcripts=transcripts)
        if isinstance(found, Unavailable):
            return found
        start = next((call.position for call in asked if starts(call.input, found.get(call.id))), None)
        if start is not None:
            return start
    return None


def page_calls(
    transcript: handle.Session, page_url: str | None, collection: str, starts: WindowTest, *, transcripts: Adapters
) -> list[PageCall] | Unavailable:
    path = _path_of(transcript)
    listed = tool_calls(transcript, (protocol.ARTIFACT_DATA,), transcripts=transcripts)
    if isinstance(listed, Unavailable):
        return listed
    typed = _asked(store.indexed_rows(path, _NEWEST_TYPED, transcripts=transcripts))
    if isinstance(typed, Unavailable):
        return typed
    calls = _own_page_calls(listed, page_url, collection)
    start = _window_start(transcript, calls, starts, transcripts)
    if isinstance(start, Unavailable):
        return start
    window = [call for call in calls if start is None or call.position >= start]
    ids = [call.id for call in window]
    found = _call_lines(path, ids, transcripts)
    if isinstance(found, Unavailable):
        return found
    turn = typed[0].rowid if typed else store.NO_ROW
    return [
        PageCall(
            call.id,
            found.inputs.get(call.id, call.input),
            call.at,
            found.texts.get(call.id),
            call.result is None or call.result.is_error,
            call.position > turn,
        )
        for call in window
    ]


def operator_lines_at_most(transcript: handle.Session, limit: int, *, transcripts: Adapters) -> bool | Unavailable:
    path = _path_of(transcript)
    query = store.Query(origin_kinds=frozenset({protocol.HUMAN}), oldest=limit + 1)
    rows = _asked(store.indexed_rows(path, query, transcripts=transcripts))
    return rows if isinstance(rows, Unavailable) else len(rows) <= limit


@dataclasses.dataclass(frozen=True)
class NewestResult:
    is_error: bool
    text: str | None


_USER_LINES = store.Query(types=frozenset({protocol.USER}))
_ASSISTANT_LINES = store.Query(types=frozenset({protocol.ASSISTANT}))
_NEWEST_RESULT_LINE = copy.replace(_USER_LINES, carries_result=True, newest=1)


def newest_result(transcript: handle.Session, *, transcripts: Adapters) -> NewestResult | Unavailable | None:
    path = _path_of(transcript)
    found = _asked(store.records(path, _NEWEST_RESULT_LINE, transcripts=transcripts))
    if isinstance(found, Unavailable):
        return found
    for _, line in found:
        record = columns.parsed(line)
        results = columns.tool_results(record) if record else []
        if results:
            *_, last = results
            return NewestResult(columns.failed(last), artifact_db_calls.result_text(last))
    return None


_HUMAN_LINES = store.Query(origin_kinds=frozenset({protocol.HUMAN}))
_NEWEST_TYPED = copy.replace(_HUMAN_LINES, types=_USER_LINES.types, newest=1)
_TYPED_USER_LINES = copy.replace(_USER_LINES, carries_result=False)
_RIDER_LINES = copy.replace(_USER_LINES, has_text=True)
_QUEUE_OPERATION_LINES = store.Query(types=frozenset({protocol.QUEUE_OPERATION}))
_QUEUED_COMMAND_LINES = store.Query(attachment_types=frozenset({protocol.QUEUED_COMMAND}))
_REJECTED_LINES = store.Query(rejected=True)
_REJECTION_WORDS_LINES = store.Query(says_on_rejection=True)
_GOAL_STATUS_LINES = store.Query(attachment_types=frozenset({protocol.GOAL_STATUS}))
_HOOK_CONTEXT_LINES = store.Query(attachment_types=frozenset({protocol.HOOK_ADDITIONAL_CONTEXT}))
_QUESTION_PROMPT_LINES = store.Query(tool_names=frozenset({protocol.ASK_USER_QUESTION}))

_AUDITED_LINES = store.Query(
    either=(
        _TYPED_USER_LINES,
        copy.replace(_USER_LINES, is_error=True),
        _RIDER_LINES,
        _QUESTION_PROMPT_LINES,
        _QUEUED_COMMAND_LINES,
        _QUEUE_OPERATION_LINES,
    )
)


@dataclasses.dataclass(frozen=True)
class AuditedMessage:
    at: str
    id: str


class TranscriptMark(int):
    pass


def _place(line: transcript_file.PlacedLine) -> tuple[TranscriptMark, TranscriptMark]:
    return TranscriptMark(line.start), TranscriptMark(line.end)


_SWEEP_MARGIN_BYTES = 262144


def persisted_mark(value: object) -> TranscriptMark | None:
    if not isinstance(value, int | str):
        return None
    try:
        number = int(value)
    except ValueError:
        return None
    return TranscriptMark(number) if number >= text_lines.FILE_START else None


class _SizedFiles(Protocol):
    def size(self, path: str) -> int: ...


def end_mark(transcript: handle.Session, *, files: _SizedFiles) -> TranscriptMark | Unavailable:
    try:
        return TranscriptMark(files.size(_file_of(transcript)))
    except FileNotFoundError:
        return Unavailable.MISSING


def transcript_present(transcript: handle.Session, *, files: _SizedFiles) -> bool:
    return not isinstance(end_mark(transcript, files=files), Unavailable)


def transcript_identity(transcript: handle.Session, *, files: ports.RealPaths) -> handle.Session:
    return handle.named(transcript_file.transcript_identity(_file_of(transcript), files))


def confined(transcript: handle.Session, roots: Iterable[str], *, files: ports.RealPaths) -> handle.Session:
    path = _path_of(transcript)
    if not path:
        return handle.EMPTY
    resolved = files.real_path(path)
    inside = any(allowed_paths.within(resolved, files.real_path(folder)) for folder in roots)
    return handle.named(resolved) if inside else handle.EMPTY


def _named_in(folder: str, name: str, *, files: ports.RealPaths) -> handle.Session:
    return confined(handle.named(os.path.join(folder, name)), [folder], files=files)


def in_project(folder: str, session_id: str, *, files: ports.RealPaths) -> handle.Session:
    return _named_in(folder, _transcript_name(session_id), files=files)


class TranscriptStamp(tuple[int, int]):
    pass


class _StampedFiles(Protocol):
    def stamp(self, path: str) -> tuple[int, int] | None: ...


def transcript_stamp(transcript: handle.Session, *, files: _StampedFiles) -> TranscriptStamp | None:
    path = _file_of(transcript)
    stamp = files.stamp(path)
    return None if stamp is None else TranscriptStamp(stamp)


@dataclasses.dataclass(frozen=True)
class TranscriptFile:
    transcript: handle.Session
    modified: datetime


class _DatedFiles(Protocol):
    def is_dir(self, path: str) -> bool: ...

    def modified(self, path: str) -> float: ...


class ListedFiles(_DatedFiles, Protocol):
    def list_dir(self, path: str) -> list[str]: ...

    def is_file(self, path: str) -> bool: ...


class WalkedFiles(_DatedFiles, Protocol):
    def walk(self, root: str) -> Iterator[tuple[str, list[str], list[str]]]: ...


_TRANSCRIPT_SUFFIX = ".jsonl"


def _transcript_named(name: str) -> bool:
    return name.lower().endswith(_TRANSCRIPT_SUFFIX)


def _dated(paths: Iterable[str], files: _DatedFiles) -> list[TranscriptFile]:
    found: list[TranscriptFile] = []
    for path in paths:
        try:
            found.append(TranscriptFile(handle.named(path), datetime.fromtimestamp(files.modified(path), UTC)))
        except OSError:
            continue
    return found


def _names_in(folder: str, files: ListedFiles) -> list[str]:
    try:
        return sorted(files.list_dir(folder))
    except OSError:
        return []


def _listed(folder: str, files: ListedFiles) -> list[str]:
    return _names_in(folder, files) if files.is_dir(folder) else []


def _transcripts_named(folder: str, names: list[str], files: ListedFiles) -> list[TranscriptFile]:
    paths = (os.path.join(folder, name) for name in names if _transcript_named(name))
    return _dated((path for path in paths if files.is_file(path)), files)


def _found_in(folder: str, files: ListedFiles) -> list[TranscriptFile]:
    return _transcripts_named(folder, _listed(folder, files), files)


def transcripts_in(folder: str, *, files: ListedFiles) -> list[TranscriptFile] | Unavailable:
    if not files.is_dir(folder):
        return Unavailable.MISSING
    return _transcripts_named(folder, _names_in(folder, files), files)


def _transcript_name(session_id: str) -> str:
    return session_id + _TRANSCRIPT_SUFFIX


def session_id(transcript: handle.Session) -> str:
    return path_parts.stem(_file_of(transcript))


def known_session_id(transcript: handle.Session, given: str | None = None) -> str | None:
    return given or (session_id(transcript) if transcript else None)


def safe_id(transcript: handle.Session, given: str | None = None) -> str:
    return safe_names.safe_name(known_session_id(transcript, given))


def _subagent_parent(absolute: str) -> str | None:
    parent = os.path.dirname(absolute)
    return os.path.dirname(parent) if os.path.basename(parent).lower() == protocol.SUBAGENTS else None


def _owner(transcript: handle.Session) -> tuple[str, str]:
    absolute = os.path.abspath(_file_of(transcript))
    held_in = _subagent_parent(absolute)
    if held_in is None:
        return os.path.dirname(absolute), path_parts.stem(absolute)
    return os.path.dirname(held_in), os.path.basename(held_in)


def owner_id(transcript: handle.Session) -> str:
    _, owner = _owner(transcript)
    return owner


def temp_folder(transcript: handle.Session, temp_root: str) -> str:
    project, owner = _owner(transcript)
    return os.path.join(temp_root, os.path.basename(project), owner)


def _project_folder(transcript: handle.Session) -> str:
    return os.path.dirname(os.path.abspath(_file_of(transcript)))


def memory_folder(transcript: handle.Session) -> str:
    return os.path.join(_project_folder(transcript), protocol.MEMORY_FOLDER)


def registry_folder(transcript: handle.Session) -> str:
    config = os.path.dirname(os.path.dirname(_project_folder(transcript)))
    return os.path.join(config, protocol.SESSIONS_FOLDER)


def _session_folder(transcript: handle.Session) -> str:
    return path_parts.without_extension(os.path.abspath(_file_of(transcript)))


def _subagents_folder(transcript: handle.Session) -> str:
    return os.path.join(_session_folder(transcript), protocol.SUBAGENTS)


def with_subagents(transcript: handle.Session, *, files: ListedFiles) -> list[handle.Session]:
    folder = _subagents_folder(transcript)
    return [transcript, *(found.transcript for found in _found_in(folder, files))]


def _subfolders(folder: str, files: ListedFiles) -> list[str]:
    return [path for path in (os.path.join(folder, name) for name in _listed(folder, files)) if files.is_dir(path)]


def recent_peers(transcript: handle.Session, now: float, window: float, *, files: ListedFiles) -> list[handle.Session]:
    own_stem = os.path.normcase(_session_folder(transcript))
    projects = _subfolders(os.path.dirname(_project_folder(transcript)), files)
    folders = [
        *projects,
        *(os.path.join(held, protocol.SUBAGENTS) for project in projects for held in _subfolders(project, files)),
    ]
    return [
        found.transcript
        for folder in folders
        for found in _found_in(folder, files)
        if not os.path.normcase(os.path.abspath(_file_of(found.transcript))).startswith(own_stem)
        and now - found.modified.timestamp() <= window
    ]


def projects_folder(environ: Mapping[str, str], *, home: str | None = None) -> str:
    return os.path.join(claude_temp.config_folder(environ, home), protocol.PROJECTS_FOLDER)


_PROJECT_SLUG_CHARACTER = re.compile(r"[^A-Za-z0-9]")
_PROJECT_SLUG_REPLACEMENT = "-"


def workspace_projects(workspace: str, environ: Mapping[str, str], *, home: str | None = None) -> str:
    slug = _PROJECT_SLUG_CHARACTER.sub(_PROJECT_SLUG_REPLACEMENT, workspace)
    return os.path.join(projects_folder(environ, home=home), slug)


def by_id(
    session_id: str, environ: Mapping[str, str], *, files: ListedFiles, home: str | None = None
) -> handle.Session:
    projects = projects_folder(environ, home=home)
    name = _transcript_name(session_id)
    paths = (os.path.join(projects, project, name) for project in _listed(projects, files))
    found = _dated((path for path in paths if files.is_file(path)), files)
    newest = max(found, key=lambda transcript: transcript.modified, default=None)
    return handle.EMPTY if newest is None else newest.transcript


def transcript_for(
    named: str | None,
    session_id: str | None,
    environ: Mapping[str, str],
    *,
    files: ListedFiles,
    home: str | None = None,
) -> handle.Session:
    if named:
        return handle.named(named)
    if session_id:
        return by_id(session_id, environ, files=files, home=home)
    return handle.EMPTY


def chain_link(root: handle.Session, token: str, *, files: ports.RealPaths) -> handle.Session:
    if not root:
        return handle.EMPTY
    return in_project(_project_folder(root), token, files=files)


def transcripts_beside(transcript: handle.Session, *, files: ListedFiles) -> list[TranscriptFile]:
    return _found_in(_project_folder(transcript), files)


def transcripts_under(root: str, *, files: WalkedFiles) -> list[TranscriptFile]:
    if not files.is_dir(root):
        return []
    walked = files.walk(root)
    return _dated(
        (os.path.join(folder, name) for folder, _, names in walked for name in names if _transcript_named(name)), files
    )


def sweep_mark(transcript: handle.Session, *, transcripts: Adapters) -> TranscriptMark:
    try:
        end = end_mark(transcript, files=transcripts.files)
    except OSError:
        return TranscriptMark(text_lines.FILE_START)
    if isinstance(end, Unavailable):
        return TranscriptMark(text_lines.FILE_START)
    return TranscriptMark(transcript_file.window_start(end, _SWEEP_MARGIN_BYTES))


def audited_messages(
    transcript: handle.Session, mark: TranscriptMark, *, transcripts: Adapters
) -> list[AuditedMessage] | Unavailable:
    path = _path_of(transcript)
    found = _asked(store.records(path, copy.replace(_AUDITED_LINES, from_offset=mark), transcripts=transcripts))
    if isinstance(found, Unavailable):
        return found
    return [
        AuditedMessage(line.at, line.uuid + row.suffix if row.suffix else line.uuid)
        for line in audit_rows.cataloged(raw for _, raw in found)
        for row in map(_catalog_row, line.found)
        if row.kind == protocol.MESSAGE
    ]


def tool_calls(
    transcript: handle.Session,
    names: Collection[str],
    *,
    transcripts: Adapters,
    whole: InputTest | None = None,
) -> list[ToolCall] | Unavailable:
    path = _path_of(transcript)
    if not names:
        return []
    rows = _asked(store.indexed_rows(path, _calls_named(names), transcripts=transcripts))
    if isinstance(rows, Unavailable):
        return rows
    calls = _assembled(rows, names)
    if whole is None:
        return calls
    wanted = {call.id for call in calls if whole(call.name, call.input)}
    found = _call_lines(path, wanted, transcripts)
    if isinstance(found, Unavailable):
        return found
    return [_whole_input(call, wanted, found) for call in calls]


def _whole_input(call: ToolCall, wanted: Collection[str], found: _CallLines) -> ToolCall:
    if call.id not in wanted or call.id not in found.inputs:
        return call
    return copy.replace(call, input=found.inputs[call.id])


def judged_calls(
    transcript: handle.Session,
    judge: str,
    commands: Mapping[str, str],
    verdict_of: Callable[[str], object],
    *,
    transcripts: Adapters,
) -> dict[str, bool] | Unavailable:
    path = _path_of(transcript)
    stored = _asked(store.stored_verdicts(path, judge, transcripts=transcripts))
    if isinstance(stored, Unavailable):
        return stored
    fresh = {call_id: bool(verdict_of(command)) for call_id, command in commands.items() if call_id not in stored}
    if fresh:
        stored = _asked(store.kept_verdicts(path, judge, fresh, transcripts=transcripts))
        if isinstance(stored, Unavailable):
            return stored
    return {call_id: stored[call_id] for call_id in commands}


class Said(enum.StrEnum):
    TYPED = "typed"
    REJECTED = "rejected"
    ANSWERED = "answered"
    GOAL = "goal"
    MID_TURN = "mid-turn"
    PROMPT_ONLY = "prompt-only"
    RIDER = "rider"


@dataclasses.dataclass(frozen=True)
class OperatorMessage:
    said: Said
    text: str
    uuid: str | None
    at: datetime | None


_COMMAND_LEADS = (protocol.COMMAND_SLASH, protocol.TAG_OPEN)
_ABSORBED = "absorbed"
_SURFACED = "surfaced"
_HARNESS = "harness"
_PROMPT = "prompt"
_ABSORBED_LINES = store.Query(
    operations=frozenset({protocol.REMOVE}), operation_reasons=frozenset({protocol.ABSORBED_MID_TURN})
)
_OPERATOR_LINES = store.Query(
    either=(
        store.Query(origin_kinds=frozenset({protocol.HUMAN, protocol.AUTO_CONTINUATION})),
        _REJECTION_WORDS_LINES,
        store.Query(answers_question=True),
        _GOAL_STATUS_LINES,
        store.Query(types=frozenset({protocol.LAST_PROMPT_RECORD})),
        _ABSORBED_LINES,
        store.Query(surfaces_mid_turn=True),
        _RIDER_LINES,
    )
)

type _Found = tuple[str, str]


_TEXT_START = r"\A\s*"
_RE_STOP_GATE = re.compile(
    _TEXT_START + "(?:" + re.escape(protocol.STOP_FEEDBACK_PREFIX) + r"\s*)?" + re.escape(hook_marks.STOP_HOOK_MARK),
    re.IGNORECASE,
)
_RE_SYSTEM_REMINDER = re.compile(_TEXT_START + re.escape(protocol.SYSTEM_REMINDER_OPEN), re.IGNORECASE)
_RE_PEER_MESSAGE = re.compile(_TEXT_START + re.escape(protocol.PEER_MESSAGE_OPEN) + r"\b", re.IGNORECASE)


def _harness_written(text: str) -> bool:
    return any(pattern.match(text) for pattern in (_RE_STOP_GATE, _RE_SYSTEM_REMINDER, _RE_PEER_MESSAGE))


def _typed_text(record: dict[str, Any]) -> str | None:
    if (
        record.get(protocol.IS_META)
        or record.get(protocol.IS_COMPACT_SUMMARY)
        or columns.origin_kind(record) != protocol.HUMAN
    ):
        return None
    if record.get(protocol.TYPE) == protocol.ATTACHMENT:
        return columns.attachment_prompt(record) if columns.queued_command(record) is not None else None
    if record.get(protocol.TYPE) != protocol.USER:
        return None
    content = columns.content_of(record)
    if isinstance(content, str):
        return content
    blocks = columns.blocks_of(record)
    if columns.carries_result(blocks) or not columns.carries_text(record):
        return None
    return columns.content_text(blocks)


def _typed(record: dict[str, Any]) -> list[_Found]:
    text = _typed_text(record)
    return [(Said.TYPED, text)] if text and not _harness_written(text) else []


def _rejected(record: dict[str, Any]) -> list[_Found]:
    said = columns.rejection_said(record)
    return [(Said.REJECTED, said)] if said else []


def _answered(record: dict[str, Any]) -> list[_Found]:
    answers = columns.question_answers(record) or {}
    return [(Said.ANSWERED, text) for text in answers.values() if isinstance(text, str) and text.strip()]


def _pinned(record: dict[str, Any]) -> list[_Found]:
    status = _goal_status_of(record)
    if status is None or not status.pinned or status.condition is None:
        return []
    return [(Said.GOAL, status.condition)]


def _harness_prompt(record: dict[str, Any]) -> list[_Found]:
    if columns.origin_kind(record) != protocol.AUTO_CONTINUATION:
        return []
    prompt = columns.attachment_prompt(record)
    return [(_HARNESS, prompt)] if prompt is not None else []


def _last_prompt(record: dict[str, Any]) -> list[_Found]:
    folded = audit_rows.last_prompt_text(record)
    return [(_PROMPT, folded)] if folded else []


def _absorbed_content(record: dict[str, Any]) -> str | None:
    if (
        record.get(protocol.TYPE) != protocol.QUEUE_OPERATION
        or record.get(protocol.OPERATION) != protocol.REMOVE
        or record.get(protocol.OPERATION_REASON) != protocol.ABSORBED_MID_TURN
    ):
        return None
    return json_fields.text(record, protocol.CONTENT)


def _absorbed(record: dict[str, Any]) -> list[_Found]:
    content = _absorbed_content(record)
    return [(_ABSORBED, content)] if content and not content.startswith(protocol.TAG_OPEN) else []


def _surfaced(record: dict[str, Any]) -> list[_Found]:
    return [
        (_SURFACED, said) for said in columns.mid_turn_texts(record) if said and not said.startswith(protocol.TAG_OPEN)
    ]


def _mid_turn_of(record: dict[str, Any]) -> tuple[str | None, tuple[str, ...]]:
    return next((text for _, text in _absorbed(record)), None), tuple(text for _, text in _surfaced(record))


def _rider(record: dict[str, Any]) -> list[_Found]:
    if record.get(protocol.TYPE) != protocol.USER or columns.origin_kind(record) not in (None, protocol.HUMAN):
        return []
    if record.get(protocol.IS_META) or record.get(protocol.IS_COMPACT_SUMMARY):
        return []
    blocks = columns.blocks_of(record)
    if not columns.carries_result(blocks):
        return []
    said = columns.content_text(blocks).strip()
    if not said or said.startswith(protocol.TAG_OPEN) or _harness_written(said):
        return []
    return [(Said.RIDER, said)]


_CLASSIFIERS = (_typed, _rejected, _answered, _pinned, _harness_prompt, _last_prompt, _absorbed, _surfaced, _rider)


def _classified(record: dict[str, Any]) -> list[_Found]:
    return [found for classify in _CLASSIFIERS for found in classify(record)]


def _record_identity(record: dict[str, Any]) -> tuple[str | None, datetime | None]:
    return json_fields.text(record, protocol.UUID), columns.record_at(record)


type _Placed = tuple[int, OperatorMessage]


def _messages_of(lines: Iterable[bytes]) -> list[OperatorMessage]:
    held: list[_Placed] = []
    absorbed_texts: list[tuple[str | None, _Placed]] = []
    attached: set[str] = set()
    shown: set[str] = set()
    harness: set[str] = set()
    prompts: list[str] = []
    for position, line in enumerate(lines):
        record = columns.parsed(line)
        if record is None:
            continue
        uuid, at = _record_identity(record)
        if (source := columns.source_uuid(record)) is not None:
            attached.add(source)
        for kind, text in _classified(record):
            if kind == _ABSORBED:
                command = json_fields.text(record, protocol.COMMAND_UUID)
                absorbed_texts.append((command, (position, OperatorMessage(Said.MID_TURN, text, uuid, at))))
            elif kind == _SURFACED:
                shown.add(text)
            elif kind == _HARNESS:
                harness.add(text)
            elif kind == _PROMPT:
                prompts.append(text)
            else:
                held.append((position, OperatorMessage(Said(kind), text, uuid, at)))
    known = {message.text for _, message in held}
    absorbed = [
        placed
        for command, placed in absorbed_texts
        if placed[1].text in shown and placed[1].text not in known and command not in attached
    ]
    ordered = [message for _, message in sorted([*held, *absorbed], key=_position)]
    return ordered + _prompts_only(prompts, ordered, harness)


def _position(placed: _Placed) -> int:
    position, _ = placed
    return position


def _prompts_only(prompts: list[str], held: list[OperatorMessage], harness: set[str]) -> list[OperatorMessage]:
    folded = [plain_words.spaced(text) for text in (*(message.text for message in held), *harness)]
    kept: list[str] = []
    for prompt in prompts:
        if prompt.startswith(_COMMAND_LEADS) or prompt in kept or any(text.startswith(prompt) for text in folded):
            continue
        kept.append(prompt)
    return [OperatorMessage(Said.PROMPT_ONLY, prompt, None, None) for prompt in kept]


def operator_messages(transcript: handle.Session, *, transcripts: Adapters) -> list[OperatorMessage] | Unavailable:
    path = _path_of(transcript)
    lines = _asked(store.since(path, None, _OPERATOR_LINES, transcripts=transcripts))
    return lines if isinstance(lines, Unavailable) else _messages_of(lines)


def swept_operator_messages(
    transcript: handle.Session, *, files: ports.ByteLines
) -> list[OperatorMessage] | Unavailable:
    try:
        return _messages_of(files.byte_lines_from(_file_of(transcript), text_lines.FILE_START))
    except FileNotFoundError:
        return Unavailable.MISSING
    except OSError:
        return Unavailable.UNREADABLE


@dataclasses.dataclass(frozen=True)
class GoalStatus:
    met: bool | None
    condition: str | None
    pinned: bool
    at: datetime | None
    reason: str | None


type GoalEvent = OperatorMessage | GoalStatus
_PIN_KINDS = frozenset({Said.TYPED, Said.RIDER})


def _goal_status_of(record: dict[str, Any]) -> GoalStatus | None:
    attachment = columns.attachment_of(record)
    if record.get(protocol.TYPE) != protocol.ATTACHMENT or attachment.get(protocol.TYPE) != protocol.GOAL_STATUS:
        return None
    met = attachment.get(protocol.GOAL_MET)
    condition = json_fields.text(attachment, protocol.GOAL_CONDITION)
    return GoalStatus(
        met if isinstance(met, bool) else None,
        condition.strip() if condition and condition.strip() else None,
        attachment.get(protocol.GOAL_SENTINEL) is True,
        columns.record_at(record),
        json_fields.text(attachment, protocol.OPERATION_REASON),
    )


def _goal_events_of(lines: list[bytes]) -> list[GoalEvent]:
    events: list[GoalEvent] = []
    waiting: list[str] = []
    for line in lines:
        record = columns.parsed(line)
        if record is None:
            continue
        status = _goal_status_of(record)
        if status is not None:
            events.append(status)
            continue
        uuid, at = _record_identity(record)
        for kind, text in _classified(record):
            if kind == _ABSORBED:
                waiting.append(text)
            elif kind == _SURFACED and text in waiting:
                waiting.remove(text)
                events.append(OperatorMessage(Said.MID_TURN, text, uuid, at))
            elif kind in _PIN_KINDS:
                events.append(OperatorMessage(Said(kind), text, uuid, at))
    return events


def goal_events(transcript: handle.Session, *, transcripts: Adapters) -> list[GoalEvent] | Unavailable:
    path = _path_of(transcript)
    lines = _asked(store.since(path, None, _OPERATOR_LINES, transcripts=transcripts))
    return lines if isinstance(lines, Unavailable) else _goal_events_of(lines)


@dataclasses.dataclass(frozen=True)
class GoalPin:
    position: TranscriptOrder
    condition: str


def goal_pins(transcript: handle.Session, *, transcripts: Adapters) -> list[GoalPin] | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, None, _GOAL_STATUS_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    pins: list[GoalPin] = []
    for stored, line in placed:
        record = columns.parsed(line)
        status = _goal_status_of(record) if record is not None else None
        if stored is not None and status is not None and status.condition is not None:
            pins.append(GoalPin(TranscriptOrder(stored.rowid), status.condition))
    return pins


def _assistant_line(line: bytes) -> bool:
    record = columns.parsed(line)
    return record is not None and record.get(protocol.TYPE) == protocol.ASSISTANT


_SINCE_ASSISTANT = store.Boundary(_ASSISTANT_LINES, _assistant_line)


def stop_goal_verdict(transcript: handle.Session, *, transcripts: Adapters) -> bool | Unavailable | None:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _SINCE_ASSISTANT, _GOAL_STATUS_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    if not placed or not _assistant_line(placed[0][1]):
        return None
    for _, line in placed:
        record = columns.parsed(line)
        status = _goal_status_of(record) if record is not None else None
        if status is not None and not status.pinned and status.met is not None:
            return status.met
    return None


@dataclasses.dataclass(frozen=True)
class Turn:
    said: str | None
    start: TranscriptMark | None
    mid_turn: bool
    spoken: bool
    calls: tuple[str, ...]


NO_TURN = Turn(None, None, False, False, ())
_OPERATOR_KINDS = frozenset({Said.TYPED, Said.REJECTED, Said.RIDER})
_TURN_KINDS = _OPERATOR_KINDS | {_ABSORBED}
_MID_TURN_TYPES = frozenset({protocol.ATTACHMENT, protocol.QUEUE_OPERATION})
_TURN_INPUT = store.Query(
    either=(
        _HUMAN_LINES,
        _REJECTION_WORDS_LINES,
        _RIDER_LINES,
        _ABSORBED_LINES,
    )
)
_TURN_LINES = store.Query(either=(*_TURN_INPUT.either, _ASSISTANT_LINES))
_SIGNATURE_HEAD_CHARS = 64
_BASE64_QUANTUM = 4
_LABEL_SIZE_AT = 1
_LABEL_AT = 2
_BEFORE_LAST_BYTE = -1
_RECENT_CALLS = 64
_RE_SIGNATURE_LABEL = re.compile(rb"[a-z_]+")


def _operator_said(record: dict[str, Any]) -> str | None:
    return next((text for kind, text in _classified(record) if kind in _OPERATOR_KINDS), None)


def _turn_said(record: dict[str, Any]) -> str | None:
    return next((text for kind, text in _classified(record) if kind in _TURN_KINDS), None)


def _starts_turn(line: bytes) -> bool:
    record = columns.parsed(line)
    return record is not None and record.get(protocol.TYPE) != protocol.ATTACHMENT and _turn_said(record) is not None


_TURN_BOUNDARY = store.Boundary(_TURN_INPUT, _starts_turn)


def _signature_label(signature: object) -> str | None:
    if not isinstance(signature, str) or not signature:
        return None
    head = signature[:_SIGNATURE_HEAD_CHARS]
    try:
        raw = base64.b64decode(head[: len(head) - len(head) % _BASE64_QUANTUM])
    except ValueError:
        return None
    for position, byte in enumerate(raw[:_BEFORE_LAST_BYTE]):
        if byte != protocol.SIGNATURE_LABEL_TAG:
            continue
        size = raw[position + _LABEL_SIZE_AT]
        label = raw[position + _LABEL_AT : position + _LABEL_AT + size]
        if size and len(label) == size and _RE_SIGNATURE_LABEL.fullmatch(label):
            return label.decode()
    return None


def _shown_words(block: object) -> str | None:
    kind = json_fields.text(block, protocol.TYPE)
    if kind == protocol.TEXT:
        words = json_fields.text(block, protocol.TEXT)
    elif (
        kind == protocol.THINKING
        and isinstance(block, dict)
        and _signature_label(block.get(protocol.SIGNATURE)) == protocol.NARRATION
    ):
        words = json_fields.text(block, protocol.THINKING)
    else:
        return None
    return words.strip() if words and words.strip() else None


def _shown(block: object) -> bool:
    return _shown_words(block) is not None


def _makes_a_call(line: bytes) -> bool:
    record = columns.parsed(line)
    return record is not None and _calls_tools(record)


_LAST_CALLS_BOUNDARY = store.Boundary(_ASSISTANT_LINES, _makes_a_call, store.PREVIOUS)


def shown_since_last_call(
    transcript: handle.Session, current_call: str | None, *, transcripts: Adapters
) -> str | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _LAST_CALLS_BOUNDARY, _ASSISTANT_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    last_call: str | None = None
    after_last: list[str] = []
    before_last: list[str] = []
    for found, line in placed:
        record = columns.parsed(line) if found is not None else None
        for block in columns.blocks_of(record) if record is not None else []:
            called = columns.use_id(block)
            if called is not None:
                before_last, last_call, after_last = after_last, called, []
            elif (words := _shown_words(block)) is not None:
                after_last.append(words)
    texts = before_last + after_last if current_call is not None and last_call == current_call else after_last
    return text_lines.LINE_END.join(texts)


def _absorbed_command(record: dict[str, Any]) -> str | None:
    if _absorbed_content(record) is None:
        return None
    return json_fields.text(record, protocol.COMMAND_UUID)


def _turn_after_assistant(turn: Turn, record: dict[str, Any]) -> Turn:
    for block in columns.blocks_of(record):
        if columns.is_tool_use(block):
            called = columns.use_id(block)
            calls = turn.calls if called is None else (*turn.calls, called)[-_RECENT_CALLS:]
            turn = copy.replace(turn, calls=calls)
        elif _shown(block):
            turn = copy.replace(turn, spoken=True)
    return turn


def _turn_step(turn: Turn, stored: store.Stored | None, record: dict[str, Any], absorbed: set[str]) -> Turn:
    said = _turn_said(record)
    kind = record.get(protocol.TYPE)
    if said is None:
        return _turn_after_assistant(turn, record) if turn.said is not None and kind == protocol.ASSISTANT else turn
    if kind == protocol.ATTACHMENT and columns.source_uuid(record) in absorbed:
        return turn
    start = None if stored is None else TranscriptMark(stored.row.start)
    return Turn(said, start, kind in _MID_TURN_TYPES, False, ())


def _turn_of(placed: list[store.Placed]) -> Turn:
    turn = NO_TURN
    absorbed: set[str] = set()
    for stored, line in placed:
        record = columns.parsed(line)
        if record is None:
            continue
        command = _absorbed_command(record)
        if command:
            absorbed.add(command)
        turn = _turn_step(turn, stored, record, absorbed)
    return turn


def current_turn(transcript: handle.Session, *, transcripts: Adapters) -> Turn | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _TURN_BOUNDARY, _TURN_LINES, transcripts=transcripts))
    return placed if isinstance(placed, Unavailable) else _turn_of(placed)


@dataclasses.dataclass(frozen=True)
class TurnOrigin:
    kind: str | None
    typed: bool | None


UNOPENED = TurnOrigin(None, None)
_ORIGIN_LINES = store.Query(types=frozenset({protocol.USER, protocol.ATTACHMENT}))


def _operator_queued(record: dict[str, Any]) -> bool:
    if record.get(protocol.TYPE) != protocol.ATTACHMENT or columns.origin_kind(record) != protocol.HUMAN:
        return False
    prompt = columns.attachment_prompt(record)
    return prompt is None or protocol.PEER_MESSAGE_OPEN not in prompt


def _opens_with_origin(line: bytes) -> bool:
    record = columns.parsed(line)
    return record is not None and columns.opens_turn(record) and columns.origin_kind(record) is not None


_OPENING_LINES = store.Query(opens_turn=True)
_ORIGIN_BOUNDARY = store.Boundary(_OPENING_LINES, _opens_with_origin)


def _origin_step(state: TurnOrigin, record: dict[str, Any]) -> TurnOrigin:
    if _operator_queued(record):
        return TurnOrigin(state.kind, True)
    if not columns.opens_turn(record):
        return state
    kind = columns.origin_kind(record)
    if kind:
        return TurnOrigin(kind, kind == protocol.HUMAN)
    return TurnOrigin(state.kind or protocol.HUMAN, state.typed is not False)


def turn_origin(transcript: handle.Session, *, transcripts: Adapters) -> TurnOrigin | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _ORIGIN_BOUNDARY, _ORIGIN_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    state = UNOPENED
    for _, line in placed:
        record = columns.parsed(line)
        if record is not None:
            state = _origin_step(state, record)
    return state


def _opens_turn_line(line: bytes) -> bool:
    record = columns.parsed(line)
    return record is not None and columns.opens_turn(record)


_TURN_OPEN = store.Boundary(_OPENING_LINES, _opens_turn_line)


@dataclasses.dataclass(frozen=True)
class Opening:
    origin: str | None
    text: str
    called: bool


def _calls_tools(record: dict[str, Any]) -> bool:
    return record.get(protocol.TYPE) == protocol.ASSISTANT and bool(columns.tool_uses(record))


def turn_opening(transcript: handle.Session, *, transcripts: Adapters) -> Opening | Unavailable | None:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _TURN_OPEN, _ASSISTANT_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    opening: Opening | None = None
    for _, line in placed:
        record = columns.parsed(line)
        if record is None:
            continue
        if columns.opens_turn(record):
            opening = Opening(columns.origin_kind(record), columns.message_text(record), False)
        elif opening is not None and _calls_tools(record):
            opening = copy.replace(opening, called=True)
    return opening


def turn_tool_calls(
    transcript: handle.Session, names: Collection[str], *, transcripts: Adapters
) -> list[CallResult] | Unavailable:
    path = _path_of(transcript)
    return _call_results_since(path, _TURN_OPEN, names, _every_call, transcripts)


_QUOTABLE_LINES = store.Query(
    either=(
        _USER_LINES,
        _QUEUED_COMMAND_LINES,
    )
)


_RE_PEER_MESSAGE_ANYWHERE = re.compile(re.escape(protocol.PEER_MESSAGE_OPEN) + r"\b", re.IGNORECASE)


def _quotable_of(record: dict[str, Any]) -> list[str]:
    prompt = columns.attachment_prompt(record)
    content = columns.content_of(record)
    texts = [text for text in (prompt, content) if isinstance(text, str) and _RE_PEER_MESSAGE_ANYWHERE.search(text)]
    return texts + [
        text for block in columns.tool_results(record) if (text := artifact_db_calls.result_text(block)) is not None
    ]


def quotable_since_operator(transcript: handle.Session, *, transcripts: Adapters) -> list[str] | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _HUMAN_BOUNDARY, _QUOTABLE_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    return [
        text
        for stored, line in placed
        if stored is not None
        and stored.row.origin_kind != protocol.HUMAN
        and (record := columns.parsed(line)) is not None
        for text in _quotable_of(record)
    ]


_MATRIX_STAMP_DIGITS = 14
_MATRIX_PATH_GROUP = "path"
_MATRIX_STAMP_GROUP = "stamp"
_RE_MATRIX_REQUEST = re.compile(
    re.escape(hook_marks.MATRIX_REQUEST_WORDS)
    + rf" (?P<{_MATRIX_PATH_GROUP}>[^;\r\n]*?"
    + re.escape(hook_marks.MATRIX_FILE_PREFIX)
    + rf"(?P<{_MATRIX_STAMP_GROUP}>\d{{{_MATRIX_STAMP_DIGITS}}})"
    + re.escape(session_home.JSON_SUFFIX)
    + ")"
)
_ESCAPED_SEPARATOR = "\\\\"
_SEPARATOR = "\\"
_MATRIX_LINES = store.Query(requests_matrix=True)


@dataclasses.dataclass(frozen=True)
class MatrixRequest:
    stamp: str
    path: str


def matrix_requests(transcript: handle.Session, *, transcripts: Adapters) -> list[MatrixRequest] | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, None, _MATRIX_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    found: list[MatrixRequest] = []
    for _, line in placed:
        text = line.decode(text_lines.UTF8, errors=text_lines.REPLACE).replace(_ESCAPED_SEPARATOR, _SEPARATOR)
        found.extend(
            MatrixRequest(match.group(_MATRIX_STAMP_GROUP), match.group(_MATRIX_PATH_GROUP).strip())
            for match in _RE_MATRIX_REQUEST.finditer(text)
        )
    return found


@dataclasses.dataclass(frozen=True)
class ReviewerSession:
    first_user: str | None
    last_assistant: str | None
    tool_uses: int


_FIRST_USER_LINE = copy.replace(_USER_LINES, oldest=1)
_LAST_ASSISTANT_LINE = copy.replace(_ASSISTANT_LINES, has_text=True, newest=1)


def _placed_texts(placed: Iterable[tuple[object, bytes]]) -> list[str]:
    return [text for _, line in placed if (record := columns.parsed(line)) for text in columns.message_texts(record)]


def reviewer_session(transcript: handle.Session, *, transcripts: Adapters) -> ReviewerSession | Unavailable:
    path = _path_of(transcript)
    first = _asked(store.records(path, _FIRST_USER_LINE, transcripts=transcripts))
    if isinstance(first, Unavailable):
        return first
    last = _asked(store.records(path, _LAST_ASSISTANT_LINE, transcripts=transcripts))
    if isinstance(last, Unavailable):
        return last
    uses = _asked(store.counted_uses(path, _ASSISTANT_LINES, transcripts=transcripts))
    if isinstance(uses, Unavailable):
        return uses
    first_texts, last_texts = _placed_texts(first), _placed_texts(last)
    return ReviewerSession(
        text_lines.LINE_END.join(first_texts) if first_texts else None,
        last_texts[-1] if last_texts else None,
        uses,
    )


_EARLIEST = datetime.min.replace(tzinfo=UTC)
_NEWEST_TIMED_HUMAN = copy.replace(_HUMAN_LINES, since=_EARLIEST, newest=1)


def newest_operator_time(transcript: handle.Session, *, transcripts: Adapters) -> datetime | Unavailable | None:
    path = _path_of(transcript)
    rows = _asked(store.indexed_rows(path, _NEWEST_TIMED_HUMAN, transcripts=transcripts))
    if isinstance(rows, Unavailable):
        return rows
    return rows[-1].row.timestamp if rows else None


@dataclasses.dataclass(frozen=True)
class AdvisorCall:
    at: datetime | None
    preceding: str


_NEWEST_ADVISOR_CALL = store.Query(calls_advisor=True, newest=1)
_PREVIOUS_ASSISTANT_LINE = store.Query(types=frozenset({protocol.ASSISTANT}), newest=1)


def newest_advisor_call(transcript: handle.Session, *, transcripts: Adapters) -> AdvisorCall | Unavailable | None:
    path = _path_of(transcript)
    found = _asked(store.records(path, _NEWEST_ADVISOR_CALL, transcripts=transcripts))
    if isinstance(found, Unavailable):
        return found
    if not found:
        return None
    called, line = found[-1]
    record = columns.parsed(line) or {}
    response = columns.response_id(record)
    texts = columns.texts_before_advisor(record)
    before = called.rowid
    while response is not None:
        query = copy.replace(_PREVIOUS_ASSISTANT_LINE, before=before)
        earlier = _asked(store.records(path, query, transcripts=transcripts))
        if isinstance(earlier, Unavailable):
            return earlier
        prior = columns.parsed(earlier[-1][1]) if earlier else None
        if prior is None or columns.response_id(prior) != response:
            break
        texts[:0] = columns.message_texts(prior)
        before = earlier[-1][0].rowid
    return AdvisorCall(called.row.timestamp, text_lines.LINE_END.join(texts))


_FIRST_STAMPED = store.Query(since=_EARLIEST, oldest=1)


def first_stamp(transcript: handle.Session, *, transcripts: Adapters) -> datetime | Unavailable | None:
    path = _path_of(transcript)
    rows = _asked(store.indexed_rows(path, _FIRST_STAMPED, transcripts=transcripts))
    if isinstance(rows, Unavailable):
        return rows
    return next((stored.row.timestamp for stored in rows), None)


@dataclasses.dataclass(frozen=True)
class SessionStart:
    at: datetime | None
    saved: str | None
    read: bool
    text: str


def _hook_context(record: dict[str, Any], event: str) -> str | None:
    attachment = columns.attachment_of(record)
    if (
        attachment.get(protocol.TYPE) != protocol.HOOK_ADDITIONAL_CONTEXT
        or attachment.get(protocol.HOOK_EVENT) != event
    ):
        return None
    content = attachment.get(protocol.CONTENT)
    parts = content if isinstance(content, list) else [content]
    return text_lines.LINE_END.join(part for part in parts if isinstance(part, str))


def _start_context(record: dict[str, Any]) -> SessionStart | None:
    text = _hook_context(record, protocol.SESSION_START)
    if text is None:
        return None
    found = protocol.SAVED_OUTPUT.search(text)
    saved = found.group(protocol.SAVED_PATH_GROUP).strip() if found else None
    return SessionStart(columns.record_at(record), saved, False, text)


def _starts_session(line: bytes) -> bool:
    record = columns.parsed(line)
    return record is not None and _start_context(record) is not None


_START_CONTEXT_LINES = copy.replace(_HOOK_CONTEXT_LINES, hook_events=frozenset({protocol.SESSION_START}))
_START_BOUNDARY = store.Boundary(_START_CONTEXT_LINES, _starts_session)
_FILE_READ_TOOLS = (protocol.READ,)
_READ_LINES = store.Query(tool_names=frozenset(_FILE_READ_TOOLS))


def _spelled_path(path: str) -> str:
    return os.path.normcase(os.path.normpath(path.strip()))


def session_start(transcript: handle.Session, *, transcripts: Adapters) -> SessionStart | Unavailable | None:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _START_BOUNDARY, _READ_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    first = columns.parsed(placed[0][1]) if placed else None
    start = _start_context(first) if first is not None else None
    if start is None or start.saved is None:
        return start
    saved = _spelled_path(start.saved)

    def reads_saved(_name: str, given: Mapping[str, Any]) -> bool:
        target = json_fields.text(given, protocol.FILE_PATH)
        return target is not None and _spelled_path(target) == saved

    results = _call_results_of(placed[1:], _FILE_READ_TOOLS, reads_saved)
    return copy.replace(start, read=True) if any(not result.is_error for result in results) else start


_MACHINE_WAKE_ORIGINS = frozenset({protocol.PEER, protocol.TASK_NOTIFICATION})
_RE_IDLE_NOTICE = re.compile(_TEXT_START + re.escape(protocol.IDLE_NOTICE), re.IGNORECASE)
_RE_TASK_NOTIFICATION = re.compile(_TEXT_START + re.escape(protocol.NOTIFICATION_OPEN), re.IGNORECASE)
UNKNOWN_LABEL = "?"


def _machine_wake(record: dict[str, Any], text: str) -> bool:
    kind = columns.kind_of(record.get(protocol.ORIGIN))
    if kind:
        return kind in _MACHINE_WAKE_ORIGINS
    if record.get(protocol.IS_META) is True and _RE_IDLE_NOTICE.match(text):
        return True
    return bool(_RE_PEER_MESSAGE.match(text) or _RE_TASK_NOTIFICATION.match(text))


def _starts_woken_turn(record: dict[str, Any]) -> bool:
    content = columns.content_of(record)
    return record.get(protocol.TYPE) == protocol.USER and isinstance(content, str) and _machine_wake(record, content)


def _feedback_text(record: dict[str, Any]) -> str | None:
    if record.get(protocol.TYPE) == protocol.ATTACHMENT:
        context = _hook_context(record, protocol.STOP_EVENT)
        return None if context is None else context.strip()
    if record.get(protocol.TYPE) != protocol.USER:
        return None
    return _stop_feedback(columns.message_text(record))


def _stop_feedback(text: str) -> str | None:
    stripped = text.lstrip()
    if not stripped.startswith(protocol.STOP_FEEDBACK_PREFIX):
        return None
    return stripped.removeprefix(protocol.STOP_FEEDBACK_PREFIX).strip()


_OPERATOR_ACTION_PREFIXES = (protocol.SHELL_INPUT_OPEN, protocol.INTERRUPT_MARK)
_OPENER_PAGE = 64
_OPENER_LINES = store.Query(
    either=(
        _TYPED_USER_LINES,
        _HOOK_CONTEXT_LINES,
    )
)


class _Opener(enum.StrEnum):
    TYPED = "typed"
    UNPROMPTED = "unprompted"


def _operator_action(record: dict[str, Any]) -> bool:
    content = columns.content_of(record)
    texts = (
        [content]
        if isinstance(content, str)
        else [json_fields.text(block, protocol.TEXT) for block in columns.blocks_of(record)]
    )
    return any(text is not None and text.lstrip().startswith(_OPERATOR_ACTION_PREFIXES) for text in texts)


def _opener_of(record: dict[str, Any]) -> _Opener | None:
    kind = record.get(protocol.TYPE)
    if kind == protocol.ATTACHMENT:
        return _Opener.UNPROMPTED if _feedback_text(record) is not None else None
    if kind != protocol.USER:
        return None
    rides = columns.carries_result(columns.blocks_of(record))
    origin = columns.origin_kind(record)
    if not record.get(protocol.IS_META) and not rides and (origin == protocol.HUMAN or _operator_action(record)):
        return _Opener.TYPED
    if origin in _MACHINE_WAKE_ORIGINS:
        return _Opener.UNPROMPTED
    if record.get(protocol.IS_META) and _feedback_text(record) is not None:
        return _Opener.UNPROMPTED
    return None


def opened_unprompted(
    transcript: handle.Session, position: TranscriptOrder, *, transcripts: Adapters
) -> bool | Unavailable:
    path = _path_of(transcript)
    before: int = position
    while True:
        query = copy.replace(_OPENER_LINES, before=before, newest=_OPENER_PAGE)
        found = _asked(store.records(path, query, transcripts=transcripts))
        if isinstance(found, Unavailable):
            return found
        if not found:
            return False
        for _, line in sorted(found, key=lambda placed: placed[0].rowid, reverse=True):
            record = columns.parsed(line)
            opener = _opener_of(record) if record is not None else None
            if opener is not None:
                return opener == _Opener.UNPROMPTED
        before = min(stored.rowid for stored, _ in found)


_PEER_DELIVERY_LINES = store.Query(
    either=(
        store.Query(origin_kinds=frozenset({protocol.PEER})),
        store.Query(
            types=frozenset({protocol.QUEUE_OPERATION}), operation_reasons=frozenset({protocol.ABSORBED_MID_TURN})
        ),
    )
)
_PEER_SEND_TOOLS = (protocol.SEND_MESSAGE,)
_PEER_ADDRESS_GROUP = "address"
_PEER_NAME_GROUP = "name"
_PEER_BODY_GROUP = "body"
_RE_PEER_BLOCK = re.compile(
    re.escape(protocol.PEER_MESSAGE_OPEN)
    + rf'\s+{protocol.PEER_FROM_ATTRIBUTE}="(?P<{_PEER_ADDRESS_GROUP}>[^"]+)"'
    + rf'(?:\s+{protocol.PEER_NAME_ATTRIBUTE}="(?P<{_PEER_NAME_GROUP}>[^"]*)")?[^>]*>'
    + rf"(?P<{_PEER_BODY_GROUP}>.*?)</"
    + re.escape(protocol.PEER_MESSAGE_TAG)
    + ">",
    re.S,
)


@dataclasses.dataclass(frozen=True)
class PeerMessage:
    address: str
    name: str | None
    body: str


def _absorbed_peer_text(record: dict[str, Any]) -> str | None:
    content = _absorbed_content(record)
    return content if content is not None and content.lstrip().startswith(protocol.PEER_MESSAGE_OPEN) else None


def _delivered_texts(record: dict[str, Any]) -> list[str]:
    queued = _absorbed_peer_text(record)
    if queued is not None:
        return [queued]
    if columns.origin_kind(record) != protocol.PEER:
        return []
    found = [
        columns.content_of(record),
        columns.attachment_of(record).get(protocol.PROMPT),
    ]
    return [text for text in found if isinstance(text, str)]


def peer_messages_in(text: str) -> list[PeerMessage]:
    return [
        PeerMessage(
            match.group(_PEER_ADDRESS_GROUP), match.group(_PEER_NAME_GROUP), match.group(_PEER_BODY_GROUP).strip()
        )
        for match in _RE_PEER_BLOCK.finditer(text)
    ]


def unanswered_peer_messages(
    transcript: handle.Session, needs_reply: Callable[[str], bool], *, transcripts: Adapters
) -> dict[str, PeerMessage] | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, None, _PEER_DELIVERY_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    sends = tool_calls(transcript, _PEER_SEND_TOOLS, transcripts=transcripts)
    if isinstance(sends, Unavailable):
        return sends
    pending: dict[str, PeerMessage] = {}
    seen: list[str] = []
    for _, record, target in _peer_events(placed, sends):
        if record is None:
            pending = _unanswered_after(pending, target)
            continue
        source = columns.source_uuid(record)
        if source is not None and source in seen:
            seen.remove(source)
            continue
        command = json_fields.text(record, protocol.COMMAND_UUID)
        if command is not None and _absorbed_peer_text(record) is not None:
            seen.append(command)
        pending.update((message.address, message) for message in _delivered_asks(record, needs_reply))
    return pending


type _PeerEvent = tuple[int, dict[str, Any] | None, str | None]


def _peer_events(placed: list[store.Placed], sends: list[ToolCall]) -> list[_PeerEvent]:
    events: list[_PeerEvent] = []
    for found, line in placed:
        record = None if found is None else columns.parsed(line)
        if found is not None and record is not None:
            events.append((found.rowid, record, None))
    events += [(call.position, None, json_fields.text(call.input, protocol.SEND_TO)) for call in sends]
    return sorted(events, key=lambda event: event[0])


def _unanswered_after(pending: dict[str, PeerMessage], target: str | None) -> dict[str, PeerMessage]:
    return {address: ask for address, ask in pending.items() if target is None or target.strip() != address}


def _delivered_asks(record: dict[str, Any], needs_reply: Callable[[str], bool]) -> list[PeerMessage]:
    return [
        message for text in _delivered_texts(record) for message in peer_messages_in(text) if needs_reply(message.body)
    ]


_NEWEST_SUMMARY = store.Query(is_compact_summary=True, newest=1)


@dataclasses.dataclass(frozen=True)
class FileRead:
    limit: int | None
    offset: int | None
    shown: str | None


def _whole_number(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def file_reads_since_compaction(
    transcript: handle.Session, reads_file: Callable[[str], bool], *, transcripts: Adapters
) -> list[FileRead] | Unavailable:
    path = _path_of(transcript)
    summary = _asked(store.indexed_rows(path, _NEWEST_SUMMARY, transcripts=transcripts))
    if isinstance(summary, Unavailable):
        return summary
    after = summary[0].rowid if summary else store.NO_ROW

    calls = tool_calls(transcript, _FILE_READ_TOOLS, transcripts=transcripts)
    if isinstance(calls, Unavailable):
        return calls
    wanted = [
        call
        for call in calls
        if call.position > after
        and isinstance(target := call.input.get(protocol.FILE_PATH), str)
        and reads_file(target)
    ]
    found = _call_lines(path, [call.id for call in wanted], transcripts)
    if isinstance(found, Unavailable):
        return found
    return [_file_read(found.inputs.get(call.id, call.input), found.texts.get(call.id)) for call in wanted]


def _file_read(given: Mapping[str, Any], text: str | None) -> FileRead:
    limit = _whole_number(given.get(protocol.READ_LIMIT))
    offset = _whole_number(given.get(protocol.READ_OFFSET))
    return FileRead(limit, offset, text if limit is None and offset is None else None)


_HALT_LINES = store.Query(attachment_types=frozenset({protocol.HALT_ATTACHMENT}))


@dataclasses.dataclass(frozen=True)
class Halt:
    at: datetime | None
    message: str


def halts(transcript: handle.Session, *, transcripts: Adapters) -> list[Halt] | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, None, _HALT_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    found: list[Halt] = []
    for _, line in placed:
        record = columns.parsed(line)
        message = json_fields.text(columns.attachment_of(record), protocol.MESSAGE) if record is not None else None
        if message is not None:
            found.append(Halt(columns.record_at(record), message))
    return found


_NEWEST_LOCAL_COMMANDS = store.Query(types=frozenset({protocol.SYSTEM}), subtypes=frozenset({protocol.LOCAL_COMMAND}))
_ANY_SPACE = r"\s*"
_RE_GOAL_CLEAR = re.compile(
    "^"
    + _ANY_SPACE
    + _ANY_SPACE.join(
        re.escape(part)
        for part in (
            protocol.GOAL_COMMAND_LINE,
            protocol.GOAL_MESSAGE_LINE,
            protocol.COMMAND_ARGS_OPEN + protocol.GOAL_CLEAR_ARGUMENT + protocol.COMMAND_ARGS_CLOSE,
        )
    )
    + _ANY_SPACE
    + "$"
)


@dataclasses.dataclass(frozen=True)
class LocalCommand:
    uuid: str
    at: datetime | None


def newest_goal_clear(transcript: handle.Session, *, transcripts: Adapters) -> LocalCommand | Unavailable | None:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, None, _NEWEST_LOCAL_COMMANDS, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    for _, line in reversed(placed):
        record = columns.parsed(line)
        content = json_fields.text(record, protocol.CONTENT)
        uuid = json_fields.text(record, protocol.UUID)
        if content is not None and uuid is not None and _RE_GOAL_CLEAR.match(content):
            return LocalCommand(uuid, columns.record_at(record))
    return None


_STOP_FEEDBACK_LINES = store.Query(
    either=(
        copy.replace(_USER_LINES, is_meta=True),
        _HOOK_CONTEXT_LINES,
    )
)


def marked_feedback_count(transcript: handle.Session, marker: str, *, transcripts: Adapters) -> int | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, None, _STOP_FEEDBACK_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    texts = [_feedback_text(record) for _, line in placed if (record := columns.parsed(line)) is not None]
    return sum(1 for text in texts if text is not None and marker in text)


class ContentShape(enum.Enum):
    BLOCKS = enum.auto()
    TEXT = enum.auto()
    ABSENT = enum.auto()


def _content_shape(record: dict[str, Any]) -> tuple[ContentShape, tuple[str, ...]]:
    content = columns.content_of(record)
    if isinstance(content, list):
        kinds = tuple(str(block.get(protocol.TYPE, UNKNOWN_LABEL)) for block in content if isinstance(block, dict))
        return ContentShape.BLOCKS, kinds
    return (ContentShape.TEXT if isinstance(content, str) else ContentShape.ABSENT), ()


@dataclasses.dataclass(frozen=True)
class Newest:
    type: str | None
    at: datetime | None
    shape: ContentShape
    block_types: tuple[str, ...]


@dataclasses.dataclass(frozen=True)
class Used:
    name: str | None
    command: str | None
    target: str | None
    sent_to: str | None
    message: str | None
    is_work: bool


@dataclasses.dataclass(frozen=True)
class TurnFacts:
    assistant_text: str | None = None
    operator_text: str | None = None
    machine_woke: bool = False
    tool_lines: int = 0
    newest: Newest | None = None
    unparsed: int = 0
    ends_on_line: bool | None = None
    uses: tuple[Used, ...] = ()
    uses_before_block: int | None = None
    work_before_block: int | None = None
    turn_texts: tuple[tuple[datetime | None, str], ...] = ()


def _used(block: dict[str, Any]) -> Used:
    name, given = columns.tool_use(block)
    target = json_fields.text(given, protocol.FILE_PATH) or json_fields.text(given, protocol.NOTEBOOK_PATH)
    return Used(
        name,
        json_fields.text(given, protocol.COMMAND),
        target,
        json_fields.text(given, protocol.SEND_TO),
        json_fields.text(given, protocol.MESSAGE),
        tool_work.call_is_work(name, given),
    )


def _refuses(text: str | None) -> bool:
    if not text:
        return False
    return bool(_RE_STOP_GATE.match(text)) or _stop_feedback(text) is not None


def _latched(facts: TurnFacts) -> TurnFacts:
    if facts.uses_before_block is not None:
        return facts
    work = sum(1 for call in facts.uses if call.is_work)
    return copy.replace(facts, uses_before_block=len(facts.uses), work_before_block=work)


def _user_step(facts: TurnFacts, record: dict[str, Any]) -> tuple[TurnFacts, bool]:
    is_prose = isinstance(columns.content_of(record), str) or columns.carries_text(record)
    if not is_prose or record.get(protocol.IS_COMPACT_SUMMARY) is True:
        return facts, False
    text = columns.message_text(record)
    if _refuses(text):
        return _latched(facts), False
    woke = _machine_wake(record, text)
    if record.get(protocol.IS_META) is True and not woke:
        return facts, False
    if facts.operator_text is None and not facts.machine_woke:
        facts = copy.replace(facts, machine_woke=woke, operator_text=None if woke else text)
    return facts, not _RE_SYSTEM_REMINDER.match(text) and not columns.carries_result(columns.blocks_of(record))


def _ends_operator_turn(line: bytes) -> bool:
    record = columns.parsed(line)
    return (
        record is not None
        and record.get(protocol.TYPE) == protocol.USER
        and protocol.MESSAGE in record
        and _user_step(TurnFacts(), record)[1]
    )


def _assistant_step(facts: TurnFacts, record: dict[str, Any]) -> TurnFacts:
    uses = columns.tool_uses(record)
    if uses:
        called = tuple(_used(block) for block in uses)
        facts = copy.replace(facts, tool_lines=facts.tool_lines + 1, uses=facts.uses + called)
    if not isinstance(columns.content_of(record), list):
        return facts
    text = columns.content_text(columns.blocks_of(record)).strip()
    if not facts.assistant_text:
        return copy.replace(facts, assistant_text=text or facts.assistant_text)
    if text:
        return copy.replace(facts, turn_texts=(*facts.turn_texts, (columns.record_at(record), text)))
    return facts


def _facts_step(facts: TurnFacts, record: dict[str, Any]) -> tuple[TurnFacts, bool]:
    if record.get(protocol.TYPE) == protocol.ATTACHMENT:
        return (_latched(facts) if _refuses(_feedback_text(record)) else facts), False
    if protocol.TYPE not in record or protocol.MESSAGE not in record:
        return facts, False
    if facts.newest is None:
        newest = Newest(json_fields.text(record, protocol.TYPE), columns.record_at(record), *_content_shape(record))
        facts = copy.replace(facts, newest=newest)
    if record.get(protocol.TYPE) == protocol.USER:
        return _user_step(facts, record)
    if record.get(protocol.TYPE) == protocol.ASSISTANT:
        return _assistant_step(facts, record), False
    return facts, False


_TURN_END = store.Boundary(_TYPED_USER_LINES, _ends_operator_turn)
_FACT_LINES = store.Query(either=(store.Query(types=store.BROAD_TYPES), store.Query(unparsed=True)))


def _facts_of(placed: list[store.Placed]) -> TurnFacts:
    facts = TurnFacts(ends_on_line=placed[-1][1].endswith(transcript_file.LF) if placed else None)
    for _, line in reversed(placed):
        if not line.strip():
            continue
        record = columns.parsed(line)
        if record is None:
            facts = copy.replace(facts, unparsed=facts.unparsed + 1)
            continue
        facts, ended = _facts_step(facts, record)
        if ended:
            break
    return facts


def turn_facts(transcript: handle.Session, *, transcripts: Adapters) -> TurnFacts | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _TURN_END, _FACT_LINES, transcripts=transcripts, include_partial=True))
    return placed if isinstance(placed, Unavailable) else _facts_of(placed)


class InputMarker(str):
    pass


@dataclasses.dataclass(frozen=True)
class OperatorInput:
    text: str | None
    marker: InputMarker
    start: TranscriptMark


@dataclasses.dataclass
class _Entry:
    text: str | None
    record: dict[str, Any]
    start: int
    order: int | None
    marker: str | None
    taken: bool = False
    operator: bool = True


_QUEUED_MARKER = "queued:"
_RIDER_MARKER = "rider:"
_PROMPT_MARKER = "prompt:"
_OFFSET_MARKER = "offset:"
_INPUT_LINES = store.Query(
    either=(
        _HUMAN_LINES,
        _QUEUE_OPERATION_LINES,
        _RIDER_LINES,
    )
)


def _input_text(record: dict[str, Any]) -> str | None:
    if record.get(protocol.TYPE) == protocol.QUEUE_OPERATION:
        return json_fields.text(record, protocol.CONTENT)
    content = columns.content_of(record)
    if isinstance(content, list):
        content = plain_words.SPACE.join(said for block in content if (said := json_fields.text(block, protocol.TEXT)))
    return content if isinstance(content, str) else columns.attachment_prompt(record)


def _plain_content(record: dict[str, Any]) -> str | None:
    prompt = columns.attachment_prompt(record)
    if prompt is not None:
        return prompt
    return json_fields.text(json_fields.mapping(record, protocol.MESSAGE), protocol.CONTENT)


def _record_marker(record: dict[str, Any], start: int) -> str:
    uuid = json_fields.text(record, protocol.UUID)
    if uuid:
        return uuid
    prompt = record.get(protocol.PROMPT_ID)
    return _PROMPT_MARKER + str(prompt) if prompt else _OFFSET_MARKER + str(start)


_QUEUE_REMOVALS = frozenset({protocol.REMOVE, protocol.DEQUEUE})


class _InputQueue:
    def __init__(self) -> None:
        self.base: _Entry | None = None
        self.queued: list[_Entry] = []

    def newest(self) -> _Entry | None:
        candidates = [entry for entry in self.queued if entry.taken and entry.operator]
        if self.base is not None:
            candidates.append(self.base)
        return max(candidates, key=lambda entry: entry.order or 0) if candidates else None

    def queue_step(self, record: dict[str, Any], start: int) -> None:
        operation, content = record.get(protocol.OPERATION), record.get(protocol.CONTENT)
        if operation == protocol.ENQUEUE and isinstance(content, str):
            operator = not content.lstrip().startswith(protocol.NOT_OPERATOR_QUEUE_OPENS)
            self.queued.append(_Entry(content, record, start, None, _QUEUED_MARKER + str(start), operator=operator))
        elif operation in _QUEUE_REMOVALS:
            waiting = [entry for entry in self.queued if not entry.taken]
            chosen = next((entry for entry in waiting if entry.text == content), None)
            if chosen is None and waiting and not isinstance(content, str):
                chosen = waiting[0]
            if chosen is None:
                return
            if not chosen.operator:
                self.queued.remove(chosen)
                return
            chosen.taken, chosen.order = True, start
        elif operation == protocol.POP_ALL:
            self.queued = [entry for entry in self.queued if entry.taken]

    def human_step(self, record: dict[str, Any], start: int) -> None:
        text = _plain_content(record)
        match = next((index for index, entry in enumerate(self.queued) if entry.operator and entry.text == text), None)
        if match is None:
            self.base = _Entry(text, record, start, start, None)
            self.queued = [entry for entry in self.queued if not entry.taken]
            return
        entry = self.queued[match]
        order = (entry.order or 0) if entry.taken else start
        self.base = _Entry(text, record, start, order, entry.marker)
        rest = [other for index, other in enumerate(self.queued) if index > match or not other.taken]
        self.queued = [other for other in rest if other is not entry]

    def step(self, record: dict[str, Any], start: int) -> None:
        if record.get(protocol.TYPE) == protocol.QUEUE_OPERATION:
            self.queue_step(record, start)
        elif columns.origin_kind(record) == protocol.HUMAN:
            self.human_step(record, start)
        elif _rider(record):
            self.base = _Entry(None, record, start, start, _RIDER_MARKER + str(start))


def newest_operator_input(transcript: handle.Session, *, transcripts: Adapters) -> OperatorInput | Unavailable | None:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, None, _INPUT_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    queue = _InputQueue()
    for stored, line in placed:
        record = columns.parsed(line)
        if record is not None and stored is not None:
            queue.step(record, stored.row.start)
    found = queue.newest()
    if found is None:
        return None
    return OperatorInput(
        _input_text(found.record),
        InputMarker(found.marker or _record_marker(found.record, found.start)),
        TranscriptMark(found.start),
    )


@dataclasses.dataclass(frozen=True)
class HeldCall:
    id: str
    used: Used


def _main_request(line: bytes) -> bool:
    record = columns.parsed(line)
    return record is not None and columns.main_request(record)


_REQUESTS = store.Query(types=frozenset({protocol.API_REQUEST}))
_REQUEST_BOUNDARY = store.Boundary(_REQUESTS, _main_request, nth=store.PREVIOUS)
_REQUEST_LINES = store.Query(
    types=frozenset({protocol.ASSISTANT, protocol.API_REQUEST, protocol.API_REQUEST_SHAPE, protocol.API_REQUEST_BLOB})
)


def _called_with(record: dict[str, Any]) -> list[CalledWith]:
    found: list[CalledWith] = []
    for block in columns.tool_uses(record):
        called = columns.use_id(block)
        name, given = columns.tool_use(block)
        if called is not None and name is not None:
            found.append(CalledWith(called, name, given))
    return found


def _blob_held(record: dict[str, Any], stored: store.Stored | None, known: set[str]) -> dict[str, HeldCall]:
    if stored is None or not stored.row.calls or columns.message_role(record) != protocol.ASSISTANT:
        return {}
    found: dict[str, HeldCall] = {}
    for block in columns.tool_uses(record):
        called = columns.use_id(block)
        if called is not None and called not in known:
            found[called] = HeldCall(called, _used(block))
    return found


def _held_of(placed: list[store.Placed]) -> list[HeldCall]:
    current: list[str] = []
    previous: list[str] = []
    held: dict[str, HeldCall] = {}
    for stored, line in placed:
        record = columns.parsed(line)
        if record is None:
            continue
        kind = record.get(protocol.TYPE)
        if columns.main_request(record):
            previous, current = current, []
        elif kind == protocol.API_REQUEST_BLOB:
            held.update(_blob_held(record, stored, {*current, *previous, *held}))
        elif kind == protocol.ASSISTANT and not record.get(protocol.IS_SIDECHAIN):
            held = {}
            current += [called for block in columns.tool_uses(record) if (called := columns.use_id(block))]
    return list(held.values())


def held_calls(transcript: handle.Session, *, transcripts: Adapters) -> list[HeldCall] | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _REQUEST_BOUNDARY, _REQUEST_LINES, transcripts=transcripts))
    return placed if isinstance(placed, Unavailable) else _held_of(placed)


@dataclasses.dataclass(frozen=True)
class CallResult:
    id: str
    name: str
    input: Mapping[str, Any]
    text: str | None
    is_error: bool


def _opens_any_turn(line: bytes) -> bool:
    record = columns.parsed(line)
    return record is not None and (columns.origin_kind(record) == protocol.HUMAN or _starts_woken_turn(record))


_ANY_TURN_OPEN = store.Boundary(
    store.Query(
        either=(
            _HUMAN_LINES,
            _TYPED_USER_LINES,
        )
    ),
    _opens_any_turn,
)


def _call_results_of(placed: list[store.Placed], names: Collection[str], wanted: InputTest) -> list[CallResult]:
    uses: dict[str, tuple[str, Mapping[str, Any]]] = {}
    found: list[CallResult] = []
    for _, line in placed:
        record = columns.parsed(line)
        for block in columns.blocks_of(record) if record is not None else []:
            name, given = columns.tool_use(block)
            called, answered_id = columns.use_id(block), columns.result_id(block)
            if name is not None and name in names and called is not None and wanted(name, given):
                uses[called] = (name, given)
            if answered_id is not None and answered_id in uses:
                used_name, used_input = uses[answered_id]
                text = artifact_db_calls.result_text(block)
                found.append(CallResult(answered_id, used_name, used_input, text, columns.failed(block)))
    return found


def _call_results_since(
    path: str | None, boundary: store.Boundary, names: Collection[str], wanted: InputTest, transcripts: Adapters
) -> list[CallResult] | Unavailable:
    if not names:
        return []
    placed = _asked(store.since_stored(path, boundary, _calls_named(names), transcripts=transcripts))
    return placed if isinstance(placed, Unavailable) else _call_results_of(placed, names, wanted)


def turn_call_results(
    transcript: handle.Session, names: Collection[str], wanted: InputTest, *, transcripts: Adapters
) -> list[CallResult] | Unavailable:
    path = _path_of(transcript)
    return _call_results_since(path, _ANY_TURN_OPEN, names, wanted, transcripts)


def call_results_since_operator(
    transcript: handle.Session, names: Collection[str], wanted: InputTest, *, transcripts: Adapters
) -> list[CallResult] | Unavailable:
    path = _path_of(transcript)
    return _call_results_since(path, _HUMAN_BOUNDARY, names, wanted, transcripts)


def _emptied_queue(line: bytes) -> bool:
    record = columns.parsed(line)
    return record is not None and record.get(protocol.OPERATION) == protocol.POP_ALL


_QUEUE_EMPTIED = store.Boundary(_QUEUE_OPERATION_LINES, _emptied_queue)


def operator_input_waiting(transcript: handle.Session, *, transcripts: Adapters) -> bool | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _QUEUE_EMPTIED, _QUEUE_OPERATION_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    queue = _InputQueue()
    for stored, line in placed:
        record = columns.parsed(line)
        if record is not None and stored is not None and record.get(protocol.TYPE) == protocol.QUEUE_OPERATION:
            queue.queue_step(record, stored.row.start)
    return any(entry.operator and not entry.taken for entry in queue.queued)


def _human_line(line: bytes) -> bool:
    return True


_HUMAN_BOUNDARY = store.Boundary(_HUMAN_LINES, _human_line)
_NEWEST_REQUEST_WORK = copy.replace(_ASSISTANT_LINES, works_request=True, newest=1)


def worked_since_operator(transcript: handle.Session, *, transcripts: Adapters) -> bool | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _HUMAN_BOUNDARY, _NEWEST_REQUEST_WORK, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    return any(stored is not None and stored.row.type == protocol.ASSISTANT for stored, _ in placed)


_WORK_CALLS = store.Query(is_work=True)


def work_count(transcript: handle.Session, *, transcripts: Adapters) -> int | Unavailable:
    path = _path_of(transcript)
    made = _asked(store.counted_calls(path, _ASSISTANT_LINES, _WORK_CALLS, transcripts=transcripts))
    if isinstance(made, Unavailable):
        return made
    held = held_calls(transcript, transcripts=transcripts)
    if isinstance(held, Unavailable):
        return held
    return made + sum(1 for call in held if call.used.is_work)


@dataclasses.dataclass(frozen=True)
class CalledWith:
    id: str
    name: str
    input: Mapping[str, Any]


_WROTE_LINES = store.Query(
    either=(
        _HUMAN_LINES,
        _GOAL_STATUS_LINES,
    )
)


def _operator_wrote(line: bytes) -> bool:
    record = columns.parsed(line)
    return record is not None and any(kind in (Said.TYPED, Said.GOAL) for kind, _ in _classified(record))


_WROTE_BOUNDARY = store.Boundary(_WROTE_LINES, _operator_wrote)


def _silent_rejection_ids(record: dict[str, Any]) -> list[str]:
    if record.get(protocol.TYPE) != protocol.USER:
        return []
    found: list[str] = []
    for block in columns.tool_results(record):
        text = artifact_db_calls.result_text(block)
        called = columns.result_id(block)
        if (
            called is not None
            and columns.failed(block)
            and columns.is_rejection(text)
            and text is not None
            and protocol.REJECTION_SAID not in text
        ):
            found.append(called)
    return found


def _uses_in(record: dict[str, Any], wanted: Collection[str]) -> list[CalledWith]:
    return [call for call in _called_with(record) if call.id in wanted]


def silently_rejected(transcript: handle.Session, *, transcripts: Adapters) -> list[CalledWith] | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _WROTE_BOUNDARY, _REJECTED_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    boundary = next((stored.rowid for stored, line in placed[:1] if stored is not None and _operator_wrote(line)), None)
    rejected_ids = {
        called for _, line in placed if (record := columns.parsed(line)) for called in _silent_rejection_ids(record)
    }
    if not rejected_ids:
        return []
    uses = _asked(store.records(path, _lines_of_calls(rejected_ids), transcripts=transcripts))
    if isinstance(uses, Unavailable):
        return uses
    return [
        call
        for stored, line in uses
        if boundary is None or stored.rowid > boundary
        if (record := columns.parsed(line)) is not None and record.get(protocol.TYPE) == protocol.ASSISTANT
        for call in _uses_in(record, rejected_ids)
    ]


_NOTIFIED = store.Query(has_notified=True)


_INPUT_TAKEN = store.Query(
    either=(
        _TYPED_USER_LINES,
        _RIDER_LINES,
        _QUEUED_COMMAND_LINES,
        _QUEUE_OPERATION_LINES,
    )
)
_NO_INPUT_ORIGINS = (None, protocol.AUTO_CONTINUATION)


def _took_input(record: dict[str, Any]) -> bool:
    kind = record.get(protocol.TYPE)
    if kind == protocol.QUEUE_OPERATION:
        return True
    if kind == protocol.ATTACHMENT:
        return columns.queued_command(record) is not None
    if kind != protocol.USER:
        return False
    if record.get(protocol.IS_META) is True and columns.kind_of(record.get(protocol.ORIGIN)) in _NO_INPUT_ORIGINS:
        return False
    content = columns.content_of(record)
    parts = content if isinstance(content, list) else [content]
    return any(not columns.is_tool_result(part) for part in parts)


def _opens_input(line: bytes) -> bool:
    record = columns.parsed(line)
    return record is not None and _took_input(record)


_INPUT_TAKEN_BOUNDARY = store.Boundary(_INPUT_TAKEN, _opens_input)


def calls_since_input(transcript: handle.Session, *, transcripts: Adapters) -> list[CalledWith] | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _INPUT_TAKEN_BOUNDARY, _ASSISTANT_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    calls: list[CalledWith] = []
    for _, line in placed:
        record = columns.parsed(line)
        if record is not None and record.get(protocol.TYPE) == protocol.ASSISTANT:
            calls += _called_with(record)
    return list(reversed(calls))


def landed_calls(
    transcript: handle.Session, names: Collection[str], *, transcripts: Adapters
) -> list[ToolCall] | Unavailable:
    calls = tool_calls(transcript, names, transcripts=transcripts)
    if isinstance(calls, Unavailable):
        return calls
    return [call for call in calls if call.result is None or call.result.landed]


_SAID_PAGE = 256


def _assistant_said(record: dict[str, Any]) -> str | None:
    if record.get(protocol.TYPE) != protocol.ASSISTANT:
        return None
    said = columns.message_text(record).strip()
    return said or None


def newest_said_before(
    transcript: handle.Session, limit: TranscriptMark, *, transcripts: Adapters
) -> str | Unavailable | None:
    path = _path_of(transcript)
    before: int | None = None
    while True:
        query = copy.replace(_ASSISTANT_LINES, until_offset=limit, before=before, newest=_SAID_PAGE)
        found = _asked(store.records(path, query, transcripts=transcripts))
        if isinstance(found, Unavailable):
            return found
        if not found:
            return None
        for _, line in sorted(found, key=lambda placed: placed[0].rowid, reverse=True):
            record = columns.parsed(line)
            said = _assistant_said(record) if record is not None else None
            if said is not None:
                return said
        before = min(stored.rowid for stored, _ in found)


class _CutFiles(transcript_file.RangeReads, Protocol):
    def write_bytes(self, path: str, data: bytes) -> None: ...


_REPLAY_TAIL_BYTES = 8600000


def write_tail_cut(transcript: handle.Session, end: TranscriptMark, folder: str, *, files: _CutFiles) -> handle.Session:
    path = _file_of(transcript)
    destination = os.path.join(folder, os.path.basename(path))
    _, cut = transcript_file.window_before(path, end, _REPLAY_TAIL_BYTES, files)
    files.write_bytes(destination, cut)
    return handle.named(destination)


_TAIL_BYTES = 3 * 1024 * 1024


class _TailFiles(transcript_file.RangeReads, _SizedFiles, Protocol): ...


@dataclasses.dataclass(frozen=True)
class HookCancelled:
    hook: str | None
    timed_out: bool


@dataclasses.dataclass(frozen=True)
class StopFeedback:
    text: str


@dataclasses.dataclass(frozen=True)
class MidTurnInput:
    pass


@dataclasses.dataclass(frozen=True)
class QueuedPeer:
    prompt: str | None


@dataclasses.dataclass(frozen=True)
class StopSummary:
    first_error: str | None
    hooks: int | None


@dataclasses.dataclass(frozen=True)
class TurnEnded:
    pass


@dataclasses.dataclass(frozen=True)
class OperatorText:
    text: str


@dataclasses.dataclass(frozen=True)
class HookDenial:
    tool: str
    reason: str


@dataclasses.dataclass(frozen=True)
class TailResult:
    tool_use_id: str | None
    denial: HookDenial | None
    rejected: bool


@dataclasses.dataclass(frozen=True)
class PeerText:
    text: str


@dataclasses.dataclass(frozen=True)
class Notification:
    pass


@dataclasses.dataclass(frozen=True)
class TailCall:
    tool: str | None
    call_id: str | None


@dataclasses.dataclass(frozen=True)
class SaidText:
    text: str | None


type TailEvent = (
    HookCancelled
    | StopFeedback
    | GoalStatus
    | MidTurnInput
    | QueuedPeer
    | StopSummary
    | TurnEnded
    | OperatorText
    | TailResult
    | PeerText
    | Notification
    | TailCall
    | SaidText
)


@dataclasses.dataclass(frozen=True)
class TailRecord:
    timestamp: datetime | None
    events: tuple[TailEvent, ...]


def _tail_blocks(record: dict[str, Any]) -> list[dict[str, Any]]:
    content = columns.content_of(record)
    if isinstance(content, str):
        return [{protocol.TYPE: protocol.TEXT, protocol.TEXT: content}]
    return columns.blocks_of(record)


def _timed_out(attachment: Mapping[str, Any]) -> bool:
    return bool(attachment.get(protocol.TIMED_OUT))


def _attachment_events(record: dict[str, Any]) -> list[TailEvent]:
    attachment = columns.attachment_of(record)
    kind = attachment.get(protocol.TYPE)
    feedback = _feedback_text(record)
    if kind == protocol.HOOK_CANCELLED:
        return [HookCancelled(json_fields.text(attachment, protocol.HOOK_NAME), _timed_out(attachment))]
    if feedback is not None:
        return [StopFeedback(feedback)]
    status = _goal_status_of(record)
    if status is not None:
        return [status]
    queued = columns.queued_command(record)
    if queued is None:
        return []
    origin = columns.kind_of(queued.get(protocol.ORIGIN))
    if origin == protocol.HUMAN:
        return [MidTurnInput()]
    return [QueuedPeer(columns.attachment_prompt(record))] if origin == protocol.PEER else []


def _system_events(record: dict[str, Any]) -> list[TailEvent]:
    if record.get(protocol.SUBTYPE) == protocol.STOP_SUMMARY_SUBTYPE:
        errors = record.get(protocol.HOOK_ERRORS) or []
        first = next(iter(errors), None)
        hooks = record.get(protocol.HOOK_COUNT)
        return [StopSummary(first if isinstance(first, str) else None, hooks if isinstance(hooks, int) else None)]
    return [TurnEnded()] if record.get(protocol.SUBTYPE) == protocol.TURN_END_SUBTYPE else []


def _hook_denial(block: dict[str, Any]) -> HookDenial | None:
    denial = columns.hook_refusal(block)
    if denial is None:
        return None
    return HookDenial(denial.group(columns.REFUSED_TOOL), denial.group(columns.REFUSAL_REASON))


def _user_text_event(text: str) -> TailEvent | None:
    feedback = _stop_feedback(text)
    if feedback is not None:
        return StopFeedback(feedback)
    if protocol.PEER_MESSAGE_OPEN in text:
        return PeerText(text)
    return Notification() if protocol.NOTIFICATION_OPEN in text else None


def _user_events(record: dict[str, Any]) -> list[TailEvent]:
    operator = _operator_said(record)
    if operator is not None:
        return [OperatorText(operator)]
    events: list[TailEvent] = []
    for block in _tail_blocks(record):
        if columns.is_tool_result(block):
            rejected = record.get(protocol.TOOL_DENIAL_KIND) == protocol.USER_REJECTED
            events.append(TailResult(columns.result_id(block), _hook_denial(block), rejected))
        elif block.get(protocol.TYPE) == protocol.TEXT and isinstance(text := block.get(protocol.TEXT), str):
            event = _user_text_event(text)
            events += [event] if event is not None else []
    return events


def _assistant_events(record: dict[str, Any]) -> list[TailEvent]:
    events: list[TailEvent] = []
    for block in _tail_blocks(record):
        if columns.is_tool_use(block):
            events.append(TailCall(columns.tool_name(block), columns.use_id(block)))
        elif block.get(protocol.TYPE) == protocol.TEXT:
            events.append(SaidText(json_fields.text(block, protocol.TEXT)))
    return events


_TAIL_EVENTS: Mapping[str, Callable[[dict[str, Any]], list[TailEvent]]] = {
    protocol.ATTACHMENT: _attachment_events,
    protocol.SYSTEM: _system_events,
    protocol.USER: _user_events,
    protocol.ASSISTANT: _assistant_events,
}


def _tail_record(line: bytes) -> TailRecord | None:
    if not line.strip():
        return None
    try:
        record = json.loads(line.decode(text_lines.UTF8, text_lines.REPLACE))
    except ValueError:
        return None
    if not isinstance(record, dict):
        return None
    events = _TAIL_EVENTS.get(str(record.get(protocol.TYPE)))
    return TailRecord(columns.record_at(record), tuple(events(record)) if events else ())


def compacted_from(transcript: handle.Session, *, files: ports.ByteLines) -> str | None:
    path = _file_of(transcript)
    for raw in files.byte_lines_from(path, text_lines.FILE_START):
        record = columns.parsed(raw)
        if record is None:
            continue
        kind = record.get(protocol.TYPE)
        if kind == protocol.SYSTEM:
            parent = (
                record.get(protocol.LOGICAL_PARENT_UUID)
                if record.get(protocol.SUBTYPE) == protocol.COMPACT_BOUNDARY
                else None
            )
            return parent if isinstance(parent, str) else None
        if kind in (protocol.USER, protocol.ASSISTANT, protocol.ATTACHMENT):
            return None
    return None


@dataclasses.dataclass(frozen=True)
class UuidLine:
    start: TranscriptMark
    end: TranscriptMark
    assistant: bool


def uuid_line(transcript: handle.Session, uuid: str, *, files: ports.ByteLines) -> UuidLine | None:
    path = _file_of(transcript)
    needle = protocol.keyed(protocol.UUID, uuid)
    for line in transcript_file.placed_lines(path, text_lines.FILE_START, files):
        if needle in line.raw:
            record = columns.parsed(line.raw)
            assistant = record is not None and record.get(protocol.TYPE) == protocol.ASSISTANT
            return UuidLine(*_place(line), assistant)
    return None


_QUESTION_PREFILTER = (
    audit_rows.ASSISTANT_TOKEN,
    audit_rows.USER_TOKEN,
    protocol.quoted(protocol.HOOK_ADDITIONAL_CONTEXT),
)


@dataclasses.dataclass(frozen=True)
class AskedBlock:
    uuid: str | None
    timestamp: str | None
    label: str
    start: TranscriptMark
    said: str | None
    tool: str | None
    tool_input: Mapping[str, Any]


@dataclasses.dataclass(frozen=True)
class TurnClosed:
    refused: bool


def _stop_hook_refused(record: dict[str, Any]) -> bool:
    if record.get(protocol.TYPE) == protocol.USER and not record.get(protocol.IS_META):
        return False
    return _feedback_text(record) is not None


def _question_events_of(record: dict[str, Any], label: str, start: int) -> list[AskedBlock | TurnClosed]:
    content = columns.content_of(record)
    kind = record.get(protocol.TYPE)
    if kind == protocol.ASSISTANT and isinstance(content, list):
        return [
            AskedBlock(
                json_fields.text(record, protocol.UUID),
                json_fields.text(record, protocol.TIMESTAMP),
                label,
                TranscriptMark(start),
                json_fields.text(block, protocol.TEXT) if block.get(protocol.TYPE) == protocol.TEXT else None,
                columns.tool_name(block),
                json_fields.mapping(block, protocol.TOOL_INPUT_FIELD),
            )
            for block in content
            if isinstance(block, dict) and block.get(protocol.TYPE) in (protocol.TEXT, protocol.TOOL_USE)
        ]
    if kind == protocol.USER and not audit_rows.carries_tool_result(content):
        return [TurnClosed(_stop_hook_refused(record))]
    return [TurnClosed(True)] if kind == protocol.ATTACHMENT and _stop_hook_refused(record) else []


def question_events(
    chain: list[tuple[str, handle.Session, int]], *, files: ports.ByteLines
) -> Iterator[AskedBlock | TurnClosed]:
    seen: set[str] = set()
    for label, transcript, limit in chain:
        for line in audit_rows.lines_before(_file_of(transcript), limit, files):
            record = _question_record(line.raw)
            if record is not None and _first_sight(record, seen):
                yield from _question_events_of(record, label, line.start)


def _question_record(raw: bytes) -> dict[str, Any] | None:
    if not any(token in raw for token in _QUESTION_PREFILTER):
        return None
    record = columns.parsed(raw)
    return None if record is None or record.get(protocol.IS_SIDECHAIN) else record


def _first_sight(record: dict[str, Any], seen: set[str]) -> bool:
    uuid = json_fields.text(record, protocol.UUID)
    if not uuid:
        return True
    if uuid in seen:
        return False
    seen.add(uuid)
    return True


@dataclasses.dataclass(frozen=True)
class SaidBlock:
    text: str


@dataclasses.dataclass(frozen=True)
class ToolBlock:
    call_id: str | None
    name: str | None
    summary: str | None


@dataclasses.dataclass(frozen=True)
class PeerSaid:
    name: str
    text: str


@dataclasses.dataclass(frozen=True)
class ToolError:
    call_id: str | None
    tool: str
    text: str


@dataclasses.dataclass(frozen=True)
class CatalogRow:
    kind: str
    channel: str
    text: str
    has_image: bool
    suffix: str | None


def _catalog_row(row: audit_rows.Row) -> CatalogRow:
    kind, channel, text, has_image, suffix = row
    return CatalogRow(kind, channel, text, has_image, suffix)


def _catalog_rows(record: dict[str, Any]) -> list[CatalogRow]:
    return [_catalog_row(row) for row in audit_rows.classify(record)]


@dataclasses.dataclass(frozen=True)
class WindowRecord:
    uuid: str | None
    assistant: Sequence[SaidBlock | ToolBlock] | None
    peer: PeerSaid | None
    base_id: str | None
    rows: Sequence[CatalogRow]
    errors: Sequence[ToolError]


@dataclasses.dataclass(frozen=True)
class WindowLine:
    start: TranscriptMark
    end: TranscriptMark
    complete: bool
    record: WindowRecord | None


def _assistant_blocks(content: list[Any]) -> list[SaidBlock | ToolBlock]:
    blocks: list[SaidBlock | ToolBlock] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        text = json_fields.text(block, protocol.TEXT)
        if block.get(protocol.TYPE) == protocol.TEXT and text is not None:
            blocks.append(SaidBlock(text))
        elif columns.is_tool_use(block):
            blocks.append(
                ToolBlock(columns.use_id(block), columns.tool_name(block), audit_rows.tool_summary_value(block))
            )
    return blocks


def _peer_said(origin: dict[str, Any], content: object) -> PeerSaid:
    text, _ = audit_rows.prose_and_image(content)
    return PeerSaid(
        str(origin.get(protocol.TOOL_NAME_FIELD) or audit_catalog.NO_FIELD),
        audit_catalog.NO_FIELD if text is None else text,
    )


def _window_peer(record: dict[str, Any]) -> PeerSaid | None:
    if record.get(protocol.TYPE) == protocol.ATTACHMENT:
        queued = columns.queued_command(record) or {}
        origin = queued.get(protocol.ORIGIN)
        if isinstance(origin, dict) and columns.kind_of(origin) == protocol.PEER:
            return _peer_said(origin, queued.get(protocol.PROMPT))
        return None
    origin = record.get(protocol.ORIGIN)
    if (
        record.get(protocol.TYPE) == protocol.USER
        and isinstance(origin, dict)
        and columns.kind_of(origin) == protocol.PEER
    ):
        return _peer_said(origin, columns.content_of(record))
    return None


def _tool_error(block: object, named: Mapping[str | None, str]) -> ToolError | None:
    if not columns.is_tool_result(block) or not columns.failed(block):
        return None
    said = audit_rows.tool_result_text(block)
    called = columns.result_id(block)
    return None if said is None else ToolError(called, named.get(called, UNKNOWN_LABEL), said)


def _tool_errors(content: list[Any], named: Mapping[str | None, str]) -> list[ToolError]:
    return [error for block in content if (error := _tool_error(block, named)) is not None]


def _window_record(record: dict[str, Any], named: dict[str | None, str]) -> WindowRecord:
    kind = record.get(protocol.TYPE)
    content = columns.content_of(record)
    uuid = json_fields.text(record, protocol.UUID)
    if kind == protocol.ASSISTANT and isinstance(content, list):
        blocks = _assistant_blocks(content)
        named.update((block.call_id, block.name or UNKNOWN_LABEL) for block in blocks if isinstance(block, ToolBlock))
        return WindowRecord(uuid, blocks, None, None, [], [])
    peer = _window_peer(record)
    if peer is not None:
        return WindowRecord(uuid, None, peer, None, [], [])
    errors = _tool_errors(content, named) if kind == protocol.USER and isinstance(content, list) else []
    return WindowRecord(uuid, None, None, uuid, _catalog_rows(record), errors)


_AUDIT_PREFILTER = (*audit_rows.LINE_PREFILTER, audit_rows.BLOB_TOKEN)


@dataclasses.dataclass(frozen=True)
class AuditRecord:
    timestamp: str | None
    uuid: str | None
    command_uuid: str | None
    source_uuid: str | None
    absorbed: str | None
    surfaced: tuple[str, ...]
    interrupted: str | None
    texts: Set[str]
    rows: Sequence[CatalogRow]


@dataclasses.dataclass(frozen=True)
class AuditLine:
    start: TranscriptMark
    end: TranscriptMark
    complete: bool
    assistant: bool
    bad_json: bool
    record: AuditRecord | None


def _audit_record(record: dict[str, Any]) -> AuditRecord:
    return AuditRecord(
        json_fields.text(record, protocol.TIMESTAMP),
        json_fields.text(record, protocol.UUID),
        json_fields.text(record, protocol.COMMAND_UUID),
        columns.source_uuid(record),
        *_mid_turn_of(record),
        audit_rows.interrupted_blob_text(record),
        audit_rows.record_texts(record),
        _catalog_rows(record),
    )


def _audit_line(line: transcript_file.PlacedLine) -> AuditLine:
    raw, complete = line.raw, line.complete
    place = _place(line)
    assistant = audit_rows.ASSISTANT_TOKEN in raw
    if not complete or not any(token in raw for token in _AUDIT_PREFILTER):
        return AuditLine(*place, complete, assistant, False, None)
    try:
        record = json.loads(raw)
    except ValueError:
        return AuditLine(*place, complete, assistant, True, None)
    return AuditLine(*place, complete, assistant, False, _audit_record(record) if isinstance(record, dict) else None)


def audit_lines(transcript: handle.Session, offset: int, *, files: ports.ByteLines) -> Iterator[AuditLine]:
    path = _file_of(transcript)
    return (_audit_line(line) for line in transcript_file.placed_lines(path, offset, files))


def store_group(name: str) -> str | None:
    key, rest = name[: claude_temp.CACHE_KEY_DIGITS], name[claude_temp.CACHE_KEY_DIGITS :]
    if claude_temp.RE_CACHE_KEY.fullmatch(key) is None or not rest.startswith(claude_temp.STORE_SUFFIX):
        return None
    return key + claude_temp.STORE_SUFFIX


class WindowWalk:
    def __init__(self, *, files: ports.ByteLines) -> None:
        self._files = files
        self._named: dict[str | None, str] = {}

    def lines(self, transcript: handle.Session, start: int) -> Iterator[WindowLine]:
        for line in transcript_file.placed_lines(_file_of(transcript), start, self._files):
            record = columns.parsed(line.raw) if line.complete else None
            yield WindowLine(
                *_place(line), line.complete, None if record is None else _window_record(record, self._named)
            )
            if not line.complete:
                return


def _operator_prompt(prompt: str | None) -> str | None:
    return None if prompt is None or audit_rows.is_local_command(prompt) else prompt


def slash_form(text: str) -> str:
    name = audit_rows.COMMAND_NAME.search(text)
    args = audit_rows.COMMAND_ARGS.search(text)
    words = (protocol.COMMAND_SLASH + audit_rows.command_name(name)).split() if name else []
    if args:
        words += args.group(audit_rows.COMMAND_ARGS_GROUP).split()
    return plain_words.SPACE.join(words)


@dataclasses.dataclass(frozen=True)
class Recount:
    counts: Mapping[str, int]
    shapes: Mapping[tuple[str, ...], int]
    record_ids: Set[str]
    last_prompts: Set[str]
    harness_prompts: Set[str]


def recount(limits: list[tuple[handle.Session, int]], *, files: ports.ByteLines) -> Recount:
    counter = audit_rows.ChannelCounter()
    record_ids: set[str] = set()
    prompts: set[str] = set()
    harness: set[str] = set()
    for transcript, limit in limits:
        for line in audit_rows.lines_before(_file_of(transcript), limit, files):
            raw = line.raw
            record_ids.update(match.decode(audit_rows.ASCII) for match in audit_rows.RECORD_UUID.findall(raw))
            prompt = _operator_prompt(audit_rows.last_prompt_of(raw))
            prompts.update([prompt] if prompt is not None else [])
            continuation = audit_rows.auto_continuation_text(raw)
            harness.update([continuation] if continuation is not None else [])
            record = columns.parsed(raw)
            if record is not None:
                counter.fold(record, *_mid_turn_of(record))
    counts, shapes = counter.totals()
    return Recount(counts, shapes, record_ids, prompts, harness)


@dataclasses.dataclass(frozen=True)
class PromptFacts:
    blob_blocks: Sequence[str]
    continuation: str | None
    prompt: str | None


@dataclasses.dataclass(frozen=True)
class PromptLine:
    start: TranscriptMark
    end: TranscriptMark
    number: int
    stamp: str | None
    facts: PromptFacts | None


def _prompt_facts(raw: bytes) -> PromptFacts | None:
    record = columns.parsed(raw) if any(token in raw for token in audit_rows.PROMPT_RECORD_TOKENS) else None
    if record is None:
        return None
    return PromptFacts(
        audit_rows.user_blob_blocks(record),
        audit_rows.auto_continuation_text(raw),
        _operator_prompt(audit_rows.last_prompt_text(record)),
    )


def prompt_lines(transcript: handle.Session, start: int, end: int, *, files: ports.ByteLines) -> Iterator[PromptLine]:
    path = _file_of(transcript)
    for number, line in audit_rows.lines_between(path, start, end, files):
        yield PromptLine(*_place(line), number, audit_rows.raw_stamp(line.raw), _prompt_facts(line.raw))


@dataclasses.dataclass(frozen=True)
class FirstReply:
    uuid: str | None
    text: str
    late: bool


def first_reply_after(
    transcript: handle.Session, end: int, next_start: int | None, *, files: ports.ByteLines
) -> FirstReply | Unavailable | None:
    try:
        for line in transcript_file.placed_lines(_file_of(transcript), end, files):
            record = columns.parsed(line.raw)
            if record is None or record.get(protocol.TYPE) != protocol.ASSISTANT:
                continue
            said = plain_words.SPACE.join(columns.message_texts(record)).strip()
            if said:
                return FirstReply(
                    json_fields.text(record, protocol.UUID), said, next_start is not None and line.start >= next_start
                )
    except FileNotFoundError:
        return Unavailable.MISSING
    return None


def tail_digest(transcript: handle.Session, offset: int, *, files: transcript_file.RangeReads) -> str:
    _, tail = transcript_file.window_before(_file_of(transcript), offset, transcript_file.CHECK_BYTES, files)
    return hashlib.sha256(tail).hexdigest()


def transcript_tail(transcript: handle.Session, *, files: _TailFiles) -> list[TailRecord]:
    try:
        end = end_mark(transcript, files=files)
        if isinstance(end, Unavailable):
            return []
        start, raw = transcript_file.window_before(_file_of(transcript), end, _TAIL_BYTES, files)
    except OSError:
        return []
    _, *after = lines = raw.split(transcript_file.LF)
    return [found for line in (after if start > text_lines.FILE_START else lines) if (found := _tail_record(line))]


class _HistoryFiles(Protocol):
    def stream_lines(self, path: str, errors: str = text_lines.STRICT) -> Iterator[str]: ...


def _history(path: str, files: _HistoryFiles) -> Iterator[dict[str, Any]]:
    for line in files.stream_lines(path, errors=text_lines.REPLACE):
        if line.lstrip().startswith(protocol.RECORD_OPEN):
            record = columns.parsed(line)
            if record is not None:
                yield record


def user_text_chunks(transcript: handle.Session, *, files: _HistoryFiles) -> list[str]:
    path = _file_of(transcript)
    return [
        chunk
        for record in _history(path, files)
        if record.get(protocol.TYPE) == protocol.USER
        for chunk in columns.message_texts(record)
    ]


@dataclasses.dataclass(frozen=True)
class HookRun:
    uuid: str | None
    at: datetime | None
    event: str | None
    hook: str | None
    cancelled: bool
    timed_out: bool
    budget_ms: float | None
    duration_ms: float | None


def _number_of(record: Mapping[str, Any], key: str) -> float | None:
    value = record.get(key)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def _hook_run_of(record: dict[str, Any]) -> HookRun | None:
    if record.get(protocol.TYPE) != protocol.ATTACHMENT:
        return None
    attachment = columns.attachment_of(record)
    kind = json_fields.text(attachment, protocol.TYPE)
    if kind is None or not kind.startswith(protocol.HOOK_ATTACHMENT_PREFIX):
        return None
    return HookRun(
        json_fields.text(record, protocol.UUID),
        columns.record_at(record),
        json_fields.text(attachment, protocol.HOOK_EVENT),
        json_fields.text(attachment, protocol.HOOK_NAME),
        kind == protocol.HOOK_CANCELLED,
        _timed_out(attachment),
        _number_of(attachment, protocol.TIMEOUT_MS),
        _number_of(attachment, protocol.DURATION_MS),
    )


@dataclasses.dataclass(frozen=True)
class HookActivity:
    runs: Sequence[HookRun]
    calls: Mapping[str, int]


def hook_activity(transcripts: Iterable[handle.Session], *, files: _HistoryFiles) -> HookActivity:
    runs: list[HookRun] = []
    calls: dict[str, int] = {}
    for transcript in transcripts:
        try:
            for record in _history(_file_of(transcript), files):
                if record.get(protocol.TYPE) == protocol.ASSISTANT:
                    for block in columns.tool_uses(record):
                        name = columns.tool_name(block) or UNKNOWN_LABEL
                        calls[name] = calls.get(name, 0) + 1
                elif (run := _hook_run_of(record)) is not None:
                    runs.append(run)
        except OSError:
            continue
    return HookActivity(runs, calls)


@dataclasses.dataclass(frozen=True)
class FileSeen:
    path: str
    text: str
    from_result: bool


_NESTING_LIMIT = 64


@dataclasses.dataclass(frozen=True)
class FileKeys:
    paths: Collection[str]
    contents: Collection[str]


def _nested_blocks(node: object, depth: int = 0) -> Iterator[dict[str, Any]]:
    if depth > _NESTING_LIMIT:
        return
    children: Iterable[object] = ()
    if isinstance(node, dict):
        yield node
        children = node.values()
    elif isinstance(node, list):
        children = node
    for child in children:
        yield from _nested_blocks(child, depth + 1)


def _used_files(block: dict[str, Any], keys: FileKeys, named: dict[str, str]) -> list[FileSeen]:
    given = json_fields.mapping(block, protocol.TOOL_INPUT_FIELD)
    target = next((given[key] for key in keys.paths if isinstance(given.get(key), str)), None)
    if not target:
        return []
    called = columns.use_id(block)
    if called:
        named[called] = target
    return [FileSeen(target, value, False) for key in keys.contents if isinstance(value := given.get(key), str)]


def _answered_files(block: dict[str, Any], named: dict[str, str]) -> list[FileSeen]:
    answered = columns.result_id(block)
    target = named.get(answered) if answered is not None else None
    said = artifact_db_calls.result_text(block)
    return [FileSeen(target, said, True)] if target and said else []


def files_seen(transcript: handle.Session, keys: FileKeys, *, files: _HistoryFiles) -> list[FileSeen]:
    path = _file_of(transcript)
    named: dict[str, str] = {}
    seen: list[FileSeen] = []
    for record in _history(path, files):
        for block in _nested_blocks(record):
            if columns.is_tool_use(block):
                seen += _used_files(block, keys, named)
            elif columns.is_tool_result(block):
                seen += _answered_files(block, named)
    return seen


def notified_tasks(transcript: handle.Session, *, transcripts: Adapters) -> list[str] | Unavailable:
    path = _path_of(transcript)
    notices = _asked(store.indexed_rows(path, _NOTIFIED, transcripts=transcripts))
    if isinstance(notices, Unavailable):
        return notices
    return [task for stored in notices for task in _tasks_notified(stored.row)]


def _tasks_notified(row: columns.Row) -> list[str]:
    return [] if row.notified is None else [task for task in row.notified.split(columns.TASK_JOIN) if task]


class Started(enum.Enum):
    TASK = enum.auto()
    AGENT = enum.auto()


_STARTS: Mapping[Started, tuple[store.Query, Callable[[columns.Call], bool]]] = {
    Started.TASK: (store.Query(starts_task=True), lambda call: call.starts_task),
    Started.AGENT: (store.Query(starts_agent=True), lambda call: call.starts_agent),
}


def background_work(
    transcript: handle.Session, started: Collection[Started], stoppers: Collection[str], *, transcripts: Adapters
) -> BackgroundWork | Unavailable:
    path = _path_of(transcript)
    picks = [_STARTS[kind] for kind in started]
    rows = _asked(store.indexed_rows(path, store.Query(either=tuple(q for q, _ in picks)), transcripts=transcripts))
    if isinstance(rows, Unavailable):
        return rows
    stops = tool_calls(transcript, stoppers, transcripts=transcripts)
    if isinstance(stops, Unavailable):
        return stops
    notices = _asked(store.indexed_rows(path, _NOTIFIED, transcripts=transcripts))
    if isinstance(notices, Unavailable):
        return notices
    launched = _launched_tasks(rows, [picked for _, picked in picks])
    landed = [call for call in stops if call.result is not None and not call.result.hook_refused]
    ends = [*_stopped_tasks(landed), *_notified_ends(notices)]
    finished_at: dict[str, int] = {}
    for task, at in ends:
        finished_at[task] = max(finished_at.get(task, at), at)
    finished = frozenset(task for task, at in finished_at.items() if task not in launched or at > launched[task][0])
    return BackgroundWork({task: written for task, (_, written) in launched.items()}, finished)


def _launched_tasks(
    rows: list[store.Stored], picked: list[Callable[[columns.Call], bool]]
) -> dict[str, tuple[int, str | None]]:
    launched: dict[str, tuple[int, str | None]] = {}
    seen: set[str] = set()
    for stored in rows:
        for call in stored.row.calls:
            if call.launched and call.tool_use_id not in seen and any(pick(call) for pick in picked):
                seen.add(call.tool_use_id)
                launched[call.launched] = (stored.rowid, call.output_file)
    return launched


def _stopped_tasks(calls: list[ToolCall]) -> list[tuple[str, int]]:
    return [
        (stopped, call.result.position)
        for call in calls
        if call.result is not None
        and not call.result.is_error
        and isinstance(stopped := call.input.get(protocol.TASK_ID), str)
    ]


def _notified_ends(notices: list[store.Stored]) -> list[tuple[str, int]]:
    return [(task, stored.rowid) for stored in notices for task in _tasks_notified(stored.row)]
