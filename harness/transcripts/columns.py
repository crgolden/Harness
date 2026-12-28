import base64
import copy
import dataclasses
import enum
import functools
import json
import os
import string
import types
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, NamedTuple, TypeGuard

from harness.shared import (
    artifact_db_calls,
    hook_marks,
    json_fields,
    plain_words,
    sha256_digest,
    stop_tokens,
    text_lines,
    tool_work,
    utc_marks,
)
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
TARGET_PATH_KEYS = (protocol.FILE_PATH, protocol.NOTEBOOK_PATH)
type KeptInput = tuple[tuple[str, str], ...]
TASK_ID_OPEN, TASK_ID_CLOSE = protocol.NOTIFICATION_TASK_ID.split("{}")
RUNNING_MARK = protocol.opening(protocol.STATUS_TAG) + protocol.TASK_RUNNING
LAUNCH_OPEN, LAUNCH_BETWEEN, *_ = protocol.BACKGROUND_LAUNCH_TEXT.split("{}")
HOOK_REFUSAL_OPEN = protocol.PRE_TOOL_USE + protocol.EVENT_SEPARATOR
MATRIX_REQUEST_BYTES = hook_marks.MATRIX_REQUEST_WORDS.encode()
MATRIX_REQUEST_TYPES = frozenset({protocol.USER, protocol.ATTACHMENT, protocol.QUEUE_OPERATION})
DELIVERING_TYPES = frozenset({protocol.USER, protocol.ATTACHMENT})
TASK_JOIN = "\n"
LAUNCH_ID_KEYS = (protocol.BACKGROUND_TASK_ID, protocol.RESULT_AGENT_ID, protocol.RESUMED_AGENT_ID)


class Call(NamedTuple):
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


class PeerBlock(NamedTuple):
    address: str | None
    body: str | None
    command: str | None
    echo_of: str | None


@dataclasses.dataclass(frozen=True)
class Row:
    start: int
    length: int
    record: dict[str, Any] | None = dataclasses.field(hash=False, repr=False)
    line: bytes = dataclasses.field(repr=False)
    unparsed: bool = False
    borrowed: datetime | None = None
    resent: bool = False

    def text_of(self, field: str) -> str | None:
        return None if self.record is None else json_fields.text(self.record, field)

    def attachment_text(self, field: str) -> str | None:
        return None if self.record is None else json_fields.text(attachment_of(self.record), field)

    def judged(self, rule: Callable[[dict[str, Any]], bool]) -> bool:
        return self.record is not None and rule(self.record)

    @functools.cached_property
    def type(self) -> str | None:
        return self.text_of(protocol.TYPE)

    @functools.cached_property
    def subtype(self) -> str | None:
        return self.text_of(protocol.SUBTYPE)

    @functools.cached_property
    def attachment_type(self) -> str | None:
        return self.attachment_text(protocol.TYPE)

    @functools.cached_property
    def is_meta(self) -> bool:
        return self.record is not None and self.record.get(protocol.IS_META) is True

    @functools.cached_property
    def is_compact_summary(self) -> bool:
        return self.record is not None and self.record.get(protocol.IS_COMPACT_SUMMARY) is True

    @functools.cached_property
    def origin_kind(self) -> str | None:
        return None if self.record is None else origin_kind(self.record)

    @functools.cached_property
    def operation(self) -> str | None:
        return self.text_of(protocol.OPERATION)

    @functools.cached_property
    def operation_reason(self) -> str | None:
        return self.text_of(protocol.OPERATION_REASON)

    @functools.cached_property
    def hook_event(self) -> str | None:
        return self.attachment_text(protocol.HOOK_EVENT)

    @functools.cached_property
    def carries_result(self) -> bool:
        return self.record is not None and carries_result(blocks_of(self.record))

    @functools.cached_property
    def has_text(self) -> bool:
        return self.judged(carries_text)

    @functools.cached_property
    def user_text(self) -> bool:
        return self.judged(user_text)

    @functools.cached_property
    def carries_rider(self) -> bool:
        return self.judged(carries_rider)

    @functools.cached_property
    def gives_stop_feedback(self) -> bool:
        return self.record is not None and feedback_text(self.record) is not None

    @functools.cached_property
    def clears_goal(self) -> bool:
        return self.judged(clears_goal)

    @functools.cached_property
    def surfaces_mid_turn(self) -> bool:
        return self.judged(surfaces_mid_turn)

    @functools.cached_property
    def answers_question(self) -> bool:
        return self.judged(answers_question)

    @functools.cached_property
    def says_on_rejection(self) -> bool:
        return self.record is not None and rejection_said(self.record) is not None

    @functools.cached_property
    def opens_turn(self) -> bool:
        return self.judged(opens_turn)

    @functools.cached_property
    def requests_matrix(self) -> bool:
        return MATRIX_REQUEST_BYTES in self.line and self.type in MATRIX_REQUEST_TYPES

    @functools.cached_property
    def pins_goal(self) -> bool:
        return self.judged(pins_goal)

    @functools.cached_property
    def decides_goal(self) -> bool:
        return self.judged(decides_goal)

    @functools.cached_property
    def starts_turn(self) -> bool:
        return self.judged(starts_turn)

    @functools.cached_property
    def makes_a_call(self) -> bool:
        return self.judged(calls_tools)

    @functools.cached_property
    def shows_words(self) -> bool:
        return self.judged(shows_words)

    @functools.cached_property
    def opens_with_origin(self) -> bool:
        return self.judged(opens_with_origin)

    @functools.cached_property
    def opens_any_turn(self) -> bool:
        return self.judged(opens_any_turn)

    @functools.cached_property
    def ends_operator_turn(self) -> bool:
        return self.judged(ends_operator_turn)

    @functools.cached_property
    def gives_prose(self) -> bool:
        return self.judged(gives_prose)

    @functools.cached_property
    def operator_wrote(self) -> bool:
        return self.judged(operator_wrote)

    @functools.cached_property
    def takes_input(self) -> bool:
        return self.judged(took_input)

    @functools.cached_property
    def main_request(self) -> bool:
        return self.judged(main_request)

    @functools.cached_property
    def uuid(self) -> str | None:
        return self.text_of(protocol.UUID)

    @functools.cached_property
    def timestamp(self) -> datetime | None:
        own = None if self.record is None else record_at(self.record)
        return own if own is not None else self.borrowed

    @functools.cached_property
    def decision(self) -> str | None:
        return None if self.record is None else recorded_decision(self.record)

    @functools.cached_property
    def notified(self) -> str | None:
        return None if self.record is None else notified_tasks(self.record, self.line)

    @functools.cached_property
    def calls(self) -> tuple[Call, ...]:
        return () if self.record is None or self.resent else calls_of(self.record)


LEAD_CHARS = 256
KIND_MARK = ","
STRING_CONTENT_ORDINAL = -1
STRING_CONTENT_KIND = "string"
STAMP_PRECISION = "microseconds"


class NativeBlock(NamedTuple):
    ordinal: int
    kind: str | None = None
    tool_use_id: str | None = None
    name: str | None = None
    is_error: bool = False
    target: str | None = None
    lead: str | None = None
    target_name: str | None = None


class DocKind(enum.StrEnum):
    WRITE = "write"
    READ = "read"
    FOUND = "found"
    PUBLISH = "publish"
    PUBLISHED = "published"
    RESULT = "result"


class NativeTask(NamedTuple):
    task: str
    tool_use_id: str
    output_file: str | None
    agent: bool


USE_DOC_KINDS = frozenset({DocKind.WRITE, DocKind.READ, DocKind.PUBLISH})
FIRST_ENTRY = 0
DOCUMENT_MARK = protocol.TAG_OPEN + protocol.DB_DOCUMENT_TAG


class NativeDoc(NamedTuple):
    ordinal: int
    entry: int
    tool_use_id: str | None
    kind: str
    action: str | None = None
    op: str | None = None
    page: str | None = None
    collection: str | None = None
    doc: str | None = None
    version: str | None = None
    data: str | None = None
    target: str | None = None
    is_error: bool | None = None
    fields: tuple[str, ...] = ()


def canonical(data: object) -> str:
    return json.dumps(data, sort_keys=True, separators=json_fields.COMPACT_SEPARATORS, ensure_ascii=False)


def version_of(text: str | None) -> str | None:
    return None if text is None else sha256_digest.hex_of(text.encode(text_lines.UTF8))


def written_fields(given: object, replaced: str | None) -> tuple[str, ...]:
    if isinstance(given, dict):
        return tuple(sorted(given))
    return (replaced,) if replaced else ()


def written_doc(
    ordinal: int, entry: int, identifier: str | None, call: tuple[str | None, str | None], found: dict[str, Any]
) -> NativeDoc:
    action, page = call
    given = found.get(protocol.DOCUMENT_DATA)
    data = canonical(given) if isinstance(given, dict) else None
    return NativeDoc(
        ordinal,
        entry,
        identifier,
        DocKind.WRITE,
        action,
        json_fields.text(found, protocol.WRITE_OP),
        page,
        json_fields.text(found, protocol.COLLECTION),
        json_fields.text(found, protocol.DOC_ID),
        version_of(data),
        data,
        fields=written_fields(given, json_fields.text(found, protocol.ARTIFACT_FIELD)),
    )


def use_docs(ordinal: int, block: dict[str, Any]) -> list[NativeDoc]:
    name, given = tool_use(block)
    identifier = use_id(block)
    action = json_fields.text(given, protocol.ACTION)
    page = artifact_db_calls.page_key(given.get(protocol.ARTIFACT_URL))
    if name == protocol.ARTIFACT:
        target = input_target(given)
        return [NativeDoc(ordinal, FIRST_ENTRY, identifier, DocKind.PUBLISH, action, page=page, target=target)]
    if name != protocol.ARTIFACT_DATA:
        return []
    if action in artifact_db_calls.READ_ACTIONS.values():
        collection, doc = json_fields.text(given, protocol.COLLECTION), json_fields.text(given, protocol.DOC_ID)
        return [
            NativeDoc(ordinal, FIRST_ENTRY, identifier, DocKind.READ, action, page=page, collection=collection, doc=doc)
        ]
    entries = artifact_db_calls.write_entries(given)
    return [written_doc(ordinal, entry, identifier, (action, page), found) for entry, found in enumerate(entries)]


def result_docs(ordinal: int, block: dict[str, Any]) -> list[NativeDoc]:
    text = artifact_db_calls.result_text(block)
    identifier = result_id(block)
    if identifier is None:
        return []
    unnumbered = NativeDoc(ordinal, FIRST_ENTRY, identifier, DocKind.RESULT, is_error=failed(block))
    found = [unnumbered, copy.replace(unnumbered, kind=DocKind.PUBLISHED)]
    if text is not None and DOCUMENT_MARK in text:
        for doc, given in artifact_db_calls.document_pairs(block):
            data = canonical(given)
            found.append(copy.replace(unnumbered, kind=DocKind.FOUND, doc=doc, version=version_of(data), data=data))
    if text is not None and protocol.ARTIFACT_HOST in text:
        found.extend(
            copy.replace(unnumbered, kind=DocKind.PUBLISHED, page=artifact_db_calls.page_key(url))
            for url in dict.fromkeys(artifact_db_calls.RE_ARTIFACT_URL.findall(text))
        )
    return [copy.replace(doc, entry=entry) for entry, doc in enumerate(found)]


def record_docs(record: dict[str, Any]) -> tuple[NativeDoc, ...]:
    kind = json_fields.text(record, protocol.TYPE)
    found: list[NativeDoc] = []
    for ordinal, block in enumerate(blocks_of(record)):
        if kind == protocol.ASSISTANT and is_tool_use(block):
            found.extend(use_docs(ordinal, block))
        elif kind == protocol.USER and is_tool_result(block):
            found.extend(result_docs(ordinal, block))
    return tuple(found)


APPENDED = "appended"
APPENDED_FIELD = types.MappingProxyType({APPENDED: True})


@dataclasses.dataclass(frozen=True)
class Native:
    type: str | None = None
    subtype: str | None = None
    attachment_type: str | None = None
    origin_kind: str | None = None
    operation: str | None = None
    operation_reason: str | None = None
    hook_event: str | None = None
    query_source: str | None = None
    is_meta: bool = False
    is_compact_summary: bool = False
    goal_sentinel: bool = False
    goal_condition: str | None = None
    goal_met: bool | None = None
    uuid: str | None = None
    command_uuid: str | None = None
    source_uuid: str | None = None
    timestamp: str | None = None
    launch_id: str | None = None
    kinds: str = KIND_MARK + KIND_MARK
    content_lead: str | None = None
    prompt_lead: str | None = None
    result_lead: str | None = None
    content: str | None = dataclasses.field(default=None, metadata=APPENDED_FIELD)
    said: str | None = dataclasses.field(default=None, metadata=APPENDED_FIELD)
    blocks: tuple[NativeBlock, ...] = dataclasses.field(default=(), metadata=APPENDED_FIELD)
    deliveries: tuple[str, ...] = dataclasses.field(default=(), metadata=APPENDED_FIELD)
    docs: tuple[NativeDoc, ...] = dataclasses.field(default=(), metadata=APPENDED_FIELD)
    tasks: tuple[NativeTask, ...] = dataclasses.field(default=(), metadata=APPENDED_FIELD)


def record_column(field: dataclasses.Field[object]) -> bool:
    return not field.metadata.get(APPENDED, False)


UNPARSED_NATIVE = Native()


LAUNCH_HOLDERS = frozenset({protocol.USER, protocol.API_REQUEST_BLOB})


def native_tasks(record: dict[str, Any]) -> tuple[NativeTask, ...]:
    if record.get(protocol.TYPE) not in LAUNCH_HOLDERS:
        return ()
    return tuple(
        NativeTask(call.launched, call.tool_use_id, call.output_file, call.starts_agent)
        for call in calls_of(record)
        if call.role == CallRole.RESULT and call.launched and (call.starts_task or call.starts_agent)
    )


def notice_tasks(notified: str | None) -> tuple[str, ...]:
    return () if notified is None else tuple(task for task in notified.split(TASK_JOIN) if task)


def lead_of(text: object) -> str | None:
    if not isinstance(text, str):
        return None
    return text.lstrip()[:LEAD_CHARS] or None


def kind_term(kind: str) -> str:
    return KIND_MARK + kind + KIND_MARK


def content_kind(block: NativeBlock) -> str | None:
    return STRING_CONTENT_KIND if block.ordinal == STRING_CONTENT_ORDINAL else block.kind


def kinds_of(blocks: tuple[NativeBlock, ...]) -> str:
    kinds = sorted({kind for block in blocks if (kind := content_kind(block)) is not None})
    return KIND_MARK + KIND_MARK.join(kinds) + KIND_MARK


def spelled_path(path: str) -> str:
    return os.path.normcase(os.path.normpath(path.strip()))


def spelled_name(path: str) -> str:
    return os.path.basename(spelled_path(path))


def named_path(held: Mapping[str, Any]) -> str | None:
    for key in TARGET_PATH_KEYS:
        path = held.get(key)
        if isinstance(path, str) and path.strip():
            return path
    return None


def input_path(held: Mapping[str, Any]) -> str | None:
    path = named_path(held)
    return None if path is None else spelled_path(path)


def input_target(held: dict[str, Any]) -> str | None:
    for key in (protocol.SEND_TO, protocol.TASK_ID):
        named = held.get(key)
        if isinstance(named, str) and named.strip():
            return named.strip()
    return input_path(held)


def spoken_key(text: str) -> str:
    return plain_words.spaced(text.lower())


def block_target(name: str | None, held: dict[str, Any]) -> str | None:
    message = held.get(protocol.MESSAGE)
    if name == protocol.PUSH_NOTIFICATION and isinstance(message, str) and message.strip():
        return spoken_key(message)
    return input_target(held)


def native_block(ordinal: int, block: dict[str, Any]) -> NativeBlock:
    kind = json_fields.text(block, protocol.TYPE)
    _, held = tool_use(block)
    text = artifact_db_calls.result_text(block) if kind == protocol.TOOL_RESULT else block.get(protocol.TEXT)
    path = input_path(held)
    name = tool_name(block)
    return NativeBlock(
        ordinal,
        kind,
        use_id(block) or result_id(block),
        name,
        failed(block),
        block_target(name, held),
        lead_of(text),
        target_name=None if path is None else os.path.basename(path),
    )


def native_blocks(record: dict[str, Any]) -> tuple[NativeBlock, ...]:
    content = content_of(record)
    if isinstance(content, str):
        return (NativeBlock(STRING_CONTENT_ORDINAL, protocol.TEXT, lead=lead_of(content)),)
    return tuple(native_block(ordinal, block) for ordinal, block in enumerate(blocks_of(record)))


def launch_id(record: dict[str, Any]) -> str | None:
    result = json_fields.mapping(record, protocol.TOOL_USE_RESULT)
    found = (json_fields.text(result, key) for key in LAUNCH_ID_KEYS)
    return next((value for value in found if value is not None), None)


def native_of(record: dict[str, Any]) -> Native:
    attachment = attachment_of(record)
    blocks = native_blocks(record)
    stamp = record_at(record)
    content = record.get(protocol.CONTENT)
    return Native(
        type=json_fields.text(record, protocol.TYPE),
        subtype=json_fields.text(record, protocol.SUBTYPE),
        attachment_type=json_fields.text(attachment, protocol.TYPE),
        origin_kind=origin_kind(record),
        operation=json_fields.text(record, protocol.OPERATION),
        operation_reason=json_fields.text(record, protocol.OPERATION_REASON),
        hook_event=json_fields.text(attachment, protocol.HOOK_EVENT),
        query_source=json_fields.text(record, protocol.QUERY_SOURCE),
        is_meta=record.get(protocol.IS_META) is True,
        is_compact_summary=record.get(protocol.IS_COMPACT_SUMMARY) is True,
        goal_sentinel=attachment.get(protocol.GOAL_SENTINEL) is True,
        goal_condition=goal_condition(record),
        goal_met=goal_met(record),
        uuid=json_fields.text(record, protocol.UUID),
        command_uuid=command_uuid(record),
        source_uuid=source_uuid(record),
        timestamp=None if stamp is None else stamp_text(stamp),
        launch_id=launch_id(record),
        kinds=kinds_of(blocks),
        content_lead=lead_of(content),
        prompt_lead=lead_of(attachment.get(protocol.PROMPT)),
        result_lead=lead_of(record.get(protocol.TOOL_USE_RESULT)),
        content=content if isinstance(content, str) else None,
        said=plain_content(record) if record.get(protocol.TYPE) in DELIVERING_TYPES else None,
        blocks=blocks,
        deliveries=tuple(address for text in delivered_texts(record) for address, _, _ in peer_block_texts(text)),
        docs=record_docs(record),
        tasks=native_tasks(record),
    )


def stamp_text(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat(timespec=STAMP_PRECISION)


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


def written_output(text: str | None) -> str | None:
    at = -1 if text is None else text.find(protocol.OUTPUT_WRITTEN)
    while text is not None and at >= 0:
        start = at + len(protocol.OUTPUT_WRITTEN)
        end = text.find(protocol.OUTPUT_SUFFIX, start + 1)
        if end >= 0 and text.find(text_lines.LINE_END, start, end) < 0:
            return text[start : end + len(protocol.OUTPUT_SUFFIX)]
        at = text.find(protocol.OUTPUT_WRITTEN, at + 1)
    return None


class Launch(NamedTuple):
    work: str | None = None
    written: str | None = None
    agent: bool = False


def launched_work(text: str | None, tool_use_result: object) -> Launch:
    result = tool_use_result if isinstance(tool_use_result, dict) else {}
    task_id = json_fields.text(result, protocol.BACKGROUND_TASK_ID)
    written = written_output(text)
    agent_id = json_fields.text(result, protocol.RESULT_AGENT_ID)
    launched_agent = result.get(protocol.IS_ASYNC) or result.get(protocol.RESULT_STATUS) == protocol.ASYNC_LAUNCHED
    if task_id is None and agent_id is not None and launched_agent:
        recorded = json_fields.text(result, protocol.OUTPUT_FILE)
        return Launch(agent_id, recorded if recorded is not None and recorded.strip() else None, agent=True)
    resumed = json_fields.text(result, protocol.RESUMED_AGENT_ID)
    if task_id is None and resumed is not None:
        return Launch(resumed, agent=True)
    return Launch(task_id or announced_task(text), written)


def announced_task(text: str | None) -> str | None:
    if text is None:
        return None
    opened = text.lstrip()
    if not opened.startswith(LAUNCH_OPEN):
        return None
    task, between, _ = opened.removeprefix(LAUNCH_OPEN).partition(LAUNCH_BETWEEN)
    return task if between and task else None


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


class HookRefusal(NamedTuple):
    tool: str
    reason: str


def is_word(text: str) -> bool:
    return bool(text) and all(character.isalnum() or character == WORD_UNDERSCORE for character in text)


def hook_refusal(block: dict[str, Any]) -> HookRefusal | None:
    text = artifact_db_calls.result_text(block)
    rest = None if text is None or not failed(block) else opening_rest(text, HOOK_REFUSAL_OPEN)
    if rest is None:
        return None
    tool, found, reason = rest.partition(protocol.HOOK_ERROR)
    return HookRefusal(tool, reason.lstrip()) if found and is_word(tool) else None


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


def command_uuid(record: dict[str, Any]) -> str | None:
    return json_fields.text(record, protocol.COMMAND_UUID)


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
    still_running = {task.strip() for task in running_task_ids(text)}
    tasks = [task.strip() for task in task_ids(text) if task.strip() not in still_running]
    return TASK_JOIN.join(tasks) if tasks else None


def tagged_task(text: str, at: int) -> tuple[str, int] | None:
    start = at + len(TASK_ID_OPEN)
    end = text.find(protocol.TAG_OPEN, start)
    if end <= start or not text.startswith(TASK_ID_CLOSE, end):
        return None
    return text[start:end], end + len(TASK_ID_CLOSE)


def tag_end(_text: str, end: int) -> int | None:
    return end


def running_end(text: str, end: int) -> int | None:
    mark = text.find(RUNNING_MARK, end)
    if mark < 0 or text.find(text_lines.LINE_END, end, mark) >= 0:
        return None
    return mark + len(RUNNING_MARK)


def scanned_tasks(text: str, ends: Callable[[str, int], int | None]) -> list[str]:
    found: list[str] = []
    at = text.find(TASK_ID_OPEN)
    while at >= 0:
        tagged = tagged_task(text, at)
        end = None if tagged is None else ends(text, tagged[1])
        if tagged is None or end is None:
            at = text.find(TASK_ID_OPEN, at + 1)
            continue
        found.append(tagged[0])
        at = text.find(TASK_ID_OPEN, end)
    return found


def task_ids(text: str) -> list[str]:
    return scanned_tasks(text, tag_end)


def running_task_ids(text: str) -> list[str]:
    return scanned_tasks(text, running_end)


def recorded_decision(record: dict[str, Any]) -> str | None:
    return json_fields.text(record.get(protocol.PERMISSION_DECISION), protocol.DECISION)


def carries_text(record: dict[str, Any]) -> bool:
    return bool(blocks_typed(record, protocol.TEXT))


def user_text(record: dict[str, Any]) -> bool:
    return record.get(protocol.TYPE) == protocol.USER and carries_text(record)


def carries_rider(record: dict[str, Any]) -> bool:
    return user_text(record) and carries_result(blocks_of(record))


def mid_turn_texts(record: dict[str, Any]) -> list[str]:
    if record.get(protocol.TYPE) != protocol.API_REQUEST_BLOB or message_role(record) != protocol.USER:
        return []
    return [
        text.removeprefix(protocol.MID_TURN_PREFIX).partition(protocol.MID_TURN_SUFFIX)[0].strip()
        for text in message_texts(record)
        if text.startswith(protocol.MID_TURN_PREFIX)
    ]


def surfaces_mid_turn(record: dict[str, Any]) -> bool:
    return bool(mid_turn_texts(record))


WORD_UNDERSCORE = "_"


def opening_rest(text: str, opening: str) -> str | None:
    stripped = text.lstrip()
    return stripped.removeprefix(opening) if stripped.startswith(opening) else None


def opens_with(text: str, opening: str) -> bool:
    return opening_rest(text, opening) is not None


def stop_gate_written(text: str) -> bool:
    fed = opening_rest(text, protocol.STOP_FEEDBACK_PREFIX)
    return opens_with(text if fed is None else fed, hook_marks.STOP_HOOK_MARK)


def word_ends(rest: str) -> bool:
    following = rest[:1]
    return not (following.isalnum() or following == WORD_UNDERSCORE)


def peer_message_text(text: str) -> bool:
    rest = opening_rest(text, protocol.PEER_MESSAGE_OPEN)
    return rest is not None and word_ends(rest)


def holds_peer_message(text: str) -> bool:
    _, *rests = text.split(protocol.PEER_MESSAGE_OPEN)
    return any(word_ends(rest) for rest in rests)


def system_reminder_text(text: str) -> bool:
    return opens_with(text, protocol.SYSTEM_REMINDER_OPEN)


def harness_written(text: str) -> bool:
    return stop_gate_written(text) or system_reminder_text(text) or peer_message_text(text)


def typed_text(record: dict[str, Any]) -> str | None:
    if record.get(protocol.IS_META) or record.get(protocol.IS_COMPACT_SUMMARY) or origin_kind(record) != protocol.HUMAN:
        return None
    if record.get(protocol.TYPE) == protocol.ATTACHMENT:
        return attachment_prompt(record) if queued_command(record) is not None else None
    if record.get(protocol.TYPE) != protocol.USER:
        return None
    content = content_of(record)
    if isinstance(content, str):
        return content
    blocks = blocks_of(record)
    if carries_result(blocks) or not carries_text(record):
        return None
    return content_text(blocks)


def typed_said(record: dict[str, Any]) -> str | None:
    text = typed_text(record)
    return text if text and not harness_written(text) else None


def absorbed_content(record: dict[str, Any]) -> str | None:
    if (
        record.get(protocol.TYPE) != protocol.QUEUE_OPERATION
        or record.get(protocol.OPERATION) != protocol.REMOVE
        or record.get(protocol.OPERATION_REASON) != protocol.ABSORBED_MID_TURN
    ):
        return None
    return json_fields.text(record, protocol.CONTENT)


def absorbed_said(record: dict[str, Any]) -> str | None:
    content = absorbed_content(record)
    return content if content and not content.startswith(protocol.TAG_OPEN) else None


def surfaced_said(record: dict[str, Any]) -> list[str]:
    return [said for said in mid_turn_texts(record) if said and not said.startswith(protocol.TAG_OPEN)]


def rider_said(record: dict[str, Any]) -> str | None:
    if record.get(protocol.TYPE) != protocol.USER or origin_kind(record) not in (None, protocol.HUMAN):
        return None
    if record.get(protocol.IS_META) or record.get(protocol.IS_COMPACT_SUMMARY):
        return None
    blocks = blocks_of(record)
    if not carries_result(blocks):
        return None
    said = text_lines.LINE_END.join(
        text for text in content_texts(blocks) if not text.startswith(protocol.MID_TURN_PREFIX)
    ).strip()
    if not said or said.startswith(protocol.TAG_OPEN) or harness_written(said):
        return None
    return said


def goal_pinned(text: str | None) -> str | None:
    return stop_tokens.goal_pin(text) if text else None


def pins_goal(record: dict[str, Any]) -> bool:
    return any(goal_pinned(said(record)) for said in (typed_said, rider_said, absorbed_said))


def plain_content(record: dict[str, Any]) -> str | None:
    prompt = attachment_prompt(record)
    if prompt is not None:
        return prompt
    return json_fields.text(json_fields.mapping(record, protocol.MESSAGE), protocol.CONTENT)


def queue_text(text: str | None) -> str | None:
    return None if text is None else protocol.PEER_HOPS.sub(protocol.BEFORE_PEER_HOPS, text)


def goal_status_attachment(record: dict[str, Any]) -> dict[str, Any] | None:
    attachment = attachment_of(record)
    if record.get(protocol.TYPE) != protocol.ATTACHMENT or attachment.get(protocol.TYPE) != protocol.GOAL_STATUS:
        return None
    return attachment


def goal_condition(record: dict[str, Any]) -> str | None:
    attachment = goal_status_attachment(record)
    condition = None if attachment is None else json_fields.text(attachment, protocol.GOAL_CONDITION)
    return condition.strip() if condition and condition.strip() else None


def goal_met(record: dict[str, Any]) -> bool | None:
    attachment = goal_status_attachment(record)
    met = None if attachment is None else attachment.get(protocol.GOAL_MET)
    return met if isinstance(met, bool) else None


def decides_goal(record: dict[str, Any]) -> bool:
    attachment = goal_status_attachment(record)
    if attachment is None:
        return False
    met = attachment.get(protocol.GOAL_MET)
    condition = json_fields.text(attachment, protocol.GOAL_CONDITION)
    return met is True or (met is False and condition is not None and bool(condition.strip()))


ATTRIBUTE_OPEN, ATTRIBUTE_CLOSE = protocol.TAG_ATTRIBUTE.split("{}")[1:]
PEER_MESSAGE_CLOSE = protocol.closing(protocol.PEER_MESSAGE_TAG)
type PeerBlockText = tuple[str, str | None, str]


def spaces_end(text: str, at: int) -> int:
    end = at
    while end < len(text) and text[end].isspace():
        end += 1
    return end


def attribute_value(text: str, at: int, name: str) -> tuple[str, int] | None:
    start = spaces_end(text, at)
    opening = name + ATTRIBUTE_OPEN
    if start == at or not text.startswith(opening, start):
        return None
    value_start = start + len(opening)
    value_end = text.find(ATTRIBUTE_CLOSE, value_start)
    return None if value_end < 0 else (text[value_start:value_end], value_end + len(ATTRIBUTE_CLOSE))


def peer_block_at(text: str, at: int) -> tuple[PeerBlockText, int] | None:
    address = attribute_value(text, at + len(protocol.PEER_MESSAGE_OPEN), protocol.PEER_FROM_ATTRIBUTE)
    if address is None or not address[0].strip():
        return None
    named = attribute_value(text, address[1], protocol.PEER_NAME_ATTRIBUTE)
    head_end = text.find(protocol.TAG_CLOSE, address[1] if named is None else named[1])
    body_end = -1 if head_end < 0 else text.find(PEER_MESSAGE_CLOSE, head_end + len(protocol.TAG_CLOSE))
    if body_end < 0:
        return None
    body = text[head_end + len(protocol.TAG_CLOSE) : body_end]
    found = (address[0].strip(), None if named is None else named[0], body.strip())
    return found, body_end + len(PEER_MESSAGE_CLOSE)


def peer_block_texts(text: str) -> list[PeerBlockText]:
    found: list[PeerBlockText] = []
    at = text.find(protocol.PEER_MESSAGE_OPEN)
    while at >= 0:
        block = peer_block_at(text, at)
        if block is None:
            at = text.find(protocol.PEER_MESSAGE_OPEN, at + 1)
            continue
        found.append(block[0])
        at = text.find(protocol.PEER_MESSAGE_OPEN, block[1])
    return found


def absorbed_peer_text(record: dict[str, Any]) -> str | None:
    content = absorbed_content(record)
    return content if content is not None and content.lstrip().startswith(protocol.PEER_MESSAGE_OPEN) else None


def delivered_texts(record: dict[str, Any]) -> list[str]:
    queued = absorbed_peer_text(record)
    if queued is not None:
        return [queued]
    if origin_kind(record) != protocol.PEER:
        return []
    found = [content_of(record), attachment_of(record).get(protocol.PROMPT)]
    return [text for text in found if isinstance(text, str)]


def peer_blocks(record: dict[str, Any]) -> tuple[PeerBlock, ...]:
    absorbed = absorbed_peer_text(record)
    if absorbed is None and origin_kind(record) != protocol.PEER:
        return ()
    command = command_uuid(record) if absorbed is not None else None
    echo_of = source_uuid(record)
    found = tuple(
        PeerBlock(address, body, command, echo_of)
        for text in delivered_texts(record)
        for address, _, body in peer_block_texts(text)
    )
    return found or (PeerBlock(None, None, command, echo_of),)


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


class Request(NamedTuple):
    at: datetime | None = None
    resending: bool = False


def row_of(line: bytes, start: int) -> Row:
    record = parsed(line)
    return Row(start, len(line), record, line, unparsed=record is None and bool(line.strip()))


def main_request(record: dict[str, Any]) -> bool:
    return (
        record.get(protocol.TYPE) == protocol.API_REQUEST
        and json_fields.text(record, protocol.QUERY_SOURCE) == protocol.MAIN_THREAD_QUERY
    )


SIGNATURE_HEAD_CHARS = 64
BASE64_QUANTUM = 4
LABEL_SIZE_AT = 1
LABEL_AT = 2
BEFORE_LAST_BYTE = -1
SIGNATURE_LABEL_BYTES = frozenset((string.ascii_lowercase + WORD_UNDERSCORE).encode())
MACHINE_WAKE_ORIGINS = frozenset({protocol.PEER, protocol.TASK_NOTIFICATION})
NO_INPUT_ORIGINS = (None, protocol.AUTO_CONTINUATION)


def signature_label(signature: object) -> str | None:
    if not isinstance(signature, str) or not signature:
        return None
    head = signature[:SIGNATURE_HEAD_CHARS]
    try:
        raw = base64.b64decode(head[: len(head) - len(head) % BASE64_QUANTUM])
    except ValueError:
        return None
    for position, byte in enumerate(raw[:BEFORE_LAST_BYTE]):
        if byte != protocol.SIGNATURE_LABEL_TAG:
            continue
        size = raw[position + LABEL_SIZE_AT]
        label = raw[position + LABEL_AT : position + LABEL_AT + size]
        if size and len(label) == size and SIGNATURE_LABEL_BYTES.issuperset(label):
            return label.decode()
    return None


def shown_words(block: object) -> str | None:
    kind = json_fields.text(block, protocol.TYPE)
    if kind == protocol.TEXT:
        words = json_fields.text(block, protocol.TEXT)
    elif (
        kind == protocol.THINKING
        and isinstance(block, dict)
        and signature_label(block.get(protocol.SIGNATURE)) == protocol.NARRATION
    ):
        words = json_fields.text(block, protocol.THINKING)
    else:
        return None
    return words.strip() if words and words.strip() else None


def shows_words(record: dict[str, Any]) -> bool:
    return record.get(protocol.TYPE) == protocol.ASSISTANT and any(
        shown_words(block) is not None for block in blocks_of(record)
    )


def calls_tools(record: dict[str, Any]) -> bool:
    return record.get(protocol.TYPE) == protocol.ASSISTANT and bool(tool_uses(record))


def turn_said(record: dict[str, Any]) -> str | None:
    return typed_said(record) or rejection_said(record) or absorbed_said(record) or rider_said(record)


def starts_turn(record: dict[str, Any]) -> bool:
    return record.get(protocol.TYPE) != protocol.ATTACHMENT and turn_said(record) is not None


def opens_with_origin(record: dict[str, Any]) -> bool:
    return opens_turn(record) and origin_kind(record) is not None


def hook_context(record: dict[str, Any], event: str) -> str | None:
    attachment = attachment_of(record)
    if (
        attachment.get(protocol.TYPE) != protocol.HOOK_ADDITIONAL_CONTEXT
        or attachment.get(protocol.HOOK_EVENT) != event
    ):
        return None
    content = attachment.get(protocol.CONTENT)
    parts = content if isinstance(content, list) else [content]
    return text_lines.LINE_END.join(part for part in parts if isinstance(part, str))


def machine_wake(record: dict[str, Any], text: str) -> bool:
    kind = kind_of(record.get(protocol.ORIGIN))
    if kind:
        return kind in MACHINE_WAKE_ORIGINS
    if record.get(protocol.IS_META) is True and opens_with(text, protocol.IDLE_NOTICE):
        return True
    return peer_message_text(text) or opens_with(text, protocol.NOTIFICATION_OPEN)


def starts_woken_turn(record: dict[str, Any]) -> bool:
    content = content_of(record)
    return record.get(protocol.TYPE) == protocol.USER and isinstance(content, str) and machine_wake(record, content)


def opens_any_turn(record: dict[str, Any]) -> bool:
    return origin_kind(record) == protocol.HUMAN or starts_woken_turn(record)


def stop_feedback(text: str) -> str | None:
    fed = opening_rest(text, protocol.STOP_FEEDBACK_PREFIX)
    return None if fed is None else fed.strip()


def feedback_text(record: dict[str, Any]) -> str | None:
    if record.get(protocol.TYPE) == protocol.ATTACHMENT:
        context = hook_context(record, protocol.STOP_EVENT)
        return None if context is None else context.strip()
    if record.get(protocol.TYPE) != protocol.USER:
        return None
    return stop_feedback(message_text(record))


GOAL_CLEAR_PARTS = (
    protocol.GOAL_COMMAND_LINE,
    protocol.GOAL_MESSAGE_LINE,
    protocol.COMMAND_ARGS_OPEN + protocol.GOAL_CLEAR_ARGUMENT + protocol.COMMAND_ARGS_CLOSE,
)


def spaced_parts(text: str, parts: tuple[str, ...]) -> bool:
    rest = text.strip()
    for part in parts:
        if not rest.startswith(part):
            return False
        rest = rest.removeprefix(part).lstrip()
    return not rest


def clears_goal(record: dict[str, Any]) -> bool:
    content = json_fields.text(record, protocol.CONTENT)
    return (
        record.get(protocol.TYPE) == protocol.SYSTEM
        and record.get(protocol.SUBTYPE) == protocol.LOCAL_COMMAND
        and json_fields.text(record, protocol.UUID) is not None
        and content is not None
        and spaced_parts(content, GOAL_CLEAR_PARTS)
    )


def refuses(text: str | None) -> bool:
    if not text:
        return False
    return stop_gate_written(text) or stop_feedback(text) is not None


def user_prose(record: dict[str, Any]) -> bool:
    is_prose = isinstance(content_of(record), str) or carries_text(record)
    return is_prose and record.get(protocol.IS_COMPACT_SUMMARY) is not True


def gives_prose(record: dict[str, Any]) -> bool:
    return record.get(protocol.TYPE) == protocol.USER and user_prose(record)


def ends_operator_turn(record: dict[str, Any]) -> bool:
    if record.get(protocol.TYPE) != protocol.USER or protocol.MESSAGE not in record or not user_prose(record):
        return False
    text = message_text(record)
    if refuses(text) or (record.get(protocol.IS_META) is True and not machine_wake(record, text)):
        return False
    return not system_reminder_text(text) and not carries_result(blocks_of(record))


def pinned_condition(record: dict[str, Any]) -> str | None:
    attachment = goal_status_attachment(record)
    if attachment is None or attachment.get(protocol.GOAL_SENTINEL) is not True:
        return None
    condition = json_fields.text(attachment, protocol.GOAL_CONDITION)
    return condition.strip() if condition and condition.strip() else None


def operator_wrote(record: dict[str, Any]) -> bool:
    return typed_said(record) is not None or pinned_condition(record) is not None


def took_input(record: dict[str, Any]) -> bool:
    kind = record.get(protocol.TYPE)
    if kind == protocol.QUEUE_OPERATION:
        return True
    if kind == protocol.ATTACHMENT:
        return queued_command(record) is not None
    if kind != protocol.USER:
        return False
    if record.get(protocol.IS_META) is True and kind_of(record.get(protocol.ORIGIN)) in NO_INPUT_ORIGINS:
        return False
    if carries_result(blocks_of(record)) and not carries_text(record):
        return False
    content = content_of(record)
    parts = content if isinstance(content, list) else [content]
    return any(not is_tool_result(part) for part in parts)


def blob_row(row: Row, request: Request) -> Row:
    return copy.replace(row, borrowed=request.at, resent=request.resending)


def parsed(line: bytes | str) -> dict[str, Any] | None:
    try:
        record = json.loads(line)
    except ValueError:
        return None
    return record if isinstance(record, dict) else None
