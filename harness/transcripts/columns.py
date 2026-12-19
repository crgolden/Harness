import dataclasses
import enum
import json
from datetime import UTC, datetime
from typing import Any

from harness.shared import claude_code_protocol as protocol
from harness.shared import utc_marks


class CallRole(enum.StrEnum):
    USE = "use"
    RESULT = "result"


@dataclasses.dataclass(frozen=True)
class Call:
    tool_use_id: str
    role: CallRole
    name: str | None = None
    is_error: bool = False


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
    has_tool_use_result: bool = False
    has_text: bool = False
    uuid: str | None = None
    timestamp: datetime | None = None
    calls: tuple[Call, ...] = ()


def text_field(record: object, key: str) -> str | None:
    value = record.get(key) if isinstance(record, dict) else None
    return value if isinstance(value, str) else None


def instant(text: str | None) -> datetime | None:
    if text is None:
        return None
    try:
        moment = datetime.fromisoformat(text.replace(utc_marks.ZULU, utc_marks.UTC_OFFSET))
    except ValueError:
        return None
    return (moment if moment.tzinfo else moment.replace(tzinfo=UTC)).astimezone(UTC)


def origin_kind(record: dict[str, Any]) -> str | None:
    own = text_field(record.get(protocol.ORIGIN), protocol.ORIGIN_KIND)
    if own is not None:
        return own
    attachment = record.get(protocol.ATTACHMENT)
    return text_field(attachment.get(protocol.ORIGIN) if isinstance(attachment, dict) else None, protocol.ORIGIN_KIND)


def block_call(block: object) -> Call | None:
    kind = text_field(block, protocol.TYPE)
    if kind == protocol.TOOL_USE:
        found = text_field(block, protocol.BLOCK_ID)
        return None if found is None else Call(found, CallRole.USE, text_field(block, protocol.TOOL_NAME_FIELD))
    if kind == protocol.TOOL_RESULT:
        found = text_field(block, protocol.TOOL_USE_ID)
        failed = isinstance(block, dict) and block.get(protocol.IS_ERROR) is True
        return None if found is None else Call(found, CallRole.RESULT, is_error=failed)
    return None


def blocks_of(record: dict[str, Any]) -> list[Any]:
    message = record.get(protocol.MESSAGE)
    content = message.get(protocol.CONTENT) if isinstance(message, dict) else None
    return content if isinstance(content, list) else []


def calls_of(record: dict[str, Any]) -> tuple[Call, ...]:
    return tuple(call for call in map(block_call, blocks_of(record)) if call is not None)


def carries_text(record: dict[str, Any]) -> bool:
    return any(text_field(block, protocol.TYPE) == protocol.TEXT for block in blocks_of(record))


def row_of(line: bytes, start: int) -> Row:
    try:
        record = json.loads(line)
    except ValueError:
        record = None
    if not isinstance(record, dict):
        return Row(start, len(line))
    return Row(
        start=start,
        length=len(line),
        type=text_field(record, protocol.TYPE),
        subtype=text_field(record, protocol.SUBTYPE),
        attachment_type=text_field(record.get(protocol.ATTACHMENT), protocol.TYPE),
        is_meta=record.get(protocol.IS_META) is True,
        is_compact_summary=record.get(protocol.IS_COMPACT_SUMMARY) is True,
        origin_kind=origin_kind(record),
        operation=text_field(record, protocol.OPERATION),
        operation_reason=text_field(record, protocol.OPERATION_REASON),
        has_tool_use_result=protocol.TOOL_USE_RESULT in record,
        has_text=carries_text(record),
        uuid=text_field(record, protocol.UUID),
        timestamp=instant(text_field(record, protocol.TIMESTAMP)),
        calls=calls_of(record),
    )
