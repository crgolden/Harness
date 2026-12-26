import functools
import json
import os
import re
from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import Any, Protocol

from harness.shared import claude_code_protocol as protocol
from harness.shared import deferred_pattern, messages, plain_words, stop_tokens
from harness.shared.adapter_set import Adapters, built
from harness.shared.safe_names import safe_name
from harness.transcripts import handle, session

VERB_GROUP = "verb"

DENY = "deny"
DEFER = "defer"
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
STOPPED_SUFFIX = ".stopped-at.json"
PROMPTED_SUFFIX = ".prompted-at.json"
SAID = "said"
ASK = "ask"
OFFSET = "offset"
MID_TURN = "mid_turn"
SPOKEN = "spoken"
CALLS = "calls"
SIZE = "size"
PREVIOUS = "previous"
SAID_WIDTH = 200
QUOTED_WIDTH = 120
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
RE_POLITE_REQUEST = deferred_pattern.deferred(
    lambda: re.compile(r"^(?:" + "|".join(POLITE_OPENERS) + r") " + YOU + r" (?:" + PLEASE + r" )?(?P<verb>[\w'-]+)")
)
PASTED_OPEN = protocol.TAG_OPEN + protocol.PASTED_CONTENT
PASTED_CLOSE = protocol.CLOSING_TAG_OPEN + protocol.PASTED_CONTENT + protocol.TAG_CLOSE
CODE_MARK = "`"
RE_SET_ASIDE = deferred_pattern.deferred(
    lambda: re.compile(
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
)
RE_SENTENCE_BREAK = deferred_pattern.deferred(lambda: re.compile(r"(?<=[.!?])\s+|\n+"))
RE_NOT_A_WORD = deferred_pattern.deferred(lambda: re.compile(r"[^\w\s'-]"))


type State = dict[str, Any]
type WorkJudge = tuple[Callable[[str], bool], Collection[str]]


class MarkFiles(Protocol):
    def size(self, path: str) -> int: ...

    def make_dirs(self, path: str) -> None: ...

    def write_text(self, path: str, text: str) -> None: ...

    def read_text(self, path: str) -> str: ...


@dataclass(frozen=True)
class Owed:
    files: MarkFiles
    turn: Callable[[handle.Session], session.Turn | session.Unavailable]
    judge: Callable[[], WorkJudge]
    state_root: Callable[[], str]


def stop_hook_judge() -> WorkJudge:
    from harness.hooks import stop_check

    return stop_check.directs_work, stop_check.DIRECTIVE_VERBS


def process_owed(adapters: Adapters) -> Owed:
    from harness.shared import claude_temp

    return Owed(
        files=adapters.files,
        turn=functools.partial(session.current_turn, transcripts=adapters),
        judge=stop_hook_judge,
        state_root=functools.partial(claude_temp.stop_hook_state_root_of, adapters),
    )


def sentences(text: str | None) -> list[str]:
    if not text:
        return []
    plain = RE_SET_ASIDE.sub(plain_words.SPACE, text)
    return [piece.strip() for piece in RE_SENTENCE_BREAK.split(plain) if piece.strip()]


def opening_words(sentence: str) -> list[str]:
    words = RE_NOT_A_WORD.sub(plain_words.SPACE, sentence.lower()).split()
    while words and next(iter(words)) in FILLERS:
        _, *words = words
    return words


def sentence_asks(sentence: str) -> bool:
    return sentence.rstrip().endswith(stop_tokens.QUESTION_MARK)


def directs_work(sentence: str, judge: Callable[[], WorkJudge]) -> bool:
    judged, verbs = judge()
    if judged(sentence):
        return True
    polite = RE_POLITE_REQUEST.match(plain_words.SPACE.join(opening_words(sentence)))
    return polite is not None and polite.group(VERB_GROUP) in verbs


def operator_asks(text: str | None, judge: Callable[[], WorkJudge]) -> bool:
    found = sentences(text)
    if not any(sentence_asks(sentence) for sentence in found):
        return False
    return not any(directs_work(sentence, judge) for sentence in found)


def state_of(turn: session.Turn, judge: Callable[[], WorkJudge]) -> State:
    said = turn.said
    asked = said is not None and operator_asks(said, judge)
    return {
        ASK: said[:SAID_WIDTH] if said is not None and asked else None,
        OFFSET: turn.start if asked or turn.mid_turn else None,
        MID_TURN: said[:SAID_WIDTH] if said is not None and turn.mid_turn else None,
        SPOKEN: turn.spoken,
        CALLS: list(turn.calls),
    }


def ask_state(transcript: handle.Session, owed: Owed, state_root: str, safe_id: str) -> State:
    turn = owed.turn(transcript)
    if isinstance(turn, session.Unavailable):
        turn = prompted_turn(state_root, safe_id, owed.files)
    return state_of(turn, owed.judge)


def stopped_path(state_root: str, safe_id: str) -> str:
    return os.path.join(state_root, safe_id + STOPPED_SUFFIX)


def prompted_path(state_root: str, safe_id: str) -> str:
    return os.path.join(state_root, safe_id + PROMPTED_SUFFIX)


def mark_prompted(transcript: handle.Session, session_id: object, prompt: object, owed: Owed | Adapters) -> None:
    if not transcript or not isinstance(prompt, str) or not prompt.strip():
        return
    place = built(owed, process_owed)
    try:
        size = session.end_mark(transcript, files=place.files)
        if isinstance(size, session.Unavailable):
            return
        state_root = place.state_root()
        given = session_id if isinstance(session_id, str) else None
        place.files.make_dirs(state_root)
        place.files.write_text(
            prompted_path(state_root, session.safe_id(transcript, given)), json.dumps({SIZE: size, SAID: prompt})
        )
    except OSError:
        return


def prompted_turn(state_root: str, safe_id: str, files: MarkFiles) -> session.Turn:
    try:
        found = json.loads(files.read_text(prompted_path(state_root, safe_id)))
    except OSError, ValueError:
        return session.NO_TURN
    if not isinstance(found, dict) or not isinstance(found.get(SAID), str):
        return session.NO_TURN
    return session.Turn(found[SAID], session.persisted_mark(found.get(SIZE)), False, False, ())


def mark_stopped(state_root: str, safe_id: str, transcript: handle.Session, owed: Owed | Adapters) -> None:
    if not transcript:
        return
    files = built(owed, process_owed).files
    try:
        size = session.end_mark(transcript, files=files)
        if isinstance(size, session.Unavailable):
            return
        before = stopped_at(state_root, safe_id, files)
        files.make_dirs(state_root)
        files.write_text(stopped_path(state_root, safe_id), json.dumps({SIZE: size, PREVIOUS: before}))
    except OSError:
        return


def stopped_at(state_root: str, safe_id: str, files: MarkFiles, field: str = SIZE) -> session.TranscriptMark | None:
    try:
        found = json.loads(files.read_text(stopped_path(state_root, safe_id)))
    except OSError, ValueError:
        return None
    return session.persisted_mark(found.get(field)) if isinstance(found, dict) else None


def stopped_before(state_root: str, safe_id: str, files: MarkFiles) -> session.TranscriptMark | None:
    return stopped_at(state_root, safe_id, files, PREVIOUS)


def carries_token(text: str | None) -> bool:
    if not text:
        return False
    return any(stop_tokens.token_line(token).search(text) for token in STOP_TOKENS)


def answering_stop(
    transcript: handle.Session, state_root: str, safe_id: str, text: str | None, owed: Owed | Adapters
) -> bool:
    if not transcript or not text or not text.strip() or carries_token(text):
        return False
    return ask_owed(transcript, state_root, safe_id, built(owed, process_owed))


def ask_owed(transcript: handle.Session, state_root: str, safe_id: str, owed: Owed) -> bool:
    state = ask_state(transcript, owed, state_root, safe_id)
    return state.get(ASK) is not None and since_stop(state.get(OFFSET), stopped_at(state_root, safe_id, owed.files))


def since_stop(offset: object, stopped: session.TranscriptMark | None) -> bool:
    return isinstance(offset, int) and (stopped is None or offset >= stopped)


ENDING_TOKENS = tuple(token for token in STOP_TOKENS if token != stop_tokens.REFUSING)


def carries_ending_token(text: str | None) -> bool:
    if not text:
        return False
    return any(stop_tokens.token_line(token).search(text) for token in ENDING_TOKENS)


def token_beside_answer(
    transcript: handle.Session, state_root: str, safe_id: str, text: str | None, owed: Owed | Adapters
) -> bool:
    if not transcript or not carries_ending_token(text):
        return False
    return ask_owed(transcript, state_root, safe_id, built(owed, process_owed))


def problem(state: State, stopped: session.TranscriptMark | None) -> messages.Text | None:
    if not since_stop(state.get(OFFSET), stopped):
        return None
    if state.get(ASK) is not None:
        return messages.text(REASON, ask=str(state[ASK])[:QUOTED_WIDTH])
    if state.get(MID_TURN) is None or state.get(SPOKEN):
        return None
    return messages.text(MID_TURN_REASON, said=str(state[MID_TURN])[:QUOTED_WIDTH])


def evaluate(
    transcript: handle.Session,
    session_id: str | None,
    tool_use_id: str | None,
    owed: Owed | Adapters,
    agent_id: str | None = None,
) -> tuple[str, messages.Text | None]:
    if not transcript or not session_id or (agent_id is not None and agent_id.strip()):
        return DEFER, None
    owed = built(owed, process_owed)
    state_root, safe_id = owed.state_root(), safe_name(session_id)
    stopped = stopped_at(state_root, safe_id, owed.files)
    now = ask_state(transcript, owed, state_root, safe_id)
    found = problem(now, stopped)
    if not found:
        return DEFER, None
    if now.get(ASK) is not None or (tool_use_id and tool_use_id in now.get(CALLS, [])):
        return DENY, found
    return DEFER, None
