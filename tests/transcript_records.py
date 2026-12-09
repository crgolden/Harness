import os
from typing import Any

from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines
from harness.testing import generated

type Record = dict[str, Any]

P_TURN = generated.session_id()
FIRST_PROMPT = generated.session_id()
TOOL_ID = generated.lowercase_token()
BACKGROUND_ID = generated.lowercase_token()
OK = generated.lowercase_token()


def user(text: str, prompt_id: str = FIRST_PROMPT) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.UUID: generated.session_id(),
        protocol.PROMPT_ID: prompt_id,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.PROMPT_SOURCE: protocol.TYPED_SOURCE,
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: text},
    }


def assistant(text: str) -> Record:
    return {
        protocol.TYPE: protocol.ASSISTANT,
        protocol.MESSAGE: {protocol.CONTENT: [{protocol.TYPE: protocol.TEXT, protocol.TEXT: text}]},
    }


def tool_use(name: str = protocol.POWERSHELL, arguments: Record | None = None, tool_id: str = TOOL_ID) -> Record:
    use = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: tool_id,
        protocol.TOOL_NAME_FIELD: name,
        protocol.TOOL_INPUT_FIELD: arguments or {},
    }
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [use]}}


def tool_result(content: str = OK, tool_id: str = TOOL_ID, **marks: Any) -> Record:
    block = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: tool_id, protocol.CONTENT: content}
    message = {protocol.ROLE: protocol.USER, protocol.CONTENT: [block]}
    return {protocol.TYPE: protocol.USER, protocol.PROMPT_ID: P_TURN, protocol.MESSAGE: message, **marks}


def background_launch(tasks: str, command: str, tool_id: str = BACKGROUND_ID) -> tuple[list[Record], str, str]:
    task_id = generated.lowercase_token()
    output_file = os.path.join(tasks, task_id + protocol.OUTPUT_SUFFIX)
    arguments = {protocol.COMMAND: command, protocol.RUN_IN_BACKGROUND: True}
    text = protocol.BACKGROUND_LAUNCH_TEXT.format(task_id, output_file)
    launched = tool_result(text, tool_id, **{protocol.TOOL_USE_RESULT: {protocol.BACKGROUND_TASK_ID: task_id}})
    return [tool_use(protocol.POWERSHELL, arguments, tool_id), launched], task_id, output_file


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
