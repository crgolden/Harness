import functools
import json
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from harness import ports
from harness.shared import (
    artifact_db_calls,
    atomic_write,
    claude_code_protocol,
    claude_temp,
    exit_codes,
    json_fields,
    session_home,
    text_lines,
)
from harness.shared.adapter_set import Adapters, built
from harness.shared.safe_names import safe_name

LOG_FOLDER = "artifact-calls"
ARTIFACT_TOOLS = (claude_code_protocol.ARTIFACT, claude_code_protocol.ARTIFACT_DATA)
STAMP_SUFFIX = ".at.json"
COMPLETE_MARKER = "complete.marker"
BACKFILL_CLAIM = "backfill"
ID = "id"
RESPONSE = "response"
AT = "at"
SEQ = "seq"
OFFSET = "offset"
COMPLETED_AT = "completed_at"
IS_ERROR = "is_error"
PENDING = "pending"
FOUND = "found"
LAST_AT = "last_at"
BACKFILL_KIND = "artifact call backfill"
USAGE = "usage: python -m harness.entries.backfill_artifact_calls <transcript.jsonl> [...]"
USAGE_EXIT = 2
WRITTEN = "{path}: {written} call(s) written, log marked complete"
BACKFILL_NEEDLES = (
    *(json.dumps(word).encode() for word in (*ARTIFACT_TOOLS, claude_code_protocol.TOOL_USE_ID)),
    claude_code_protocol.ARTIFACTS_SERVER_NEEDLE,
)

type Record = dict[str, Any]
type Step = Callable[[dict[str, Any], Record], dict[str, Any]]
type Fold = Callable[[str, str, Sequence[bytes], Callable[[], dict[str, Any]], Step], dict[str, Any]]


class CallFiles(ports.AtomicWrites, ports.PathChecks, ports.FileChecks, Protocol):
    def list_dir(self, path: str) -> list[str]: ...

    def modified(self, path: str) -> float: ...

    def read_text(self, path: str) -> str: ...

    def write_text(self, path: str, text: str) -> None: ...

    def size(self, path: str) -> int: ...


@dataclass(frozen=True)
class CallLog:
    root: str
    files: CallFiles
    now: Callable[[], datetime]
    fold: Fold
    claim: Callable[[str], str | None]
    release: Callable[[str, str], None]


def log_directory(session_id: str, root: str) -> str:
    return os.path.join(root, LOG_FOLDER, safe_name(session_id))


def call_file(session_id: str, tool_use_id: str, root: str) -> str:
    return os.path.join(log_directory(session_id, root), safe_name(tool_use_id) + session_home.JSON_SUFFIX)


def stamp_file(session_id: str, tool_use_id: str, root: str) -> str:
    return os.path.join(log_directory(session_id, root), safe_name(tool_use_id) + STAMP_SUFFIX)


def write_once(path: str, data: dict[str, Any], files: CallFiles) -> bool:
    if files.exists(path):
        return False
    atomic_write.write(path, json.dumps(data, separators=json_fields.COMPACT_SEPARATORS).encode(text_lines.UTF8), files)
    return True


def landed(record: Record) -> bool:
    return artifact_db_calls.landed(record.get(RESPONSE))


NONE_WRITTEN = 0
FIRST_SEQ = 0


def text_or_none(value: object) -> str | None:
    return value if isinstance(value, str) and value else None


def record_batch(payload: dict[str, Any], *, log: CallLog | Adapters) -> int:
    session_id = text_or_none(payload.get(claude_code_protocol.SESSION_ID))
    calls_made = payload.get(claude_code_protocol.TOOL_CALLS)
    if session_id is None or not isinstance(calls_made, list):
        return NONE_WRITTEN
    log = built(log, process_log)
    at = log.now().isoformat()
    recorded = NONE_WRITTEN
    for index, call in enumerate(calls_made, FIRST_SEQ):
        if not isinstance(call, dict) or call.get(claude_code_protocol.TOOL_NAME) not in ARTIFACT_TOOLS:
            continue
        tool_use_id = text_or_none(call.get(claude_code_protocol.TOOL_USE_ID))
        if tool_use_id is None:
            continue
        record = {
            ID: tool_use_id,
            claude_code_protocol.TOOL_NAME_FIELD: call.get(claude_code_protocol.TOOL_NAME),
            claude_code_protocol.TOOL_INPUT_FIELD: call.get(claude_code_protocol.TOOL_INPUT),
            RESPONSE: call.get(claude_code_protocol.TOOL_RESPONSE),
            AT: at,
            SEQ: index,
        }
        recorded += write_once(call_file(session_id, tool_use_id, log.root), record, log.files)
    return recorded


def record_completion(payload: dict[str, Any], *, log: CallLog | Adapters) -> bool:
    session_id = text_or_none(payload.get(claude_code_protocol.SESSION_ID))
    tool_use_id = text_or_none(payload.get(claude_code_protocol.TOOL_USE_ID))
    if payload.get(claude_code_protocol.TOOL_NAME) not in ARTIFACT_TOOLS or session_id is None or tool_use_id is None:
        return False
    log = built(log, process_log)
    stamp = {ID: tool_use_id, AT: log.now().isoformat()}
    return write_once(stamp_file(session_id, tool_use_id, log.root), stamp, log.files)


def session_of(transcript_path: str | None) -> str | None:
    if not transcript_path:
        return None
    name = os.path.basename(transcript_path)
    suffix = claude_code_protocol.TRANSCRIPT_SUFFIX
    return name[: -len(suffix)] if name.endswith(suffix) else None


def mark_complete(session_id: str, offset: int, *, log: CallLog | Adapters) -> None:
    log = built(log, process_log)
    folder = log_directory(session_id, log.root)
    log.files.make_dirs(folder)
    marker = {OFFSET: offset, AT: log.now().isoformat()}
    log.files.write_text(os.path.join(folder, COMPLETE_MARKER), json.dumps(marker))


def is_complete(session_id: str | None, *, log: CallLog | Adapters) -> bool:
    if not session_id:
        return False
    log = built(log, process_log)
    return log.files.is_file(os.path.join(log_directory(session_id, log.root), COMPLETE_MARKER))


def no_calls() -> dict[str, Any]:
    return {PENDING: {}, FOUND: [], LAST_AT: None}


def fold_backfill(state: dict[str, Any], record: Record) -> dict[str, Any]:
    stamp = record.get(claude_code_protocol.TIMESTAMP)
    if isinstance(stamp, str):
        state[LAST_AT] = stamp
    content = (record.get(claude_code_protocol.MESSAGE) or {}).get(claude_code_protocol.CONTENT)
    for found_part in content if isinstance(content, list) else []:
        if isinstance(found_part, dict):
            fold_backfill_part(state, artifact_db_calls.translated_part(found_part), stamp)
    return state


def fold_backfill_part(state: dict[str, Any], part: dict[str, Any], stamp: object) -> None:
    kind = part.get(claude_code_protocol.TYPE)
    if (
        kind == claude_code_protocol.TOOL_USE
        and part.get(claude_code_protocol.TOOL_NAME_FIELD) in ARTIFACT_TOOLS
        and isinstance(part.get(ID), str)
    ):
        state[PENDING][part[ID]] = {
            claude_code_protocol.TOOL_NAME_FIELD: part.get(claude_code_protocol.TOOL_NAME_FIELD),
            claude_code_protocol.TOOL_INPUT_FIELD: part.get(claude_code_protocol.TOOL_INPUT_FIELD),
        }
    elif kind == claude_code_protocol.TOOL_RESULT and part.get(claude_code_protocol.TOOL_USE_ID) in state[PENDING]:
        tool_use_id = part[claude_code_protocol.TOOL_USE_ID]
        call = state[PENDING].pop(tool_use_id)
        completed = stamp if isinstance(stamp, str) else None
        found = dict(call, **{ID: tool_use_id, RESPONSE: part.get(claude_code_protocol.CONTENT)})
        state[FOUND].append(dict(found, **{COMPLETED_AT: completed, AT: completed or state.get(LAST_AT)}))


def backfill(transcript_path: str, *, log: CallLog | Adapters) -> int:
    session_id = session_of(transcript_path)
    log = built(log, process_log)
    if session_id is None or not log.files.is_file(transcript_path):
        return NONE_WRITTEN
    size = log.files.size(transcript_path)
    state = log.fold(transcript_path, BACKFILL_KIND, BACKFILL_NEEDLES, no_calls, fold_backfill)
    written = NONE_WRITTEN
    for seq, call in enumerate(state[FOUND], FIRST_SEQ):
        record = {
            ID: call[ID],
            claude_code_protocol.TOOL_NAME_FIELD: call[claude_code_protocol.TOOL_NAME_FIELD],
            claude_code_protocol.TOOL_INPUT_FIELD: call[claude_code_protocol.TOOL_INPUT_FIELD],
            RESPONSE: call[RESPONSE],
            AT: call.get(AT),
            SEQ: seq,
        }
        written += write_once(call_file(session_id, call[ID], log.root), record, log.files)
        if isinstance(call.get(COMPLETED_AT), str):
            write_once(stamp_file(session_id, call[ID], log.root), {ID: call[ID], AT: call[COMPLETED_AT]}, log.files)
    mark_complete(session_id, size, log=log)
    return written


def filled(payload: dict[str, Any], *, log: CallLog | Adapters) -> int | None:
    transcript_path = text_or_none(payload.get(claude_code_protocol.TRANSCRIPT_PATH))
    session_id = session_of(transcript_path)
    if transcript_path is None or session_id is None:
        return None
    log = built(log, process_log)
    if is_complete(session_id, log=log):
        return None
    claim = os.path.join(log_directory(session_id, log.root), BACKFILL_CLAIM)
    token = log.claim(claim)
    if token is None:
        return None
    try:
        return backfill(transcript_path, log=log)
    finally:
        log.release(claim, token)


def run_backfill(paths: list[str], log: CallLog) -> tuple[int, list[str]]:
    if not paths:
        return USAGE_EXIT, [USAGE]
    return exit_codes.SUCCEEDED, [WRITTEN.format(path=path, written=backfill(path, log=log)) for path in paths]


def tool_use_part(record: Record) -> dict[str, Any]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.TOOL_NAME_FIELD: record.get(claude_code_protocol.TOOL_NAME_FIELD),
        ID: record.get(ID),
        claude_code_protocol.TOOL_INPUT_FIELD: record.get(claude_code_protocol.TOOL_INPUT_FIELD),
    }


def read_json(path: str, files: CallFiles) -> Any:
    try:
        return json.loads(files.read_text(path))
    except OSError, ValueError:
        return None


LOADED: dict[str, tuple[tuple[float, int], list[Record]]] = {}


def calls(session_id: str, *, log: CallLog | Adapters) -> list[Record]:
    log = built(log, process_log)
    folder = log_directory(session_id, log.root)
    try:
        names = log.files.list_dir(folder)
        key = (log.files.modified(folder), len(names))
    except OSError:
        return []
    held_key, held_calls = LOADED.get(folder, (None, ()))
    if held_key == key:
        return list(held_calls)
    found = read_calls(folder, names, log.files)
    LOADED[folder] = (key, found)
    return list(found)


def call_order(record: Record) -> tuple[bool, str, int]:
    moment = record.get(COMPLETED_AT) or record.get(AT)
    return moment is not None, str(moment), int(record.get(SEQ) or FIRST_SEQ)


def read_calls(folder: str, names: list[str], files: CallFiles) -> list[Record]:
    found: list[Record] = []
    for name in names:
        if not name.endswith(session_home.JSON_SUFFIX) or name.endswith(STAMP_SUFFIX):
            continue
        record = read_json(os.path.join(folder, name), files)
        if not isinstance(record, dict):
            continue
        stamp = read_json(os.path.join(folder, name[: -len(session_home.JSON_SUFFIX)] + STAMP_SUFFIX), files)
        record[COMPLETED_AT] = stamp.get(AT) if isinstance(stamp, dict) else None
        record[IS_ERROR] = not landed(record)
        found.append(record)
    return sorted(found, key=call_order)


def process_log(adapters: Adapters) -> CallLog:
    from harness.hooks import transcript_fold

    def fold(
        path: str, kind: str, needles: Sequence[bytes], initial: Callable[[], dict[str, Any]], step: Step
    ) -> dict[str, Any]:
        result: dict[str, Any] = transcript_fold.fold(path, kind, needles, initial, step, folds=adapters)
        return result

    folds = transcript_fold.process_folds(adapters)
    return CallLog(
        root=claude_temp.account_root_of(adapters),
        files=adapters.files,
        now=lambda: datetime.now(UTC),
        fold=fold,
        claim=functools.partial(transcript_fold.took_lock, folds=folds),
        release=functools.partial(transcript_fold.released, folds=folds),
    )
