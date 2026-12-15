import hashlib
import json
import os
import re
import types
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol, overload

from harness import ports
from harness.hooks import mid_turn, stop_tokens, transcript_index
from harness.shared import atomic_write, claude_code_protocol, json_fields, path_parts, plain_words, text_lines
from harness.shared.adapter_set import Adapters
from harness.shared.safe_names import safe_name

TEXT_START = 0
QUOTE_PAIR = 2
UNPAIRED_QUOTE = 1
GOAL_GROUP = 1
DIGEST_CHARS = 16

GOAL_JSON = ".goal.json"

OFFSET = "offset"
READER = "reader"
COMMAND = "command"
TEXT_PIN = "text"
SEEN_ASSISTANT = "seen_assistant"
LINE_BREAK = b"\n"
WORD_GAP = " "
STOP_VERDICT_KIND = "goal stop verdict"

RE_STOP_GATE = re.compile(
    r"\A\s*(?:"
    + re.escape(claude_code_protocol.STOP_FEEDBACK_PREFIX)
    + r"\s*)?"
    + re.escape(stop_tokens.STOP_HOOK_MARK),
    re.IGNORECASE,
)
RE_SYSTEM_REMINDER = re.compile(re.escape(claude_code_protocol.SYSTEM_REMINDER_OPEN), re.IGNORECASE)
QUOTE_MARKS = (plain_words.DOUBLE_QUOTE, plain_words.CURLY_OPEN, plain_words.CURLY_CLOSE)
RE_QUOTE_MARK = re.compile("[" + "".join(QUOTE_MARKS) + "]")
RE_PEER_MESSAGE = re.compile(re.escape(claude_code_protocol.PEER_MESSAGE_OPEN) + r"\b", re.IGNORECASE)
RETIRING_WORDS = ("none", "clear", "cleared", "retire", "retired", "unset", "off")
RE_GOAL_RETIRED = re.compile(r"^[\s*_`\-]*(" + "|".join(RETIRING_WORDS) + r")[\s.!]*$", re.IGNORECASE)
RE_NOT_ALNUM = re.compile(r"[^a-z0-9]+")
PIN_MARK = stop_tokens.GOAL_TOKEN + stop_tokens.TOKEN_COLON
LINE_NEEDLES = (PIN_MARK.encode(), claude_code_protocol.GOAL_STATUS.encode())
ABSORBED_PINS = "absorbed"
TRANSCRIPT_READ_ATTEMPTS = 2
ASSISTANT_NEEDLE = b'"type":"assistant"'
GOAL_STATUS_NEEDLE = b'"goal_status"'

type Record = dict[str, Any]
type Step = Callable[[Record, Record], Record]
type Candidates = Callable[[str | None, Sequence[bytes]], list[Record]]
type Fold = Callable[[str, str, Sequence[bytes], Callable[[], Record], Step], Record]


class PinFiles(ports.LatchFiles, ports.FileChecks, Protocol): ...


@dataclass(frozen=True)
class Pins:
    files: PinFiles
    candidates: Candidates
    fold: Fold


def normalised_words(text: str) -> str:
    return WORD_GAP + RE_NOT_ALNUM.sub(WORD_GAP, text.lower()).strip() + WORD_GAP


@overload
def block_text(content: str | list[Any]) -> str: ...


@overload
def block_text(content: object) -> str | None: ...


def block_text(content: object) -> str | None:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    return text_lines.LINE_END.join(
        text
        for block in content
        if json_fields.text(block, claude_code_protocol.TYPE) == claude_code_protocol.TEXT
        and (text := json_fields.text(block, claude_code_protocol.TEXT)) is not None
    )


def operator_text(record: object) -> str | None:
    if (
        not isinstance(record, dict)
        or record.get(claude_code_protocol.IS_COMPACT_SUMMARY)
        or record.get(claude_code_protocol.IS_META)
    ):
        return None
    if record.get(claude_code_protocol.TYPE) == claude_code_protocol.ATTACHMENT:
        return queued_operator_text(record)
    if record.get(claude_code_protocol.TYPE) != claude_code_protocol.USER:
        return None
    return user_operator_text(record)


def queued_operator_text(record: Record) -> str | None:
    attachment = json_fields.mapping(record, claude_code_protocol.ATTACHMENT)
    origin = json_fields.mapping(attachment, claude_code_protocol.ORIGIN)
    prompt = attachment.get(claude_code_protocol.PROMPT)
    if (
        attachment.get(claude_code_protocol.TYPE) == claude_code_protocol.QUEUED_COMMAND
        and origin.get(claude_code_protocol.ORIGIN_KIND) == claude_code_protocol.HUMAN
        and isinstance(prompt, str)
    ):
        return prompt
    return None


def user_operator_text(record: Record) -> str | None:
    message = record.get(claude_code_protocol.MESSAGE)
    content = message.get(claude_code_protocol.CONTENT) if isinstance(message, dict) else None
    blocks = [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []
    if isinstance(content, list) and not any(
        block.get(claude_code_protocol.TYPE) == claude_code_protocol.TEXT for block in blocks
    ):
        return None
    origin = json_fields.mapping(record, claude_code_protocol.ORIGIN)
    rides_a_tool_result = any(
        block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_RESULT for block in blocks
    )
    if origin.get(claude_code_protocol.ORIGIN_KIND) != claude_code_protocol.HUMAN and not (
        rides_a_tool_result and not origin.get(claude_code_protocol.ORIGIN_KIND)
    ):
        return None
    if rides_a_tool_result:
        content = [block for block in blocks if block.get(claude_code_protocol.TYPE) == claude_code_protocol.TEXT]
    text = block_text(content)
    if not text or RE_STOP_GATE.search(text) or RE_SYSTEM_REMINDER.search(text) or RE_PEER_MESSAGE.search(text):
        return None
    return text


def goal_pin(text: str | None) -> str | None:
    if text is None:
        return None
    for match in stop_tokens.RE_GOAL_LINE.finditer(text):
        opened = len(RE_QUOTE_MARK.findall(text, TEXT_START, match.start())) % QUOTE_PAIR == UNPAIRED_QUOTE
        if not (opened and RE_QUOTE_MARK.search(text, match.start(GOAL_GROUP))):
            return match.group(GOAL_GROUP)
    return None


def goal_attachment(record: object) -> Record | None:
    if not isinstance(record, dict) or record.get(claude_code_protocol.TYPE) != claude_code_protocol.ATTACHMENT:
        return None
    attachment = record.get(claude_code_protocol.ATTACHMENT)
    if (
        not isinstance(attachment, dict)
        or attachment.get(claude_code_protocol.TYPE) != claude_code_protocol.GOAL_STATUS
    ):
        return None
    return attachment


def goal_cleared(record: object) -> bool:
    attachment = goal_attachment(record)
    return attachment is not None and attachment.get(claude_code_protocol.GOAL_MET) is True


def goal_command(record: object) -> str | None:
    attachment = goal_attachment(record)
    if attachment is None or attachment.get(claude_code_protocol.GOAL_MET) is not False:
        return None
    condition = json_fields.text(attachment, claude_code_protocol.GOAL_CONDITION)
    return condition.strip() if condition and condition.strip() else None


def absorb(state: Record, record: object) -> None:
    if goal_cleared(record):
        state[COMMAND] = None
        return
    command = goal_command(record)
    if command is not None:
        state[COMMAND] = command
        return
    queued = mid_turn.absorbed_text(record) if isinstance(record, dict) else None
    if queued is not None:
        if goal_pin(queued):
            state.setdefault(ABSORBED_PINS, []).append(queued)
        return
    if isinstance(record, dict) and record.get(claude_code_protocol.TYPE) == claude_code_protocol.API_REQUEST_BLOB:
        held = state.get(ABSORBED_PINS) or []
        for said in mid_turn.surfaced_texts(record):
            if said in held:
                held.remove(said)
                pin_text(state, said)
        return
    pin_text(state, operator_text(record))


def pin_text(state: Record, text: str | None) -> None:
    pin = goal_pin(text) if text else None
    if pin:
        state[TEXT_PIN] = None if RE_GOAL_RETIRED.match(pin) else pin


def in_force(state: Record) -> str | None:
    return state.get(COMMAND) or state.get(TEXT_PIN)


def unpinned() -> Record:
    return {COMMAND: None, TEXT_PIN: None}


def pin_reader_digest() -> str:
    digest = hashlib.sha256()
    for function in (
        goal_pin,
        goal_attachment,
        goal_cleared,
        goal_command,
        absorb,
        pin_text,
        in_force,
        operator_text,
        queued_operator_text,
        user_operator_text,
        mid_turn.absorbed_text,
        mid_turn.surfaced_texts,
    ):
        code_digest(digest, function.__code__)
    for pattern in (stop_tokens.RE_GOAL_LINE, RE_GOAL_RETIRED, RE_QUOTE_MARK):
        digest.update(pattern.pattern.encode(text_lines.UTF8))
    digest.update(repr(LINE_NEEDLES).encode(text_lines.UTF8))
    return digest.hexdigest()[:DIGEST_CHARS]


def code_digest(digest: hashlib._Hash, code: types.CodeType) -> None:
    for part in transcript_index.code_parts(code):
        digest.update(part)


def latch_path(state_root: str | None, session_id: str | None, transcript_path: str | None) -> str | None:
    if not state_root:
        return None
    stem = path_parts.stem(transcript_path) if transcript_path else None
    return os.path.join(state_root, safe_name(session_id or stem) + GOAL_JSON)


def read_latch(path: str, files: PinFiles) -> Record | None:
    try:
        state = json.loads(files.read_text(path))
    except OSError, ValueError, TypeError:
        return None
    if (
        not isinstance(state, dict)
        or state.get(READER) != pin_reader_digest()
        or not isinstance(state.get(OFFSET), int)
    ):
        return None
    return state


def write_latch(path: str, state: Record, files: PinFiles) -> None:
    try:
        atomic_write.write(
            path, json.dumps(state, separators=json_fields.COMPACT_SEPARATORS).encode(text_lines.UTF8), files
        )
    except OSError:
        return


def goal_in_force(
    transcript_path: str | None, state_root: str | None = None, session_id: str | None = None, *, pins: Pins
) -> str | None:
    state = goal_state(transcript_path, state_root, session_id, pins=pins)
    return in_force(state) if state else None


def record_seconds(record: object) -> float | None:
    stamp = record.get(claude_code_protocol.TIMESTAMP) if isinstance(record, dict) else None
    if not isinstance(stamp, str):
        return None
    try:
        return datetime.fromisoformat(stamp).timestamp()
    except ValueError:
        return None


def goal_set_time(transcript_path: str | None, pins: Pins) -> float | None:
    state = unpinned()
    current, since = None, None
    for record in goal_records(transcript_path, pins):
        absorb(state, record)
        goal = in_force(state)
        if goal != current:
            current = goal
            since = record_seconds(record)
    return since if current else None


def goal_records(transcript_path: str | None, pins: Pins) -> list[Record]:
    return pins.candidates(transcript_path, LINE_NEEDLES)


def active_goal_command(
    transcript_path: str | None, state_root: str | None = None, session_id: str | None = None, *, pins: Pins
) -> str | None:
    state = goal_state(transcript_path, state_root, session_id, pins=pins)
    return state.get(COMMAND) if state else None


def read_from_latch(transcript_path: str, state: Record | None, files: PinFiles) -> tuple[Record, bytes]:
    if state is None or state[OFFSET] > files.size(transcript_path):
        state = {READER: pin_reader_digest(), OFFSET: text_lines.FILE_START, **unpinned()}
    return state, files.read_bytes_from(transcript_path, state[OFFSET])


def goal_state(
    transcript_path: str | None, state_root: str | None = None, session_id: str | None = None, *, pins: Pins
) -> Record | None:
    path = latch_path(state_root, session_id, transcript_path)
    latched = read_latch(path, pins.files) if path else None
    if not transcript_path or not pins.files.is_file(transcript_path):
        return latched
    if not path:
        return folded_goal(transcript_path, pins)
    read = read_with_retries(transcript_path, latched, pins.files)
    if read is None:
        return latched
    state, data = read
    end = data.rfind(LINE_BREAK) + len(LINE_BREAK)
    if end:
        absorb_lines(state, data[:end])
        state[OFFSET] += end
        write_latch(path, state, pins.files)
    return state


def folded_goal(transcript_path: str, pins: Pins) -> Record:
    state = unpinned()
    for record in goal_records(transcript_path, pins):
        absorb(state, record)
    return state


def read_with_retries(transcript_path: str, latched: Record | None, files: PinFiles) -> tuple[Record, bytes] | None:
    for _ in range(TRANSCRIPT_READ_ATTEMPTS):
        try:
            return read_from_latch(transcript_path, latched, files)
        except OSError:
            continue
    return None


def no_verdict() -> Record:
    return {SEEN_ASSISTANT: False, claude_code_protocol.GOAL_MET: None}


def stop_verdict(transcript_path: str | None, pins: Pins) -> bool | None:
    try:
        state = pins.fold(
            str(transcript_path),
            STOP_VERDICT_KIND,
            (ASSISTANT_NEEDLE, GOAL_STATUS_NEEDLE),
            no_verdict,
            fold_stop_verdict,
        )
    except OSError, TypeError, ValueError:
        return None
    met = state[claude_code_protocol.GOAL_MET]
    return met if isinstance(met, bool) else None


def fold_stop_verdict(state: Record, record: Record) -> Record:
    if record.get(claude_code_protocol.TYPE) == claude_code_protocol.ASSISTANT:
        return {SEEN_ASSISTANT: True, claude_code_protocol.GOAL_MET: None}
    attachment = record.get(claude_code_protocol.ATTACHMENT)
    if (
        not state[SEEN_ASSISTANT]
        or state[claude_code_protocol.GOAL_MET] is not None
        or not isinstance(attachment, dict)
    ):
        return state
    met = attachment.get(claude_code_protocol.GOAL_MET)
    if (
        attachment.get(claude_code_protocol.TYPE) == claude_code_protocol.GOAL_STATUS
        and attachment.get(claude_code_protocol.GOAL_SENTINEL) is not True
        and isinstance(met, bool)
    ):
        return {SEEN_ASSISTANT: True, claude_code_protocol.GOAL_MET: met}
    return state


def absorb_lines(state: Record, data: bytes) -> None:
    for raw in data.split(LINE_BREAK):
        if not any(needle in raw for needle in LINE_NEEDLES):
            continue
        try:
            absorb(state, json.loads(raw.decode(text_lines.UTF8, errors=text_lines.REPLACE)))
        except ValueError:
            continue


def process_pins(adapters: Adapters) -> Pins:
    from harness.hooks import transcript_fold, transcript_index

    def candidates(path: str | None, needles: Sequence[bytes]) -> list[Record]:
        return transcript_index.candidate_records(path, tuple(needles), indexes=adapters)

    def fold(path: str, kind: str, needles: Sequence[bytes], initial: Callable[[], Record], step: Step) -> Record:
        digest = transcript_fold.reader_digest(stop_verdict, fold_stop_verdict)
        folded: Record = transcript_fold.fold(path, kind, tuple(needles), initial, step, digest, folds=adapters)
        return folded

    return Pins(files=adapters.files, candidates=candidates, fold=fold)
