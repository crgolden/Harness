import functools
import re
import string
from collections.abc import Callable, Iterable
from typing import Any, NamedTuple

from harness.hooks import parking_lot_fields, recorded_questions
from harness.hooks.goal_pin import normalised_words
from harness.hooks.landing_claims import asks_to_land
from harness.hooks.question_mentions import (
    RE_FENCE,
    RE_PARKED_SHORT_ID,
    RE_SHORT_ID_MENTION,
)
from harness.shared import claude_code_protocol as protocol
from harness.shared import deferred_pattern, json_fields, judge_names, plain_words
from harness.shared.adapter_set import Adapters, built
from harness.shared.stop_tokens import closing_question, token_line
from harness.transcripts import handle, session

PUSH_TOOLS = (protocol.PUSH_NOTIFICATION,)
NOT_WORD_BEFORE = r"(?<![a-z0-9])"
NON_WORD_RUN = r"[^a-z0-9]+"
NOT_WORD_AFTER = r"(?![a-z0-9])"

ID_SEPARATOR = "-"

QUESTION_SIGNAL = "allow:question-mark"
BLOCKER_SIGNAL = "allow:blocker-token"

NEEDED_TOKEN = "NEEDED"
RE_NEEDED_LINE = token_line(NEEDED_TOKEN)
NEGATED_WORD = "nothing"
NEGATIONS = (NEGATED_WORD, r"none", r"no", r"nil", r"n/?a", r"zero", r"nada", r"not\s+a\s+thing")
RE_NEEDED_NEGATED = deferred_pattern.deferred(r"^[\s*_`\-]*(" + "|".join(NEGATIONS) + r")\b", re.IGNORECASE)

RE_QUESTION_WORD = deferred_pattern.deferred(r"[a-z0-9']+")
REPEAT_QUESTION_SIMILARITY = 0.8
GOAL_WORD = "goal"
RE_GOAL_WORD = deferred_pattern.deferred(r"\b" + GOAL_WORD + r"\b", re.IGNORECASE)
PARKED_ID_SIMILARITY = 0.5
PARKED_NEEDED_MIN_WORDS = 4
OPENING_OPERATOR_RECORDS = 1
TOLD_TO_END_ON_NEEDED = "end the turn with a needed:"
ASCII_WORD = frozenset(string.ascii_lowercase + string.digits)

type Record = dict[str, Any]


class Parked(NamedTuple):
    operator_lines_at_most: Callable[[handle.Session, int], bool]
    newest_result: Callable[[handle.Session], session.NewestResult | None]
    pushed: Callable[[handle.Session, str, str | None], bool]
    recorded: Callable[[handle.Session], list[Record] | None]


def question_words(text: str | None) -> set[str]:
    return set(RE_QUESTION_WORD.findall(text.lower())) if text else set()


def same_question(first: str | None, second: str | None, similarity: float = REPEAT_QUESTION_SIMILARITY) -> bool:
    first_words, second_words = question_words(first), question_words(second)
    if not first_words or not second_words:
        return False
    return len(first_words & second_words) / len(first_words | second_words) >= similarity


def operator_records_at_most(transcript: handle.Session, limit: int, *, parked: Parked | Adapters) -> bool:
    if not transcript:
        return False
    return built(parked, process_parked).operator_lines_at_most(transcript, limit)


def asks_for_the_goal(
    text: str, signal: str, goal: str | None, transcript: handle.Session, *, parked: Parked | Adapters
) -> bool:
    if signal != QUESTION_SIGNAL:
        return False
    question = closing_question(text)
    if not question or not RE_GOAL_WORD.search(question):
        return False
    return goal is None or operator_records_at_most(transcript, OPENING_OPERATOR_RECORDS, parked=parked)


def asks_for_a_goal(text: str, signal: str, goal: str | None) -> bool:
    if goal is not None or signal not in (BLOCKER_SIGNAL, QUESTION_SIGNAL):
        return False
    asks = earning_asks(text, signal)
    return bool(asks) and all(RE_GOAL_WORD.search(ask) for ask in asks)


def parked_questions(transcript: handle.Session, *, parked: Parked | Adapters) -> list[tuple[str, str]]:
    return [(data[parking_lot_fields.QUESTION], doc_id) for data, doc_id in parked_writes(transcript, parked=parked)]


def parked_writes(transcript: handle.Session, *, parked: Parked | Adapters) -> list[tuple[Record, str]]:
    parked = built(parked, process_parked)
    if not transcript:
        return []
    return [(doc, doc[parking_lot_fields.ROW_ID]) for doc in parked.recorded(transcript) or []]


def short_id(doc_id: str) -> str:
    return plain_words.before(doc_id, ID_SEPARATOR).lower()


def is_parked(question: str | None, transcript: handle.Session, *, parked: Parked | Adapters) -> bool:
    mentioned = RE_SHORT_ID_MENTION.findall(question.lower()) if question else []
    for text, doc_id in parked_questions(transcript, parked=parked):
        lead = short_id(doc_id)
        if RE_PARKED_SHORT_ID.match(lead) and lead in mentioned and same_question(question, text, PARKED_ID_SIMILARITY):
            return True
        if same_question(question, text):
            return True
    return False


def unparked_needed(text: str, signal: str, transcript: handle.Session, *, parked: Parked | Adapters) -> str | None:
    if signal != BLOCKER_SIGNAL:
        return None
    named = [(question, short_id(doc_id)) for question, doc_id in parked_questions(transcript, parked=parked)]
    for ask in earning_asks(text, signal):
        if asks_to_land(ask):
            continue
        mentions = set(RE_SHORT_ID_MENTION.findall(ask.lower()))
        if any(
            (
                RE_PARKED_SHORT_ID.match(lead)
                and lead in mentions
                and len(set(RE_QUESTION_WORD.findall(question.lower()))) >= PARKED_NEEDED_MIN_WORDS
            )
            or same_question(ask, question)
            for question, lead in named
        ):
            continue
        return ask
    return None


def told_to_end_on_needed(transcript: handle.Session, *, parked: Parked | Adapters) -> bool:
    parked = built(parked, process_parked)
    try:
        newest = parked.newest_result(transcript)
    except OSError:
        return False
    return bool(
        newest is not None
        and newest.is_error
        and newest.text is not None
        and TOLD_TO_END_ON_NEEDED in newest.text.lower()
    )


def question_statuses(transcript: handle.Session, *, parked: Parked | Adapters) -> dict[str, str]:
    return recorded_questions.statuses(built(parked, process_parked).recorded(transcript) or [])


def parked_ids_named(ask: str, parked: Iterable[tuple[str, str]]) -> set[str]:
    mentions = set(RE_SHORT_ID_MENTION.findall(ask.lower()))
    named: set[str] = set()
    for question, doc_id in parked:
        lead = short_id(doc_id)
        if (RE_PARKED_SHORT_ID.match(lead) and lead in mentions) or same_question(ask, question):
            named.add(doc_id.lower())
    return named


def answered_asks(asks: list[str], transcript: handle.Session, *, parked: Parked | Adapters) -> list[str]:
    if not asks:
        return []
    parked = built(parked, process_parked)
    questions = parked_questions(transcript, parked=parked)
    statuses = question_statuses(transcript, parked=parked)
    return [
        ask
        for ask in asks
        if any(statuses.get(doc_id) == parking_lot_fields.ANSWERED for doc_id in parked_ids_named(ask, questions))
    ]


def without_goal_text(line: str, goal: str | None) -> str:
    words = normalised_words(goal).split() if goal else []
    if not words:
        return line
    pattern = NOT_WORD_BEFORE + NON_WORD_RUN.join(re.escape(word) for word in words) + NOT_WORD_AFTER
    return re.sub(pattern, " ", line, flags=re.IGNORECASE)


def earning_asks(text: str, signal: str) -> list[str]:
    if signal == BLOCKER_SIGNAL:
        return [p.strip() for p in RE_NEEDED_LINE.findall(RE_FENCE.sub("", text)) if not RE_NEEDED_NEGATED.match(p)]
    if signal == QUESTION_SIGNAL:
        question = closing_question(text)
        return [question] if question else []
    return []


def digits_from(text: str, start: int) -> str:
    end = start
    while end < len(text) and text[end].isdecimal():
        end += 1
    return text[start:end]


def opens_question_id(text: str, place: int) -> bool:
    return text[place].lower() == parking_lot_fields.QUESTION_LETTER and not (
        place and text[place - 1].lower() in ASCII_WORD
    )


def named_questions(text: str) -> list[str]:
    found = {
        parking_lot_fields.QUESTION_LETTER + digits
        for place in range(len(text))
        if opens_question_id(text, place) and (digits := digits_from(text, place + 1))
    }
    return sorted(found)


def pushed_questions(call: session.ToolCall) -> list[str]:
    text = json_fields.text(call.input, protocol.MESSAGE)
    return named_questions(text) if text else []


PUSHED_QUESTIONS = session.EditJudging((), PUSH_TOOLS, pushed_questions, judge_names.judge_name(pushed_questions))


def process_parked(adapters: Adapters) -> Parked:
    def at_most(transcript: handle.Session, limit: int) -> bool:
        return session.known_unless_missing(
            session.operator_lines_at_most(transcript, limit, transcripts=adapters), False
        )

    def newest(transcript: handle.Session) -> session.NewestResult | None:
        return session.known(session.newest_result(transcript, transcripts=adapters))

    def pushed(transcript: handle.Session, short: str, current: str | None) -> bool:
        found = session.judged_before(transcript, PUSHED_QUESTIONS, short, current, transcripts=adapters)
        return session.known(found)

    return Parked(
        operator_lines_at_most=at_most,
        newest_result=newest,
        pushed=pushed,
        recorded=functools.partial(recorded_questions.of_transcript, adapters=adapters),
    )
