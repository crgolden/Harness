import json
from collections.abc import Iterator, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.hooks import (
    caretaker_state,
    permission_requests,
    recorded_questions,
    redaction,
    session_board,
    session_name_check,
    signed_words,
)
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    env_names,
    json_fields,
    process_liveness,
    session_home,
    utc_marks,
)
from harness.shared.adapter_set import Adapters
from harness.transcripts import session

SESSION_ID = "sessionId"
STOPPED_AT = "stoppedAt"
TIMELINE = "timeline"
AT = "at"
KIND = "kind"
TEXT = "text"
OPERATOR = "operator"
AGENT = "agent"
TOOL = "tool"
FAILURE = "failure"

RECENT = timedelta(days=7)
ENTRIES_KEPT = 40
LONGEST_TEXT = 500
ELLIPSIS = "..."
TAIL_BYTES = 512 * 1024
CALL_TEXT = "{tool}\n{given}"

type Doc = dict[str, Any]


def runs(entry: Doc, adapters: Adapters) -> bool:
    pid = entry.get(claude_code_protocol.REGISTRY_PID)
    if not isinstance(pid, int):
        return False
    written = process_liveness.written_at(entry.get(claude_code_protocol.REGISTRY_UPDATED_AT))
    started = entry.get(claude_code_protocol.REGISTRY_PROC_START) or None
    return process_liveness.runs(adapters.process_status(pid), started, written)


def running_entries(adapters: Adapters) -> list[Doc]:
    machine = adapters.environ[env_names.COMPUTERNAME].strip().lower()
    domain = claude_code_protocol.PID_DOMAIN_WIN32 + machine
    registry = session_name_check.registry_in(adapters.environ)
    return [
        entry
        for entry in session_name_check.registry_entries(registry, adapters.files)
        if entry.get(claude_code_protocol.PID_DOMAIN) == domain and runs(entry, adapters)
    ]


def running_sessions(adapters: Adapters) -> set[str]:
    return {str(entry.get(claude_code_protocol.REGISTRY_SESSION_ID)) for entry in running_entries(adapters)}


def running_pids(session_id: str, adapters: Adapters) -> list[int]:
    return [
        entry[claude_code_protocol.REGISTRY_PID]
        for entry in running_entries(adapters)
        if entry.get(claude_code_protocol.REGISTRY_SESSION_ID) == session_id
    ]


def said(event: session.TailEvent) -> tuple[str, str | None] | None:
    match event:
        case session.OperatorText() | session.MidTurnInput():
            return OPERATOR, event.text
        case session.SaidText():
            return AGENT, event.text
        case session.TailCall():
            return TOOL, CALL_TEXT.format(tool=event.tool, given=redaction.input_text(event.given))
        case session.TailResult():
            return FAILURE, event.failure
    return None


def shortened(text: str) -> str:
    return text[:LONGEST_TEXT] + ELLIPSIS if len(text) > LONGEST_TEXT else text


def entries(records: Sequence[session.TailRecord], credentials: Sequence[str]) -> Iterator[Doc]:
    for record in reversed(records):
        for event in reversed(record.events):
            found = said(event)
            if found is None or record.timestamp is None:
                continue
            kind, text = found
            if text is not None and text.strip():
                shown = shortened(redaction.redacted(text.strip(), credentials))
                yield {AT: utc_marks.record_stamp(record.timestamp), KIND: kind, TEXT: shown}


def last_written(records: Sequence[session.TailRecord], record: Doc) -> str:
    newest = max((found.timestamp for found in records if found.timestamp is not None), default=None)
    return str(record[session_board.LAST_SEEN_AT]) if newest is None else utc_marks.record_stamp(newest)


def recent(record: Doc, now: datetime) -> bool:
    return datetime.fromisoformat(record[session_board.LAST_SEEN_AT]) >= now - RECENT


def recorded_ids(folder: str, adapters: Adapters) -> list[str]:
    if not adapters.files.is_dir(folder):
        return []
    named = (name.removesuffix(session_home.JSON_SUFFIX) for name in sorted(adapters.files.list_dir(folder)))
    return [session_id for session_id in named if session_home.RE_SESSION_ID.fullmatch(session_id)]


def tail_of(session_id: str, adapters: Adapters) -> Sequence[session.TailRecord]:
    transcript = session.by_id(session_id, adapters.environ, files=adapters.files)
    return session.transcript_tail(transcript, files=adapters.files, limit=TAIL_BYTES) if transcript else []


def settled_calls(
    records: Sequence[session.TailRecord], credentials: Sequence[str]
) -> list[tuple[tuple[str | None, str], datetime]]:
    events = [(event, record.timestamp) for record in records for event in record.events]
    calls = {
        event.call_id: (event.tool, redaction.redacted(redaction.input_text(event.given), credentials))
        for event, _ in events
        if isinstance(event, session.TailCall)
    }
    return [
        (calls[event.tool_use_id], at)
        for event, at in events
        if isinstance(event, session.TailResult) and event.tool_use_id in calls and at is not None
    ]


def close_settled(
    desk: permission_requests.Desk, records: Sequence[session.TailRecord], credentials: Sequence[str]
) -> None:
    if not permission_requests.open_rows(permission_requests.record_of(desk)):
        return
    settled = settled_calls(records, credentials)

    def ended(row: Doc, _: Doc) -> bool:
        asked = row[signed_words.TOOL], row[signed_words.DETAIL]
        since = datetime.fromisoformat(row[permission_requests.REQUESTED_AT])
        return any(call == asked and at >= since for call, at in settled)

    permission_requests.close(desk, ended)


def state(
    session_id: str, record: Doc, running: bool, records: Sequence[session.TailRecord], credentials: Sequence[str]
) -> Doc:
    newest = [entry for entry, _ in zip(entries(records, credentials), range(ENTRIES_KEPT), strict=False)]
    return {
        SESSION_ID: session_id,
        STOPPED_AT: None if running else last_written(records, record),
        TIMELINE: newest,
    }


def report(adapters: Adapters) -> str:
    folder = recorded_questions.records_folder(claude_temp.account_root_of(adapters))
    credentials, running, now = redaction.known_credentials(adapters), running_sessions(adapters), datetime.now(UTC)
    states = []
    for session_id in recorded_ids(folder, adapters):
        path = recorded_questions.record_path(folder, session_id)
        record = recorded_questions.read_doc(path, adapters.files)
        alive = session_id in running or caretaker_state.run_lives(session_id, adapters)
        if record is None or (not alive and not recent(record, now)):
            continue
        records = tail_of(session_id, adapters)
        if json_fields.sequence(record, permission_requests.PERMISSIONS):
            desk = permission_requests.Desk(session_id, folder, adapters)
            permission_requests.close_abandoned(desk)
            close_settled(desk, records, credentials)
        states.append(state(session_id, record, alive, records, credentials))
    return json.dumps(states)
