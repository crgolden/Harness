import json
from collections.abc import Callable
from typing import Any

from harness.hooks import operator_words, tool_work
from harness.hooks.parked_questions import is_human_record
from harness.hooks.queued_commands import NOT_OPERATOR_INPUT
from harness.shared import claude_code_protocol, json_fields
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import folding, queries, store

HELD_INPUT_KEYS = (
    claude_code_protocol.FILE_PATH,
    claude_code_protocol.NOTEBOOK_PATH,
    claude_code_protocol.COMMAND,
    claude_code_protocol.ACTION,
    claude_code_protocol.SEND_TO,
    claude_code_protocol.MESSAGE,
)
HELD = "held"
RESENDING = "resending"
WORK_NEEDLES = (
    b'"tool_use"',
    b'"type":"assistant"',
    b'"api-request-shape"',
    b'"repl_main_thread"',
)
OPERATOR_NEEDLES = ((b'"human"',), (b'"queue-operation"',), operator_words.RIDER_NEEDLES)
WORK_LINES = store.Query(
    types=frozenset({
        claude_code_protocol.ASSISTANT,
        claude_code_protocol.API_REQUEST,
        claude_code_protocol.API_REQUEST_SHAPE,
        claude_code_protocol.API_REQUEST_BLOB,
    })
)
OPERATOR_LINES = store.Query(either=(queries.OPERATOR, queries.QUEUE, queries.RIDERS))
QUEUED_MARKER = "queued:"
RIDER_MARKER = "rider:"
RECORD = "record"
MARKER = "marker"
CURRENT_IDS = "request_ids"
PREVIOUS_IDS = "prior_request_ids"
WORK_KIND = "working calls and held calls"
OPERATOR_KIND = "operator record and queued messages"
OFFSET = "offset"
BASE = "base"
QUEUED = "queued"
ORDER = "order"
TAKEN = "taken"
OPERATOR = "operator"
TEXT = "text"
ONE_CALL = 1
UNORDERED = 0


NO_WORK = 0


def fresh_work() -> dict[str, Any]:
    return {tool_work.WORK_FLAG: NO_WORK, HELD: {}, CURRENT_IDS: [], PREVIOUS_IDS: [], RESENDING: False}


def tool_uses(message: object) -> list[dict[str, Any]]:
    content = message.get(claude_code_protocol.CONTENT) if isinstance(message, dict) else None
    blocks = content if isinstance(content, list) else []
    return [
        block
        for block in blocks
        if isinstance(block, dict) and block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_USE
    ]


def held_block(block: dict[str, Any]) -> dict[str, Any]:
    arguments = json_fields.mapping(block, claude_code_protocol.TOOL_INPUT_FIELD)
    return {
        claude_code_protocol.TOOL_NAME_FIELD: block.get(claude_code_protocol.TOOL_NAME_FIELD),
        tool_work.WORK_FLAG: tool_work.tool_use_is_work(block),
        claude_code_protocol.TOOL_INPUT_FIELD: {
            key: arguments[key] for key in HELD_INPUT_KEYS if isinstance(arguments.get(key), str)
        },
    }


def count_work(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    kind = record.get(claude_code_protocol.TYPE)
    if kind == claude_code_protocol.API_REQUEST_SHAPE:
        return {**state, RESENDING: True}
    if kind == claude_code_protocol.API_REQUEST:
        if record.get(claude_code_protocol.QUERY_SOURCE) != claude_code_protocol.MAIN_THREAD_QUERY:
            return state
        return {**state, RESENDING: False, PREVIOUS_IDS: state[CURRENT_IDS], CURRENT_IDS: []}
    if kind == claude_code_protocol.API_REQUEST_BLOB:
        message = record.get(claude_code_protocol.MESSAGE)
        if (
            state[RESENDING]
            or not isinstance(message, dict)
            or message.get(claude_code_protocol.ROLE) != claude_code_protocol.ASSISTANT
        ):
            return state
        known = set(state[CURRENT_IDS]) | set(state[PREVIOUS_IDS]) | set(state[HELD])
        added = {
            block[claude_code_protocol.BLOCK_ID]: held_block(block)
            for block in tool_uses(message)
            if isinstance(block.get(claude_code_protocol.BLOCK_ID), str)
            and block[claude_code_protocol.BLOCK_ID] not in known
        }
        return {**state, HELD: {**state[HELD], **added}} if added else state
    if kind != claude_code_protocol.ASSISTANT:
        return state
    calls = tool_uses(record.get(claude_code_protocol.MESSAGE))
    work = state[tool_work.WORK_FLAG] + sum(ONE_CALL for block in calls if tool_work.tool_use_is_work(block))
    if record.get(claude_code_protocol.IS_SIDECHAIN):
        return {**state, tool_work.WORK_FLAG: work}
    ids = [
        block[claude_code_protocol.BLOCK_ID]
        for block in calls
        if isinstance(block.get(claude_code_protocol.BLOCK_ID), str)
    ]
    return {**state, tool_work.WORK_FLAG: work, HELD: {}, CURRENT_IDS: state[CURRENT_IDS] + ids}


def work_state(transcript_path: str | None, *, fold: Callable[..., Any] | Adapters) -> dict[str, Any]:
    if not transcript_path:
        return fresh_work()
    state = built(fold, folding.fold_with(WORK_LINES))(
        transcript_path,
        WORK_KIND,
        WORK_NEEDLES,
        fresh_work,
        count_work,
    )
    return state if isinstance(state, dict) and isinstance(state.get(HELD), dict) else fresh_work()


def work_total(transcript_path: str | None, *, fold: Callable[..., Any] | Adapters) -> int:
    state = work_state(transcript_path, fold=fold)
    return int(state[tool_work.WORK_FLAG]) + sum(
        ONE_CALL for block in state[HELD].values() if block.get(tool_work.WORK_FLAG)
    )


def held_calls(transcript_path: str | None, *, fold: Callable[..., Any] | Adapters) -> list[dict[str, Any]]:
    state = work_state(transcript_path, fold=fold)
    return [
        {
            claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
            claude_code_protocol.BLOCK_ID: ident,
            claude_code_protocol.TOOL_NAME_FIELD: block.get(claude_code_protocol.TOOL_NAME_FIELD),
            claude_code_protocol.TOOL_INPUT_FIELD: block.get(claude_code_protocol.TOOL_INPUT_FIELD) or {},
            tool_work.WORK_FLAG: bool(block.get(tool_work.WORK_FLAG)),
        }
        for ident, block in state[HELD].items()
    ]


def fresh_operator() -> dict[str, Any]:
    return {RECORD: None, OFFSET: None, MARKER: None, BASE: None, QUEUED: []}


def entry_order(entry: dict[str, Any]) -> int:
    return int(entry.get(ORDER) or UNORDERED)


def operator_content(record: dict[str, Any]) -> str | None:
    attachment = json_fields.mapping(record, claude_code_protocol.ATTACHMENT)
    prompt = attachment.get(claude_code_protocol.PROMPT)
    if isinstance(prompt, str):
        return prompt
    message = record.get(claude_code_protocol.MESSAGE)
    content = message.get(claude_code_protocol.CONTENT) if isinstance(message, dict) else None
    return content if isinstance(content, str) else None


def newest(state: dict[str, Any]) -> dict[str, Any]:
    candidates = [entry for entry in state[QUEUED] if entry[TAKEN] and entry[OPERATOR]]
    if state[BASE] is not None:
        candidates.append(state[BASE])
    if not candidates:
        return {**state, RECORD: None, OFFSET: None, MARKER: None}
    latest = max(candidates, key=entry_order)
    return {**state, RECORD: latest[RECORD], OFFSET: latest[OFFSET], MARKER: latest[MARKER]}


def queue_step(state: dict[str, Any], record: dict[str, Any], offset: int) -> dict[str, Any]:
    operation, content = record.get(claude_code_protocol.OPERATION), record.get(claude_code_protocol.CONTENT)
    queued = state[QUEUED]
    if operation == claude_code_protocol.ENQUEUE and isinstance(content, str):
        entry = {
            TEXT: content,
            RECORD: record,
            OFFSET: offset,
            ORDER: None,
            MARKER: QUEUED_MARKER + str(offset),
            TAKEN: False,
            OPERATOR: not content.lstrip().startswith(NOT_OPERATOR_INPUT),
        }
        return {**state, QUEUED: [*queued, entry]}
    if operation in (claude_code_protocol.REMOVE, claude_code_protocol.DEQUEUE):
        waiting = [index for index, entry in enumerate(queued) if not entry[TAKEN]]
        chosen = next((index for index in waiting if queued[index][TEXT] == content), None)
        if chosen is None and waiting and not isinstance(content, str):
            chosen = next(iter(waiting))
        if chosen is None:
            return state
        if not queued[chosen][OPERATOR]:
            return {**state, QUEUED: [entry for index, entry in enumerate(queued) if index != chosen]}
        delivered = {**queued[chosen], TAKEN: True, ORDER: offset}
        after = [delivered if index == chosen else entry for index, entry in enumerate(queued)]
        return newest({**state, QUEUED: after})
    if operation == claude_code_protocol.POP_ALL:
        return newest({**state, QUEUED: [entry for entry in queued if entry[TAKEN]]})
    return state


def human_step(state: dict[str, Any], record: dict[str, Any], offset: int) -> dict[str, Any]:
    queued = state[QUEUED]
    text = operator_content(record)
    match = next(
        (index for index, entry in enumerate(queued) if entry[OPERATOR] and entry[TEXT] == text),
        None,
    )
    if match is None:
        base = {RECORD: record, OFFSET: offset, ORDER: offset, MARKER: None}
        return newest({**state, BASE: base, QUEUED: [entry for entry in queued if not entry[TAKEN]]})
    entry = queued[match]
    order = entry_order(entry) if entry[TAKEN] else offset
    base = {RECORD: record, OFFSET: offset, ORDER: order, MARKER: entry[MARKER]}
    rest = [other for index, other in enumerate(queued) if index > match or not other[TAKEN]]
    rest = [other for other in rest if other is not entry]
    return newest({**state, BASE: base, QUEUED: rest})


def operator_step(state: dict[str, Any], raw: bytes, offset: int) -> dict[str, Any]:
    try:
        record = json.loads(raw)
    except ValueError:
        return state
    if not isinstance(record, dict):
        return state
    if record.get(claude_code_protocol.TYPE) == claude_code_protocol.QUEUE_OPERATION:
        return queue_step(state, record, offset)
    if is_human_record(record):
        return human_step(state, record, offset)
    if operator_words.rider_text(record) is None:
        return state
    base = {RECORD: record, OFFSET: offset, ORDER: offset, MARKER: RIDER_MARKER + str(offset)}
    return newest({**state, BASE: base})


def operator_state(transcript_path: str | None, *, fold_lines: Callable[..., Any] | Adapters) -> dict[str, Any]:
    if transcript_path is None:
        return fresh_operator()
    state = built(fold_lines, folding.fold_lines_with(OPERATOR_LINES))(
        transcript_path,
        OPERATOR_KIND,
        fresh_operator,
        operator_step,
        groups=OPERATOR_NEEDLES,
    )
    return state if isinstance(state, dict) and QUEUED in state else fresh_operator()
