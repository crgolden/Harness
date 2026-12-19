import json
import re
from collections.abc import Callable
from typing import Any

from harness.hooks import declaration_fields, parking_lot_fields, stop_feedback
from harness.shared import artifact_db_calls, json_fields, text_lines
from harness.shared import claude_code_protocol as protocol
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import folding, store

ARTIFACT_CALL_NEEDLE = json.dumps(protocol.ARTIFACT_DATA).encode()
OPERATOR_NEEDLE = b'"human"'
WAKE_NEEDLES = (
    b'"peer"',
    b'"task-notification"',
    b"cross-session-message",
    b"CROSS-SESSION-MESSAGE",
    b"task-notification>",
    b"TASK-NOTIFICATION>",
    b"idle notice",
    b"Idle notice",
    b"IDLE NOTICE",
)
ASSISTANT_TEXT_NEEDLE = (b'"assistant"', b'"text"')
RIDER_NEEDLE = (b'"tool_result"', b'"text"')
VIEW_LINES = store.Query(types=frozenset({protocol.USER, protocol.ASSISTANT, protocol.ATTACHMENT}))
VIEW_NEEDLES = folding.as_groups(
    (
        ARTIFACT_CALL_NEEDLE,
        protocol.ARTIFACTS_SERVER_NEEDLE,
        OPERATOR_NEEDLE,
        ASSISTANT_TEXT_NEEDLE,
        RIDER_NEEDLE,
        *WAKE_NEEDLES,
        *stop_feedback.LINE_NEEDLES,
    )
)
RESULT_NEEDLE = b'"tool_use_id"'
CANDIDATE_GROUPS = (*VIEW_NEEDLES, (RESULT_NEEDLE,))
READ_COLLECTIONS = (parking_lot_fields.QUESTIONS, declaration_fields.ASKS)
READ_ACTIONS = (protocol.ARTIFACT_GET, protocol.ARTIFACT_QUERY, protocol.ARTIFACT_LIST)
RE_SHORT_ID_CANDIDATE = re.compile(r"q\d", re.IGNORECASE)
RECORD_KEYS = (protocol.TYPE, protocol.ORIGIN, protocol.IS_META, protocol.IS_COMPACT_SUMMARY)
ATTACHMENT_KEYS = (protocol.TYPE, protocol.HOOK_EVENT, protocol.CONTENT, protocol.ORIGIN, protocol.PROMPT)
MARK_KEYS = (protocol.ORIGIN, protocol.ATTACHMENT, protocol.IS_META, protocol.IS_COMPACT_SUMMARY)
VIEW_CALLS = "view calls"
VIEW_KIND = "transcript view"
INNER = "inner"

type Record = dict[str, Any]
type Calls = dict[str, bool]
type LineStep = Callable[[Record, bytes, int], Record]
type LineFold = Callable[[str, str, Callable[[], Record], LineStep], Record]


def call_needs_content(call: Record) -> bool:
    return call.get(protocol.ACTION) in READ_ACTIONS and call.get(protocol.COLLECTION) in READ_COLLECTIONS


def trimmed_write(write: Any) -> Any:
    if not isinstance(write, dict) or write.get(protocol.COLLECTION) in READ_COLLECTIONS:
        return write
    return {key: value for key, value in write.items() if key != protocol.DOCUMENT_DATA}


def trimmed_input(call: Any) -> Any:
    if not isinstance(call, dict):
        return call
    trimmed = trimmed_write(call)
    if isinstance(call.get(protocol.WRITES), list):
        trimmed[protocol.WRITES] = [trimmed_write(write) for write in call[protocol.WRITES]]
    return trimmed


def project_part(part: Record, calls: Calls, assistant: bool) -> Record | None:
    part = artifact_db_calls.translated_part(part)
    kind = part.get(protocol.TYPE)
    if kind == protocol.TOOL_USE:
        if part.get(protocol.TOOL_NAME_FIELD) != protocol.ARTIFACT_DATA:
            return None
        call = json_fields.mapping(part, protocol.TOOL_INPUT_FIELD)
        tool_id = part.get(protocol.BLOCK_ID)
        if isinstance(tool_id, str):
            calls[tool_id] = call_needs_content(call)
        return {
            protocol.TYPE: kind,
            protocol.TOOL_NAME_FIELD: protocol.ARTIFACT_DATA,
            protocol.BLOCK_ID: tool_id,
            protocol.TOOL_INPUT_FIELD: trimmed_input(part.get(protocol.TOOL_INPUT_FIELD)),
        }
    if kind == protocol.TOOL_RESULT:
        tool_use_id = part.get(protocol.TOOL_USE_ID)
        projected = {
            protocol.TYPE: kind,
            protocol.TOOL_USE_ID: tool_use_id,
            protocol.IS_ERROR: part.get(protocol.IS_ERROR),
        }
        if isinstance(tool_use_id, str) and calls.get(tool_use_id):
            projected[protocol.CONTENT] = part.get(protocol.CONTENT)
        return projected
    if kind == protocol.TEXT:
        text = part.get(protocol.TEXT)
        if assistant and not (isinstance(text, str) and RE_SHORT_ID_CANDIDATE.search(text)):
            text = None
        return {protocol.TYPE: kind, protocol.TEXT: text}
    return None


def bare_result(content: list[Record], calls: Calls) -> bool:
    results = [part for part in content if part.get(protocol.TYPE) == protocol.TOOL_RESULT]
    riding = any(part.get(protocol.TYPE) == protocol.TEXT and part.get(protocol.TEXT) for part in content)
    return bool(results) and not riding and not any(part.get(protocol.TOOL_USE_ID) in calls for part in results)


def project(record: Record, calls: Calls) -> Record:
    projected = {key: record[key] for key in RECORD_KEYS if key in record}
    attachment = record.get(protocol.ATTACHMENT)
    if isinstance(attachment, dict):
        projected[protocol.ATTACHMENT] = {key: attachment[key] for key in ATTACHMENT_KEYS if key in attachment}
    message = record.get(protocol.MESSAGE)
    if isinstance(message, dict):
        content = message.get(protocol.CONTENT)
        if isinstance(content, list):
            assistant = record.get(protocol.TYPE) == protocol.ASSISTANT
            parts = [project_part(part, calls, assistant) for part in content if isinstance(part, dict)]
            content = [part for part in parts if part is not None]
            if bare_result(content, calls):
                content = []
        projected[protocol.MESSAGE] = {protocol.CONTENT: content}
    return projected


def carries_anything(projected: Record) -> bool:
    content = (projected.get(protocol.MESSAGE) or {}).get(protocol.CONTENT)
    if isinstance(content, list):
        content = [
            part for part in content if not (part.get(protocol.TYPE) == protocol.TEXT and not part.get(protocol.TEXT))
        ]
    return bool(content) or any(key in projected for key in MARK_KEYS)


def result_ids(record: Record) -> list[str]:
    content = (record.get(protocol.MESSAGE) or {}).get(protocol.CONTENT) if isinstance(record, dict) else None
    return [
        found
        for part in (content if isinstance(content, list) else [])
        if isinstance(part, dict)
        and part.get(protocol.TYPE) == protocol.TOOL_RESULT
        and isinstance(found := part.get(protocol.TOOL_USE_ID), str)
    ]


def wanted(line: bytes, record: Record, calls: Calls) -> bool:
    if folding.matches(line, VIEW_NEEDLES):
        return True
    return RESULT_NEEDLE in line and any(found in calls for found in result_ids(record))


def folded(
    transcript_path: str | None,
    kind: str,
    initial: Callable[[], Any],
    step: Callable[[Any, Record], Any],
    *,
    fold: LineFold | Adapters,
) -> Any:
    if not transcript_path:
        return initial()

    def line_step(state: Record, line: bytes, _offset: int) -> Record:
        calls = state[VIEW_CALLS]
        try:
            record = json.loads(line.decode(text_lines.UTF8, errors=text_lines.REPLACE))
        except ValueError:
            return state
        if not isinstance(record, dict) or not wanted(line, record, calls):
            return state
        projected = project(record, calls)
        if carries_anything(projected):
            state[INNER] = step(state[INNER], projected)
        return state

    def fresh() -> Record:
        return {VIEW_CALLS: {}, INNER: initial()}

    state = built(fold, process_fold)(
        transcript_path, VIEW_KIND + folding.KIND_SEPARATOR + kind, fresh, line_step
    )
    return state[INNER]


def process_fold(adapters: Adapters) -> LineFold:
    def fold(path: str, kind: str, initial: Callable[[], Record], step: LineStep) -> Record:
        result = folding.fold_lines(path, kind, VIEW_LINES, initial, step, transcripts=adapters, groups=CANDIDATE_GROUPS)
        return initial() if result is None else result

    return fold
