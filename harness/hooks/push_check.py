import functools
import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from harness.hooks import landing_words, parked_questions
from harness.ports import ErrorRecorder
from harness.shared import claude_code_protocol as protocol
from harness.shared import json_fields, messages, plain_words
from harness.shared.adapter_set import Adapters, built

DENY = "deny"
DEFER = "defer"
PUSH_NEEDLES = (json.dumps(protocol.PUSH_NOTIFICATION).encode(),)
DECISION_WORDS = ("approve", "answer", "decide", "choose", "sign in", "run")
DECISION_VERBS = "|".join(DECISION_WORDS)
OPERATOR_VERBS = landing_words.LANDING_ALTERNATION + "|" + DECISION_VERBS
NOTHING = "nothing"
NO = "no"
NEGATION_LINK = "to"
WORDS_BETWEEN = 3
RE_NEGATED_ASK = re.compile(
    rf"\b({NOTHING}|{NO}(?:\s+\w+){{0,{WORDS_BETWEEN}}})\s+{NEGATION_LINK}\s+(" + OPERATOR_VERBS + r")\b",
    re.IGNORECASE,
)

QUESTION_PREFIX = "q"
ID_JOIN = "-"
LIST_JOIN = ", "
RE_QUESTION_ID = re.compile(r"(?<![a-z0-9])" + QUESTION_PREFIX + r"(\d+)(?!\d)", re.IGNORECASE)
RE_OPERATOR_ASK = re.compile(r"\b(" + OPERATOR_VERBS + r")\b", re.IGNORECASE)

REPEAT_REASON = messages.Message(
    "push_check.REPEAT_REASON",
    "Blocked: this push repeats an earlier one word for word. A push is for something the operator can act on now, "
    "once; they have already seen this one. End the turn without it.",
)
NOTHING_REASON = messages.Message(
    "push_check.NOTHING_REASON",
    "Blocked: this push asks the operator nothing: it names no newly parked question and no landing or decision "
    "only they can make. A status, a running gate or an idle cycle is not a push. End the turn without it.",
)
UNPARKED_REASON = messages.Message(
    "push_check.UNPARKED_REASON",
    "Blocked: this push names {ids}, which this session never parked on its page (no questions write of it came "
    "back without an error), so the operator would look for a question that is not there. Park it, read it back by "
    "id, then push.",
)
REPEATED_IDS_REASON = messages.Message(
    "push_check.REPEATED_IDS_REASON",
    "Blocked: every question this push names ({ids}) was already named by an earlier push, so it re-asks. Push a "
    "question once; the operator answers it on the page. End the turn without it.",
)


PUSHES_KIND = "pushed messages"
PUSHED = "pushed"

type Record = dict[str, Any]
type Step = Callable[[Record, Record], Record]
type Fold = Callable[[str, str, Sequence[bytes], Callable[[], Record], Step], Record]


@dataclass(frozen=True)
class Pushes:
    fold: Fold
    parked: Callable[[str], list[tuple[Any, str]]]
    record: ErrorRecorder


def process_pushes(adapters: Adapters) -> Pushes:
    from harness.transcripts import folding, queries

    pushed = queries.tools(protocol.PUSH_NOTIFICATION)

    def fold(path: str, kind: str, needles: Sequence[bytes], initial: Callable[[], Record], step: Step) -> Record:
        folded = folding.fold(path, kind, pushed, needles, initial, step, transcripts=adapters)
        return initial() if folded is None else folded

    return Pushes(
        fold=fold,
        parked=functools.partial(parked_questions.parked_questions, parked=adapters),
        record=adapters.record,
    )


def normalized(text: str) -> str:
    return " ".join(text.lower().split())


def pushed_message(part: object) -> list[Any] | None:
    if not isinstance(part, dict) or part.get(protocol.TYPE) != protocol.TOOL_USE:
        return None
    if part.get(protocol.TOOL_NAME_FIELD) != protocol.PUSH_NOTIFICATION:
        return None
    pushed = part.get(protocol.TOOL_INPUT_FIELD)
    message = json_fields.text(pushed, protocol.MESSAGE) if isinstance(pushed, dict) else None
    return None if message is None else [part.get(protocol.BLOCK_ID), message]


def no_pushes() -> Record:
    return {PUSHED: []}


def kept_pushes(state: Record, record: Record) -> Record:
    content = (record.get(protocol.MESSAGE) or {}).get(protocol.CONTENT)
    found = [pushed for part in (content if isinstance(content, list) else []) if (pushed := pushed_message(part))]
    return {PUSHED: [*state[PUSHED], *found]} if found else state


def earlier_pushes(transcript_path: str, current: str | None, pushes: Pushes) -> list[str]:
    folded = pushes.fold(transcript_path, PUSHES_KIND, PUSH_NEEDLES, no_pushes, kept_pushes)
    return [message for block_id, message in folded[PUSHED] if current is None or block_id != current]


def parked_numbers(transcript_path: str | None, pushes: Pushes) -> set[str] | None:
    if not transcript_path:
        return None
    try:
        writes = pushes.parked(transcript_path)
    except Exception as hook_error:
        pushes.record(hook_error)
        return None
    return {
        match.lower() for _, doc_id in writes for match in RE_QUESTION_ID.findall(plain_words.before(doc_id, ID_JOIN))
    }


def question_list(numbers: set[str]) -> str:
    return LIST_JOIN.join(QUESTION_PREFIX + number for number in sorted(numbers, key=int))


def unparked_decision(new: set[str], known: set[str] | None) -> tuple[str, messages.Text | None]:
    missing = new - known if known is not None else set()
    if missing:
        return DENY, messages.text(UNPARKED_REASON, ids=question_list(missing))
    return DEFER, None


def evaluate(
    tool_name: object,
    tool_input: object,
    transcript_path: str | None = None,
    tool_use_id: str | None = None,
    *,
    pushes: Pushes | Adapters,
) -> tuple[str, messages.Text | None]:
    raw = json_fields.text(tool_input, protocol.MESSAGE)
    if tool_name != protocol.PUSH_NOTIFICATION or raw is None:
        return DEFER, None
    found = built(pushes, process_pushes)
    before = earlier_pushes(transcript_path, tool_use_id, found) if transcript_path else []
    if normalized(raw) in {normalized(text) for text in before}:
        return DENY, messages.text(REPEAT_REASON)
    message = RE_NEGATED_ASK.sub(" ", raw)
    named = {match.lower() for match in RE_QUESTION_ID.findall(message)}
    pushed = {match.lower() for text in before for match in RE_QUESTION_ID.findall(text)}
    new = named - pushed
    if new:
        return unparked_decision(new, parked_numbers(transcript_path, found))
    if named:
        if landing_words.RE_LANDING_VERB.search(message):
            return DEFER, None
        return DENY, messages.text(REPEATED_IDS_REASON, ids=question_list(named))
    return (DEFER, None) if RE_OPERATOR_ASK.search(message) else (DENY, messages.text(NOTHING_REASON))
