import copy
import dataclasses
import enum
import json
import re
from datetime import UTC, datetime
from typing import Any, TypeGuard

from harness.shared import artifact_db_calls, hook_marks, json_fields, plain_words, text_lines, tool_work, utc_marks
from harness.shared import claude_code_protocol as protocol


class CallRole(enum.StrEnum):
    USE = "use"
    RESULT = "result"


KEPT_INPUT_KEYS = (
    protocol.COMMAND,
    protocol.FILE_PATH,
    protocol.NOTEBOOK_PATH,
    protocol.TASK_ID,
    protocol.RUN_IN_BACKGROUND,
    protocol.DESCRIPTION,
    protocol.ACTION,
    protocol.COLLECTION,
    protocol.DOC_ID,
    protocol.ARTIFACT_URL,
    protocol.ARTIFACT_ASSET,
    protocol.ARTIFACT_TYPE_URL,
    protocol.ARTIFACT_QUERY,
    protocol.PATTERN,
    protocol.SEND_TO,
    protocol.SEARCH_PATH,
)
type KeptInput = tuple[tuple[str, str], ...]
TASK_ID_OPEN, TASK_ID_CLOSE = protocol.NOTIFICATION_TASK_ID.split("{}")
RE_TASK_ID = re.compile(re.escape(TASK_ID_OPEN) + "([^<]+)" + re.escape(TASK_ID_CLOSE))
RE_RUNNING_TASK = re.compile(
    re.escape(TASK_ID_OPEN)
    + "([^<]+)"
    + re.escape(TASK_ID_CLOSE)
    + ".*?"
    + re.escape(protocol.TAG_OPEN + protocol.STATUS_TAG + protocol.TAG_CLOSE + protocol.TASK_RUNNING)
)
RE_OUTPUT_FILE = re.compile(re.escape(protocol.OUTPUT_WRITTEN) + "(.+?" + re.escape(protocol.OUTPUT_SUFFIX) + ")")
LAUNCH_OPEN, LAUNCH_BETWEEN, *_ = protocol.BACKGROUND_LAUNCH_TEXT.split("{}")
RE_LAUNCHED_TASK = re.compile(re.escape(LAUNCH_OPEN) + "(.+?)" + re.escape(LAUNCH_BETWEEN))
REFUSED_TOOL = "tool"
REFUSAL_REASON = "reason"
RE_HOOK_REFUSAL = re.compile(
    r"\s*"
    + re.escape(protocol.PRE_TOOL_USE + protocol.EVENT_SEPARATOR)
    + rf"(?P<{REFUSED_TOOL}>\w+)"
    + re.escape(protocol.HOOK_ERROR)
    + rf"\s*(?P<{REFUSAL_REASON}>.*)",
    re.DOTALL,
)
MATRIX_REQUEST_BYTES = hook_marks.MATRIX_REQUEST_WORDS.encode()
MATRIX_REQUEST_TYPES = frozenset({protocol.USER, protocol.ATTACHMENT, protocol.QUEUE_OPERATION})
FOUND_GROUP = 1
TASK_JOIN = "\n"


@dataclasses.dataclass(frozen=True)
class Call:
    tool_use_id: str
    role: CallRole
    name: str | None = None
    is_error: bool = False
    kept_input: KeptInput = ()
    rejected: bool = False
    hook_refused: bool = False
    launched: str | None = None
    output_file: str | None = None
    is_work: bool = False
    works_request: bool = False
    starts_task: bool = False
    starts_agent: bool = False


@dataclasses.dataclass(frozen=True)
class Row:
    start: int
    length: int
    type: str | None = None
    subtype: str | None = None
    attachment_type: str | None = None
    is_meta: bool = False
    is_compact_summary: bool = False
    origin_kind: str | None = None
    operation: str | None = None
    operation_reason: str | None = None
    hook_event: str | None = None
    carries_result: bool = False
    has_text: bool = False
    surfaces_mid_turn: bool = False
    answers_question: bool = False
    says_on_rejection: bool = False
    opens_turn: bool = False
    requests_matrix: bool = False
    calls_advisor: bool = False
    unparsed: bool = False
    uuid: str | None = None
    timestamp: datetime | None = None
    decision: str | None = None
    notified: str | None = None
    calls: tuple[Call, ...] = ()


def instant(text: str | None) -> datetime | None:
    if text is None:
        return None
    try:
        moment = datetime.fromisoformat(text.replace(utc_marks.ZULU, utc_marks.UTC_OFFSET))
    except ValueError:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone(UTC)


def record_at(record: object) -> datetime | None:
    return instant(json_fields.text(record, protocol.TIMESTAMP))


def kind_of(origin: object) -> str | None:
    return json_fields.text(origin, protocol.ORIGIN_KIND)


def origin_kind(record: dict[str, Any]) -> str | None:
    own = kind_of(record.get(protocol.ORIGIN))
    if own is not None:
        return own
    return kind_of(attachment_of(record).get(protocol.ORIGIN))


def tool_use(block: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
    name = tool_name(block)
    raw = block.get(protocol.TOOL_INPUT_FIELD)
    given = raw if isinstance(raw, dict) else {}
    form = artifact_db_calls.artifact_form(name, given)
    return (name, given) if form is None else form


def kept_input(given: dict[str, Any]) -> KeptInput:
    return tuple(
        (key, json.dumps(given[key], separators=json_fields.COMPACT_SEPARATORS, ensure_ascii=False))
        for key in KEPT_INPUT_KEYS
        if key in given
    )


def first_match(pattern: re.Pattern[str], text: str | None) -> str | None:
    found = pattern.search(text) if text is not None else None
    return found.group(FOUND_GROUP) if found else None


@dataclasses.dataclass(frozen=True)
class Launch:
    work: str | None = None
    written: str | None = None
    agent: bool = False


def launched_work(text: str | None, tool_use_result: object) -> Launch:
    result = tool_use_result if isinstance(tool_use_result, dict) else {}
    task_id = json_fields.text(result, protocol.BACKGROUND_TASK_ID)
    written = first_match(RE_OUTPUT_FILE, text)
    agent_id = json_fields.text(result, protocol.RESULT_AGENT_ID)
    launched_agent = result.get(protocol.IS_ASYNC) or result.get(protocol.RESULT_STATUS) == protocol.ASYNC_LAUNCHED
    if task_id is None and agent_id is not None and launched_agent:
        recorded = json_fields.text(result, protocol.OUTPUT_FILE)
        return Launch(agent_id, recorded if recorded is not None and recorded.strip() else None, agent=True)
    resumed = json_fields.text(result, protocol.RESUMED_AGENT_ID)
    if task_id is None and resumed is not None:
        return Launch(resumed, agent=True)
    return Launch(task_id or first_match(RE_LAUNCHED_TASK, text), written)


def is_rejection(text: str | None) -> bool:
    return text is not None and text.lstrip().removeprefix(protocol.ERROR_LEAD).startswith(protocol.REJECTION_SENTENCE)


def said_in_rejection(text: str) -> str:
    return plain_words.before_last(plain_words.after(text, protocol.REJECTION_SAID), protocol.REJECTION_NOTE).strip()


def rejection_in_result(result: object) -> str | None:
    if not isinstance(result, str) or not result.startswith(protocol.REJECTION_RESULT):
        return None
    if protocol.REJECTION_SAID not in result:
        return None
    return said_in_rejection(result) or None


def rejection_said(record: dict[str, Any]) -> str | None:
    if record.get(protocol.TYPE) != protocol.USER:
        return None
    return rejection_in_result(record.get(protocol.TOOL_USE_RESULT))


def hook_refusal(block: dict[str, Any]) -> re.Match[str] | None:
    text = artifact_db_calls.result_text(block)
    if text is None or not failed(block):
        return None
    return RE_HOOK_REFUSAL.match(text)


def result_call(block: dict[str, Any], found: str, tool_use_result: object) -> Call:
    text = artifact_db_calls.result_text(block)
    is_error = failed(block)
    launch = launched_work(text, tool_use_result)
    refused = hook_refusal(block) is not None
    starts = launch.work is not None and not refused
    return Call(
        found,
        CallRole.RESULT,
        is_error=is_error,
        rejected=is_error and is_rejection(text),
        hook_refused=refused,
        launched=launch.work,
        output_file=launch.written,
        starts_task=starts and not launch.agent,
        starts_agent=starts and launch.agent,
    )


def block_call(block: object, tool_use_result: object = None) -> Call | None:
    if not isinstance(block, dict):
        return None
    used, answered = use_id(block), result_id(block)
    if used is not None:
        name, given = tool_use(block)
        working = tool_work.call_is_work(name, given)
        return Call(
            used,
            CallRole.USE,
            name,
            kept_input=kept_input(given),
            is_work=working,
            works_request=working and name not in tool_work.ARTIFACT_TOOLS,
        )
    return None if answered is None else result_call(block, answered, tool_use_result)


def content_of(record: dict[str, Any]) -> object:
    return json_fields.mapping(record, protocol.MESSAGE).get(protocol.CONTENT)


def message_role(record: dict[str, Any]) -> str | None:
    return json_fields.text(record.get(protocol.MESSAGE), protocol.ROLE)


def attachment_of(record: object) -> dict[str, Any]:
    return json_fields.mapping(record, protocol.ATTACHMENT)


def attachment_prompt(record: dict[str, Any]) -> str | None:
    return json_fields.text(attachment_of(record), protocol.PROMPT)


def blocks_of(record: dict[str, Any]) -> list[dict[str, Any]]:
    content = content_of(record)
    return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []


def blocks_typed(record: dict[str, Any], kind: str) -> list[dict[str, Any]]:
    return [block for block in blocks_of(record) if json_fields.text(block, protocol.TYPE) == kind]


def tool_uses(record: dict[str, Any]) -> list[dict[str, Any]]:
    return blocks_typed(record, protocol.TOOL_USE)


def tool_results(record: dict[str, Any]) -> list[dict[str, Any]]:
    return blocks_typed(record, protocol.TOOL_RESULT)


def is_tool_use(block: object) -> TypeGuard[dict[str, Any]]:
    return json_fields.text(block, protocol.TYPE) == protocol.TOOL_USE


def is_tool_result(block: object) -> TypeGuard[dict[str, Any]]:
    return json_fields.text(block, protocol.TYPE) == protocol.TOOL_RESULT


def use_id(block: dict[str, Any]) -> str | None:
    return json_fields.text(block, protocol.BLOCK_ID) if is_tool_use(block) else None


def tool_name(block: dict[str, Any]) -> str | None:
    return json_fields.text(block, protocol.TOOL_NAME_FIELD)


def result_id(block: dict[str, Any]) -> str | None:
    return json_fields.text(block, protocol.TOOL_USE_ID) if is_tool_result(block) else None


def failed(block: dict[str, Any]) -> bool:
    return bool(block.get(protocol.IS_ERROR))


def content_texts(content: object) -> list[str]:
    if isinstance(content, str):
        return [content]
    parts = content if isinstance(content, list) else []
    return [
        text
        for part in parts
        if json_fields.text(part, protocol.TYPE) == protocol.TEXT
        and (text := json_fields.text(part, protocol.TEXT)) is not None
    ]


def message_texts(record: dict[str, Any]) -> list[str]:
    return content_texts(content_of(record))


def queued_command(record: dict[str, Any]) -> dict[str, Any] | None:
    attachment = attachment_of(record)
    return attachment if attachment.get(protocol.TYPE) == protocol.QUEUED_COMMAND else None


def source_uuid(record: dict[str, Any]) -> str | None:
    return json_fields.text(attachment_of(record), protocol.SOURCE_UUID)


def content_text(content: object) -> str:
    return text_lines.LINE_END.join(content_texts(content))


def message_text(record: dict[str, Any]) -> str:
    return content_text(content_of(record))


def calls_of(record: dict[str, Any]) -> tuple[Call, ...]:
    tool_use_result = record.get(protocol.TOOL_USE_RESULT)
    found = (block_call(block, tool_use_result) for block in blocks_of(record))
    quoted = record.get(protocol.TYPE) == protocol.USER
    return tuple(call for call in found if call is not None and not (quoted and call.role == CallRole.USE))


def notified_tasks(record: dict[str, Any], line: bytes) -> str | None:
    texts = (record.get(protocol.CONTENT), attachment_prompt(record), content_of(record))
    notice = origin_kind(record) == protocol.TASK_NOTIFICATION or any(
        isinstance(text, str) and text.lstrip().startswith(protocol.NOTIFICATION_OPEN) for text in texts
    )
    if not notice:
        return None
    text = line.decode(text_lines.UTF8, errors=text_lines.REPLACE)
    still_running = {task.strip() for task in RE_RUNNING_TASK.findall(text)}
    tasks = [task.strip() for task in RE_TASK_ID.findall(text) if task.strip() not in still_running]
    return TASK_JOIN.join(tasks) if tasks else None


def recorded_decision(record: dict[str, Any]) -> str | None:
    return json_fields.text(record.get(protocol.PERMISSION_DECISION), protocol.DECISION)


def carries_text(record: dict[str, Any]) -> bool:
    return bool(blocks_typed(record, protocol.TEXT))


def is_advisor_call(block: object) -> bool:
    return (
        json_fields.text(block, protocol.TYPE) == protocol.SERVER_TOOL_USE
        and json_fields.text(block, protocol.TOOL_NAME_FIELD) == protocol.ADVISOR_TOOL
    )


def calls_advisor(record: dict[str, Any]) -> bool:
    return any(is_advisor_call(block) for block in blocks_of(record))


def response_id(record: dict[str, Any]) -> str | None:
    return json_fields.text(json_fields.mapping(record, protocol.MESSAGE), protocol.BLOCK_ID)


def texts_before_advisor(record: dict[str, Any]) -> list[str]:
    texts: list[str] = []
    for block in blocks_of(record):
        if is_advisor_call(block):
            break
        if json_fields.text(block, protocol.TYPE) == protocol.TEXT and (text := json_fields.text(block, protocol.TEXT)):
            texts.append(text)
    return texts


def mid_turn_texts(record: dict[str, Any]) -> list[str]:
    if message_role(record) != protocol.USER:
        return []
    return [
        text.removeprefix(protocol.MID_TURN_PREFIX).partition(protocol.MID_TURN_SUFFIX)[0].strip()
        for text in message_texts(record)
        if text.startswith(protocol.MID_TURN_PREFIX)
    ]


def surfaces_mid_turn(record: dict[str, Any]) -> bool:
    return bool(mid_turn_texts(record))


def question_answers(record: dict[str, Any]) -> dict[str, Any] | None:
    result = record.get(protocol.TOOL_USE_RESULT) if record.get(protocol.TYPE) == protocol.USER else None
    if not isinstance(result, dict) or not isinstance(result.get(protocol.QUESTION_PROMPTS), list):
        return None
    return json_fields.mapping(result, protocol.QUESTION_ANSWERS)


def answers_question(record: dict[str, Any]) -> bool:
    return question_answers(record) is not None


def opens_turn(record: dict[str, Any]) -> bool:
    if json_fields.text(record, protocol.TYPE) != protocol.USER:
        return False
    if record.get(protocol.IS_META) and origin_kind(record) is None:
        return False
    return not carries_result(blocks_of(record))


def carries_result(blocks: list[dict[str, Any]]) -> bool:
    return any(is_tool_result(block) for block in blocks)


@dataclasses.dataclass(frozen=True)
class Request:
    at: datetime | None = None
    resending: bool = False


NO_REQUEST = Request()


def row_of(line: bytes, start: int) -> Row:
    return request_stamped(line, start, NO_REQUEST)[0]


def main_request(record: dict[str, Any]) -> bool:
    return (
        record.get(protocol.TYPE) == protocol.API_REQUEST
        and json_fields.text(record, protocol.QUERY_SOURCE) == protocol.MAIN_THREAD_QUERY
    )


def opens_resend(row: Row) -> bool:
    return row.type == protocol.API_REQUEST_SHAPE or row.subtype == protocol.COMPACT_BOUNDARY


def blob_row(row: Row, request: Request) -> Row:
    stamped = row if row.timestamp is not None else copy.replace(row, timestamp=request.at)
    return copy.replace(stamped, calls=()) if request.resending else stamped


def parsed(line: bytes | str) -> dict[str, Any] | None:
    try:
        record = json.loads(line)
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def request_stamped(line: bytes, start: int, request: Request) -> tuple[Row, Request]:
    record = parsed(line)
    if record is None:
        return Row(start, len(line), unparsed=bool(line.strip())), request
    row = record_row(record, line, start)
    if main_request(record):
        return row, Request(row.timestamp)
    if opens_resend(row):
        return row, copy.replace(request, resending=True)
    if row.type == protocol.API_REQUEST_BLOB:
        return blob_row(row, request), request
    return row, request


def record_row(record: dict[str, Any], line: bytes, start: int) -> Row:
    attachment = attachment_of(record)
    return Row(
        start=start,
        length=len(line),
        type=json_fields.text(record, protocol.TYPE),
        subtype=json_fields.text(record, protocol.SUBTYPE),
        attachment_type=json_fields.text(attachment, protocol.TYPE),
        is_meta=record.get(protocol.IS_META) is True,
        is_compact_summary=record.get(protocol.IS_COMPACT_SUMMARY) is True,
        origin_kind=origin_kind(record),
        operation=json_fields.text(record, protocol.OPERATION),
        operation_reason=json_fields.text(record, protocol.OPERATION_REASON),
        hook_event=json_fields.text(attachment, protocol.HOOK_EVENT),
        carries_result=carries_result(blocks_of(record)),
        has_text=carries_text(record),
        surfaces_mid_turn=surfaces_mid_turn(record),
        answers_question=answers_question(record),
        says_on_rejection=rejection_said(record) is not None,
        opens_turn=opens_turn(record),
        requests_matrix=MATRIX_REQUEST_BYTES in line
        and json_fields.text(record, protocol.TYPE) in MATRIX_REQUEST_TYPES,
        calls_advisor=calls_advisor(record),
        uuid=json_fields.text(record, protocol.UUID),
        timestamp=record_at(record),
        decision=recorded_decision(record),
        notified=notified_tasks(record, line),
        calls=calls_of(record),
    )
