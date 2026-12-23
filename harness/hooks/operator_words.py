from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from harness.shared import utc_marks
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

NEVER_SAID = 0.0
SAID_KINDS = frozenset({session.Said.TYPED, session.Said.REJECTED, session.Said.MID_TURN, session.Said.PROMPT_ONLY})
TYPED_KINDS = frozenset({session.Said.TYPED, session.Said.REJECTED})
ANSWERED_KINDS = frozenset({session.Said.ANSWERED})
GOAL_KINDS = frozenset({session.Said.GOAL})

type SaidRecord = tuple[str | None, str | None, str]
type Timed = list[tuple[float | None, str]]
type Scan = tuple[Timed, Timed, Timed]
type Messages = Callable[[handle.Session], list[session.OperatorMessage] | session.Unavailable]

OPERATOR_TEXT_SCANS: dict[tuple[handle.Session, session.TranscriptStamp], Scan] = {}


@dataclass(frozen=True)
class Words:
    transcript_stamp: Callable[[handle.Session], session.TranscriptStamp | None]
    messages: Messages
    answers: Callable[[handle.Session], list[tuple[str, Any]]]
    scans: dict[tuple[handle.Session, session.TranscriptStamp], Scan] = field(default_factory=dict)


def process_words(adapters: Adapters) -> Words:
    def messages(transcript: handle.Session) -> list[session.OperatorMessage] | session.Unavailable:
        found = session.operator_messages(transcript, transcripts=adapters)
        return found if found is session.Unavailable.MISSING else session.otherwise(found, [])

    def answers(transcript: handle.Session) -> list[tuple[str, Any]]:
        from harness.hooks import artifact_check

        return artifact_check.page_answers(transcript, adapters)

    def stamped(transcript: handle.Session) -> session.TranscriptStamp | None:
        return session.transcript_stamp(transcript, files=adapters.files)

    return Words(transcript_stamp=stamped, messages=messages, answers=answers, scans=OPERATOR_TEXT_SCANS)


def instant_text(at: datetime | None) -> str | None:
    return None if at is None else utc_marks.record_stamp(at)


def instant_seconds(at: datetime | None) -> float | None:
    return None if at is None else at.timestamp()


def said_records(
    transcript: handle.Session, kinds: frozenset[session.Said], *, words: Words | Adapters
) -> list[SaidRecord]:
    found = session.otherwise(built(words, process_words).messages(transcript), [])
    return [(message.uuid, instant_text(message.at), message.text) for message in found if message.said in kinds]


def typed_records(transcript: handle.Session, *, words: Words | Adapters) -> list[SaidRecord]:
    return said_records(transcript, TYPED_KINDS, words=words)


def answered_records(transcript: handle.Session, *, words: Words | Adapters) -> list[SaidRecord]:
    return said_records(transcript, ANSWERED_KINDS, words=words)


def parse_timestamp(value: object) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value).timestamp()
    except ValueError:
        return None


def operator_texts(
    transcript: handle.Session,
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

    scan = timed_operator_texts(transcript, words=words)
    if isinstance(scan, session.Unavailable):
        return scan
    said, pinned, answered = scan
    texts = [text for at, text in said if within(at)]
    if goals:
        texts += unique_texts((text for at, text in pinned if within(at)), texts)
    texts += [answer for at, answer in answered if within(at)]
    return texts


def unique_texts(found: Iterable[str], known: list[str]) -> list[str]:
    kept: list[str] = []
    for text in found:
        if text not in known and text not in kept:
            kept.append(text)
    return kept


def timed(found: list[session.OperatorMessage], kinds: frozenset[session.Said]) -> Timed:
    return [(instant_seconds(message.at), message.text) for message in found if message.said in kinds]


def silent_scan() -> Scan:
    return [], [], []


def timed_operator_texts(transcript: handle.Session, *, words: Words | Adapters) -> Scan | session.Unavailable:
    words = built(words, process_words)
    key: tuple[handle.Session, session.TranscriptStamp] | None = None
    if transcript:
        stamp = words.transcript_stamp(transcript)
        key = (transcript, stamp) if stamp is not None else None
    if key is not None and key in words.scans:
        return words.scans[key]
    found = words.messages(transcript)
    if isinstance(found, session.Unavailable):
        return found
    answered = [(parse_timestamp(answered_at), answer) for answered_at, answer in words.answers(transcript)]
    scan = (timed(found, SAID_KINDS), timed(found, GOAL_KINDS), answered)
    if key is not None:
        words.scans[key] = scan
    return scan
