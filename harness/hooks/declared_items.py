import datetime
import functools
import json
import os
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.hooks import goal_clear, parking_lot_fields
from harness.hooks.declared_verdicts import (
    DECLARED_OPEN,
    OUTSTANDING,
    RECORDED_STATUSES,
    names_declared_item,
    open_items,
    waits_on_question,
)
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    json_fields,
    text_lines,
    utc_marks,
)
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

TS = "ts"
AT = "at"
FILES = "files"
PAGE_URL = "page_url"
EVIDENCE = "evidence"
STATUS = "status"
ACTION = "action"
PUBLISH = "publish"
URL = "url"
AUDIT_PAGE_NAME = "session-audit.html"
PUBLISH_TOOLS = (claude_code_protocol.ARTIFACT,)

type Record = dict[str, Any]


class AuditFiles(ports.RealPaths, ports.OpenedFiles, Protocol):
    def read_text(self, path: str) -> str: ...

    def read_lines(self, path: str) -> list[str]: ...


@dataclass(frozen=True)
class Audits:
    root: str
    files: AuditFiles
    link: Callable[[handle.Session, str], handle.Session]
    by_id: Callable[[str], handle.Session]
    messages: Callable[[handle.Session, session.TranscriptMark], list[session.AuditedMessage]]
    published: Callable[[handle.Session, datetime.datetime], list[session.ToolCall]]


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


def messages_from(transcript: handle.Session, mark: session.TranscriptMark, audits: Audits) -> list[tuple[str, str]]:
    return [(message.at, message.id) for message in audits.messages(transcript, mark)]


def messages_after_sync(folder: str, root: handle.Session, audits: Audits) -> list[tuple[str, str]]:
    state = read_record(os.path.join(folder, parking_lot_fields.STATE_FILE), audits.files)
    if not isinstance(state, dict):
        return []
    found: list[tuple[str, str]] = []
    for token, entry in (state.get(FILES) or {}).items():
        mark = session.persisted_mark(entry.get(goal_clear.MARKER_OFFSET)) if isinstance(entry, dict) else None
        transcript = audits.link(root, token)
        if mark is not None and transcript:
            found += messages_from(transcript, mark, audits)
    return found


def messages_since(
    transcript: handle.Session, offset: int | str | None, since: str | None, audits: Audits
) -> list[tuple[str, str]]:
    mark = session.persisted_mark(offset or text_lines.FILE_START)
    if mark is None:
        return []
    found = messages_from(transcript, mark, audits)
    return [(stamp, message_id) for stamp, message_id in found if since is None or stamp > since]


def swept_unrecorded(session_id: str, audits: Audits) -> list[str]:
    marker = read_record(swept_marker_path(session_id, audits.root), audits.files)
    if not isinstance(marker, dict):
        return []
    transcript = audits.by_id(session_id)
    if not transcript:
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
    cataloged = read_jsonl(os.path.join(folder, claude_temp.MESSAGES_JSONL), audits.files)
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
        (ts, message_id)
        for ts, message_id in messages_after_sync(folder, audits.by_id(session_id), audits)
        if message_id not in known_ids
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


def timed_publishes(
    tokens: Iterable[str], root: handle.Session, since: datetime.datetime, audits: Audits
) -> Iterator[session.ToolCall]:
    for token in tokens:
        found = audits.link(root, token)
        if not found:
            continue
        yield from (call for call in audits.published(found, since) if call.at is not None and call.at >= since)


def publishes_the_page(args: Mapping[str, Any], url: object, page: str) -> bool:
    if args.get(ACTION, PUBLISH) != PUBLISH or args.get(claude_code_protocol.ARTIFACT_ASSET):
        return False
    target = args.get(claude_code_protocol.FILE_PATH)
    return bool(url and args.get(URL) == url) or (
        isinstance(target, str) and os.path.normcase(os.path.normpath(target)) == page
    )


def page_publishes(
    folder: str, state: Record, root: handle.Session, since: datetime.datetime, audits: Audits
) -> list[datetime.datetime]:
    url = state.get(PAGE_URL)
    page = os.path.normcase(os.path.normpath(os.path.join(folder, AUDIT_PAGE_NAME)))
    return [
        call.at
        for call in timed_publishes(state.get(FILES) or {}, root, since, audits)
        if call.at is not None
        and publishes_the_page(call.input, url, page)
        and not (call.result is not None and call.result.is_error)
    ]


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
    root = audits.by_id(session_id)
    if any(published >= newest for published in page_publishes(folder, state, root, newest, audits)):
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
    def messages(transcript: handle.Session, mark: session.TranscriptMark) -> list[session.AuditedMessage]:
        return session.known_unless_missing(session.audited_messages(transcript, mark, transcripts=adapters), [])

    def published(transcript: handle.Session, since: datetime.datetime) -> list[session.ToolCall]:
        window = session.CallsSince(since)
        return session.known_unless_missing(
            session.tool_calls(transcript, PUBLISH_TOOLS, window, transcripts=adapters), []
        )

    return Audits(
        root=root or os.path.join(claude_temp.audits_root_of(adapters), claude_temp.SESSION_AUDIT),
        files=adapters.files,
        link=functools.partial(session.chain_link, files=adapters.files),
        by_id=functools.partial(session.by_id, environ=adapters.environ, files=adapters.files),
        messages=messages,
        published=published,
    )
