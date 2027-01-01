from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any, NamedTuple

from harness.shared import plain_words
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

NEVER_SAID = 0.0
SAID_KINDS = frozenset({session.Said.TYPED, session.Said.REJECTED, session.Said.MID_TURN, session.Said.PROMPT_ONLY})
GOAL_KINDS = frozenset({session.Said.GOAL})

type Saying = Callable[[handle.Session, session.Says, str], list[session.OperatorMessage] | session.Unavailable]
type Since = Callable[[handle.Session, datetime], list[session.OperatorMessage] | session.Unavailable]


class Words(NamedTuple):
    saying: Saying
    since: Since
    answers: Callable[[handle.Session], list[tuple[str, Any]]]


def process_words(adapters: Adapters) -> Words:
    def saying(
        transcript: handle.Session, says: session.Says, key: str
    ) -> list[session.OperatorMessage] | session.Unavailable:
        return session.operator_messages_saying(transcript, says, key, transcripts=adapters)

    def since(transcript: handle.Session, at: datetime) -> list[session.OperatorMessage] | session.Unavailable:
        return session.operator_messages_since(transcript, at, transcripts=adapters)

    def answers(transcript: handle.Session) -> list[tuple[str, Any]]:
        from harness.hooks import parking_lot_fields, recorded_questions

        return [
            (doc[parking_lot_fields.ANSWERED_AT], doc[parking_lot_fields.ANSWER])
            for doc in recorded_questions.answered(transcript, adapters=adapters)
        ]

    return Words(saying=saying, since=since, answers=answers)


def says_phrase(text: str, phrase: str) -> bool:
    return phrase in plain_words.normalised_words(text)


def instant_seconds(at: datetime | None) -> float | None:
    return None if at is None else at.timestamp()


def parse_timestamp(value: object) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return None


def operator_texts(
    transcript: handle.Session,
    says: session.Says,
    key: str,
    since: float | None = None,
    goals: bool = True,
    until: float | None = None,
    *,
    words: Words | Adapters,
) -> list[str] | session.Unavailable:
    def within(at: float | None) -> bool:
        if since is not None and (at or NEVER_SAID) <= since:
            return False
        return until is None or (at is not None and at <= until)

    words = built(words, process_words)
    found = words.saying(transcript, says, key)
    if isinstance(found, session.Unavailable):
        return found
    texts = [text for at, text in timed(found, SAID_KINDS) if within(at)]
    if goals:
        texts += unique_texts((text for at, text in timed(found, GOAL_KINDS) if within(at)), texts)
    texts += [
        answer
        for answered_at, answer in words.answers(transcript)
        if says(answer, key) and within(parse_timestamp(answered_at))
    ]
    return texts


def wrote_since(transcript: handle.Session, at: float, *, words: Words | Adapters) -> bool:
    words = built(words, process_words)
    found = session.otherwise(words.since(transcript, datetime.fromtimestamp(at, UTC)), [])
    said = [moment for moment, _ in timed(found, SAID_KINDS) if moment is not None and moment > at]
    answered = (parse_timestamp(answered_at) for answered_at, _ in words.answers(transcript))
    return bool(said) or any(moment is not None and moment > at for moment in answered)


def unique_texts(found: Iterable[str], known: list[str]) -> list[str]:
    kept: list[str] = []
    for text in found:
        if text not in known and text not in kept:
            kept.append(text)
    return kept


def timed(found: list[session.OperatorMessage], kinds: frozenset[session.Said]) -> list[tuple[float | None, str]]:
    return [(instant_seconds(message.at), message.text) for message in found if message.said in kinds]
