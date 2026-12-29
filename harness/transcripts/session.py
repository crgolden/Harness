import contextlib
import copy
import dataclasses
import enum
import functools
import json
import os
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence, Set
from datetime import UTC, datetime
from typing import Any, NamedTuple, Protocol

from harness import ports
from harness.shared import (
    allowed_paths,
    artifact_db_calls,
    audit_catalog,
    claude_temp,
    deferred_pattern,
    hook_marks,
    json_fields,
    judge_names,
    path_parts,
    plain_words,
    safe_names,
    session_home,
    sha256_digest,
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


class ToolResult(NamedTuple):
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


class ToolCall(NamedTuple):
    id: str
    name: str
    input: Mapping[str, Any]
    at: datetime | None
    result: ToolResult | None
    position: TranscriptOrder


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


class _CallLines(NamedTuple):
    inputs: Mapping[str, Mapping[str, Any]]
    texts: Mapping[str, str | None]


def _call_lines(path: str | None, ids: Collection[str], transcripts: Adapters) -> _CallLines | Unavailable:
    if not ids:
        return _CallLines({}, {})
    found = _asked(store.records(path, _lines_of_calls(ids), transcripts=transcripts))
    return found if isinstance(found, Unavailable) else _lines_among(found, ids)


def _lines_among(found: Iterable[tuple[store.Stored, bytes]], ids: Collection[str]) -> _CallLines:
    inputs: dict[str, Mapping[str, Any]] = {}
    texts: dict[str, str | None] = {}
    for stored, _ in found:
        record = stored.row.record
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


class DocCall(NamedTuple):
    row: store.DocRow
    result: ToolResult | None
    text: str | None

    @property
    def data(self) -> Mapping[str, Any] | None:
        found = None if self.row.data is None else json.loads(self.row.data)
        return found if isinstance(found, dict) else None

    @property
    def position(self) -> TranscriptOrder:
        return TranscriptOrder(self.row.record)


class DocKey(NamedTuple):
    collection: str
    doc: str
    page: str | None


type DocTest = Callable[[DocCall], bool]


def _first_results(found: list[tuple[store.Stored, bytes]], ids: Set[str]) -> dict[str, ToolResult]:
    results: dict[str, ToolResult] = {}
    for stored, _ in found:
        for call in stored.row.calls:
            if call.role == columns.CallRole.RESULT and call.tool_use_id in ids:
                results.setdefault(call.tool_use_id, _result_of(call, stored))
    return results


def _first_texts(found: list[tuple[store.Stored, bytes]], ids: Set[str]) -> dict[str, str | None]:
    texts: dict[str, str | None] = {}
    for record in _records_of(found):
        for block in columns.blocks_of(record) if record is not None else []:
            answered = columns.result_id(block)
            if answered is not None and answered in ids:
                texts.setdefault(answered, artifact_db_calls.result_text(block))
    return texts


def _doc_results(path: str | None, rows: list[store.DocRow], transcripts: Adapters) -> list[DocCall] | Unavailable:
    ids = {row.tool_use_id for row in rows if row.tool_use_id is not None}
    found = _asked(store.records(path, _lines_of_calls(ids), transcripts=transcripts)) if ids else []
    if isinstance(found, Unavailable):
        return found
    results, texts = _first_results(found, ids), _first_texts(found, ids)
    return [
        DocCall(row, None, None)
        if row.tool_use_id is None
        else DocCall(row, results.get(row.tool_use_id), texts.get(row.tool_use_id))
        for row in rows
    ]


def _doc_rows(
    path: str | None, statement: str, values: tuple[Any, ...], transcripts: Adapters
) -> list[DocCall] | Unavailable:
    rows = _asked(store.doc_rows(path, statement, values, transcripts=transcripts))
    return rows if isinstance(rows, Unavailable) else _doc_results(path, rows, transcripts)


class _WriteScope(NamedTuple):
    collection: str
    page: str | None
    any_page: bool

    @property
    def key(self) -> str:
        return json.dumps([self.collection, self.any_page, self.page])

    def holds(self, row: store.DocRow) -> bool:
        return row.collection == self.collection and (self.any_page or row.page == self.page)

    def address(self, doc: str) -> str:
        return json.dumps([self.collection, self.any_page, self.page, doc])


_PAGE_CALL_TOOLS = (protocol.ARTIFACT_DATA,)


def _judge_writes(
    path: str | None, judge: str, scope: _WriteScope, decides: DocTest, transcripts: Adapters
) -> Unavailable | None:
    unjudged = _asked(store.unjudged_writes(path, judge, scope.key, _PAGE_CALL_TOOLS, transcripts=transcripts))
    if isinstance(unjudged, Unavailable):
        return unjudged
    if not unjudged.uses:
        return None
    calls = _doc_results(path, [row for row in unjudged.rows if scope.holds(row)], transcripts)
    if isinstance(calls, Unavailable):
        return calls
    saved: list[ports.Statement] = [
        (store.SAVE_ASK, (judge, scope.address(call.row.doc), call.row.rowid))
        for call in calls
        if call.row.doc is not None and decides(call)
    ]
    through = max(at for _, at in unjudged.uses)
    written = _asked(store.save_judged(path, judge, scope.key, through, saved, transcripts=transcripts))
    return written if isinstance(written, Unavailable) else None


def _newest_judged(
    path: str | None, judge: str, scope: _WriteScope, doc: str, transcripts: Adapters
) -> DocCall | Unavailable | None:
    newest = _asked(store.newest_ask(path, judge, scope.address(doc), transcripts=transcripts))
    if isinstance(newest, Unavailable):
        return newest
    if newest == store.NO_ROW:
        return None
    found = _doc_rows(path, store.ROW_DOCS, (newest,), transcripts)
    return found if isinstance(found, Unavailable) else next(iter(found), None)


def _newest_write(
    transcript: handle.Session, scope: _WriteScope, doc: str, decides: DocTest, transcripts: Adapters
) -> DocCall | Unavailable | None:
    path = _path_of(transcript)
    judge = judge_names.judge_name(decides)
    judged = _judge_writes(path, judge, scope, decides, transcripts)
    return judged if isinstance(judged, Unavailable) else _newest_judged(path, judge, scope, doc, transcripts)


def newest_write(
    transcript: handle.Session, key: DocKey, decides: DocTest, *, transcripts: Adapters
) -> DocCall | Unavailable | None:
    return _newest_write(transcript, _WriteScope(key.collection, key.page, False), key.doc, decides, transcripts)


def newest_write_on_any_page(
    transcript: handle.Session, collection: str, doc: str, decides: DocTest, *, transcripts: Adapters
) -> DocCall | Unavailable | None:
    return _newest_write(transcript, _WriteScope(collection, None, True), doc, decides, transcripts)


def doc_write_calls(
    transcript: handle.Session, key: DocKey, names: Collection[str], *, transcripts: Adapters
) -> list[ToolCall] | Unavailable:
    path = _path_of(transcript)
    values = (key.collection, key.doc, columns.DocKind.WRITE, key.page)
    used: set[str] = set()
    cursor = store.FURTHEST
    while True:
        found = _asked(
            store.doc_rows(path, store.KEY_DOCS, (*values, cursor, store.PAGE_ROWS), transcripts=transcripts)
        )
        if isinstance(found, Unavailable):
            return found
        used.update(row.tool_use_id for row in found if row.tool_use_id is not None)
        if len(found) < store.PAGE_ROWS:
            break
        cursor = found[-1].rowid
    calls = _calls_by_id(path, used, names, transcripts)
    if isinstance(calls, Unavailable):
        return calls
    lines = _call_lines(path, used, transcripts)
    if isinstance(lines, Unavailable):
        return lines
    return sorted((_whole_input(call, used, lines) for call in calls.values()), key=_call_place)


_FIRST_READ = 1


def read_done_after(
    transcript: handle.Session, page: str | None, collection: str, after: TranscriptOrder, *, transcripts: Adapters
) -> bool | Unavailable:
    values = (page, collection, after, _FIRST_READ)
    found = _asked(store.doc_rows(_path_of(transcript), store.READ_DONE_DOCS, values, transcripts=transcripts))
    return found if isinstance(found, Unavailable) else bool(found)


def bare_doc_calls(
    transcript: handle.Session, collection: str, *, transcripts: Adapters
) -> list[DocCall] | Unavailable:
    return _every_doc_call(_path_of(transcript), store.BARE_DOCS, (collection,), transcripts)


def prefixed_writes(
    transcript: handle.Session, collection: str, prefixes: Collection[str], *, transcripts: Adapters
) -> list[DocCall] | Unavailable:
    path = _path_of(transcript)
    rows: list[store.DocRow] = []
    for prefix in sorted(prefix for prefix in prefixes if prefix):
        values = (collection, prefix, store.past(prefix))
        found = _asked(store.doc_rows(path, store.PREFIX_DOCS, values, transcripts=transcripts))
        if isinstance(found, Unavailable):
            return found
        rows.extend(found)
    return _doc_results(path, sorted(rows, key=lambda row: row.rowid), transcripts)


def _every_doc_call(
    path: str | None, statement: str, values: tuple[Any, ...], transcripts: Adapters
) -> list[DocCall] | Unavailable:
    every: list[DocCall] = []
    cursor = store.NO_ROW
    while True:
        found = _doc_rows(path, statement, (*values, cursor, store.PAGE_ROWS), transcripts)
        if isinstance(found, Unavailable):
            return found
        every.extend(found)
        if len(found) < store.PAGE_ROWS:
            return every
        cursor = found[-1].row.rowid


def field_doc_calls(
    transcript: handle.Session, field: str, collection: str, *, op: str | None = None, transcripts: Adapters
) -> list[DocCall] | Unavailable:
    path = _path_of(transcript)
    if op is None:
        found = _doc_rows(path, store.FIELD_DOCS, (field, collection), transcripts)
    else:
        found = _doc_rows(path, store.FIELD_OP_DOCS, (field, op, collection), transcripts)
    return found if isinstance(found, Unavailable) else sorted(found, key=lambda call: call.row.rowid)


def _distinct_rows(
    path: str | None,
    walk: store.DistinctDocs,
    values: tuple[Any, ...],
    transcripts: Adapters,
    floor: tuple[Any, ...] = (),
) -> list[store.DocRow] | Unavailable:
    every: list[store.DocRow] = []
    asks = [(walk.first, (*values, *floor))]
    while asks:
        statement, given = asks.pop(0)
        found = _asked(store.doc_rows(path, statement, given, transcripts=transcripts))
        if isinstance(found, Unavailable):
            return found
        if not found:
            continue
        every.extend(found)
        last = tuple(getattr(found[-1], key) for key in walk.keys)
        places = reversed(range(len(walk.keys)))
        asks = [(after, (*values, *last[: place + 1])) for after, place in zip(walk.afters, places, strict=True)]
    return every


def found_versions(
    transcript: handle.Session, collection: str, page: str | None, *, transcripts: Adapters
) -> list[DocCall] | Unavailable:
    rows = _distinct_rows(_path_of(transcript), store.FOUND_VERSIONS, (collection, page), transcripts)
    return rows if isinstance(rows, Unavailable) else [DocCall(row, None, None) for row in rows]


class FoundDoc(NamedTuple):
    doc: str
    page: str
    position: TranscriptOrder


def found_docs(
    transcript: handle.Session, collection: str, prefixes: Collection[str], *, transcripts: Adapters
) -> list[FoundDoc] | Unavailable:
    path = _path_of(transcript)
    found: list[FoundDoc] = []
    for prefix in sorted(prefix for prefix in prefixes if prefix):
        docs = _distinct_rows(path, store.FOUND_RANGE, (collection, store.past(prefix)), transcripts, (prefix,))
        if isinstance(docs, Unavailable):
            return docs
        found.extend(
            FoundDoc(row.doc, row.page, TranscriptOrder(row.record))
            for row in docs
            if row.doc is not None and row.page is not None
        )
    return sorted(found, key=lambda read: read.position)


def newest_doc_writes(
    transcript: handle.Session, collection: str, page: str | None, decides: DocTest, *, transcripts: Adapters
) -> list[DocCall] | Unavailable:
    path = _path_of(transcript)
    judge = judge_names.judge_name(decides)
    scope = _WriteScope(collection, page, page is None)
    judged = _judge_writes(path, judge, scope, decides, transcripts)
    if isinstance(judged, Unavailable):
        return judged
    docs = _distinct_rows(path, store.WRITTEN_DOCS, (collection,), transcripts)
    if isinstance(docs, Unavailable):
        return docs
    found: list[DocCall] = []
    for doc in (row.doc for row in docs if row.doc is not None):
        newest = _newest_judged(path, judge, scope, doc, transcripts)
        if isinstance(newest, Unavailable):
            return newest
        if newest is not None:
            found.append(newest)
    return sorted(found, key=lambda call: call.row.rowid)


def published_pages(
    transcript: handle.Session, publishes: Callable[[str], bool], *, transcripts: Adapters
) -> set[str] | Unavailable:
    pairs = _distinct_rows(_path_of(transcript), store.PUBLISHED_PAIRS, (), transcripts)
    if isinstance(pairs, Unavailable):
        return pairs
    return {pair.page for pair in pairs if pair.target is not None and pair.page is not None and publishes(pair.target)}


class PageCall(NamedTuple):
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


def _newest_window_start(
    transcript: handle.Session, page_url: str | None, collection: str, starts: WindowTest, transcripts: Adapters
) -> int | Unavailable:
    path = _path_of(transcript)
    judge = judge_names.judge_name(starts)
    scope = json.dumps([collection, page_url])
    unjudged = _asked(
        store.unjudged_uses(path, judge, scope, store.SETTLED_USES, _PAGE_CALL_TOOLS, transcripts=transcripts)
    )
    if isinstance(unjudged, Unavailable):
        return unjudged
    if unjudged.uses:
        calls = _calls_by_id(path, [used for used, _ in unjudged.uses], _PAGE_CALL_TOOLS, transcripts)
        if isinstance(calls, Unavailable):
            return calls
        candidates = [
            call
            for call in _own_page_calls(list(calls.values()), page_url, collection)
            if call.result is not None and not call.result.is_error and starts(call.input, None)
        ]
        texts = result_texts(transcript, [call.id for call in candidates], transcripts=transcripts)
        if isinstance(texts, Unavailable):
            return texts
        saved: list[ports.Statement] = [
            (store.SAVE_ASK, (judge, scope, call.position))
            for call in candidates
            if starts(call.input, texts.get(call.id))
        ]
        through = max(at for _, at in unjudged.uses)
        written = _asked(store.save_judged(path, judge, scope, through, saved, transcripts=transcripts))
        if isinstance(written, Unavailable):
            return written
    return _asked(store.newest_ask(path, judge, scope, transcripts=transcripts))


def page_calls(
    transcript: handle.Session, page_url: str | None, collection: str, starts: WindowTest, *, transcripts: Adapters
) -> list[PageCall] | Unavailable:
    path = _path_of(transcript)
    typed = _asked(store.indexed_rows(path, _NEWEST_TYPED, transcripts=transcripts))
    if isinstance(typed, Unavailable):
        return typed
    turn = typed[0].rowid if typed else store.NO_ROW
    start = _newest_window_start(transcript, page_url, collection, starts, transcripts)
    if isinstance(start, Unavailable):
        return start
    span = CallsAfter(TranscriptOrder(turn)) if start == store.NO_ROW else CallsFrom(TranscriptOrder(start))
    calls = tool_calls(transcript, _PAGE_CALL_TOOLS, span, transcripts=transcripts)
    if isinstance(calls, Unavailable):
        return calls
    window = _own_page_calls(calls, page_url, collection)
    ids = [call.id for call in window]
    found = _call_lines(path, ids, transcripts)
    if isinstance(found, Unavailable):
        return found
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


class NewestResult(NamedTuple):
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
    for stored, _ in found:
        record = stored.row.record
        results = columns.tool_results(record) if record else []
        if results:
            *_, last = results
            return NewestResult(columns.failed(last), artifact_db_calls.result_text(last))
    return None


_HUMAN_LINES = store.Query(origin_kinds=frozenset({protocol.HUMAN}))
_NEWEST_TYPED = copy.replace(_HUMAN_LINES, types=_USER_LINES.types, newest=1)
_TYPED_USER_LINES = copy.replace(_USER_LINES, carries_result=False)
_RIDER_LINES = store.Query(user_text=True)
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


class AuditedMessage(NamedTuple):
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


def one_read() -> contextlib.AbstractContextManager[None]:
    return store.one_read()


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


class TranscriptFile(NamedTuple):
    transcript: handle.Session
    modified: datetime


class _DatedFiles(Protocol):
    def modified(self, path: str) -> float: ...


class NamedFiles(_DatedFiles, Protocol):
    def is_dir(self, path: str) -> bool: ...

    def list_dir(self, path: str) -> list[str]: ...

    def is_file(self, path: str) -> bool: ...


class ListedFiles(NamedFiles, ports.FolderEntries, Protocol): ...


class WalkedFiles(_DatedFiles, Protocol):
    def is_dir(self, path: str) -> bool: ...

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


def _names_in(folder: str, files: NamedFiles) -> list[str]:
    try:
        return sorted(files.list_dir(folder))
    except OSError:
        return []


def _listed(folder: str, files: NamedFiles) -> list[str]:
    return _names_in(folder, files) if files.is_dir(folder) else []


type _PathEntry = tuple[str, ports.ListedEntry]


def _entries_in(folders: Iterable[str], files: ports.FolderEntries) -> list[_PathEntry]:
    found: list[_PathEntry] = []
    for folder in folders:
        try:
            found.extend((os.path.join(folder, entry.name), entry) for entry in sorted(files.listed_entries(folder)))
        except OSError:
            continue
    return found


def _transcripts_of(entries: Iterable[_PathEntry]) -> list[_PathEntry]:
    return [(path, entry) for path, entry in entries if not entry.is_folder and _transcript_named(entry.name)]


def _folders_of(entries: Iterable[_PathEntry]) -> list[str]:
    return [path for path, entry in entries if entry.is_folder]


def _found_in(folder: str, files: ports.FolderEntries) -> list[TranscriptFile]:
    return [
        TranscriptFile(handle.named(path), datetime.fromtimestamp(entry.modified, UTC))
        for path, entry in _transcripts_of(_entries_in([folder], files))
    ]


def transcripts_in(folder: str, *, files: ListedFiles) -> list[TranscriptFile] | Unavailable:
    return _found_in(folder, files) if files.is_dir(folder) else Unavailable.MISSING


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


def with_subagents(transcript: handle.Session, *, files: ports.FolderEntries) -> list[handle.Session]:
    found = _transcripts_of(_entries_in([_subagents_folder(transcript)], files))
    store.note_stamps({path: entry.stamp for path, entry in found})
    return [transcript, *(handle.named(path) for path, _ in found)]


def _covered(transcript: handle.Session, transcripts: Adapters, *, alone: bool = False) -> list[handle.Session]:
    path = _path_of(transcript)
    if path is None or alone:
        return [transcript]
    files = transcripts.files
    return store.once_per_read(files, path, lambda: with_subagents(transcript, files=files))


def _across[R](
    transcript: handle.Session,
    transcripts: Adapters,
    ask: Callable[[handle.Session], R | Unavailable],
    *,
    alone: bool = False,
) -> list[R] | Unavailable:
    found: list[R] = []
    for held in _covered(transcript, transcripts, alone=alone):
        answer = ask(held)
        if answer is Unavailable.MISSING and held != transcript:
            continue
        if isinstance(answer, Unavailable):
            return answer
        found.append(answer)
    return found


def recent_peers(
    transcript: handle.Session, now: float, window: float, *, files: ports.FolderEntries
) -> list[handle.Session]:
    own = os.path.normcase(owner_id(transcript))
    projects = _folders_of(_entries_in([os.path.dirname(_project_folder(transcript))], files))
    held = _entries_in(projects, files)
    subagents = _entries_in([os.path.join(folder, protocol.SUBAGENTS) for folder in _folders_of(held)], files)
    recent = (
        handle.named(path) for path, entry in _transcripts_of([*held, *subagents]) if now - entry.modified <= window
    )
    return [peer for peer in recent if os.path.normcase(owner_id(peer)) != own]


def projects_folder(environ: Mapping[str, str], *, home: str | None = None) -> str:
    return os.path.join(claude_temp.config_folder(environ, home), protocol.PROJECTS_FOLDER)


_PROJECT_SLUG_CHARACTER = deferred_pattern.deferred(r"[^A-Za-z0-9]")
_PROJECT_SLUG_REPLACEMENT = "-"


def workspace_projects(workspace: str, environ: Mapping[str, str], *, home: str | None = None) -> str:
    slug = _PROJECT_SLUG_CHARACTER.sub(_PROJECT_SLUG_REPLACEMENT, workspace)
    return os.path.join(projects_folder(environ, home=home), slug)


def by_id(session_id: str, environ: Mapping[str, str], *, files: NamedFiles, home: str | None = None) -> handle.Session:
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
    files: NamedFiles,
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


class CallsAfter(NamedTuple):
    order: TranscriptOrder


class CallsFrom(NamedTuple):
    order: TranscriptOrder


@dataclasses.dataclass(frozen=True)
class NewestCalls:
    count: int


class CallsSince(NamedTuple):
    at: datetime


type CallWindow = CallsAfter | CallsFrom | NewestCalls | CallsSince
_NEXT_ROW = 1


def _use_place(use: tuple[str, int]) -> int:
    return use[1]


def _call_place(call: ToolCall) -> int:
    return call.position


def _window_uses(
    path: str | None, names: Collection[str], window: CallWindow, transcripts: Adapters
) -> list[tuple[str, int]] | Unavailable:
    if isinstance(window, CallsSince):
        floor = _asked(store.floor_since(path, window.at, transcripts=transcripts))
        if isinstance(floor, Unavailable):
            return floor
        window = CallsFrom(TranscriptOrder(floor))
    if isinstance(window, CallsFrom):
        window = CallsAfter(TranscriptOrder(window.order - _NEXT_ROW))
    if isinstance(window, CallsAfter):
        return _asked(store.named_uses(path, store.NAMED_USES_AFTER, names, (window.order,), transcripts=transcripts))
    values = (store.FURTHEST, window.count)
    found = _asked(store.named_uses(path, store.NEWEST_USES, names, values, transcripts=transcripts))
    if isinstance(found, Unavailable):
        return found
    return sorted(found, key=_use_place)[-window.count :]


def tool_calls(
    transcript: handle.Session,
    names: Collection[str],
    window: CallWindow,
    *,
    transcripts: Adapters,
    whole: InputTest | None = None,
) -> list[ToolCall] | Unavailable:
    path = _path_of(transcript)
    if not names:
        return []
    uses = _window_uses(path, names, window, transcripts)
    if isinstance(uses, Unavailable):
        return uses
    found = _calls_by_id(path, [used for used, _ in uses], names, transcripts)
    if isinstance(found, Unavailable):
        return found
    calls = sorted(found.values(), key=_call_place)
    if whole is None:
        return calls
    wanted = {call.id for call in calls if whole(call.name, call.input)}
    lines = _call_lines(path, wanted, transcripts)
    if isinstance(lines, Unavailable):
        return lines
    return [_whole_input(call, wanted, lines) for call in calls]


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
    found = _verdicts(path, judge, commands, verdict_of, transcripts)
    if isinstance(found, Unavailable):
        return found
    if not found.fresh:
        return found.every
    kept = _asked(store.kept_verdicts(path, judge, found.fresh, transcripts=transcripts))
    return kept if isinstance(kept, Unavailable) else found.every | kept


class _Verdicts(NamedTuple):
    every: dict[str, bool]
    fresh: dict[str, bool]


def _verdicts(
    path: str | None,
    judge: str,
    commands: Mapping[str, str],
    verdict_of: Callable[[str], object],
    transcripts: Adapters,
) -> _Verdicts | Unavailable:
    if not commands:
        return _Verdicts({}, {})
    stored = _asked(store.stored_verdicts(path, judge, commands.keys(), transcripts=transcripts))
    if isinstance(stored, Unavailable):
        return stored
    fresh = {call_id: bool(verdict_of(command)) for call_id, command in commands.items() if call_id not in stored}
    every = {**stored, **fresh}
    return _Verdicts({call_id: every[call_id] for call_id in commands}, fresh)


class Said(enum.StrEnum):
    TYPED = "typed"
    REJECTED = "rejected"
    ANSWERED = "answered"
    GOAL = "goal"
    MID_TURN = "mid-turn"
    PROMPT_ONLY = "prompt-only"
    RIDER = "rider"


class OperatorMessage(NamedTuple):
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
_SAID_KINDS = (
    store.Query(origin_kinds=frozenset({protocol.HUMAN, protocol.AUTO_CONTINUATION})),
    _REJECTION_WORDS_LINES,
    store.Query(answers_question=True),
    _GOAL_STATUS_LINES,
    _ABSORBED_LINES,
    store.Query(surfaces_mid_turn=True),
    _RIDER_LINES,
)
_SAID_LINES = store.Query(either=_SAID_KINDS)
_OPERATOR_LINES = store.Query(
    either=(*_SAID_KINDS, store.Query(types=frozenset({protocol.LAST_PROMPT_RECORD}))),
)

_GOAL_EVENT_LINES = store.Query(
    either=(
        store.Query(origin_kinds=frozenset({protocol.HUMAN})),
        _GOAL_STATUS_LINES,
        _ABSORBED_LINES,
        store.Query(surfaces_mid_turn=True),
        _RIDER_LINES,
    )
)

type _Found = tuple[str, str]


def _typed(record: dict[str, Any]) -> list[_Found]:
    text = columns.typed_said(record)
    return [(Said.TYPED, text)] if text else []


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


def _absorbed(record: dict[str, Any]) -> list[_Found]:
    said = columns.absorbed_said(record)
    return [(_ABSORBED, said)] if said else []


def _surfaced(record: dict[str, Any]) -> list[_Found]:
    return [(_SURFACED, said) for said in columns.surfaced_said(record)]


def _mid_turn_of(record: dict[str, Any]) -> tuple[str | None, tuple[str, ...]]:
    return next((text for _, text in _absorbed(record)), None), tuple(text for _, text in _surfaced(record))


def _rider(record: dict[str, Any]) -> list[_Found]:
    said = columns.rider_said(record)
    return [(Said.RIDER, said)] if said else []


_CLASSIFIERS = (_typed, _rejected, _answered, _pinned, _harness_prompt, _last_prompt, _absorbed, _surfaced, _rider)


def _classified(record: dict[str, Any]) -> list[_Found]:
    return [found for classify in _CLASSIFIERS for found in classify(record)]


def _record_identity(record: dict[str, Any]) -> tuple[str | None, datetime | None]:
    return json_fields.text(record, protocol.UUID), columns.record_at(record)


def _record_of(stored: store.Stored | None, line: bytes) -> dict[str, Any] | None:
    return columns.parsed(line) if stored is None else stored.row.record


def _records_of(placed: Iterable[tuple[store.Stored | None, bytes]]) -> Iterator[dict[str, Any] | None]:
    return (_record_of(stored, line) for stored, line in placed)


def _parsed_lines(lines: Iterable[bytes]) -> Iterator[dict[str, Any] | None]:
    return (columns.parsed(line) for line in lines)


type _Placed = tuple[int, OperatorMessage]


def _messages_of(records: Iterable[dict[str, Any] | None]) -> list[OperatorMessage]:
    held: list[_Placed] = []
    absorbed_texts: list[tuple[str | None, _Placed]] = []
    attached: set[str] = set()
    shown: set[str] = set()
    harness: set[str] = set()
    prompts: list[str] = []
    for position, record in enumerate(records):
        if record is None:
            continue
        uuid, at = _record_identity(record)
        if (source := columns.source_uuid(record)) is not None:
            attached.add(source)
        for kind, text in _classified(record):
            if kind == _ABSORBED:
                command = columns.command_uuid(record)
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


type Says = Callable[[str, str], bool]


type _Judged = list[tuple[store.Stored, bytes]]


def _opens_with(prompt: str, record: dict[str, Any]) -> bool:
    return any(plain_words.spaced(text).startswith(prompt) for _, text in _classified(record))


def _runs(character: str) -> bool:
    return character.isascii() and character.isalnum()


def _run_starts(said: str) -> list[int]:
    return [
        place
        for place, character in enumerate(said)
        if _runs(character) and (place == text_lines.FILE_START or not _runs(said[place - _PREVIOUS_CHARACTER]))
    ]


def _phrase_leads(record: dict[str, Any]) -> set[str]:
    leads: set[str] = set()
    for _, text in _classified(record):
        said = plain_words.normalised_words(text)
        leads.update(said[place : place + columns.LEAD_CHARS] for place in _run_starts(said))
    return leads


def _said_leads(record: dict[str, Any]) -> set[str]:
    return _phrase_leads(record)


def _prompt_leads(record: dict[str, Any]) -> set[str]:
    return _phrase_leads(record)


_PREVIOUS_CHARACTER = 1
_SAID_JUDGE = judge_names.judge_name(_said_leads)
_PROMPT_JUDGE = judge_names.judge_name(_prompt_leads)
_OUTSIDE_RUNS = plain_words.APOSTROPHE + plain_words.SPACE


def _phrase_seek(phrase: str) -> str:
    return plain_words.normalised_words(phrase).lstrip(_OUTSIDE_RUNS)[: columns.LEAD_CHARS]


def _phrased(path: str | None, phrase: str, test: store.RecordTest, transcripts: Adapters) -> _Judged | Unavailable:
    seek = _phrase_seek(phrase)
    if not seek:
        return []
    said = store.Phrase(_SAID_JUDGE, _said_leads, seek, test)
    lines = _asked(store.phrase_matches(path, _SAID_LINES, said, transcripts=transcripts))
    if isinstance(lines, Unavailable):
        return lines
    prompted = store.Phrase(_PROMPT_JUDGE, _prompt_leads, seek, test)
    prompts = _asked(store.prompt_matches(path, prompted, transcripts=transcripts))
    return prompts if isinstance(prompts, Unavailable) else _merged(lines, prompts)


def _merged(first: _Judged, second: _Judged) -> _Judged:
    held = {stored.rowid: (stored, line) for stored, line in (*first, *second)}
    return [held[rowid] for rowid in sorted(held)]


def operator_messages_saying(
    transcript: handle.Session, says: Says, key: str, *, transcripts: Adapters
) -> list[OperatorMessage] | Unavailable:
    def record_says(record: dict[str, Any]) -> bool:
        return any(says(text, key) for _, text in _classified(record))

    path = _path_of(transcript)
    placed = _phrased(path, key, record_says, transcripts)
    if isinstance(placed, Unavailable):
        return placed
    messages = _messages_of(_records_of(placed))
    prompts = [message.text for message in messages if message.said is Said.PROMPT_ONLY and says(message.text, key)]
    for prompt in prompts:
        opening = _phrased(path, prompt, functools.partial(_opens_with, prompt), transcripts)
        if isinstance(opening, Unavailable):
            return opening
        placed = _merged(placed, opening)
    if prompts:
        messages = _messages_of(_records_of(placed))
    return [message for message in messages if says(message.text, key)]


def operator_messages_since(
    transcript: handle.Session, since: datetime, *, transcripts: Adapters
) -> list[OperatorMessage] | Unavailable:
    path = _path_of(transcript)
    window = copy.replace(_OPERATOR_LINES, since=since)
    placed = _asked(store.since_stored(path, None, window, transcripts=transcripts))
    return placed if isinstance(placed, Unavailable) else _messages_of(_records_of(placed))


_CORPUS_LINES = store.Query(
    either=(store.Query(origin_kinds=frozenset({protocol.HUMAN})), _REJECTION_WORDS_LINES, _RIDER_LINES)
)


def _said_in(record: dict[str, Any] | None, kinds: Set[Said]) -> OperatorMessage | None:
    if record is None:
        return None
    uuid, at = _record_identity(record)
    found = [OperatorMessage(Said(kind), text, uuid, at) for kind, text in _classified(record) if kind in kinds]
    return found[-1] if found else None


def _growing_pages(largest: int) -> Iterator[int]:
    return store.Paging(store.DESCENDING, largest, store.NEWEST).sizes()


def newest_said(
    transcript: handle.Session, kinds: Set[Said], *, transcripts: Adapters
) -> OperatorMessage | Unavailable | None:
    path = _path_of(transcript)
    before: int | None = None
    pages = _growing_pages(store.PAGE_ROWS)
    while True:
        query = copy.replace(_CORPUS_LINES, before=before, newest=next(pages))
        found = _asked(store.records(path, query, transcripts=transcripts))
        if isinstance(found, Unavailable):
            return found
        if not found:
            return None
        for stored, _ in sorted(found, key=lambda placed: placed[0].rowid, reverse=True):
            said = _said_in(stored.row.record, kinds)
            if said is not None:
                return said
        before = min(stored.rowid for stored, _ in found)


def swept_operator_messages(
    transcript: handle.Session, *, files: ports.ByteLines
) -> list[OperatorMessage] | Unavailable:
    try:
        return _messages_of(_parsed_lines(files.byte_lines_from(_file_of(transcript), text_lines.FILE_START)))
    except FileNotFoundError:
        return Unavailable.MISSING
    except OSError:
        return Unavailable.UNREADABLE


class GoalStatus(NamedTuple):
    met: bool | None
    condition: str | None
    pinned: bool
    at: datetime | None
    reason: str | None


type GoalEvent = OperatorMessage | GoalStatus
_PIN_KINDS = frozenset({Said.TYPED, Said.RIDER})


def _goal_status_of(record: dict[str, Any]) -> GoalStatus | None:
    attachment = columns.goal_status_attachment(record)
    if attachment is None:
        return None
    met = attachment.get(protocol.GOAL_MET)
    return GoalStatus(
        met if isinstance(met, bool) else None,
        columns.goal_condition(record),
        attachment.get(protocol.GOAL_SENTINEL) is True,
        columns.record_at(record),
        json_fields.text(attachment, protocol.OPERATION_REASON),
    )


def _goal_events_of(records: Iterable[dict[str, Any] | None], waiting: list[str] | None = None) -> list[GoalEvent]:
    events: list[GoalEvent] = []
    waiting = [] if waiting is None else waiting
    for record in records:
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


WALK_ROWS = 16
_DECIDED_GOAL = store.Query(decides_goal=True)
_TYPED_PIN_LINES = store.Query(pins_goal=True, types=frozenset({protocol.USER, protocol.ATTACHMENT}))


class _Unread(Exception):
    def __init__(self, unavailable: Unavailable) -> None:
        super().__init__(unavailable)
        self.unavailable = unavailable


def _walked_page(path: str | None, query: store.Query, transcripts: Adapters) -> list[tuple[store.Stored, bytes]]:
    placed = _asked(store.since_stored(path, None, query, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        raise _Unread(placed)
    return [(stored, line) for stored, line in placed if stored is not None]


def _oldest_first(
    path: str | None, query: store.Query, transcripts: Adapters
) -> Iterator[list[tuple[store.Stored, bytes]]]:
    after = query.after
    while page := _walked_page(path, copy.replace(query, after=after, oldest=WALK_ROWS), transcripts):
        yield page
        after = page[-1][0].rowid


class PinnedGoal(NamedTuple):
    command: str | None
    pin: str | None
    achieved: bool = False


def pinned_goal(transcript: handle.Session, *, transcripts: Adapters) -> PinnedGoal | Unavailable:
    path = _path_of(transcript)
    reads = _asked(store.goal_reads(path, _DECIDED_GOAL, _TYPED_PIN_LINES, transcripts=transcripts))
    if isinstance(reads, Unavailable):
        return reads
    pin = store.newest_pin(reads.typed, reads.surfaced)
    return PinnedGoal(
        store.decided_command(reads.decided), None if pin is None else pin.pin, store.goal_achieved(reads.decided)
    )


def goal_set_at(transcript: handle.Session, *, transcripts: Adapters) -> datetime | Unavailable | None:
    return _asked(store.goal_moment(_path_of(transcript), _DECIDED_GOAL, _TYPED_PIN_LINES, transcripts=transcripts))


OPENING_MESSAGES = 2


class OpeningGoal(NamedTuple):
    settled: bool
    goal: str | None


_UNSETTLED = OpeningGoal(False, None)


def _opening_of(events: Iterable[GoalEvent], seen: int) -> tuple[OpeningGoal | None, int]:
    for event in events:
        if isinstance(event, GoalStatus):
            if event.met is False and event.condition is not None:
                return OpeningGoal(True, event.condition), seen
            continue
        pinned = columns.goal_pinned(event.text)
        if pinned:
            return OpeningGoal(True, pinned), seen
        seen += 1
        if seen >= OPENING_MESSAGES:
            return OpeningGoal(True, None), seen
    return None, seen


def opening_goal(transcript: handle.Session, *, transcripts: Adapters) -> OpeningGoal | Unavailable:
    path = _path_of(transcript)
    waiting: list[str] = []
    seen = 0
    try:
        for page in _oldest_first(path, _GOAL_EVENT_LINES, transcripts):
            opening, seen = _opening_of(_goal_events_of(_records_of(page), waiting), seen)
            if opening is not None:
                return opening
    except _Unread as unread:
        return unread.unavailable
    return _UNSETTLED


def first_goal_pin(
    transcript: handle.Session, condition: str, *, transcripts: Adapters
) -> TranscriptOrder | Unavailable | None:
    found = _asked(store.first_pin(_path_of(transcript), condition.strip(), transcripts=transcripts))
    if isinstance(found, Unavailable):
        return found
    return None if found == store.NO_ROW else TranscriptOrder(found)


def _assistant_record(record: dict[str, Any] | None) -> bool:
    return record is not None and record.get(protocol.TYPE) == protocol.ASSISTANT


_SINCE_ASSISTANT = store.Boundary(_ASSISTANT_LINES)


def stop_goal_verdict(transcript: handle.Session, *, transcripts: Adapters) -> bool | Unavailable | None:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _SINCE_ASSISTANT, _GOAL_STATUS_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    if not placed or not _assistant_record(_record_of(*placed[0])):
        return None
    for record in _records_of(placed):
        status = _goal_status_of(record) if record is not None else None
        if status is not None and not status.pinned and status.met is not None:
            return status.met
    return None


class Turn(NamedTuple):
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
_NEWEST_SHOWN = store.Query(shows_words=True, newest=1)
_RECENT_CALLS = 64


def _operator_said(record: dict[str, Any]) -> str | None:
    return next((text for kind, text in _classified(record) if kind in _OPERATOR_KINDS), None)


_TURN_BOUNDARY = store.Boundary(store.Query(starts_turn=True))


_LAST_CALLS_BOUNDARY = store.Boundary(store.Query(makes_a_call=True), store.PREVIOUS)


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
    for found, _ in placed:
        record = found.row.record if found is not None else None
        for block in columns.blocks_of(record) if record is not None else []:
            called = columns.use_id(block)
            if called is not None:
                before_last, last_call, after_last = after_last, called, []
            elif (words := columns.shown_words(block)) is not None:
                after_last.append(words)
    texts = before_last + after_last if current_call is not None and last_call == current_call else after_last
    return text_lines.LINE_END.join(texts)


def _absorbed_command(record: dict[str, Any]) -> str | None:
    if columns.absorbed_content(record) is None:
        return None
    return json_fields.text(record, protocol.COMMAND_UUID)


def _turn_step(turn: Turn, stored: store.Stored | None, record: dict[str, Any], absorbed: set[str]) -> Turn:
    said = columns.turn_said(record)
    kind = record.get(protocol.TYPE)
    if said is None or (kind == protocol.ATTACHMENT and columns.source_uuid(record) in absorbed):
        return turn
    start = None if stored is None else TranscriptMark(stored.row.start)
    return Turn(said, start, kind in _MID_TURN_TYPES, False, ())


def _turn_of(placed: list[store.Placed]) -> Turn:
    turn = NO_TURN
    absorbed: set[str] = set()
    for stored, line in placed:
        record = _record_of(stored, line)
        if record is None:
            continue
        command = _absorbed_command(record)
        if command:
            absorbed.add(command)
        turn = _turn_step(turn, stored, record, absorbed)
    return turn


def current_turn(transcript: handle.Session, *, transcripts: Adapters) -> Turn | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _TURN_BOUNDARY, _TURN_INPUT, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    turn = _turn_of(placed)
    if turn.start is None:
        return turn
    spoken = _shown_after(path, turn.start, transcripts=transcripts) if turn.mid_turn else False
    if isinstance(spoken, Unavailable):
        return spoken
    calls = _asked(store.newest_calls_after(path, turn.start, _RECENT_CALLS, transcripts=transcripts))
    if isinstance(calls, Unavailable):
        return calls
    return copy.replace(turn, spoken=spoken, calls=tuple(reversed(calls)))


def _shown_after(path: str | None, start: TranscriptMark, *, transcripts: Adapters) -> bool | Unavailable:
    shown = _asked(store.records(path, copy.replace(_NEWEST_SHOWN, after=start), transcripts=transcripts))
    return shown if isinstance(shown, Unavailable) else bool(shown)


class TurnOrigin(NamedTuple):
    kind: str | None
    typed: bool | None


UNOPENED = TurnOrigin(None, None)
_ORIGIN_LINES = store.Query(types=frozenset({protocol.USER, protocol.ATTACHMENT}))


def _operator_queued(record: dict[str, Any]) -> bool:
    if record.get(protocol.TYPE) != protocol.ATTACHMENT or columns.origin_kind(record) != protocol.HUMAN:
        return False
    prompt = columns.attachment_prompt(record)
    return prompt is None or protocol.PEER_MESSAGE_OPEN not in prompt


_OPENING_LINES = store.Query(opens_turn=True)
_ORIGIN_BOUNDARY = store.Boundary(store.Query(opens_with_origin=True))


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
    for record in _records_of(placed):
        if record is not None:
            state = _origin_step(state, record)
    return state


_TURN_OPEN = store.Boundary(_OPENING_LINES)


class Opening(NamedTuple):
    origin: str | None
    text: str
    called: bool


def turn_opening(transcript: handle.Session, *, transcripts: Adapters) -> Opening | Unavailable | None:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _TURN_OPEN, _ASSISTANT_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    opening: Opening | None = None
    for record in _records_of(placed):
        if record is None:
            continue
        if columns.opens_turn(record):
            opening = Opening(columns.origin_kind(record), columns.message_text(record), False)
        elif opening is not None and columns.calls_tools(record):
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


def _quotable_of(record: dict[str, Any]) -> list[str]:
    prompt = columns.attachment_prompt(record)
    content = columns.content_of(record)
    texts = [text for text in (prompt, content) if isinstance(text, str) and columns.holds_peer_message(text)]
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
        for stored, _ in placed
        if stored is not None and stored.row.origin_kind != protocol.HUMAN and (record := stored.row.record) is not None
        for text in _quotable_of(record)
    ]


MATRIX_STAMP_DIGITS = 14
MATRIX_PATH_END = ";"
_MATRIX_REQUEST_OPEN = hook_marks.MATRIX_REQUEST_WORDS + plain_words.SPACE
_MATRIX_PATH_STOPS = frozenset((MATRIX_PATH_END, "\r", text_lines.LINE_END))
_ESCAPED_SEPARATOR = "\\\\"
_SEPARATOR = "\\"
_MATRIX_LINES = store.Query(requests_matrix=True)


class MatrixRequest(NamedTuple):
    stamp: str
    path: str


def matrix_requests(transcript: handle.Session, *, transcripts: Adapters) -> list[MatrixRequest] | Unavailable:
    found = _across(transcript, transcripts, lambda held: _matrix_requests_of(held, transcripts))
    return found if isinstance(found, Unavailable) else [request for requests in found for request in requests]


def _matrix_requests_of(transcript: handle.Session, transcripts: Adapters) -> list[MatrixRequest] | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, None, _MATRIX_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    found: list[MatrixRequest] = []
    for _, line in placed:
        text = line.decode(text_lines.UTF8, errors=text_lines.REPLACE).replace(_ESCAPED_SEPARATOR, _SEPARATOR)
        found.extend(_matrix_requests_in(text))
    return found


def _matrix_stamp_at(text: str, at: int) -> str | None:
    start = at + len(hook_marks.MATRIX_FILE_PREFIX)
    stamp = text[start : start + MATRIX_STAMP_DIGITS]
    whole = len(stamp) == MATRIX_STAMP_DIGITS and stamp.isdecimal()
    return stamp if whole and text.startswith(session_home.JSON_SUFFIX, start + MATRIX_STAMP_DIGITS) else None


def _matrix_request_at(text: str, start: int) -> tuple[MatrixRequest, int] | None:
    at = text.find(hook_marks.MATRIX_FILE_PREFIX, start)
    while at >= 0 and not _MATRIX_PATH_STOPS.intersection(text[start:at]):
        stamp = _matrix_stamp_at(text, at)
        if stamp is not None:
            end = at + len(hook_marks.MATRIX_FILE_PREFIX) + MATRIX_STAMP_DIGITS + len(session_home.JSON_SUFFIX)
            return MatrixRequest(stamp, text[start:end].strip()), end
        at = text.find(hook_marks.MATRIX_FILE_PREFIX, at + 1)
    return None


def _matrix_requests_in(text: str) -> list[MatrixRequest]:
    found: list[MatrixRequest] = []
    at = text.find(_MATRIX_REQUEST_OPEN)
    while at >= 0:
        request = _matrix_request_at(text, at + len(_MATRIX_REQUEST_OPEN))
        if request is None:
            at = text.find(_MATRIX_REQUEST_OPEN, at + 1)
            continue
        found.append(request[0])
        at = text.find(_MATRIX_REQUEST_OPEN, request[1])
    return found


class ReviewerSession(NamedTuple):
    first_user: str | None
    last_assistant: str | None
    tool_uses: int


_FIRST_USER_LINE = copy.replace(_USER_LINES, oldest=1)
_LAST_ASSISTANT_LINE = copy.replace(_ASSISTANT_LINES, has_text=True, newest=1)
_CALLING_LINES = copy.replace(_ASSISTANT_LINES, makes_a_call=True)


def _placed_texts(placed: Iterable[tuple[store.Stored, bytes]]) -> list[str]:
    return [text for stored, _ in placed if (record := stored.row.record) for text in columns.message_texts(record)]


def reviewer_session(transcript: handle.Session, *, transcripts: Adapters) -> ReviewerSession | Unavailable:
    path = _path_of(transcript)
    first = _asked(store.records(path, _FIRST_USER_LINE, transcripts=transcripts))
    if isinstance(first, Unavailable):
        return first
    last = _asked(store.records(path, _LAST_ASSISTANT_LINE, transcripts=transcripts))
    if isinstance(last, Unavailable):
        return last
    uses = _asked(store.judged_tally(path, _USES_MADE, _USES_MADE, _CALLING_LINES, _uses_made, transcripts=transcripts))
    if isinstance(uses, Unavailable):
        return uses
    first_texts, last_texts = _placed_texts(first), _placed_texts(last)
    return ReviewerSession(
        text_lines.LINE_END.join(first_texts) if first_texts else None, last_texts[-1] if last_texts else None, uses
    )


def _uses_made(record: dict[str, Any]) -> int:
    return sum(1 for call in columns.calls_of(record) if call.role == columns.CallRole.USE)


_USES_MADE = judge_names.judge_name(_uses_made)


_NEWEST_TIMED_HUMAN = copy.replace(_HUMAN_LINES, stamped=True, newest=1)


def newest_operator_time(transcript: handle.Session, *, transcripts: Adapters) -> datetime | Unavailable | None:
    path = _path_of(transcript)
    rows = _asked(store.indexed_rows(path, _NEWEST_TIMED_HUMAN, transcripts=transcripts))
    if isinstance(rows, Unavailable):
        return rows
    return rows[-1].row.timestamp if rows else None


_FIRST_STAMPED = store.Query(stamped=True, oldest=1)


def first_stamp(transcript: handle.Session, *, transcripts: Adapters) -> datetime | Unavailable | None:
    path = _path_of(transcript)
    rows = _asked(store.indexed_rows(path, _FIRST_STAMPED, transcripts=transcripts))
    if isinstance(rows, Unavailable):
        return rows
    return next((stored.row.timestamp for stored in rows), None)


class SessionStart(NamedTuple):
    at: datetime | None
    saved: str | None
    text: str


def _start_context(record: dict[str, Any]) -> SessionStart | None:
    text = columns.hook_context(record, protocol.SESSION_START)
    if text is None:
        return None
    found = protocol.SAVED_OUTPUT.search(text)
    saved = found.group(protocol.SAVED_PATH_GROUP).strip() if found else None
    return SessionStart(columns.record_at(record), saved, text)


_START_CONTEXT_LINES = copy.replace(_HOOK_CONTEXT_LINES, hook_events=frozenset({protocol.SESSION_START}))
_NEWEST_START_CONTEXT = copy.replace(_START_CONTEXT_LINES, newest=store.NEWEST)


def session_start(transcript: handle.Session, *, transcripts: Adapters) -> SessionStart | Unavailable | None:
    path = _path_of(transcript)
    found = _asked(store.indexed_rows(path, _NEWEST_START_CONTEXT, transcripts=transcripts))
    if isinstance(found, Unavailable):
        return found
    record = found[0].row.record if found else None
    return _start_context(record) if record is not None else None


UNKNOWN_LABEL = "?"


_OPERATOR_ACTION_PREFIXES = (protocol.SHELL_INPUT_OPEN, protocol.INTERRUPT_MARK)
_OPENER_PAGE = 64
_OPENER_LINES = store.Query(
    either=(
        store.Query(opens_turn=True),
        copy.replace(_USER_LINES, origin_kinds=frozenset(columns.MACHINE_WAKE_ORIGINS)),
        copy.replace(_USER_LINES, is_meta=True),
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
        return _Opener.UNPROMPTED if columns.feedback_text(record) is not None else None
    if kind != protocol.USER:
        return None
    rides = columns.carries_result(columns.blocks_of(record))
    origin = columns.origin_kind(record)
    if not record.get(protocol.IS_META) and not rides and (origin == protocol.HUMAN or _operator_action(record)):
        return _Opener.TYPED
    if origin in columns.MACHINE_WAKE_ORIGINS:
        return _Opener.UNPROMPTED
    if record.get(protocol.IS_META) and columns.feedback_text(record) is not None:
        return _Opener.UNPROMPTED
    return None


def opened_unprompted(
    transcript: handle.Session, position: TranscriptOrder, *, transcripts: Adapters
) -> bool | Unavailable:
    path = _path_of(transcript)
    before: int = position
    pages = _growing_pages(_OPENER_PAGE)
    while True:
        query = copy.replace(_OPENER_LINES, before=before, newest=next(pages))
        found = _asked(store.records(path, query, transcripts=transcripts))
        if isinstance(found, Unavailable):
            return found
        if not found:
            return False
        for stored, _ in sorted(found, key=lambda placed: placed[0].rowid, reverse=True):
            record = stored.row.record
            opener = _opener_of(record) if record is not None else None
            if opener is not None:
                return opener == _Opener.UNPROMPTED
        before = min(stored.rowid for stored, _ in found)


class PeerMessage(NamedTuple):
    address: str
    name: str | None
    body: str


def peer_messages_in(text: str) -> list[PeerMessage]:
    return [PeerMessage(address, name, body) for address, name, body in columns.peer_block_texts(text)]


def _newest_ask(address: str, record: dict[str, Any], asks_reply: store.AsksReply) -> PeerMessage | None:
    texts = columns.delivered_texts(record)
    asks = [
        message
        for text in texts
        for message in peer_messages_in(text)
        if message.address == address and asks_reply(message.body)
    ]
    return asks[-1] if asks else None


def unanswered_peer_messages(
    transcript: handle.Session, asks_reply: store.AsksReply, *, transcripts: Adapters
) -> dict[str, PeerMessage] | Unavailable:
    path = _path_of(transcript)
    found = _asked(store.pending_peer_asks(path, asks_reply, transcripts=transcripts))
    if isinstance(found, Unavailable):
        return found
    return {address: ask for address, record in found if (ask := _newest_ask(address, record, asks_reply)) is not None}


_HALT_LINES = store.Query(attachment_types=frozenset({protocol.HALT_ATTACHMENT}))


class Halt(NamedTuple):
    at: datetime | None
    message: str


def halts(transcript: handle.Session, *, transcripts: Adapters) -> list[Halt] | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, None, _HALT_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    found: list[Halt] = []
    for record in _records_of(placed):
        message = json_fields.text(columns.attachment_of(record), protocol.MESSAGE) if record is not None else None
        if message is not None:
            found.append(Halt(columns.record_at(record), message))
    return found


_NEWEST_GOAL_CLEAR = store.Query(clears_goal=True, newest=1)


class LocalCommand(NamedTuple):
    uuid: str
    at: datetime | None


def newest_goal_clear(transcript: handle.Session, *, transcripts: Adapters) -> LocalCommand | Unavailable | None:
    path = _path_of(transcript)
    found = _asked(store.records(path, _NEWEST_GOAL_CLEAR, transcripts=transcripts))
    if isinstance(found, Unavailable):
        return found
    record = found[-1][0].row.record if found else None
    uuid = json_fields.text(record, protocol.UUID)
    return None if record is None or uuid is None else LocalCommand(uuid, columns.record_at(record))


_STOP_FEEDBACK_LINES = store.Query(
    either=(
        store.Query(gives_stop_feedback=True, types=frozenset({protocol.USER}), is_meta=True),
        store.Query(gives_stop_feedback=True, types=frozenset({protocol.ATTACHMENT})),
    )
)


def _feedback_marked(marker: str, record: dict[str, Any]) -> int:
    text = columns.feedback_text(record)
    return int(text is not None and marker in text)


_FEEDBACK_MARKED = judge_names.judge_name(_feedback_marked)


def marked_feedback_count(
    transcript: handle.Session, marker: str, most: int, *, transcripts: Adapters
) -> int | Unavailable:
    weigh = functools.partial(_feedback_marked, marker)
    path = _path_of(transcript)
    found = _asked(
        store.judged_tally(path, _FEEDBACK_MARKED, marker, _STOP_FEEDBACK_LINES, weigh, transcripts=transcripts)
    )
    return found if isinstance(found, Unavailable) else min(found, most)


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


class Newest(NamedTuple):
    type: str | None
    at: datetime | None
    shape: ContentShape
    block_types: tuple[str, ...]


class Used(NamedTuple):
    name: str | None
    command: str | None
    target: str | None
    sent_to: str | None
    message: str | None
    is_work: bool


class TurnFacts(NamedTuple):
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


def _latched(facts: TurnFacts) -> TurnFacts:
    if facts.uses_before_block is not None:
        return facts
    work = sum(1 for call in facts.uses if call.is_work)
    return copy.replace(facts, uses_before_block=len(facts.uses), work_before_block=work)


def _user_step(facts: TurnFacts, record: dict[str, Any]) -> tuple[TurnFacts, bool]:
    if not columns.user_prose(record):
        return facts, False
    text = columns.message_text(record)
    if columns.refuses(text):
        return _latched(facts), False
    woke = columns.machine_wake(record, text)
    if record.get(protocol.IS_META) is True and not woke:
        return facts, False
    if facts.operator_text is None and not facts.machine_woke:
        facts = copy.replace(facts, machine_woke=woke, operator_text=None if woke else text)
    return facts, columns.ends_operator_turn(record)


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
        return (_latched(facts) if columns.refuses(columns.feedback_text(record)) else facts), False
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


_TURN_END = store.Boundary(store.Query(ends_operator_turn=True))
_FACTS_BESIDE_SPEECH = store.Query(
    either=(
        store.Query(gives_prose=True),
        store.Query(gives_stop_feedback=True),
        store.Query(unparsed=True),
    )
)
_NEWEST_SPOKEN = store.Query(types=frozenset({protocol.USER, protocol.ASSISTANT}), newest=store.NEWEST)


def _facts_of(placed: list[store.Placed]) -> TurnFacts:
    facts = TurnFacts(ends_on_line=placed[-1][1].endswith(transcript_file.LF) if placed else None)
    for stored, line in reversed(placed):
        if not line.strip():
            continue
        record = _record_of(stored, line)
        if record is None:
            facts = copy.replace(facts, unparsed=facts.unparsed + 1)
            continue
        facts, ended = _facts_step(facts, record)
        if ended:
            break
    return facts


def _place_of(line: store.Placed) -> int:
    stored, _ = line
    return store.FURTHEST if stored is None else stored.rowid


def _in_order(placed: list[store.Placed], newest: list[store.Placed]) -> list[store.Placed]:
    return sorted({_place_of(line): line for line in (*placed, *newest)}.values(), key=_place_of)


def turn_facts(transcript: handle.Session, *, transcripts: Adapters) -> TurnFacts | Unavailable:
    path = _path_of(transcript)
    placed = _asked(
        store.since_stored(
            path,
            _TURN_END,
            _FACTS_BESIDE_SPEECH,
            transcripts=transcripts,
            include_partial=True,
            include_spoken=True,
        )
    )
    newest = _asked(store.since_stored(path, None, _NEWEST_SPOKEN, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    return newest if isinstance(newest, Unavailable) else _facts_of(_in_order(placed, newest))


class InputMarker(str):
    pass


class OperatorInput(NamedTuple):
    text: str | None
    marker: InputMarker
    start: TranscriptMark


_QUEUED_MARKER = "queued:"
_RIDER_MARKER = "rider:"
_PROMPT_MARKER = "prompt:"
_OFFSET_MARKER = "offset:"


def _input_text(record: dict[str, Any]) -> str | None:
    if record.get(protocol.TYPE) == protocol.QUEUE_OPERATION:
        return json_fields.text(record, protocol.CONTENT)
    content = columns.content_of(record)
    if isinstance(content, list):
        content = plain_words.SPACE.join(said for block in content if (said := json_fields.text(block, protocol.TEXT)))
    return content if isinstance(content, str) else columns.attachment_prompt(record)


def _record_marker(record: dict[str, Any], start: int) -> str:
    uuid = json_fields.text(record, protocol.UUID)
    if uuid:
        return uuid
    prompt = record.get(protocol.PROMPT_ID)
    return _PROMPT_MARKER + str(prompt) if prompt else _OFFSET_MARKER + str(start)


def _input_marker(found: store.InputLine, record: dict[str, Any]) -> str:
    if found.queued_from is not None:
        return _QUEUED_MARKER + str(found.queued_from)
    if found.rider:
        return _RIDER_MARKER + str(found.start)
    return _record_marker(record, found.start)


def _newest_input(reads: store.InputReads) -> store.InputLine | None:
    taken, base = reads.taken, reads.base
    if taken is not None and (base is None or taken.order >= base.order):
        return taken
    return base


def newest_operator_input(transcript: handle.Session, *, transcripts: Adapters) -> OperatorInput | Unavailable | None:
    path = _path_of(transcript)
    reads = _asked(store.input_reads(path, transcripts=transcripts))
    if isinstance(reads, Unavailable):
        return reads
    found = _newest_input(reads)
    if found is None:
        return None
    record = found.record
    return OperatorInput(_input_text(record), InputMarker(_input_marker(found, record)), TranscriptMark(found.start))


class HeldCall(NamedTuple):
    id: str
    used: Used


_REQUEST_BOUNDARY = store.Boundary(store.Query(main_request=True), store.PREVIOUS)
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
        record = _record_of(stored, line)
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


class CallResult(NamedTuple):
    id: str
    name: str
    input: Mapping[str, Any]
    text: str | None
    is_error: bool


_ANY_TURN_OPEN = store.Boundary(store.Query(opens_any_turn=True))


def _call_results_of(placed: list[store.Placed], names: Collection[str], wanted: InputTest) -> list[CallResult]:
    uses: dict[str, tuple[str, Mapping[str, Any]]] = {}
    found: list[CallResult] = []
    for record in _records_of(placed):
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


_HUMAN_BOUNDARY = store.Boundary(_HUMAN_LINES)
_NEWEST_REQUEST_WORK = copy.replace(_ASSISTANT_LINES, works_request=True, newest=1)


def worked_since_operator(transcript: handle.Session, *, transcripts: Adapters) -> bool | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _HUMAN_BOUNDARY, _NEWEST_REQUEST_WORK, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    return any(stored is not None and stored.row.type == protocol.ASSISTANT for stored, _ in placed)


_WORK_LINES = copy.replace(_ASSISTANT_LINES, is_work=True)
_NEWEST_WORK_LINE = copy.replace(_WORK_LINES, newest=1)


class WorkMark(NamedTuple):
    after: int
    held: tuple[str, ...] = ()

    def saved(self) -> list[int | str]:
        return [self.after, *self.held]


NO_WORK = WorkMark(store.NO_ROW)


def saved_work_mark(saved: object) -> WorkMark | None:
    if not isinstance(saved, list) or not saved:
        return None
    after, *held = saved
    if not isinstance(after, int) or isinstance(after, bool) or not all(isinstance(called, str) for called in held):
        return None
    return WorkMark(after, tuple(held))


@dataclasses.dataclass(frozen=True)
class WorkSince:
    mark: WorkMark
    count: int


def work_since(transcript: handle.Session, after: WorkMark | None, *, transcripts: Adapters) -> WorkSince | Unavailable:
    path = _path_of(transcript)
    query = _NEWEST_WORK_LINE if after is None else copy.replace(_WORK_LINES, after=after.after)
    found = _asked(store.indexed_rows(path, query, transcripts=transcripts))
    if isinstance(found, Unavailable):
        return found
    held = held_calls(transcript, transcripts=transcripts)
    if isinstance(held, Unavailable):
        return held
    made = {
        call.tool_use_id
        for stored in found
        for call in stored.row.calls
        if call.role == columns.CallRole.USE and call.is_work
    }
    holding = tuple(sorted(call.id for call in held if call.used.is_work))
    newest = found[-1].rowid if found else (after or NO_WORK).after
    moved = 0 if after is None else len((made | set(holding)) - set(after.held))
    return WorkSince(WorkMark(newest, holding), moved)


class CalledWith(NamedTuple):
    id: str
    name: str
    input: Mapping[str, Any]


_WROTE_BOUNDARY = store.Boundary(store.Query(operator_wrote=True))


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
    boundary = next(
        (stored.rowid for stored, _ in placed[:1] if stored is not None and stored.row.operator_wrote), None
    )
    rejected_ids = {called for record in _records_of(placed) if record for called in _silent_rejection_ids(record)}
    if not rejected_ids:
        return []
    uses = _asked(store.records(path, _lines_of_calls(rejected_ids), transcripts=transcripts))
    if isinstance(uses, Unavailable):
        return uses
    return [
        call
        for stored, _ in uses
        if boundary is None or stored.rowid > boundary
        if (record := stored.row.record) is not None and record.get(protocol.TYPE) == protocol.ASSISTANT
        for call in _uses_in(record, rejected_ids)
    ]


_INPUT_TAKEN_BOUNDARY = store.Boundary(store.Query(takes_input=True))


def calls_since_input(transcript: handle.Session, *, transcripts: Adapters) -> list[CalledWith] | Unavailable:
    path = _path_of(transcript)
    placed = _asked(store.since_stored(path, _INPUT_TAKEN_BOUNDARY, _ASSISTANT_LINES, transcripts=transcripts))
    if isinstance(placed, Unavailable):
        return placed
    calls: list[CalledWith] = []
    for record in _records_of(placed):
        if record is not None and record.get(protocol.TYPE) == protocol.ASSISTANT:
            calls += _called_with(record)
    return list(reversed(calls))


def _landed(call: ToolCall) -> bool:
    return call.result is None or call.result.landed


class EditedFile(NamedTuple):
    path: str
    at: datetime | None
    position: TranscriptOrder


def _newest_landed_targets(
    path: str | None, walk: store.TargetWalk, keys: tuple[str, ...], names: Collection[str], transcripts: Adapters
) -> dict[str, ToolCall] | Unavailable:
    targets = _asked(store.edited_targets(path, walk, keys, transcripts=transcripts))
    if isinstance(targets, Unavailable):
        return targets
    return _newest_landed_of(path, walk, keys, names, targets, transcripts)


type _EditRows = list[tuple[int, str | None, str]]


def _paged_targets(rows: _EditRows) -> dict[str, list[tuple[int, str]]]:
    paged: dict[str, list[tuple[int, str]]] = {}
    for at, target, used in rows:
        if target is not None:
            paged.setdefault(target, []).append((at, used))
    return paged


def _newest_landed_of(
    path: str | None,
    walk: store.TargetWalk,
    keys: tuple[str, ...],
    names: Collection[str],
    targets: Iterable[str],
    transcripts: Adapters,
) -> dict[str, ToolCall] | Unavailable:
    found: dict[str, ToolCall] = {}
    waiting = dict.fromkeys(targets, store.FURTHEST)
    limit = store.NEWEST
    while waiting:
        asks = [(walk.newest, (*keys, target, before, limit)) for target, before in waiting.items()]
        rows = _asked(store.edit_rows(path, asks, transcripts=transcripts))
        if isinstance(rows, Unavailable):
            return rows
        calls = _calls_by_id(path, {used for _, _, used in rows}, names, transcripts)
        if isinstance(calls, Unavailable):
            return calls
        unsettled: dict[str, int] = {}
        for target, page in _paged_targets(rows).items():
            landed = [calls[used] for _, used in page if used in calls and _landed(calls[used])]
            if landed:
                found[target] = max(landed, key=_call_place)
            elif len(page) == limit:
                unsettled[target] = min(at for at, _ in page)
        waiting, limit = unsettled, limit * store.PAGE_GROWTH
    return found


def _tool_edited(newest_by_ask: Iterable[dict[str, ToolCall] | Unavailable]) -> dict[str, EditedFile] | Unavailable:
    found: dict[str, EditedFile] = {}
    for newest in newest_by_ask:
        if isinstance(newest, Unavailable):
            return newest
        for target, call in newest.items():
            _keep_newest(found, target, EditedFile(columns.named_path(call.input) or target, call.at, call.position))
    return found


def _edited_place(edited: tuple[str, EditedFile]) -> TranscriptOrder:
    _, file = edited
    return file.position


def _edited_later(edited: EditedFile, kept: EditedFile) -> bool:
    return edited.at is not None and (kept.at is None or edited.at > kept.at)


def _newest_edited(found: list[dict[str, EditedFile]] | Unavailable) -> dict[str, EditedFile] | Unavailable:
    return found if isinstance(found, Unavailable) else _newest_across(found)


def _newest_across(found: list[dict[str, EditedFile]]) -> dict[str, EditedFile]:
    newest: dict[str, EditedFile] = {}
    for edits in found:
        for target, edited in sorted(edits.items(), key=_edited_place):
            if target not in newest or _edited_later(edited, newest[target]):
                newest[target] = edited
    return newest


def edited_files(
    transcript: handle.Session, tools: Collection[str], *, transcripts: Adapters
) -> dict[str, EditedFile] | Unavailable:
    def ask(held: handle.Session) -> dict[str, EditedFile] | Unavailable:
        path = _path_of(held)
        return _tool_edited(
            _newest_landed_targets(path, store.TOOL_TARGETS, (tool,), (tool,), transcripts) for tool in sorted(tools)
        )

    return _newest_edited(_across(transcript, transcripts, ask))


def _file_names(files: Collection[str]) -> list[str]:
    return sorted({columns.spelled_name(file) for file in files})


def edited_files_named(
    transcript: handle.Session, tools: Collection[str], files: Collection[str], *, transcripts: Adapters
) -> dict[str, EditedFile] | Unavailable:
    def ask(held: handle.Session) -> dict[str, EditedFile] | Unavailable:
        path = _path_of(held)
        return _tool_edited(
            _newest_landed_targets(path, store.NAMED_TOOL_TARGETS, (tool, name), (tool,), transcripts)
            for tool in sorted(tools)
            for name in _file_names(files)
        )

    return _newest_edited(_across(transcript, transcripts, ask))


def edited_paths(
    transcript: handle.Session, tools: Collection[str], *, transcripts: Adapters
) -> list[str] | Unavailable:
    def ask(held: handle.Session) -> set[str] | Unavailable:
        named: set[str] = set()
        for tool in sorted(tools):
            targets = _asked(store.edited_targets(_path_of(held), store.TOOL_TARGETS, (tool,), transcripts=transcripts))
            if isinstance(targets, Unavailable):
                return targets
            named.update(targets)
        return named

    found = _across(transcript, transcripts, ask)
    return found if isinstance(found, Unavailable) else sorted(set[str]().union(*found))


def edited_files_at(
    transcript: handle.Session, tools: Collection[str], targets: Collection[str], *, transcripts: Adapters
) -> dict[str, EditedFile] | Unavailable:
    def ask(held: handle.Session) -> dict[str, EditedFile] | Unavailable:
        path = _path_of(held)
        return _tool_edited(
            _newest_landed_of(path, store.TOOL_TARGETS, (tool,), (tool,), sorted(targets), transcripts)
            for tool in sorted(tools)
        )

    return _newest_edited(_across(transcript, transcripts, ask))


class EditMark(NamedTuple):
    at: int
    used: str
    waiting: tuple[str, ...] = ()


class EditsPast(NamedTuple):
    landed: dict[str, EditedFile]
    waiting: dict[str, EditedFile]
    marks: dict[str, EditMark]


type _PastEdits = tuple[dict[str, EditedFile], dict[str, EditedFile], EditMark | None]


def _edits_past_in(
    path: str | None, tools: Collection[str], mark: EditMark | None, transcripts: Adapters
) -> _PastEdits | Unavailable:
    floor, pending = (store.NO_ROW, ()) if mark is None else (mark.at, mark.waiting)
    rows = _asked(store.edit_uses(path, tools, floor, pending, transcripts=transcripts))
    if isinstance(rows, Unavailable):
        return rows
    places = {(row.record, row.tool_use_id) for row in rows}
    if mark is not None and (mark.at, mark.used) not in places:
        return _edits_past_in(path, tools, None, transcripts)
    fresh = {row.tool_use_id: row for row in rows if row.record > floor or row.tool_use_id in pending}
    landed = _newest_uses(row for row in fresh.values() if row.answered and not row.failed)
    waiting = _newest_uses(row for row in fresh.values() if not row.answered)
    files = _files_of_uses(path, [*landed.values(), *waiting.values()], transcripts)
    if isinstance(files, Unavailable):
        return files
    unanswered = tuple(sorted(row.tool_use_id for row in fresh.values() if not row.answered))
    newest = max(places, default=None)
    return (
        {target: files[row.tool_use_id] for target, row in landed.items() if row.tool_use_id in files},
        {target: files[row.tool_use_id] for target, row in waiting.items() if row.tool_use_id in files},
        None if newest is None else EditMark(*newest, unanswered),
    )


def _newest_uses(rows: Iterable[store.EditUse]) -> dict[str, store.EditUse]:
    return {row.target: row for row in sorted(rows, key=_edit_place) if row.target is not None}


def _edit_place(row: store.EditUse) -> int:
    return row.record


def _files_of_uses(
    path: str | None, uses: list[store.EditUse], transcripts: Adapters
) -> dict[str, EditedFile] | Unavailable:
    if not uses:
        return {}
    places = {(use.record, use.tool_use_id) for use in uses}
    rows = _asked(store.rows_at(path, {use.record for use in uses}, transcripts=transcripts))
    if isinstance(rows, Unavailable):
        return rows
    return {
        call.tool_use_id: EditedFile(named, stored.row.timestamp, TranscriptOrder(stored.rowid))
        for stored in rows
        for call in stored.row.calls
        if call.role == columns.CallRole.USE and (stored.rowid, call.tool_use_id) in places
        if (named := columns.named_path(_kept(call.kept_input))) is not None
    }


def edits_past(
    transcript: handle.Session, tools: Collection[str], marks: Mapping[str, EditMark], *, transcripts: Adapters
) -> EditsPast | Unavailable:
    reached = dict(marks)

    def ask(held: handle.Session) -> _PastEdits | Unavailable:
        name = session_id(held)
        past = _edits_past_in(_path_of(held), tools, marks.get(name), transcripts)
        if not isinstance(past, Unavailable):
            *_, mark = past
            if mark is not None:
                reached[name] = mark
        return past

    found = _across(transcript, transcripts, ask)
    if isinstance(found, Unavailable):
        return found
    landed = _newest_across([edits for edits, _, _ in found])
    waiting = _newest_across([edits for _, edits, _ in found])
    return EditsPast(landed, waiting, reached)


def _keep_newest(found: dict[str, EditedFile], target: str, edited: EditedFile) -> None:
    kept = found.get(target)
    if kept is None or edited.position > kept.position:
        found[target] = edited


def _keep_judged(found: dict[str, EditedFile], edits: Iterable[_JudgedEdit]) -> None:
    for judged in edits:
        if judged.target is not None and _landed(judged.call):
            _keep_newest(found, judged.target, EditedFile(judged.target, judged.call.at, judged.call.position))


def judged_targets_since(
    transcript: handle.Session, since: datetime, judging: EditJudging, *, transcripts: Adapters
) -> dict[str, EditedFile] | Unavailable:
    return _newest_edited(
        _across(transcript, transcripts, lambda held: _judged_since(held, since, judging, transcripts))
    )


def _judged_since(
    transcript: handle.Session, since: datetime, judging: EditJudging, transcripts: Adapters
) -> dict[str, EditedFile] | Unavailable:
    fresh = _judged_edits(transcript, judging, transcripts)
    if isinstance(fresh, Unavailable):
        return fresh
    path = _path_of(transcript)
    floor = _asked(store.floor_since(path, since, transcripts=transcripts))
    if isinstance(floor, Unavailable):
        return floor
    rows = _asked(
        store.edit_rows(path, [(store.SHELL_EDITS_FROM, (judging.judge_name, floor))], transcripts=transcripts)
    )
    if isinstance(rows, Unavailable):
        return rows
    calls = _calls_by_id(path, {used for _, _, used in rows}, judging.shell_tools, transcripts)
    if isinstance(calls, Unavailable):
        return calls
    found: dict[str, EditedFile] = {}
    _keep_judged(found, (_JudgedEdit(calls[used], target) for _, target, used in rows if used in calls))
    _keep_judged(found, (judged for judged in fresh if judged.call.position >= floor))
    return found


def judged_targets(
    transcript: handle.Session, judging: EditJudging, *, transcripts: Adapters, alone: bool = False
) -> dict[str, EditedFile] | Unavailable:
    return _newest_edited(
        _across(transcript, transcripts, lambda held: _judged_in(held, judging, transcripts), alone=alone)
    )


def _judged_in(
    transcript: handle.Session, judging: EditJudging, transcripts: Adapters
) -> dict[str, EditedFile] | Unavailable:
    fresh = _judged_edits(transcript, judging, transcripts)
    if isinstance(fresh, Unavailable):
        return fresh
    newest = _newest_landed_targets(
        _path_of(transcript), store.SHELL_TARGETS, (judging.judge_name,), judging.shell_tools, transcripts
    )
    if isinstance(newest, Unavailable):
        return newest
    found = {target: EditedFile(target, call.at, call.position) for target, call in newest.items()}
    _keep_judged(found, fresh)
    return found


def _other_use(
    path: str | None, statement: str, values: tuple[Any, ...], current: str | None, transcripts: Adapters
) -> bool | Unavailable:
    before = store.FURTHEST
    while True:
        asked = [(statement, (*values, before, store.PAGE_ROWS))]
        rows = _asked(store.edit_rows(path, asked, transcripts=transcripts))
        if isinstance(rows, Unavailable):
            return rows
        if any(used != current for _, _, used in rows):
            return True
        if len(rows) < store.PAGE_ROWS:
            return False
        before = min(at for at, _, _ in rows)


def said_before(
    transcript: handle.Session, tool: str, message: str, current: str | None, *, transcripts: Adapters
) -> bool | Unavailable:
    values = (tool, columns.spoken_key(message))
    return _other_use(_path_of(transcript), store.TOOL_TARGETS.newest, values, current, transcripts)


def judged_before(
    transcript: handle.Session, judging: EditJudging, target: str, current: str | None, *, transcripts: Adapters
) -> bool | Unavailable:
    fresh = _judged_edits(transcript, judging, transcripts)
    if isinstance(fresh, Unavailable):
        return fresh
    if any(judged.target == target and judged.call.id != current for judged in fresh):
        return True
    values = (judging.judge_name, target)
    return _other_use(_path_of(transcript), store.SHELL_TARGETS.newest, values, current, transcripts)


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
    pages = _growing_pages(store.PAGE_ROWS)
    while True:
        query = copy.replace(_ASSISTANT_LINES, until_offset=limit, before=before, newest=next(pages))
        found = _asked(store.records(path, query, transcripts=transcripts))
        if isinstance(found, Unavailable):
            return found
        if not found:
            return None
        for stored, _ in sorted(found, key=lambda placed: placed[0].rowid, reverse=True):
            record = stored.row.record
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


class HookCancelled(NamedTuple):
    hook: str | None
    timed_out: bool


class StopFeedback(NamedTuple):
    text: str


@dataclasses.dataclass(frozen=True)
class MidTurnInput:
    pass


class QueuedPeer(NamedTuple):
    prompt: str | None


class StopSummary(NamedTuple):
    first_error: str | None
    hooks: int | None


@dataclasses.dataclass(frozen=True)
class TurnEnded:
    pass


class OperatorText(NamedTuple):
    text: str


class HookDenial(NamedTuple):
    tool: str
    reason: str


class TailResult(NamedTuple):
    tool_use_id: str | None
    denial: HookDenial | None
    rejected: bool


class PeerText(NamedTuple):
    text: str


@dataclasses.dataclass(frozen=True)
class Notification:
    pass


class TailCall(NamedTuple):
    tool: str | None
    call_id: str | None


class SaidText(NamedTuple):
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


class TailRecord(NamedTuple):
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
    feedback = columns.feedback_text(record)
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
    return HookDenial(denial.tool, denial.reason)


def _user_text_event(text: str) -> TailEvent | None:
    feedback = columns.stop_feedback(text)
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


class UuidLine(NamedTuple):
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


class AskedBlock(NamedTuple):
    uuid: str | None
    timestamp: str | None
    label: str
    start: TranscriptMark
    said: str | None
    tool: str | None
    tool_input: Mapping[str, Any]


class TurnClosed(NamedTuple):
    refused: bool


def _stop_hook_refused(record: dict[str, Any]) -> bool:
    if record.get(protocol.TYPE) == protocol.USER and not record.get(protocol.IS_META):
        return False
    return columns.feedback_text(record) is not None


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


class SaidBlock(NamedTuple):
    text: str


class ToolBlock(NamedTuple):
    call_id: str | None
    name: str | None
    summary: str | None


class PeerSaid(NamedTuple):
    name: str
    text: str


class ToolError(NamedTuple):
    call_id: str | None
    tool: str
    text: str


class CatalogRow(NamedTuple):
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


class WindowRecord(NamedTuple):
    uuid: str | None
    assistant: Sequence[SaidBlock | ToolBlock] | None
    peer: PeerSaid | None
    base_id: str | None
    rows: Sequence[CatalogRow]
    errors: Sequence[ToolError]


class WindowLine(NamedTuple):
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


class AuditRecord(NamedTuple):
    timestamp: str | None
    uuid: str | None
    command_uuid: str | None
    source_uuid: str | None
    absorbed: str | None
    surfaced: tuple[str, ...]
    interrupted: str | None
    texts: Set[str]
    rows: Sequence[CatalogRow]


class AuditLine(NamedTuple):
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


def _store_group(name: str) -> str | None:
    key, rest = name[: sha256_digest.HEX_DIGITS], name[sha256_digest.HEX_DIGITS :]
    if claude_temp.RE_CACHE_KEY.fullmatch(key) is None or not rest.startswith(claude_temp.STORE_SUFFIX):
        return None
    return key + claude_temp.STORE_SUFFIX


class SweptStores(ports.StoreReads, Protocol):
    def try_locked(self, store: str) -> contextlib.AbstractContextManager[bool]: ...

    def newest_change(self, store: str) -> float | None: ...

    def refresh(self, store: str) -> None: ...

    def remove(self, store: str) -> None: ...

    def remove_lock(self, store: str) -> None: ...


@dataclasses.dataclass(frozen=True)
class StoreSweep:
    root: str
    _stores: SweptStores
    _files: ports.FileChecks

    def group(self, root: str, name: str) -> str | None:
        member = _store_group(name)
        return None if root != self.root or member is None else os.path.join(self.root, member)

    def newest(self, group: str) -> float | None:
        return self._stores.newest_change(group)

    def removed(self, group: str, moment: float, stale_after: float) -> bool:
        try:
            with self._stores.try_locked(group) as held:
                newest = self._stores.newest_change(group)
                if not held or (newest is not None and moment - newest <= stale_after):
                    return False
                path = store.named_transcript(group, self._stores)
                if path is not None and self._files.is_file(path):
                    self._stores.refresh(group)
                    return False
                self._stores.remove(group)
        except OSError:
            return False
        with contextlib.suppress(OSError):
            self._stores.remove_lock(group)
        return True


def changed_tables(path: str, landed: str) -> list[str]:
    return store.changed_tables(path, landed)


def store_sweep(*, transcripts: Adapters) -> StoreSweep:
    return StoreSweep(claude_temp.index_stores_root_of(transcripts), transcripts.stores, transcripts.files)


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


class Recount(NamedTuple):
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


class PromptFacts(NamedTuple):
    blob_blocks: Sequence[str]
    continuation: str | None
    prompt: str | None


class PromptLine(NamedTuple):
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


class FirstReply(NamedTuple):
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
    return sha256_digest.hex_of(tail)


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


class HookRun(NamedTuple):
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


class HookActivity(NamedTuple):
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


class FileSeen(NamedTuple):
    path: str
    text: str
    from_result: bool


_NESTING_LIMIT = 64


class FileKeys(NamedTuple):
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


class OpenTask(NamedTuple):
    task: str
    output_file: str | None
    agent: bool
    stopped: bool
    ended: bool
    call: ToolCall | None


def _open_task_rows(
    held: Sequence[handle.Session], transcripts: Adapters
) -> list[tuple[handle.Session, store.TaskRow]] | Unavailable:
    found: list[tuple[handle.Session, store.TaskRow]] = []
    for transcript in held:
        rows = _asked(store.open_tasks(_path_of(transcript), transcripts=transcripts))
        if isinstance(rows, Unavailable):
            return rows
        found.extend((transcript, row) for row in rows)
    ended: dict[handle.Session, set[str]] = {}
    for transcript in held:
        elsewhere = {row.task for owner, row in found if owner != transcript}
        if not elsewhere:
            continue
        among = _asked(store.ended_among(_path_of(transcript), elsewhere, transcripts=transcripts))
        if isinstance(among, Unavailable):
            return among
        ended[transcript] = among
    return [
        (owner, row)
        for owner, row in found
        if not any(row.task in tasks for transcript, tasks in ended.items() if transcript != owner)
    ]


def running_tasks(transcript: handle.Session, *, transcripts: Adapters) -> dict[str, str | None] | Unavailable:
    rows = _open_task_rows(_covered(transcript, transcripts), transcripts)
    return rows if isinstance(rows, Unavailable) else {row.task: row.output_file for _, row in rows}


def running_agents(transcript: handle.Session, *, transcripts: Adapters) -> list[str] | Unavailable:
    rows = _asked(store.open_agents(_path_of(transcript), transcripts=transcripts))
    return rows if isinstance(rows, Unavailable) else sorted(row.task for row in rows)


class OpenLaunches(NamedTuple):
    pending: list[ToolCall]
    running: list[OpenTask]


def _calls_by_id(
    path: str | None, ids: Collection[str], names: Collection[str], transcripts: Adapters
) -> dict[str, ToolCall] | Unavailable:
    if not ids:
        return {}
    rows = _asked(store.indexed_rows(path, _lines_of_calls(ids), transcripts=transcripts))
    if isinstance(rows, Unavailable):
        return rows
    return {call.id: call for call in _assembled(rows, names) if call.id in ids}


def _open_task(row: store.TaskRow, calls: Mapping[str, ToolCall]) -> OpenTask:
    return OpenTask(
        row.task,
        row.output_file,
        bool(row.agent),
        row.stopped is not None,
        row.ended is not None,
        calls.get(row.tool_use_id),
    )


def _pending_calls(
    transcript: handle.Session, names: Collection[str], transcripts: Adapters
) -> list[ToolCall] | Unavailable:
    path = _path_of(transcript)
    pending: list[str] = []
    for name in sorted(names):
        uses = _asked(store.open_uses(path, name, transcripts=transcripts))
        if isinstance(uses, Unavailable):
            return uses
        pending.extend(use.tool_use_id for use in uses)
    calls = _calls_by_id(path, pending, names, transcripts)
    return calls if isinstance(calls, Unavailable) else [calls[found] for found in pending if found in calls]


def open_launches(
    transcript: handle.Session, names: Collection[str], *, transcripts: Adapters, alone: bool = False
) -> dict[handle.Session, OpenLaunches] | Unavailable:
    covered = _covered(transcript, transcripts, alone=alone)
    rows = _open_task_rows(covered, transcripts)
    if isinstance(rows, Unavailable):
        return rows
    found: dict[handle.Session, OpenLaunches] = {}
    for held in covered:
        pending = _pending_calls(held, names, transcripts)
        if isinstance(pending, Unavailable):
            return pending
        owned = [row for owner, row in rows if owner == held]
        launches = _calls_by_id(_path_of(held), [row.tool_use_id for row in owned], names, transcripts)
        if isinstance(launches, Unavailable):
            return launches
        found[held] = OpenLaunches(pending, [_open_task(row, launches) for row in owned])
    return found


def task_launch(
    transcript: handle.Session, task: str, names: Collection[str], *, transcripts: Adapters
) -> OpenTask | Unavailable | None:
    launched: OpenTask | None = None
    ended_elsewhere = False
    for held in _covered(transcript, transcripts):
        path = _path_of(held)
        rows = _asked(store.named_task(path, task, transcripts=transcripts))
        if isinstance(rows, Unavailable):
            return rows
        if not rows:
            ended = _asked(store.ended_among(path, (task,), transcripts=transcripts))
            if isinstance(ended, Unavailable):
                return ended
            ended_elsewhere = ended_elsewhere or bool(ended)
            continue
        calls = _calls_by_id(path, {row.tool_use_id for row in rows}, names, transcripts)
        if isinstance(calls, Unavailable):
            return calls
        launched = _open_task(rows[0], calls)
    if launched is None or not ended_elsewhere:
        return launched
    return copy.replace(launched, ended=True)


def known_uses(transcript: handle.Session, ids: Collection[str], *, transcripts: Adapters) -> set[str] | Unavailable:
    found = _across(
        transcript, transcripts, lambda held: _asked(store.known_uses(_path_of(held), ids, transcripts=transcripts))
    )
    return found if isinstance(found, Unavailable) else set[str]().union(*found)


type LaunchOf = Callable[[ToolCall], str | None]
type CallVerdict = Callable[[str], object]
type CheckoutOf = Callable[[str], str | None]


class HistoryJudging(NamedTuple):
    names: tuple[str, ...]
    launch_of: LaunchOf
    gate_name: str
    gate: CallVerdict
    history_name: str
    history: CallVerdict
    checkout_of: CheckoutOf
    probe: CallVerdict


class HistoryGate(NamedTuple):
    call: ToolCall
    command: str


class HistoryAsk(NamedTuple):
    checkout: str | None
    before: datetime | None


class _JudgedGate(NamedTuple):
    found: HistoryGate
    checkout: str | None
    probe: bool


_HISTORY_FIRST_PAGE = 4


class _NewCalls(NamedTuple):
    rows: list[store.Stored]
    lines: _CallLines

    def among(self, unjudged: store.Unjudged, names: Collection[str]) -> dict[str, ToolCall]:
        ids = {used for used, _ in unjudged.uses}
        return {call.id: call for call in _assembled(self.rows, names) if call.id in ids}


class _Verdicted[Found](NamedTuple):
    fresh: list[Found]
    saved: list[ports.Statement]
    verdicts: list[store.Verdicts]


def _new_calls(path: str | None, unjudged: list[store.Unjudged], transcripts: Adapters) -> _NewCalls | Unavailable:
    ids = {used for found in unjudged for used, _ in found.uses}
    read = _asked(store.records(path, _lines_of_calls(ids), transcripts=transcripts)) if ids else []
    if isinstance(read, Unavailable):
        return read
    return _NewCalls([stored for stored, _ in read], _lines_among(read, ids))


def _reached(asks: list[store.JudgeAsk], unjudged: list[store.Unjudged]) -> list[tuple[str, str, int]]:
    return [
        (ask.judge, ask.scope, max(at for _, at in found.uses))
        for ask, found in zip(asks, unjudged, strict=False)
        if found.uses
    ]


def _history_ask(judging: HistoryJudging) -> store.JudgeAsk:
    return store.JudgeAsk(judging.gate_name, judging.history_name, store.SETTLED_USES, judging.names)


def _judged_history(
    transcript: handle.Session, judging: HistoryJudging, transcripts: Adapters
) -> list[_JudgedGate] | Unavailable:
    found = _judged_anew(transcript, (judging,), (), transcripts)
    if isinstance(found, Unavailable):
        return found
    gates, _ = found
    return gates


def _judged_edits(
    transcript: handle.Session, judging: EditJudging, transcripts: Adapters
) -> list[_JudgedEdit] | Unavailable:
    found = _judged_anew(transcript, (), (judging,), transcripts)
    if isinstance(found, Unavailable):
        return found
    _, edits = found
    return edits


def _judged_anew(
    transcript: handle.Session,
    histories: Sequence[HistoryJudging],
    editings: Sequence[EditJudging],
    transcripts: Adapters,
) -> tuple[list[_JudgedGate], list[_JudgedEdit]] | Unavailable:
    path = _path_of(transcript)
    asks = [*map(_history_ask, histories), *map(_edit_ask, editings)]
    unjudged = _asked(store.unjudged_by(path, asks, transcripts=transcripts))
    if isinstance(unjudged, Unavailable):
        return unjudged
    reached = _reached(asks, unjudged)
    if not reached:
        return [], []
    calls = _new_calls(path, unjudged, transcripts)
    if isinstance(calls, Unavailable):
        return calls
    gates = _gates_among(path, list(zip(histories, unjudged, strict=False)), calls, transcripts)
    if isinstance(gates, Unavailable):
        return gates
    edits = _edits_among(zip(editings, unjudged[len(histories) :], strict=False), calls)
    saved = [*gates.saved, *edits.saved]
    written = _asked(store.save_judged_by(path, reached, saved, gates.verdicts, transcripts=transcripts))
    return written if isinstance(written, Unavailable) else (gates.fresh, edits.fresh)


def _gates_among(
    path: str | None,
    asked: list[tuple[HistoryJudging, store.Unjudged]],
    calls: _NewCalls,
    transcripts: Adapters,
) -> _Verdicted[_JudgedGate] | Unavailable:
    every = _Verdicted[_JudgedGate]([], [], [])
    for judging, unjudged in asked:
        judged = _judged_gates(path, judging, calls.among(unjudged, judging.names), transcripts)
        if isinstance(judged, Unavailable):
            return judged
        every.fresh.extend(judged.fresh)
        every.saved.extend(judged.saved)
        every.verdicts.extend(judged.verdicts)
    return every


def _judged_gates(
    path: str | None, judging: HistoryJudging, calls: Mapping[str, ToolCall], transcripts: Adapters
) -> _Verdicted[_JudgedGate] | Unavailable:
    commands = {call.id: command for call in calls.values() if (command := judging.launch_of(call)) is not None}
    gated = _verdicts(path, judging.gate_name, commands, judging.gate, transcripts)
    if isinstance(gated, Unavailable):
        return gated
    gates = {call_id: command for call_id, command in commands.items() if gated.every[call_id]}
    kept = _verdicts(path, judging.history_name, gates, judging.history, transcripts)
    if isinstance(kept, Unavailable):
        return kept
    fresh = [
        _JudgedGate(HistoryGate(calls[call_id], command), judging.checkout_of(command), bool(judging.probe(command)))
        for call_id, command in gates.items()
        if kept.every[call_id]
    ]
    saved: list[ports.Statement] = [
        (
            store.SAVE_HISTORY_GATE,
            (
                judging.gate_name,
                judging.history_name,
                judged.found.call.position,
                judged.found.call.id,
                judged.checkout,
                int(judged.probe),
            ),
        )
        for judged in fresh
    ]
    return _Verdicted(fresh, saved, [(judging.gate_name, gated.fresh), (judging.history_name, kept.fresh)])


def keep_judged(
    transcript: handle.Session, history: HistoryJudging, edits: Sequence[EditJudging], *, transcripts: Adapters
) -> int | Unavailable:
    fresh = _judged_anew(transcript, (history,), edits, transcripts)
    if isinstance(fresh, Unavailable):
        return fresh
    gates, edited = fresh
    return len(gates) + len(edited)


def _stored_history(
    transcript: handle.Session, judging: HistoryJudging, checkout: str | None, transcripts: Adapters
) -> Iterator[tuple[int, str] | Unavailable]:
    path, before, size = _path_of(transcript), store.FURTHEST, _HISTORY_FIRST_PAGE
    while True:
        page = _asked(
            store.history_page(
                path, judging.gate_name, judging.history_name, checkout, before, size, transcripts=transcripts
            )
        )
        if isinstance(page, Unavailable):
            yield page
            return
        yield from page
        if len(page) < size:
            return
        before, size = page[-1][0], size + size


def _launched_by(found: HistoryGate, before: datetime | None) -> bool:
    return before is None or (found.call.at is not None and found.call.at <= before)


def _newest_fresh(fresh: list[_JudgedGate], checkout: str | None, before: datetime | None) -> HistoryGate | None:
    candidates = [
        judged.found
        for judged in fresh
        if not judged.probe and (checkout is None or judged.checkout == checkout) and _launched_by(judged.found, before)
    ]
    return max(candidates, key=lambda found: found.call.position, default=None)


def _newest_settling(
    transcript: handle.Session,
    judging: HistoryJudging,
    fresh: list[_JudgedGate],
    checkout: str | None,
    before: datetime | None,
    transcripts: Adapters,
) -> HistoryGate | Unavailable | None:
    newest = _newest_fresh(fresh, checkout, before)
    floor = store.NO_ROW if newest is None else newest.call.position
    for stored in _stored_history(transcript, judging, checkout, transcripts):
        if isinstance(stored, Unavailable):
            return stored
        position, call_id = stored
        if position <= floor:
            return newest
        calls = _calls_by_id(_path_of(transcript), {call_id}, judging.names, transcripts)
        if isinstance(calls, Unavailable):
            return calls
        command = judging.launch_of(calls[call_id]) if call_id in calls else None
        if command is None:
            continue
        found = HistoryGate(calls[call_id], command)
        if _launched_by(found, before):
            return found
    return newest


def newest_history_gates(
    transcript: handle.Session, judging: HistoryJudging, ask: HistoryAsk, *, transcripts: Adapters
) -> list[HistoryGate] | Unavailable:
    found = _across(transcript, transcripts, lambda held: _history_gates_in(held, judging, ask, transcripts))
    return found if isinstance(found, Unavailable) else [gate for gates in found for gate in gates]


def _history_gates_in(
    transcript: handle.Session, judging: HistoryJudging, ask: HistoryAsk, transcripts: Adapters
) -> list[HistoryGate] | Unavailable:
    fresh = _judged_history(transcript, judging, transcripts)
    if isinstance(fresh, Unavailable):
        return fresh
    asked: list[tuple[str | None, datetime | None]] = [(None, None)]
    if ask.checkout is not None:
        asked.append((ask.checkout, None))
    if ask.checkout is not None and ask.before is not None:
        asked.append((ask.checkout, ask.before))
    found: dict[str, HistoryGate] = {}
    for checkout, before in asked:
        newest = _newest_settling(transcript, judging, fresh, checkout, before, transcripts)
        if isinstance(newest, Unavailable):
            return newest
        if newest is not None:
            found[newest.call.id] = newest
    return list(found.values())


type EditTargets = Callable[[ToolCall], Sequence[str | None] | None]


class EditJudging(NamedTuple):
    edit_tools: tuple[str, ...]
    shell_tools: tuple[str, ...]
    targets_of: EditTargets
    judge_name: str


class FileEdit(NamedTuple):
    at: datetime | None
    target: str | None
    shell: bool


_SHELL_EDIT_SCOPE = "shell-edits"


class _JudgedEdit(NamedTuple):
    call: ToolCall
    target: str | None


def _edit_ask(judging: EditJudging) -> store.JudgeAsk:
    return store.JudgeAsk(judging.judge_name, _SHELL_EDIT_SCOPE, store.NAMED_USES_AFTER, judging.shell_tools)


def _edits_among(asked: Iterable[tuple[EditJudging, store.Unjudged]], calls: _NewCalls) -> _Verdicted[_JudgedEdit]:
    every = _Verdicted[_JudgedEdit]([], [], [])
    for judging, unjudged in asked:
        among = calls.among(unjudged, judging.shell_tools)
        for call in among.values():
            for ordinal, target in enumerate(judging.targets_of(_whole_input(call, among, calls.lines)) or ()):
                named = None if target is None else columns.spelled_name(target)
                values = (judging.judge_name, call.id, ordinal, call.position, target, named)
                every.saved.append((store.SAVE_SHELL_EDIT, values))
                every.fresh.append(_JudgedEdit(call, target))
    return every


type _EditAsk = tuple[str, Sequence[Any]]


def _placed_edits(
    transcript: handle.Session,
    judging: EditJudging,
    tools: Sequence[_EditAsk],
    shell: _EditAsk,
    fresh: Iterable[_JudgedEdit],
    transcripts: Adapters,
) -> list[FileEdit] | Unavailable:
    path = _path_of(transcript)
    targets: dict[tuple[str, str | None, bool], None] = {}
    for asks, by_shell in ((tools, False), ((shell,), True)):
        rows = _asked(store.edit_rows(path, asks, transcripts=transcripts))
        if isinstance(rows, Unavailable):
            return rows
        targets.update(((used, target, by_shell), None) for _, target, used in rows)
    targets.update(((judged.call.id, judged.target, True), None) for judged in fresh)
    names = (*judging.edit_tools, *judging.shell_tools)
    calls = _calls_by_id(path, {used for used, _, _ in targets}, names, transcripts)
    if isinstance(calls, Unavailable):
        return calls
    return [
        FileEdit(calls[used].at, target if by_shell else columns.named_path(calls[used].input), by_shell)
        for used, target, by_shell in targets
        if used in calls
    ]


def edits_named(
    transcript: handle.Session, path: str, judging: EditJudging, *, transcripts: Adapters
) -> list[FileEdit] | Unavailable:
    name = columns.spelled_name(path)
    found: list[FileEdit] = []
    for held in _covered(transcript, transcripts):
        fresh = _judged_edits(held, judging, transcripts)
        if isinstance(fresh, Unavailable):
            return fresh
        tools = [(store.TOOL_EDITS_NAMED, (tool, name)) for tool in judging.edit_tools]
        shell = (store.SHELL_EDITS_NAMED, (judging.judge_name, name))
        named = [
            judged for judged in fresh if judged.target is not None and columns.spelled_name(judged.target) == name
        ]
        placed = _placed_edits(held, judging, tools, shell, named, transcripts)
        if isinstance(placed, Unavailable):
            return placed
        found.extend(placed)
    return found


def sent_since(transcript: handle.Session, since: datetime | None, *, transcripts: Adapters) -> list[str] | Unavailable:
    return _asked(store.sent_since(_path_of(transcript), since, transcripts=transcripts))


def file_edit_calls(
    transcript: handle.Session, file: str, names: Collection[str], *, transcripts: Adapters
) -> list[ToolCall] | Unavailable:
    path = _path_of(transcript)
    spelled = columns.spelled_path(file)
    asks = [(store.TOOL_EDITS_NAMED, (tool, os.path.basename(spelled))) for tool in sorted(names)]
    rows = _asked(store.edit_rows(path, asks, transcripts=transcripts))
    if isinstance(rows, Unavailable):
        return rows
    ids = {used for _, target, used in rows if target == spelled}
    calls = _calls_by_id(path, ids, names, transcripts)
    if isinstance(calls, Unavailable):
        return calls
    lines = _call_lines(path, ids, transcripts)
    if isinstance(lines, Unavailable):
        return lines
    return sorted((_whole_input(call, ids, lines) for call in calls.values()), key=_call_place)


def edits_since(
    transcript: handle.Session, since: datetime, judging: EditJudging, *, transcripts: Adapters
) -> list[FileEdit] | Unavailable:
    found: list[FileEdit] = []
    for held in _covered(transcript, transcripts):
        fresh = _judged_edits(held, judging, transcripts)
        if isinstance(fresh, Unavailable):
            return fresh
        floor = _asked(store.floor_since(_path_of(held), since, transcripts=transcripts))
        if isinstance(floor, Unavailable):
            return floor
        tools = [(store.TOOL_EDITS_FROM, (tool, floor)) for tool in judging.edit_tools]
        shell = (store.SHELL_EDITS_FROM, (judging.judge_name, floor))
        since_floor = [judged for judged in fresh if judged.call.position >= floor]
        placed = _placed_edits(held, judging, tools, shell, since_floor, transcripts)
        if isinstance(placed, Unavailable):
            return placed
        found.extend(placed)
    return found
