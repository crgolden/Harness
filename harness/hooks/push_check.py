import functools
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from harness.hooks import landing_words, parked_questions, parking_lot_fields
from harness.ports import ErrorRecorder
from harness.shared import claude_code_protocol as protocol
from harness.shared import deferred_pattern, json_fields, messages, plain_words
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle

DENY = "deny"
DEFER = "defer"
DECISION_WORDS = ("approve", "answer", "decide", "choose", "sign in", "run")
DECISION_VERBS = "|".join(DECISION_WORDS)
OPERATOR_VERBS = landing_words.LANDING_ALTERNATION + "|" + DECISION_VERBS
NOTHING = "nothing"
NO = "no"
NEGATION_LINK = "to"
WORDS_BETWEEN = 3
RE_NEGATED_ASK = deferred_pattern.deferred(
    lambda: re.compile(
        rf"\b({NOTHING}|{NO}(?:\s+\w+){{0,{WORDS_BETWEEN}}})\s+{NEGATION_LINK}\s+(" + OPERATOR_VERBS + r")\b",
        re.IGNORECASE,
    )
)

LIST_JOIN = ", "
RE_OPERATOR_ASK = deferred_pattern.deferred(lambda: re.compile(r"\b(" + OPERATOR_VERBS + r")\b", re.IGNORECASE))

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


@dataclass(frozen=True)
class Pushes:
    repeated: Callable[[handle.Session, str, str | None], bool]
    named_before: Callable[[handle.Session, str, str | None], bool]
    parked: Callable[[handle.Session], list[tuple[Any, str]]]
    record: ErrorRecorder


def process_pushes(adapters: Adapters) -> Pushes:
    from harness.transcripts import session

    def repeated(transcript: handle.Session, message: str, current: str | None) -> bool:
        found = session.said_before(transcript, protocol.PUSH_NOTIFICATION, message, current, transcripts=adapters)
        return session.known(found)

    return Pushes(
        repeated=repeated,
        named_before=parked_questions.process_parked(adapters).pushed,
        parked=functools.partial(parked_questions.parked_questions, parked=adapters),
        record=adapters.record,
    )


def question_numbers(text: str) -> set[str]:
    return {short[len(parking_lot_fields.QUESTION_LETTER) :] for short in parked_questions.named_questions(text)}


def parked_numbers(transcript: handle.Session, pushes: Pushes) -> set[str] | None:
    if not transcript:
        return None
    try:
        writes = pushes.parked(transcript)
    except Exception as hook_error:
        pushes.record(hook_error)
        return None
    return {
        number
        for _, doc_id in writes
        for number in question_numbers(plain_words.before(doc_id, parked_questions.ID_SEPARATOR))
    }


def question_list(numbers: set[str]) -> str:
    return LIST_JOIN.join(parking_lot_fields.QUESTION_LETTER + number for number in sorted(numbers, key=int))


def unparked_decision(new: set[str], known: set[str] | None) -> tuple[str, messages.Text | None]:
    missing = new - known if known is not None else set()
    if missing:
        return DENY, messages.text(UNPARKED_REASON, ids=question_list(missing))
    return DEFER, None


def evaluate(
    tool_name: object,
    tool_input: object,
    transcript: handle.Session,
    tool_use_id: str | None = None,
    *,
    pushes: Pushes | Adapters,
) -> tuple[str, messages.Text | None]:
    raw = json_fields.text(tool_input, protocol.MESSAGE)
    if tool_name != protocol.PUSH_NOTIFICATION or raw is None:
        return DEFER, None
    found = built(pushes, process_pushes)
    if transcript and found.repeated(transcript, raw, tool_use_id):
        return DENY, messages.text(REPEAT_REASON)
    message = RE_NEGATED_ASK.sub(" ", raw)
    named = question_numbers(message)
    new = {
        number
        for number in named
        if not (transcript and found.named_before(transcript, parking_lot_fields.QUESTION_LETTER + number, tool_use_id))
    }
    if new:
        return unparked_decision(new, parked_numbers(transcript, found))
    if named:
        if landing_words.RE_LANDING_VERB.search(message):
            return DEFER, None
        return DENY, messages.text(REPEATED_IDS_REASON, ids=question_list(named))
    return (DEFER, None) if RE_OPERATOR_ASK.search(message) else (DENY, messages.text(NOTHING_REASON))
