import datetime
import functools
import json
import os
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.hooks import goal_clear, parking_lot_fields, transcript_index
from harness.hooks.declared_verdicts import (
    DECLARED_OPEN,
    OUTSTANDING,
    RECORDED_STATUSES,
    names_declared_item,
    open_items,
    waits_on_question,
)
from harness.shared import (
    allowed_paths,
    artifact_db_calls,
    claude_code_protocol,
    claude_temp,
    json_fields,
    text_lines,
    utc_marks,
)
from harness.shared.adapter_set import Adapters, built

NO_CARRY = b""

TS = "ts"
AT = "at"
FILES = "files"
PAGE_URL = "page_url"
EVIDENCE = "evidence"
STATUS = "status"
ACTION = "action"
PUBLISH = "publish"
URL = "url"
MESSAGES_JSONL = "messages.jsonl"
AUDIT_PAGE_NAME = "session-audit.html"
AUDIT_MESSAGES_KIND = "audit messages"
LINE_BREAK = b"\n"
TAIL_BLOCK = 4 * 1024 * 1024
RECORDS_KIND = "page publishes"

type Record = dict[str, Any]
type Classified = tuple[str, str, str, bool, str | None]
type Folded = list[list[Any]]
type LineStep = Callable[[Folded, bytes, int], Folded]
type Fold = Callable[[str, Callable[[], Folded], LineStep], Folded]


class AuditFiles(ports.RealPaths, ports.OpenedFiles, Protocol):
    def read_text(self, path: str) -> str: ...

    def read_lines(self, path: str) -> list[str]: ...

    def size(self, path: str) -> int: ...


@dataclass(frozen=True)
class Audits:
    root: str
    files: AuditFiles
    local: Callable[[str], str]
    prefilter: tuple[bytes, ...]
    classify: Callable[[Record], list[Classified]]
    fold: Fold
    allowed: Callable[[], Iterable[str]]


def audit_verdicts_path(session_id: str, root: str) -> str:
    return os.path.join(root, str(session_id), claude_temp.AUDIT_VERDICTS)


def swept_marker_path(session_id: str, root: str) -> str:
    return os.path.join(root, str(session_id) + goal_clear.SWEPT_JSON)


def object_rows(lines: Iterable[str]) -> list[Record]:
    rows: list[Record] = []
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)
    return rows


def read_jsonl(path: str, files: AuditFiles) -> list[Record] | None:
    try:
        lines = files.read_lines(path)
    except OSError:
        return None
    return object_rows(lines)


def read_record(path: str, files: AuditFiles) -> Any:
    try:
        return json.loads(files.read_text(path))
    except OSError, ValueError:
        return None


def latest_verdicts(path: str, files: AuditFiles) -> dict[str, Record]:
    latest: dict[str, Record] = {}
    for row in read_jsonl(path, files) or []:
        if isinstance(row.get(claude_code_protocol.BLOCK_ID), str):
            latest[row[claude_code_protocol.BLOCK_ID]] = (
                row if row.get(STATUS) in RECORDED_STATUSES else {**row, STATUS: OUTSTANDING}
            )
    return latest


def prefiltered_record(raw: bytes, prefilter: tuple[bytes, ...]) -> Record | None:
    if not any(marker in raw for marker in prefilter):
        return None
    try:
        record = json.loads(raw)
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def classified_messages(lines: Iterable[bytes], audits: Audits, after: str | None = None) -> list[tuple[str, str]]:
    found: list[tuple[str, str]] = []
    for raw in lines:
        if raw.startswith(claude_code_protocol.BOOKKEEPING_LINE_STARTS):
            continue
        record = prefiltered_record(raw, audits.prefilter)
        stamp = json_fields.text(record, claude_code_protocol.TIMESTAMP)
        uuid = json_fields.text(record, claude_code_protocol.UUID)
        if record is None or stamp is None or uuid is None or (after is not None and stamp <= after):
            continue
        found += [
            (stamp, uuid + suffix if suffix else uuid)
            for kind, _channel, _text, _image, suffix in audits.classify(record)
            if kind == claude_code_protocol.MESSAGE
        ]
    return found


def folded_messages(path: str, audits: Audits) -> Folded:
    def step(state: Folded, line: bytes, offset: int) -> Folded:
        state.extend([offset, stamp, message_id] for stamp, message_id in classified_messages([line], audits))
        return state

    return audits.fold(path, list, step)


def messages_after_sync(folder: str, audits: Audits) -> list[tuple[str, str]]:
    state = read_record(os.path.join(folder, parking_lot_fields.STATE_FILE), audits.files)
    if not isinstance(state, dict):
        return []
    found: list[tuple[str, str]] = []
    for name, entry in (state.get(FILES) or {}).items():
        offset = entry.get(goal_clear.MARKER_OFFSET) if isinstance(entry, dict) else None
        if isinstance(offset, int):
            found += [
                (stamp, message_id)
                for at, stamp, message_id in folded_messages(audits.local(name), audits)
                if at >= offset
            ]
    return found


def messages_since(
    transcript: str, offset: int | str | None, since: str | None, audits: Audits
) -> list[tuple[str, str]]:
    try:
        start = max(text_lines.FILE_START, int(offset or text_lines.FILE_START))
        folded = folded_messages(transcript, audits)
    except OSError, TypeError, ValueError:
        return []
    return [(stamp, message_id) for at, stamp, message_id in folded if at >= start and (since is None or stamp > since)]


def swept_unrecorded(session_id: str, audits: Audits) -> list[str]:
    marker = read_record(swept_marker_path(session_id, audits.root), audits.files)
    transcript = marker.get(goal_clear.MARKER_TRANSCRIPT) if isinstance(marker, dict) else None
    if not isinstance(marker, dict) or not isinstance(transcript, str):
        return []
    found = sorted(
        messages_since(
            transcript, marker.get(goal_clear.MARKER_OFFSET), marker.get(goal_clear.MARKER_CLEARED_AT), audits
        )
    )
    newest = next((message_id for _, message_id in reversed(found)), None)
    return [message_id for _, message_id in found if message_id != newest]


def stamp_order(pair: tuple[str | None, str]) -> tuple[bool, str, str]:
    stamp, message_id = pair
    return stamp is not None, str(stamp), message_id


def unrecorded_messages(session_id: str, *, audits: Audits | Adapters) -> list[str]:
    audits = built(audits, process_audits)
    folder = os.path.dirname(audit_verdicts_path(session_id, audits.root))
    cataloged = read_jsonl(os.path.join(folder, MESSAGES_JSONL), audits.files)
    if cataloged is None:
        return swept_unrecorded(session_id, audits)
    verdicts = latest_verdicts(audit_verdicts_path(session_id, audits.root), audits.files)
    known = [
        (json_fields.text(row, TS), row[claude_code_protocol.BLOCK_ID])
        for row in cataloged
        if isinstance(row.get(claude_code_protocol.BLOCK_ID), str)
    ]
    known_ids = {message_id for _, message_id in known}
    later: list[tuple[str | None, str]] = [
        (ts, message_id) for ts, message_id in messages_after_sync(folder, audits) if message_id not in known_ids
    ]
    newest = next((message_id for _, message_id in sorted(known + later, key=stamp_order, reverse=True)), None)
    missing = [message_id for _, message_id in known if message_id not in verdicts and message_id != newest]
    missing += [message_id for _, message_id in later if message_id != newest]
    return missing


def parse_time(text: object) -> datetime.datetime | None:
    try:
        stamp = datetime.datetime.fromisoformat(str(text).replace(utc_marks.ZULU, utc_marks.UTC_OFFSET))
    except ValueError:
        return None
    return stamp if stamp.tzinfo else stamp.replace(tzinfo=datetime.UTC)


def records_since(path: str, since: datetime.datetime, files: AuditFiles) -> list[Record]:
    records: list[Record] = []
    stop: int | None = None
    size = end = text_lines.FILE_START
    try:
        size = end = files.size(path)
        stop = transcript_index.claim(text_lines.FILE_START, size)
        floor = text_lines.FILE_START if stop is None else size - stop
        carry = NO_CARRY
        covered = False
        while end > floor and not covered:
            start = max(floor, end - TAIL_BLOCK)
            lines = (transcript_index.byte_range(path, start, end, files) + carry).split(LINE_BREAK)
            if start > floor:
                carry, *lines = lines
            else:
                carry = NO_CARRY
            end = start
            block, covered = records_in_window(lines, since)
            records = block + records
        transcript_index.settle_claim(stop, size - end)
        if not covered and floor > text_lines.FILE_START:
            transcript_index.mark_behind(RECORDS_KIND)
    except OSError:
        transcript_index.settle_claim(stop, size - end)
        return []
    return records


def records_in_window(lines: Iterable[bytes], since: datetime.datetime) -> tuple[list[Record], bool]:
    block: list[Record] = []
    covered = False
    for raw in lines:
        try:
            record = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(record, dict):
            continue
        stamp = (
            parse_time(record.get(claude_code_protocol.TIMESTAMP))
            if record.get(claude_code_protocol.TIMESTAMP)
            else None
        )
        if stamp is not None and stamp < since:
            covered = True
        else:
            block.append(record)
    return block, covered


def record_parts(record: Record) -> list[Record]:
    content = (record.get(claude_code_protocol.MESSAGE) or {}).get(claude_code_protocol.CONTENT)
    if not isinstance(content, list):
        return []
    return [artifact_db_calls.translated_part(part) for part in content if isinstance(part, dict)]


def timed_parts(names: Iterable[str], since: datetime.datetime, audits: Audits) -> Iterator[tuple[Record, Record]]:
    allowed = list(audits.allowed())
    for name in names:
        path = allowed_paths.payload_path_in(audits.local(name), allowed, audits.files)
        if path is None:
            continue
        for record in records_since(path, since, audits.files):
            if record.get(claude_code_protocol.TIMESTAMP):
                for part in record_parts(record):
                    yield record, part


def publishes_the_page(part: Record, url: object, page: str) -> bool:
    if (
        part.get(claude_code_protocol.TYPE) != claude_code_protocol.TOOL_USE
        or part.get(claude_code_protocol.TOOL_NAME_FIELD) != claude_code_protocol.ARTIFACT
    ):
        return False
    args = json_fields.mapping(part, claude_code_protocol.TOOL_INPUT_FIELD)
    if args.get(ACTION, PUBLISH) != PUBLISH or args.get(claude_code_protocol.ARTIFACT_ASSET):
        return False
    target = args.get(claude_code_protocol.FILE_PATH)
    return bool(url and args.get(URL) == url) or (
        isinstance(target, str) and os.path.normcase(os.path.normpath(target)) == page
    )


def page_publishes(folder: str, state: Record, since: datetime.datetime, audits: Audits) -> list[datetime.datetime]:
    url = state.get(PAGE_URL)
    page = os.path.normcase(os.path.normpath(os.path.join(folder, AUDIT_PAGE_NAME)))
    calls: dict[object, datetime.datetime | None] = {}
    failed: set[object] = set()
    for record, part in timed_parts(state.get(FILES) or {}, since, audits):
        if part.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_RESULT and part.get(
            claude_code_protocol.IS_ERROR
        ):
            failed.add(part.get(claude_code_protocol.TOOL_USE_ID))
        elif publishes_the_page(part, url, page):
            calls[part.get(claude_code_protocol.BLOCK_ID)] = parse_time(record.get(claude_code_protocol.TIMESTAMP))
    return [stamp for call, stamp in calls.items() if call not in failed and stamp is not None]


def stale_page(session_id: str, *, audits: Audits | Adapters) -> datetime.datetime | None:
    audits = built(audits, process_audits)
    verdicts_path = audit_verdicts_path(session_id, audits.root)
    folder = os.path.dirname(verdicts_path)
    state = read_record(os.path.join(folder, parking_lot_fields.STATE_FILE), audits.files)
    if not isinstance(state, dict) or not state.get(PAGE_URL):
        return None
    parsed = [parse_time(row.get(AT)) for row in latest_verdicts(verdicts_path, audits.files).values()]
    stamps = [stamp for stamp in parsed if stamp is not None]
    if not stamps:
        return None
    newest = max(stamps)
    if any(published >= newest for published in page_publishes(folder, state, newest, audits)):
        return None
    return newest


def undeclared_open_rows(data: object, verdicts_path: str, files: AuditFiles) -> list[tuple[str, Any]]:
    items = open_items(data)
    return [
        (message_id, row.get(STATUS))
        for message_id, row in sorted(latest_verdicts(verdicts_path, files).items())
        if row.get(STATUS) in DECLARED_OPEN
        and not names_declared_item(json_fields.text(row, EVIDENCE), items)
        and not waits_on_question(row.get(STATUS), json_fields.text(row, EVIDENCE))
    ]


def process_audits(adapters: Adapters, root: str | None = None) -> Audits:
    from harness.hooks import transcript_fold, transcript_index
    from harness.skills.session_audit import session_audit

    groups = transcript_index.as_groups(tuple(session_audit.LINE_PREFILTER))

    def fold(path: str, initial: Callable[[], Folded], step: LineStep) -> Folded:
        folded: Folded = transcript_fold.fold_lines(
            path, AUDIT_MESSAGES_KIND, initial, step, folds=adapters, groups=groups
        )
        return folded

    return Audits(
        root=root or os.path.join(claude_temp.audits_root_of(adapters), claude_temp.SESSION_AUDIT),
        files=adapters.files,
        local=functools.partial(claude_temp.expand_in, environ=adapters.environ),
        prefilter=tuple(session_audit.LINE_PREFILTER),
        classify=session_audit.classify,
        fold=fold,
        allowed=functools.partial(allowed_paths.roots_of, adapters),
    )
