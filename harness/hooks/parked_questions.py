import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from harness.hooks import parking_lot_fields
from harness.hooks.goal_pin import normalised_words
from harness.hooks.landing_claims import asks_to_land
from harness.hooks.question_mentions import (
    RE_FENCE,
    RE_PARKED_SHORT_ID,
    RE_SHORT_ID_MENTION,
    PageReads,
    ReadHistory,
    full_read,
    on_page,
)
from harness.hooks.stop_tokens import closing_question, token_line
from harness.shared import claude_code_protocol as protocol
from harness.shared import json_fields, plain_words
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

ARTIFACT_TOOLS = (protocol.ARTIFACT_DATA,)
PUSH_TOOLS = (protocol.PUSH_NOTIFICATION,)
NOT_WORD_BEFORE = r"(?<![a-z0-9])"
NON_WORD_RUN = r"[^a-z0-9]+"
NOT_WORD_AFTER = r"(?![a-z0-9])"

QUEUED = "QUEUED:"
ID_SEPARATOR = "-"

ALLOW_QUEUED_FOR_GATE = "allow:queued-for-gate"

QUESTION_SIGNAL = "allow:question-mark"
BLOCKER_SIGNAL = "allow:blocker-token"

NEEDED_TOKEN = "NEEDED"
RE_NEEDED_LINE = token_line(NEEDED_TOKEN)
NEGATED_WORD = "nothing"
NEGATIONS = (NEGATED_WORD, r"none", r"no", r"nil", r"n/?a", r"zero", r"nada", r"not\s+a\s+thing")
RE_NEEDED_NEGATED = re.compile(r"^[\s*_`\-]*(" + "|".join(NEGATIONS) + r")\b", re.IGNORECASE)

RE_QUESTION_WORD = re.compile(r"[a-z0-9']+")
REPEAT_QUESTION_SIMILARITY = 0.8
GOAL_WORD = "goal"
RE_GOAL_WORD = re.compile(r"\b" + GOAL_WORD + r"\b", re.IGNORECASE)
PARKED_ID_SIMILARITY = 0.5
PARKED_NEEDED_MIN_WORDS = 4
OPENING_OPERATOR_RECORDS = 1
TOLD_TO_END_ON_NEEDED = "end the turn with a needed:"

type Record = dict[str, Any]


@dataclass(frozen=True)
class Parked:
    question_calls: Callable[[handle.Session], list[session.ToolCall]]
    page_calls: Callable[[handle.Session, str | None], list[session.PageCall]]
    operator_lines_at_most: Callable[[handle.Session, int], bool]
    newest_result: Callable[[handle.Session], session.NewestResult | None]
    pushes: Callable[[handle.Session], list[str]]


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


def parked_questions(
    transcript: handle.Session, page_url: str | None = None, *, parked: Parked | Adapters
) -> list[tuple[str, str]]:
    return [
        (data[parking_lot_fields.QUESTION], doc_id)
        for data, doc_id in parked_writes(transcript, page_url, parked=parked)
    ]


def parked_writes(
    transcript: handle.Session, page_url: str | None = None, *, parked: Parked | Adapters
) -> list[tuple[Record, str]]:
    parked = built(parked, process_parked)
    if not transcript:
        return []
    return [
        (data, doc_id)
        for call in landed_page_writes(transcript, page_url, parked)
        for data, doc_id in question_writes(call.input)
    ]


def landed_page_writes(transcript: handle.Session, page_url: str | None, parked: Parked) -> list[session.ToolCall]:
    return [
        call
        for call in parked.question_calls(transcript)
        if on_page(call.input, page_url) and call.result is not None and not call.result.is_error
    ]


def writes_questions(_name: str, given: Mapping[str, Any]) -> bool:
    action = given.get(protocol.ACTION)
    return action == protocol.ARTIFACT_BATCH or (
        given.get(protocol.COLLECTION) == parking_lot_fields.QUESTIONS
        and action in (protocol.ARTIFACT_SET, protocol.ARTIFACT_UPDATE)
    )


def question_writes(call: Mapping[str, Any]) -> list[tuple[Record, str]]:
    writes = call.get(protocol.WRITES) if call.get(protocol.ACTION) == protocol.ARTIFACT_BATCH else [call]
    found: list[tuple[Record, str]] = []
    for write in writes if isinstance(writes, list) else []:
        data = write.get(protocol.DOCUMENT_DATA) if isinstance(write, dict) else None
        doc_id = json_fields.text(write, protocol.DOC_ID)
        if (
            write.get(protocol.COLLECTION) == parking_lot_fields.QUESTIONS
            and isinstance(data, dict)
            and isinstance(data.get(parking_lot_fields.QUESTION), str)
            and doc_id
        ):
            found.append((data, doc_id))
    return found


def short_id(doc_id: str) -> str:
    return plain_words.before(doc_id, ID_SEPARATOR).lower()


def is_parked(
    question: str | None, transcript: handle.Session, page_url: str | None = None, *, parked: Parked | Adapters
) -> bool:
    mentioned = RE_SHORT_ID_MENTION.findall(question.lower()) if question else []
    for text, doc_id in parked_questions(transcript, page_url, parked=parked):
        lead = short_id(doc_id)
        if RE_PARKED_SHORT_ID.match(lead) and lead in mentioned and same_question(question, text, PARKED_ID_SIMILARITY):
            return True
        if same_question(question, text):
            return True
    return False


def unparked_needed(
    text: str, signal: str, transcript: handle.Session, page_url: str | None = None, *, parked: Parked | Adapters
) -> str | None:
    if signal != BLOCKER_SIGNAL:
        return None
    named = [(question, short_id(doc_id)) for question, doc_id in parked_questions(transcript, page_url, parked=parked)]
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


def page_reads_this_turn(
    transcript: handle.Session, page_url: str | None = None, *, parked: Parked | Adapters
) -> tuple[bool, Record]:
    parked = built(parked, process_parked)
    history = ReadHistory()
    reads = PageReads(page_url, history)
    turn_begun = False
    for call in parked.page_calls(transcript, page_url):
        if call.this_turn and not turn_begun:
            turn_begun = True
            reads = PageReads(page_url, history)
        if not call.is_error:
            reads.take(call.input, call.text, call.at)
    if not turn_begun:
        reads = PageReads(page_url, history)
    return reads.covers_all, dict(reads.statuses)


def parked_ids_named(ask: str, parked: Iterable[tuple[str, str]]) -> set[str]:
    mentions = set(RE_SHORT_ID_MENTION.findall(ask.lower()))
    named: set[str] = set()
    for question, doc_id in parked:
        lead = short_id(doc_id)
        if (RE_PARKED_SHORT_ID.match(lead) and lead in mentions) or same_question(ask, question):
            named.add(doc_id.lower())
    return named


def parked_ask_states(
    asks: list[str], transcript: handle.Session, page_url: str | None = None, *, parked: Parked | Adapters
) -> tuple[list[str], list[str]]:
    if not asks:
        return [], []
    parked = built(parked, process_parked)
    questions = parked_questions(transcript, page_url, parked=parked)
    covers_all, statuses = page_reads_this_turn(transcript, page_url, parked=parked)
    answered: list[str] = []
    unread_asks: list[str] = []
    for ask in asks:
        named = parked_ids_named(ask, questions)
        if any(statuses.get(doc_id) == parking_lot_fields.ANSWERED for doc_id in named):
            answered.append(ask)
        elif not covers_all and any(doc_id not in statuses for doc_id in named):
            unread_asks.append(ask)
    return answered, unread_asks


def without_goal_text(line: str, goal: str | None) -> str:
    words = normalised_words(goal).split() if goal else []
    if not words:
        return line
    pattern = NOT_WORD_BEFORE + NON_WORD_RUN.join(re.escape(word) for word in words) + NOT_WORD_AFTER
    return re.sub(pattern, " ", line, flags=re.IGNORECASE)


WAIT_SIGNALS = (ALLOW_QUEUED_FOR_GATE, "allow:waiting-on-own-gate", "allow:queued-on-peer-wait")


def earning_asks(text: str, signal: str) -> list[str]:
    if signal == BLOCKER_SIGNAL:
        return [p.strip() for p in RE_NEEDED_LINE.findall(RE_FENCE.sub("", text)) if not RE_NEEDED_NEGATED.match(p)]
    if signal == QUESTION_SIGNAL:
        question = closing_question(text)
        return [question] if question else []
    return []


def wants_message(_name: str, _given: Mapping[str, Any]) -> bool:
    return True


def process_parked(adapters: Adapters) -> Parked:
    def question_calls(transcript: handle.Session) -> list[session.ToolCall]:
        found = session.tool_calls(transcript, ARTIFACT_TOOLS, transcripts=adapters, whole=writes_questions)
        return session.known_unless_missing(found, [])

    def page_calls(transcript: handle.Session, page_url: str | None) -> list[session.PageCall]:
        found = session.page_calls(transcript, page_url, parking_lot_fields.QUESTIONS, full_read, transcripts=adapters)
        return session.known(found)

    def at_most(transcript: handle.Session, limit: int) -> bool:
        return session.known_unless_missing(
            session.operator_lines_at_most(transcript, limit, transcripts=adapters), False
        )

    def newest(transcript: handle.Session) -> session.NewestResult | None:
        return session.known(session.newest_result(transcript, transcripts=adapters))

    def pushes(transcript: handle.Session) -> list[str]:
        calls = session.known(session.tool_calls(transcript, PUSH_TOOLS, transcripts=adapters, whole=wants_message))
        return [text for call in calls if (text := json_fields.text(call.input, protocol.MESSAGE)) is not None]

    return Parked(
        question_calls=question_calls,
        page_calls=page_calls,
        operator_lines_at_most=at_most,
        newest_result=newest,
        pushes=pushes,
    )
