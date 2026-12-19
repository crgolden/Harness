import base64
import functools
import json
import os
import re
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import Any, Protocol

from harness.hooks import operator_words, stop_tokens
from harness.shared import claude_code_protocol as protocol
from harness.shared import json_fields, messages, plain_words
from harness.shared.adapter_set import Adapters, built
from harness.shared.safe_names import safe_name
from harness.transcripts import folding, queries, store

VERB_GROUP = "verb"
BEFORE_LAST_BYTE = -1

DENY = "deny"
DEFER = "defer"
RECENT_CALLS = 64
CALL_REREADS = 5
CALL_REREAD_SECONDS = 0.1
REASON = messages.Message(
    "answer_owed.REASON",
    "Blocked: the operator asked you something ({ask!r}) and you have not answered it yet, so the answer comes "
    "first: write it as a reply with no tool call in it, ending on the answer. Text sent in a reply that also "
    "calls a tool is never the answer, however long, since it may never reach the operator. Once that reply ends, "
    "its Stop marks the ask answered and calls run again. Every tool call is refused until then, a read included: "
    "answer from what you already know.",
)
MID_TURN_REASON = messages.Message(
    "answer_owed.MID_TURN_REASON",
    "Blocked: the operator wrote to you while you were working ({said!r}) and you have not replied yet, so the "
    "reply comes first: write, as this turn's text, what you take from it and what you will do, then run the call.",
)
CHECKPOINT = messages.Message("answer_owed.CHECKPOINT", "Answer delivered; continue with the work.")
THINKING = "thinking"
SIGNATURE = "signature"
NARRATION = "narration"
SIGNATURE_LABEL_TAG = 0x42
SIGNATURE_HEAD_CHARS = 64
BASE64_QUANTUM = 4
LABEL_SIZE_AT = 1
LABEL_AT = 2
RE_SIGNATURE_LABEL = re.compile(rb"[a-z_]+")
STOPPED_SUFFIX = ".stopped-at.json"
FOLD_KIND = "answer owed"
ASK = "ask"
OFFSET = "offset"
MID_TURN = "mid_turn"
SPOKEN = "spoken"
CALLS = "calls"
SIZE = "size"
PREVIOUS = "previous"
NO_STOP = -1
SAID_WIDTH = 200
QUOTED_WIDTH = 120
BLANK = " "
STOP_TOKENS = (
    stop_tokens.NEEDED,
    stop_tokens.REFUSING,
    stop_tokens.QUEUED,
    stop_tokens.WAITING,
    stop_tokens.DONE,
    stop_tokens.BUGGED,
    stop_tokens.IDLE,
)
FILLERS = frozenset({"please", "also", "now", "then", "and", "so", "just", "ok", "okay", "yes", "but"})
POLITE_OPENERS = ("can", "could", "will", "would")
YOU = "you"
PLEASE = "please"
RE_POLITE_REQUEST = re.compile(
    r"^(?:" + "|".join(POLITE_OPENERS) + r") " + YOU + r" (?:" + PLEASE + r" )?(?P<verb>[\w'-]+)"
)
PASTED_OPEN = protocol.TAG_OPEN + protocol.PASTED_CONTENT
PASTED_CLOSE = protocol.CLOSING_TAG_OPEN + protocol.PASTED_CONTENT + protocol.TAG_CLOSE
CODE_MARK = "`"
RE_SET_ASIDE = re.compile(
    re.escape(PASTED_OPEN)
    + r".*?"
    + re.escape(PASTED_CLOSE)
    + r"|"
    + plain_words.FENCE
    + r".*?"
    + plain_words.FENCE
    + r"|"
    + CODE_MARK
    + r"[^`\n]*"
    + CODE_MARK
    + r"|"
    + plain_words.DOUBLE_QUOTE
    + r"[^\"\n]*"
    + plain_words.DOUBLE_QUOTE
    + r"|"
    + plain_words.CURLY_OPEN
    + r"[^"
    + plain_words.CURLY_CLOSE
    + r"\n]*"
    + plain_words.CURLY_CLOSE,
    re.DOTALL,
)
RE_SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+|\n+")
RE_NOT_A_WORD = re.compile(r"[^\w\s'-]")


def typed_needle(kind: str) -> bytes:
    return (json.dumps(protocol.TYPE) + protocol.RECORD_KEY_SEPARATOR + json.dumps(kind)).encode()


HUMAN_NEEDLE = json.dumps(protocol.HUMAN).encode()
REJECTION_NEEDLE = protocol.REJECTION_SAID.encode()
NEEDLES = (
    HUMAN_NEEDLE,
    REJECTION_NEEDLE,
    typed_needle(protocol.TEXT),
    json.dumps(protocol.TOOL_USE).encode(),
    typed_needle(THINKING),
)
GROUPS = tuple((needle,) for needle in NEEDLES)
RESTART_GROUPS = ((HUMAN_NEEDLE,), (REJECTION_NEEDLE,), operator_words.RIDER_NEEDLES)

type State = dict[str, Any]
type LineStep = Callable[[State, bytes, int], State]
type Groups = tuple[tuple[bytes, ...], ...]
type LineFold = Callable[[str, str, Callable[[], State], LineStep, Groups], State]
type WorkJudge = tuple[Callable[[str], bool], Collection[str]]


class MarkFiles(Protocol):
    def size(self, path: str) -> int: ...

    def make_dirs(self, path: str) -> None: ...

    def write_text(self, path: str, text: str) -> None: ...

    def read_text(self, path: str) -> str: ...


@dataclass(frozen=True)
class Owed:
    files: MarkFiles
    fold: LineFold
    judge: Callable[[], WorkJudge]
    state_root: Callable[[], str]
    pause: Callable[[float], None]


def stop_gate_judge() -> WorkJudge:
    from harness.hooks import stop_check

    return stop_check.directs_work, stop_check.DIRECTIVE_VERBS


ANSWER_LINES = store.Query(either=(*queries.OPERATOR_INPUT.either, queries.ASSISTANT))


def process_owed(adapters: Adapters) -> Owed:
    from harness.shared import claude_temp

    boundary = folding.boundary_of(queries.OPERATOR_INPUT, RESTART_GROUPS, restarts)

    def fold(path: str, kind: str, initial: Callable[[], State], step: LineStep, groups: Groups) -> State:
        found = folding.fold_lines(
            path, kind, ANSWER_LINES, initial, step, transcripts=adapters, groups=groups, boundary=boundary
        )
        return initial() if found is None else dict(found)

    return Owed(
        files=adapters.files,
        fold=fold,
        judge=stop_gate_judge,
        state_root=functools.partial(claude_temp.stop_gate_state_root_of, adapters),
        pause=time.sleep,
    )


def sentences(text: str | None) -> list[str]:
    if not text:
        return []
    plain = RE_SET_ASIDE.sub(BLANK, text)
    return [piece.strip() for piece in RE_SENTENCE_BREAK.split(plain) if piece.strip()]


def opening_words(sentence: str) -> list[str]:
    words = RE_NOT_A_WORD.sub(BLANK, sentence.lower()).split()
    while words and next(iter(words)) in FILLERS:
        _, *words = words
    return words


def sentence_asks(sentence: str) -> bool:
    return sentence.rstrip().endswith(stop_tokens.QUESTION_MARK)


def directs_work(sentence: str, judge: Callable[[], WorkJudge]) -> bool:
    judged, verbs = judge()
    if judged(sentence):
        return True
    polite = RE_POLITE_REQUEST.match(BLANK.join(opening_words(sentence)))
    return polite is not None and polite.group(VERB_GROUP) in verbs


def operator_asks(text: str | None, judge: Callable[[], WorkJudge]) -> bool:
    found = sentences(text)
    if not any(sentence_asks(sentence) for sentence in found):
        return False
    return not any(directs_work(sentence, judge) for sentence in found)


def operator_words_of(record: dict[str, Any]) -> str | None:
    return (
        operator_words.human_text(record) or operator_words.rejection_text(record) or operator_words.rider_text(record)
    )


def initial() -> State:
    return {ASK: None, OFFSET: None, MID_TURN: None, SPOKEN: False, CALLS: []}


def restarts(raw: bytes) -> bool:
    try:
        record = json.loads(raw)
    except ValueError:
        return False
    return isinstance(record, dict) and operator_words_of(record) is not None


def mid_turn_words(record: dict[str, Any]) -> str | None:
    if record.get(protocol.TYPE) != protocol.ATTACHMENT:
        return None
    return operator_words.human_text(record)


def fold_ask(state: State, raw: bytes, offset: int, judge: Callable[[], WorkJudge]) -> State:
    try:
        record = json.loads(raw)
    except ValueError:
        return state
    if not isinstance(record, dict):
        return state
    said = operator_words_of(record)
    if said is not None:
        return asked_state(said, offset, mid_turn_words(record) is not None, judge)
    if state[OFFSET] is None or record.get(protocol.TYPE) != protocol.ASSISTANT:
        return state
    content = json_fields.mapping(record, protocol.MESSAGE).get(protocol.CONTENT)
    for block in content if isinstance(content, list) else []:
        state = fold_block(state, block)
    return state


def asked_state(said: str, offset: int, mid_turn: bool, judge: Callable[[], WorkJudge]) -> State:
    asked = operator_asks(said, judge)
    return {
        ASK: said[:SAID_WIDTH] if asked else None,
        OFFSET: offset if asked or mid_turn else None,
        MID_TURN: said[:SAID_WIDTH] if mid_turn else None,
        SPOKEN: False,
        CALLS: [],
    }


def signature_label(signature: object) -> str | None:
    if not isinstance(signature, str) or not signature:
        return None
    head = signature[:SIGNATURE_HEAD_CHARS]
    try:
        raw = base64.b64decode(head[: len(head) - len(head) % BASE64_QUANTUM])
    except ValueError:
        return None
    for position, byte in enumerate(raw[:BEFORE_LAST_BYTE]):
        if byte != SIGNATURE_LABEL_TAG:
            continue
        size = raw[position + LABEL_SIZE_AT]
        label = raw[position + LABEL_AT : position + LABEL_AT + size]
        if size and len(label) == size and RE_SIGNATURE_LABEL.fullmatch(label):
            return label.decode()
    return None


def shown_words(block: dict[str, Any]) -> str | None:
    kind = block.get(protocol.TYPE)
    if kind == protocol.TEXT:
        words = block.get(protocol.TEXT)
    elif kind == THINKING and signature_label(block.get(SIGNATURE)) == NARRATION:
        words = block.get(THINKING)
    else:
        return None
    return words.strip() if isinstance(words, str) and words.strip() else None


def fold_block(state: State, block: object) -> State:
    if not isinstance(block, dict):
        return state
    if block.get(protocol.TYPE) == protocol.TOOL_USE:
        return {**state, CALLS: [*state.get(CALLS, []), block.get(protocol.BLOCK_ID)][-RECENT_CALLS:]}
    if not shown_words(block):
        return state
    return {**state, SPOKEN: True}


def ask_state(transcript_path: str, owed: Owed) -> State:
    return owed.fold(transcript_path, FOLD_KIND, initial, functools.partial(fold_ask, judge=owed.judge), GROUPS)


def stopped_path(state_root: str, safe_id: str) -> str:
    return os.path.join(state_root, safe_id + STOPPED_SUFFIX)


def mark_stopped(state_root: str, safe_id: str, transcript_path: str | None, owed: Owed | Adapters) -> None:
    if not transcript_path:
        return
    files = built(owed, process_owed).files
    try:
        size = files.size(transcript_path)
        before = stopped_at(state_root, safe_id, files)
        files.make_dirs(state_root)
        files.write_text(stopped_path(state_root, safe_id), json.dumps({SIZE: size, PREVIOUS: before}))
    except OSError:
        return


def stopped_at(state_root: str, safe_id: str, files: MarkFiles, field: str = SIZE) -> int:
    try:
        found = json.loads(files.read_text(stopped_path(state_root, safe_id)))
    except OSError, ValueError:
        return NO_STOP
    size = found.get(field) if isinstance(found, dict) else None
    return size if isinstance(size, int) else NO_STOP


def stopped_before(state_root: str, safe_id: str, files: MarkFiles) -> int:
    return stopped_at(state_root, safe_id, files, PREVIOUS)


def carries_token(text: str | None) -> bool:
    if not text:
        return False
    return any(stop_tokens.token_line(token).search(text) for token in STOP_TOKENS)


def answering_stop(
    transcript_path: str | None, state_root: str, safe_id: str, text: str | None, owed: Owed | Adapters
) -> bool:
    if not transcript_path or not text or not text.strip() or carries_token(text):
        return False
    return ask_owed(transcript_path, state_root, safe_id, built(owed, process_owed))


def ask_owed(transcript_path: str, state_root: str, safe_id: str, owed: Owed) -> bool:
    state = ask_state(transcript_path, owed)
    offset = state.get(OFFSET)
    return (
        state.get(ASK) is not None and isinstance(offset, int) and offset >= stopped_at(state_root, safe_id, owed.files)
    )


ENDING_TOKENS = tuple(token for token in STOP_TOKENS if token != stop_tokens.REFUSING)


def carries_ending_token(text: str | None) -> bool:
    if not text:
        return False
    return any(stop_tokens.token_line(token).search(text) for token in ENDING_TOKENS)


def token_beside_answer(
    transcript_path: str | None, state_root: str, safe_id: str, text: str | None, owed: Owed | Adapters
) -> bool:
    if not transcript_path or not carries_ending_token(text):
        return False
    return ask_owed(transcript_path, state_root, safe_id, built(owed, process_owed))


def problem(state: State, stopped: int) -> messages.Text | None:
    if state.get(OFFSET) is None or state[OFFSET] < stopped:
        return None
    if state.get(ASK) is not None:
        return messages.text(REASON, ask=str(state[ASK])[:QUOTED_WIDTH])
    if state.get(MID_TURN) is None or state.get(SPOKEN):
        return None
    return messages.text(MID_TURN_REASON, said=str(state[MID_TURN])[:QUOTED_WIDTH])


def evaluate(
    transcript_path: str | None, session_id: str | None, tool_use_id: str | None, owed: Owed | Adapters
) -> tuple[str, messages.Text | None]:
    if not transcript_path or not session_id:
        return DEFER, None
    owed = built(owed, process_owed)
    stopped = stopped_at(owed.state_root(), safe_name(session_id), owed.files)
    now = ask_state(transcript_path, owed)
    found = problem(now, stopped)
    if not found:
        return DEFER, None
    if now.get(ASK) is not None:
        return DENY, found
    state = state_holding_call(transcript_path, tool_use_id, owed)
    held = problem(state, stopped) if state is not None else None
    return (DENY, held) if held else (DEFER, None)


def state_holding_call(transcript_path: str, tool_use_id: str | None, owed: Owed) -> State | None:
    if not tool_use_id:
        return None
    for attempt in range(CALL_REREADS):
        if attempt:
            owed.pause(CALL_REREAD_SECONDS)
        state = ask_state(transcript_path, owed)
        if tool_use_id in state.get(CALLS, []):
            return state
    return None
