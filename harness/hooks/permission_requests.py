import json
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, NamedTuple

from harness.hooks import (
    hook_timings,
    parking_lot_fields,
    recorded_questions,
    redaction,
    session_board,
    signed_words,
)
from harness.hooks.signed_words import DETAIL, TOOL
from harness.shared import (
    atomic_write,
    claude_code_protocol,
    claude_temp,
    json_fields,
    messages,
    permission_host,
    process_liveness,
    session_home,
    utc_marks,
)
from harness.shared.adapter_set import Adapters

TIMINGS_HOOK = "permission"
PERMISSIONS = "permissions"
REQUESTED_AT = "requestedAt"
CLOSED_AT = "closedAt"
PID = "pid"
CREATED = "created"
LARGEST_DETAIL = 20_000
JSON_INDENT = 1

DENIED = messages.Message(
    "permission_requests.DENIED",
    "The operator denied this call from the session's page. Do not retry it or reach the same result another way.",
)
PERMISSION_REQUEST_LAUNCHER = r"""import os,runpy,sys
r=os.path.join(os.environ.get('CLAUDE_PROJECT_DIR',''),os.environ.get('HARNESS_ROOT') or '?')
sys.path.insert(0,r)
p=os.path.join(r,'harness','entries','permission_request_hook.py')
try:runpy.run_path(p,run_name='__main__')
except OSError:pass
"""

type Row = dict[str, Any]


class Desk(NamedTuple):
    session_id: str
    folder: str
    adapters: Adapters


def desk_of(session_id: str | None, adapters: Adapters) -> Desk | None:
    if session_id is None or not session_home.RE_SESSION_ID.fullmatch(session_id):
        return None
    folder = recorded_questions.records_folder(claude_temp.account_root_of(adapters))
    kept = adapters.files.is_file(recorded_questions.record_path(folder, session_id))
    return Desk(session_id, folder, adapters) if kept else None


def record_path(desk: Desk) -> str:
    return recorded_questions.record_path(desk.folder, desk.session_id)


def waiting_path(desk: Desk) -> str:
    return recorded_questions.waiting_path(desk.folder, desk.session_id)


def record_of(desk: Desk) -> Row:
    return recorded_questions.read_doc(record_path(desk), desk.adapters.files) or {}


def waiters(desk: Desk) -> Row:
    return recorded_questions.read_doc(waiting_path(desk), desk.adapters.files) or {}


def write_doc(desk: Desk, path: str, doc: Row) -> None:
    atomic_write.write(path, json.dumps(doc, indent=JSON_INDENT).encode(), desk.adapters.files)


def now() -> str:
    return utc_marks.record_stamp(datetime.now(UTC))


def own_process(adapters: Adapters) -> Row:
    return {PID: adapters.pid, CREATED: adapters.process_status(adapters.pid).created}


def opened(desk: Desk, tool: str, detail: str) -> Row:
    with desk.adapters.files.exclusive(record_path(desk)):
        record = record_of(desk)
        row: Row = {
            parking_lot_fields.ROW_ID: session_board.numbered(record, PERMISSIONS, tool),
            TOOL: tool,
            DETAIL: detail,
            REQUESTED_AT: now(),
            CLOSED_AT: None,
        }
        session_board.added(record, PERMISSIONS, row)
        waiting: Row = {**waiters(desk), row[parking_lot_fields.ROW_ID]: own_process(desk.adapters)}
        write_doc(desk, waiting_path(desk), waiting)
        write_doc(desk, record_path(desk), record)
    return row


def open_rows(record: Row) -> list[Row]:
    return [row for row in json_fields.sequence(record, PERMISSIONS) if row[CLOSED_AT] is None]


def close(desk: Desk, ended: Callable[[Row, Row], bool]) -> None:
    with desk.adapters.files.exclusive(record_path(desk)):
        record, waiting = record_of(desk), waiters(desk)
        closing = [row for row in open_rows(record) if ended(row, waiting)]
        if not closing:
            return
        for row in closing:
            row[CLOSED_AT] = now()
            waiting.pop(row[parking_lot_fields.ROW_ID], None)
        write_doc(desk, record_path(desk), record)
        if waiting:
            write_doc(desk, waiting_path(desk), waiting)
        elif desk.adapters.files.is_file(waiting_path(desk)):
            desk.adapters.files.remove(waiting_path(desk))


def close_abandoned(desk: Desk) -> None:
    if not open_rows(record_of(desk)):
        return
    status = desk.adapters.process_status

    def abandoned(row: Row, waiting: Row) -> bool:
        waiter = waiting.get(row[parking_lot_fields.ROW_ID])
        return waiter is None or not process_liveness.runs(status(waiter[PID]), waiter[CREATED])

    close(desk, abandoned)


def asked_of(payload: Mapping[str, Any], adapters: Adapters) -> tuple[str, str] | None:
    tool = json_fields.text(payload, claude_code_protocol.TOOL_NAME)
    given = redaction.input_text(json_fields.mapping(payload, claude_code_protocol.TOOL_INPUT))
    if tool is None or not given.strip():
        return None
    return tool, redaction.redacted(given, redaction.known_credentials(adapters))


def close_answered(payload: Mapping[str, Any], adapters: Adapters) -> None:
    desk = desk_of(json_fields.text(payload, claude_code_protocol.SESSION_ID), adapters)
    asked = None if desk is None else asked_of(payload, adapters)
    if desk is not None and asked is not None:
        close(desk, lambda row, _: (row[TOOL], row[DETAIL]) == asked)


def still_open(desk: Desk, row: Row) -> bool:
    return any(held[parking_lot_fields.ROW_ID] == row[parking_lot_fields.ROW_ID] for held in open_rows(record_of(desk)))


def awaited(desk: Desk, row: Row, key: int, pause: Callable[[], None]) -> str | None:
    path = recorded_questions.operator_path(desk.folder, desk.session_id)
    while still_open(desk, row):
        operator = recorded_questions.read_doc(path, desk.adapters.files)
        decision = signed_words.decision(operator, desk.session_id, row, key)
        if decision is not None:
            return decision
        pause()
    return None


def decided(
    payload: Mapping[str, Any], adapters: Adapters, pause: Callable[[], None], clock: hook_timings.Clock
) -> str | None:
    desk = desk_of(json_fields.text(payload, claude_code_protocol.SESSION_ID), adapters)
    key = signed_words.public_key(adapters.environ)
    if desk is None or key is None or payload.get(claude_code_protocol.TOOL_NAME) in permission_host.UNOFFERED_TOOLS:
        return None
    asked = asked_of(payload, adapters)
    if asked is None:
        return None
    tool, detail = asked
    if len(detail) > LARGEST_DETAIL:
        return None
    row = opened(desk, tool, detail)
    try:
        with clock.left_out():
            return awaited(desk, row, key, pause)
    finally:
        close(desk, lambda held, _: bool(held[parking_lot_fields.ROW_ID] == row[parking_lot_fields.ROW_ID]))


def timing_fields(payload: Mapping[str, Any]) -> list[tuple[str, object]]:
    return hook_timings.run_fields(
        claude_code_protocol.PERMISSION_REQUEST, payload.get(claude_code_protocol.SESSION_ID)
    )


def respond(
    payload: Mapping[str, Any],
    adapters: Adapters,
    pause: Callable[[], None],
    catalog: Mapping[str, object],
    clock: hook_timings.Clock,
) -> str | None:
    behavior = decided(payload, adapters, pause, clock)
    if behavior is None:
        return None
    denied = behavior == claude_code_protocol.DENY
    reason = {claude_code_protocol.MESSAGE: messages.render(messages.text(DENIED), catalog)} if denied else {}
    return json.dumps(
        {
            claude_code_protocol.HOOK_SPECIFIC_OUTPUT: {
                claude_code_protocol.HOOK_EVENT_NAME_OUTPUT: claude_code_protocol.PERMISSION_REQUEST,
                claude_code_protocol.DECISION: {claude_code_protocol.PERMISSION_BEHAVIOR: behavior, **reason},
            }
        }
    )
