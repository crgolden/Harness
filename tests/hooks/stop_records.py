import json
from collections.abc import Iterable
from typing import Any

from harness.shared import claude_code_protocol as protocol
from harness.shared import json_fields, text_lines
from tests.words import folder, word

type Record = dict[str, Any]


def jsonl(records: Iterable[Record]) -> str:
    return "".join(
        json.dumps(record, separators=json_fields.COMPACT_SEPARATORS) + text_lines.LINE_END for record in records
    )


def user(text: str, prompt_id: str | None = None) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.UUID: word(),
        protocol.PROMPT_ID: prompt_id or word(),
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.PROMPT_SOURCE: protocol.TYPED_SOURCE,
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: text},
    }


def assistant(text: str) -> Record:
    block = {protocol.TYPE: protocol.TEXT, protocol.TEXT: text}
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [block]}}


def call(name: str, tool_input: dict[str, Any], call_id: str | None = None) -> Record:
    block = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: call_id or word(),
        protocol.TOOL_NAME_FIELD: name,
        protocol.TOOL_INPUT_FIELD: tool_input,
    }
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [block]}}


def result(call_id: str, content: object, prompt_id: str | None = None, **extra: Any) -> Record:
    block = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: call_id, protocol.CONTENT: content}
    return {
        protocol.TYPE: protocol.USER,
        protocol.PROMPT_ID: prompt_id or word(),
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: [block]},
        **extra,
    }


def goal_status(condition: str, met: bool = False) -> Record:
    status = {protocol.TYPE: protocol.GOAL_STATUS, protocol.GOAL_MET: met, protocol.GOAL_CONDITION: condition}
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: status}


def task_notification(task_id: str) -> Record:
    lines = (
        protocol.NOTIFICATION_OPEN,
        protocol.NOTIFICATION_TASK_ID.format(task_id),
        protocol.NOTIFICATION_COMPLETED,
        protocol.NOTIFICATION_CLOSE,
    )
    return {
        protocol.TYPE: protocol.QUEUE_OPERATION,
        protocol.OPERATION: protocol.ENQUEUE,
        protocol.CONTENT: text_lines.LINE_END.join(lines),
    }


def output_file(task_id: str) -> str:
    return folder(word(), protocol.TASKS_FOLDER, task_id + protocol.OUTPUT_SUFFIX)


def background_launch(command: str, task_id: str, output: str) -> list[Record]:
    call_id = word()
    launch = call(protocol.POWERSHELL, {protocol.COMMAND: command, protocol.RUN_IN_BACKGROUND: True}, call_id)
    started = {
        **result(call_id, protocol.BACKGROUND_LAUNCH_TEXT.format(task_id, output)),
        protocol.TOOL_USE_RESULT: {protocol.BACKGROUND_TASK_ID: task_id},
    }
    return [launch, started]
