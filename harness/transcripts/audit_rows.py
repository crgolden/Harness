import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any, TypeGuard

from harness import ports
from harness.shared import audit_catalog, claude_code_protocol, deferred_pattern, json_fields, plain_words, text_lines
from harness.transcripts import columns, transcript_file

type Record = dict[str, Any]

RESIDUE_LABEL_WIDTH = 40
IMAGE_LABEL = "(image)"
COMMAND_ARGS_GROUP = 1
COMMAND_NAME_GROUP = "name"
COMMAND_NAME = deferred_pattern.deferred(
    lambda: re.compile(
        claude_code_protocol.opening(claude_code_protocol.COMMAND_NAME_TAG)
        + rf"(?P<{COMMAND_NAME_GROUP}>.*?)"
        + claude_code_protocol.closing(claude_code_protocol.COMMAND_NAME_TAG),
        re.DOTALL,
    )
)
COMMAND_ARGS = deferred_pattern.deferred(
    lambda: re.compile(
        claude_code_protocol.COMMAND_ARGS_OPEN + r"(.*?)" + claude_code_protocol.COMMAND_ARGS_CLOSE,
        re.DOTALL,
    )
)
BLOB_HARNESS_PREFIXES = (
    claude_code_protocol.TAG_OPEN,
    claude_code_protocol.PEER_SESSION_SENT,
    claude_code_protocol.CROSS_SESSION_NOTICE_OPEN,
    claude_code_protocol.SKILL_BASE_DIRECTORY,
    claude_code_protocol.STOP_FEEDBACK_PREFIX,
    claude_code_protocol.MID_TURN_PREFIX.rstrip(),
)
RIDER_RESIDUE = "tool-result rider"


USER_TOKEN = claude_code_protocol.typed_as(claude_code_protocol.USER)
ASSISTANT_TOKEN = claude_code_protocol.typed_as(claude_code_protocol.ASSISTANT)
LINE_PREFILTER = (
    USER_TOKEN,
    claude_code_protocol.quoted(claude_code_protocol.QUEUED_COMMAND),
    claude_code_protocol.quoted(claude_code_protocol.ABSORBED_MID_TURN),
)

type Row = tuple[str, str, str, bool, str | None]


def prose_and_image(content: object) -> tuple[str | None, bool]:
    if isinstance(content, str):
        return content, False
    if not isinstance(content, list):
        return None, False
    has_image = any(
        json_fields.text(block, claude_code_protocol.TYPE) == claude_code_protocol.IMAGE for block in content
    )
    return columns.content_text(content), has_image


def tool_result_text(block: dict[str, Any]) -> str | None:
    inner = block.get(claude_code_protocol.CONTENT)
    return columns.content_text(inner) if isinstance(inner, str | list) else None


def carries_tool_result(content: object) -> TypeGuard[list[Any]]:
    return isinstance(content, list) and columns.carries_result([part for part in content if isinstance(part, dict)])


def tool_result_messages(content: list[Any]) -> list[Row]:
    found: list[Row] = []
    for block in content:
        if not columns.is_tool_result(block):
            continue
        inner = tool_result_text(block)
        suffix = f"{audit_catalog.ID_SUFFIX_MARK}{block.get(claude_code_protocol.TOOL_USE_ID)}"
        if inner is None:
            continue
        if (
            columns.failed(block)
            and inner.startswith(claude_code_protocol.REJECTION_SENTENCE)
            and claude_code_protocol.REJECTION_SAID in inner
        ):
            feedback = columns.said_in_rejection(inner)
            if feedback:
                found.append((claude_code_protocol.MESSAGE, audit_catalog.REJECTION_CHANNEL, feedback, False, suffix))
        elif not columns.failed(block) and inner.startswith(claude_code_protocol.ANSWER_PREFIXES):
            found.append((claude_code_protocol.MESSAGE, audit_catalog.ANSWER_CHANNEL, inner, False, suffix))
    return found


@dataclass(frozen=True)
class Cataloged:
    at: str
    uuid: str
    found: list[Row]


def cataloged(lines: Iterable[bytes]) -> list[Cataloged]:
    found: list[Cataloged] = []
    for line in lines:
        if not any(marker in line for marker in LINE_PREFILTER):
            continue
        record = columns.parsed(line)
        if record is None:
            continue
        stamp = json_fields.text(record, claude_code_protocol.TIMESTAMP)
        uuid = json_fields.text(record, claude_code_protocol.UUID)
        if stamp is not None and uuid is not None:
            found.append(Cataloged(stamp, uuid, classify(record)))
    return found


def classify(record: Record) -> list[Row]:
    kind = record.get(claude_code_protocol.TYPE)
    if kind == claude_code_protocol.ATTACHMENT:
        return queued_messages(record)
    if (
        kind != claude_code_protocol.USER
        or record.get(claude_code_protocol.IS_COMPACT_SUMMARY)
        or record.get(claude_code_protocol.IS_META)
    ):
        return []
    content = columns.content_of(record)
    text, has_image = prose_and_image(content)
    if text is None:
        return []
    origin = columns.kind_of(record.get(claude_code_protocol.ORIGIN))
    if carries_tool_result(content):
        return tool_result_messages(content) + rider_rows(text, has_image, origin)
    if not text.strip() and not has_image:
        return []
    if origin == claude_code_protocol.HUMAN:
        return [
            (
                claude_code_protocol.MESSAGE,
                str(record.get(claude_code_protocol.PROMPT_SOURCE) or claude_code_protocol.HUMAN),
                text,
                has_image,
                None,
            )
        ]
    if origin is not None:
        return []
    if record.get(claude_code_protocol.PROMPT_SOURCE) == claude_code_protocol.SDK_SOURCE:
        return [(claude_code_protocol.MESSAGE, claude_code_protocol.SDK_SOURCE, text, has_image, None)]
    return prose_rows(text, has_image)


def queued_messages(record: Record) -> list[Row]:
    queued = columns.queued_command(record)
    if queued is None or columns.kind_of(queued.get(claude_code_protocol.ORIGIN)) != claude_code_protocol.HUMAN:
        return []
    text, has_image = prose_and_image(queued.get(claude_code_protocol.PROMPT))
    if text is None:
        return []
    return (
        [(claude_code_protocol.MESSAGE, audit_catalog.MID_TURN_CHANNEL, text, has_image, None)]
        if text.strip() or has_image
        else []
    )


def rider_rows(text: str, has_image: bool, origin: str | None) -> list[Row]:
    if not (text.strip() or has_image) or origin not in (None, claude_code_protocol.HUMAN):
        return []
    if text.lstrip().startswith(claude_code_protocol.TAG_OPEN):
        return [(audit_catalog.RESIDUE_FIELD, RIDER_RESIDUE, text, has_image, None)]
    return [(claude_code_protocol.MESSAGE, audit_catalog.RIDER_CHANNEL, text, has_image, None)]


def command_name(found: re.Match[str]) -> str:
    return found.group(COMMAND_NAME_GROUP).strip().lstrip(claude_code_protocol.COMMAND_SLASH)


def prose_rows(text: str, has_image: bool) -> list[Row]:
    name = COMMAND_NAME.search(text)
    if name:
        command = command_name(name)
        args = COMMAND_ARGS.search(text)
        has_args = bool(args and args.group(COMMAND_ARGS_GROUP).strip())
        return (
            [(claude_code_protocol.MESSAGE, audit_catalog.SLASH_CHANNEL, text, has_image, None)]
            if has_args or command not in claude_code_protocol.LOCAL_COMMANDS
            else []
        )
    label = next(iter(text.strip().splitlines()))[:RESIDUE_LABEL_WIDTH] if text.strip() else IMAGE_LABEL
    return [(audit_catalog.RESIDUE_FIELD, label, text, has_image, None)]


INTERRUPT_BLOCKS = 2
SHAPE_PADDING = 5
BLOB_KEY_PREFIX = "blob:"
QUEUED_KEY_PREFIX = "queued:"
ASCII = "ascii"
LAST_PROMPT_NEEDLE = claude_code_protocol.quoted(claude_code_protocol.LAST_PROMPT_RECORD)
REJECTION_SUFFIX = "rejection"
RECORD_UUID = deferred_pattern.deferred(
    lambda: re.compile(
        claude_code_protocol.keyed(
            re.escape(claude_code_protocol.UUID), "([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"
        )
    )
)
AUTO_CONTINUATION_TOKEN = claude_code_protocol.quoted(claude_code_protocol.AUTO_CONTINUATION)


def record_texts(record: Record) -> set[str]:
    kind = record.get(claude_code_protocol.TYPE)
    if kind == claude_code_protocol.USER:
        content = columns.content_of(record)
    elif kind == claude_code_protocol.ATTACHMENT:
        content = columns.attachment_of(record).get(claude_code_protocol.PROMPT)
    else:
        return set()
    blocks = columns.content_texts(content)
    return {plain_words.spaced(t) for t in [*blocks, columns.content_text(content)] if t.strip()}


def interrupted_blob_text(record: Record) -> str | None:
    blocks = user_blob_blocks(record)
    if len(blocks) < INTERRUPT_BLOCKS:
        return None
    marker, typed, *_ = blocks
    if marker not in claude_code_protocol.INTERRUPT_MARKERS:
        return None
    return None if typed.startswith(BLOB_HARNESS_PREFIXES) or typed in claude_code_protocol.INTERRUPT_MARKERS else typed


def lines_before(transcript: str, limit: int, files: ports.ByteLines) -> Iterator[transcript_file.PlacedLine]:
    for line in transcript_file.placed_lines(transcript, text_lines.FILE_START, files):
        if line.end > limit:
            return
        yield line


def shape_of(record: Record) -> tuple[str, ...]:
    kind = record.get(claude_code_protocol.TYPE)
    if kind == claude_code_protocol.ATTACHMENT:
        attachment = columns.attachment_of(record)
        origin = columns.kind_of(attachment.get(claude_code_protocol.ORIGIN)) or audit_catalog.NO_FIELD
        return (claude_code_protocol.QUEUED_COMMAND, origin, *(audit_catalog.NO_FIELD,) * SHAPE_PADDING)
    content = columns.content_of(record)
    text, _ = prose_and_image(content)
    return (
        claude_code_protocol.USER,
        columns.kind_of(record.get(claude_code_protocol.ORIGIN)) or audit_catalog.NO_FIELD,
        str(record.get(claude_code_protocol.PROMPT_SOURCE) or audit_catalog.NO_FIELD),
        claude_code_protocol.TOOL_RESULT if carries_tool_result(content) else audit_catalog.NO_FIELD,
        audit_catalog.TEXT_SHAPE if text and text.strip() else audit_catalog.NO_FIELD,
        audit_catalog.META_SHAPE if record.get(claude_code_protocol.IS_META) else audit_catalog.NO_FIELD,
        audit_catalog.COMPACT_SHAPE if record.get(claude_code_protocol.IS_COMPACT_SUMMARY) else audit_catalog.NO_FIELD,
    )


TIMESTAMP_GROUP = 1
BLOB_TOKEN = claude_code_protocol.quoted(claude_code_protocol.API_REQUEST_BLOB)
PROMPT_RECORD_TOKENS = (LAST_PROMPT_NEEDLE, BLOB_TOKEN, AUTO_CONTINUATION_TOKEN)
RE_RAW_TIMESTAMP = deferred_pattern.deferred(
    lambda: re.compile(re.escape(claude_code_protocol.quoted(claude_code_protocol.TIMESTAMP)) + rb': ?"([^"]+)"')
)


def user_blob_blocks(record: Record) -> list[str]:
    if (
        record.get(claude_code_protocol.TYPE) != claude_code_protocol.API_REQUEST_BLOB
        or columns.message_role(record) != claude_code_protocol.USER
    ):
        return []
    return [plain_words.spaced(t) for t in columns.message_texts(record) if t.strip()]


def lines_between(
    path: str, start: int, end: int, files: ports.ByteLines
) -> Iterator[tuple[int, transcript_file.PlacedLine]]:
    for number, line in enumerate(transcript_file.placed_lines(path, start, files), text_lines.FIRST_LINE):
        if line.start >= end or not line.complete:
            return
        yield number, line


def raw_stamp(raw: bytes) -> str | None:
    found = RE_RAW_TIMESTAMP.search(raw)
    return found.group(TIMESTAMP_GROUP).decode(ASCII, errors=text_lines.REPLACE) if found else None


def last_prompt_of(raw: bytes) -> str | None:
    record = columns.parsed(raw) if LAST_PROMPT_NEEDLE in raw else None
    return last_prompt_text(record) if record is not None else None


class ChannelCounter:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.shapes: dict[tuple[str, ...], int] = {}
        self.seen: set[str | None] = set()
        self.tool_names: dict[str, str] = {}
        self.carried: set[str] = set()
        self.blob_texts: set[str] = set()
        self.queued: dict[str, str] = {}
        self.surfaced: set[str] = set()
        self.attached: set[str] = set()

    def bump(self, channel: str, key: str | None) -> None:
        if key not in self.seen:
            self.seen.add(key)
            self.counts[channel] = self.counts.get(channel, text_lines.NO_LINES) + text_lines.ONE_LINE

    def tally(self, record: Record) -> None:
        shape = shape_of(record)
        self.shapes[shape] = self.shapes.get(shape, text_lines.NO_LINES) + text_lines.ONE_LINE

    def fold(self, record: Record, absorbed: str | None, surfaced: Iterable[str]) -> None:
        typed = interrupted_blob_text(record)
        if typed:
            self.blob_texts.add(typed)
            return
        self.carried |= record_texts(record)
        content = columns.content_of(record)
        if absorbed is not None:
            self.queued[str(record.get(claude_code_protocol.COMMAND_UUID))] = absorbed
        self.surfaced.update(surfaced)
        if record.get(claude_code_protocol.TYPE) == claude_code_protocol.ASSISTANT:
            self.tool_names.update(
                (str(block.get(claude_code_protocol.BLOCK_ID)), str(block.get(claude_code_protocol.TOOL_NAME_FIELD)))
                for block in columns.tool_uses(record)
            )
        elif record.get(claude_code_protocol.TYPE) == claude_code_protocol.ATTACHMENT:
            self.fold_queued(record)
        elif record.get(claude_code_protocol.TYPE) == claude_code_protocol.USER:
            self.fold_user(record, content)

    def fold_queued(self, record: Record) -> None:
        queued = columns.queued_command(record)
        if queued is None:
            return
        self.attached.add(str(columns.source_uuid(record)))
        self.tally(record)
        if columns.kind_of(queued.get(claude_code_protocol.ORIGIN)) == claude_code_protocol.HUMAN:
            self.bump(audit_catalog.MID_TURN_CHANNEL, json_fields.text(record, claude_code_protocol.UUID))

    def fold_user(self, record: Record, content: object) -> None:
        self.tally(record)
        if record.get(claude_code_protocol.IS_COMPACT_SUMMARY) or record.get(claude_code_protocol.IS_META):
            return
        uuid, origin = json_fields.text(record, claude_code_protocol.UUID), record.get(claude_code_protocol.ORIGIN)
        if rejection_feedback(record.get(claude_code_protocol.TOOL_USE_RESULT)):
            self.bump(
                audit_catalog.REJECTION_CHANNEL,
                audit_catalog.row_id(uuid, audit_catalog.ID_SUFFIX_MARK + REJECTION_SUFFIX),
            )
        if carries_tool_result(content):
            self.fold_tool_results(uuid, origin, content)
        elif origin is None and record.get(claude_code_protocol.PROMPT_SOURCE) == claude_code_protocol.SDK_SOURCE:
            self.bump(claude_code_protocol.SDK_SOURCE, uuid)
        elif columns.kind_of(origin) == claude_code_protocol.HUMAN:
            self.bump(str(record.get(claude_code_protocol.PROMPT_SOURCE) or claude_code_protocol.HUMAN), uuid)

    def fold_tool_results(self, uuid: str | None, origin: object, content: list[Any]) -> None:
        for block in content:
            if (
                columns.is_tool_result(block)
                and not columns.failed(block)
                and self.tool_names.get(str(block.get(claude_code_protocol.TOOL_USE_ID)))
                == claude_code_protocol.ASK_USER_QUESTION
            ):
                self.bump(
                    audit_catalog.ANSWER_CHANNEL,
                    audit_catalog.row_id(
                        uuid, f"{audit_catalog.ID_SUFFIX_MARK}{block.get(claude_code_protocol.TOOL_USE_ID)}"
                    ),
                )
        riders = columns.content_texts(content)
        plain = [t for t in riders if t.strip() and not t.lstrip().startswith(claude_code_protocol.TAG_OPEN)]
        if plain and not (
            isinstance(origin, dict)
            and origin.get(claude_code_protocol.ORIGIN_KIND) not in (None, claude_code_protocol.HUMAN)
        ):
            self.bump(audit_catalog.RIDER_CHANNEL, uuid)

    def totals(self) -> tuple[dict[str, int], dict[tuple[str, ...], int]]:
        for typed in self.blob_texts - self.carried:
            self.bump(audit_catalog.AFTER_INTERRUPT_CHANNEL, BLOB_KEY_PREFIX + typed)
        for command, text in self.queued.items():
            if text in self.surfaced and command not in self.attached and plain_words.spaced(text) not in self.carried:
                self.bump(audit_catalog.MID_TURN_CHANNEL, QUEUED_KEY_PREFIX + command)
        return self.counts, self.shapes


def rejection_feedback(result: object) -> bool:
    return (
        isinstance(result, str)
        and result.startswith(claude_code_protocol.REJECTION_RESULT)
        and claude_code_protocol.REJECTION_SAID in result
        and bool(plain_words.after(result, claude_code_protocol.REJECTION_SAID).strip())
    )


def auto_continuation_text(raw: bytes) -> str | None:
    record = columns.parsed(raw) if AUTO_CONTINUATION_TOKEN in raw else None
    if record is None:
        return None
    content = columns.content_of(record)
    if columns.kind_of(
        record.get(claude_code_protocol.ORIGIN)
    ) == claude_code_protocol.AUTO_CONTINUATION and isinstance(content, str):
        return plain_words.spaced(content)
    return None


def last_prompt_text(record: Record) -> str | None:
    if record.get(claude_code_protocol.TYPE) != claude_code_protocol.LAST_PROMPT_RECORD or not record.get(
        claude_code_protocol.LAST_PROMPT
    ):
        return None
    return (
        plain_words.spaced(str(record[claude_code_protocol.LAST_PROMPT]))
        .removesuffix(claude_code_protocol.LAST_PROMPT_ELLIPSIS)
        .rstrip()
    )


SUMMARY_KEYS = (
    claude_code_protocol.FILE_PATH,
    claude_code_protocol.COMMAND,
    claude_code_protocol.PATTERN,
    claude_code_protocol.SEND_TO,
    claude_code_protocol.SKILL_FIELD,
    claude_code_protocol.DESCRIPTION,
    claude_code_protocol.FETCHED_URL,
    claude_code_protocol.PROMPT,
)


def tool_summary_value(block: Record) -> str | None:
    arguments = json_fields.mapping(block, claude_code_protocol.TOOL_INPUT_FIELD)
    return next((value for key in SUMMARY_KEYS if isinstance(value := arguments.get(key), str) and value.strip()), None)


def is_local_command(prompt: str) -> bool:
    first = next(iter(prompt.split()), None)
    return (
        first is not None
        and first.startswith(claude_code_protocol.COMMAND_SLASH)
        and first.removeprefix(claude_code_protocol.COMMAND_SLASH) in claude_code_protocol.LOCAL_COMMANDS
    )
