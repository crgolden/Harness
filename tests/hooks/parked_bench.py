import json
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.hooks import (
    parked_questions,
    parking_lot_fields,
    record_rules,
    recorded_questions,
)
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, stop_tokens, text_lines
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from harness.transcripts import handle, session
from tests import operator_signer
from tests.fakes import FakeFiles, fake_adapters
from tests.transcript_records import compact_lines
from tests.transcripts import transcript_fixtures

type Record = dict[str, Any]

NEEDED = parked_questions.NEEDED_TOKEN + stop_tokens.TOKEN_COLON


def words(count: int) -> str:
    return generated.blank().join(generated.lowercase_token() for _ in range(count))


def question_of(count: int) -> str:
    return words(count) + stop_tokens.QUESTION_MARK


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def later(at: datetime) -> datetime:
    return at + timedelta(seconds=generated.number())


def stamp(at: datetime) -> str:
    return at.isoformat()


def doc_id() -> str:
    return (
        parking_lot_fields.QUESTION_LETTER
        + str(generated.number())
        + parked_questions.ID_SEPARATOR
        + generated.lowercase_token()
    )


def short(document: str) -> str:
    return parked_questions.short_id(document)


def recorded_question(document: str, *, withdrawn_at: str | None = None) -> Record:
    return {
        parking_lot_fields.ROW_ID: document,
        parking_lot_fields.QUESTION: question_of(parked_questions.PARKED_NEEDED_MIN_WORDS),
        parking_lot_fields.CONTEXT: generated.text(),
        parking_lot_fields.RECOMMENDATION: generated.text(),
        parking_lot_fields.OPTIONS: [generated.text()],
        record_rules.ASKEDAT: stamp(moment()),
        recorded_questions.WITHDRAWN_AT: withdrawn_at,
    }


def recorded_as(document: str, question: str) -> Record:
    return {**recorded_question(document), parking_lot_fields.QUESTION: question}


def recorded_answer(document: str) -> Record:
    return {
        parking_lot_fields.ROW_ID: document,
        parking_lot_fields.ANSWER: generated.text(),
        parking_lot_fields.ANSWERED_AT: stamp(moment()),
    }


def answered_question(asked: dict[str, Record], answer: Record) -> Record:
    document = answer[parking_lot_fields.ROW_ID]
    return {**asked.get(document, recorded_question(document)), **answer}


def keep_record(
    files: FakeFiles, adapters: Adapters, transcript: handle.Session, *held: Record, answers: tuple[Record, ...] = ()
) -> None:
    folder = recorded_questions.records_folder(claude_temp.account_root_of(adapters))
    session_id = session.session_id(transcript)
    asked = {row[parking_lot_fields.ROW_ID]: row for row in held}
    signed = [operator_signer.answered(session_id, answered_question(asked, row)) for row in answers]
    files.write_text(
        recorded_questions.record_path(folder, session_id), json.dumps({parking_lot_fields.QUESTIONS: held})
    )
    files.write_text(
        recorded_questions.operator_path(folder, session_id), json.dumps({parking_lot_fields.ANSWERED: signed})
    )


class Bench:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.transcript = transcript_fixtures.placed(self.files.temp)
        self.session = generated.session_id()
        self.adapters = fake_adapters(self.files)

    def keep_record(self, *held: Record, answers: tuple[Record, ...] = ()) -> None:
        keep_record(self.files, self.adapters, self.transcript, *held, answers=answers)

    def parked(self) -> parked_questions.Parked:
        return parked_questions.process_parked(self.adapters)

    def write(self, records: list[Record]) -> None:
        transcript_fixtures.write_bytes(self.files, self.transcript, compact_lines(*records))

    def questions(self) -> list[tuple[str, str]]:
        return parked_questions.parked_questions(self.transcript, parked=self.parked())


def use_id() -> str:
    return generated.lowercase_token()


def user(content: Any, at: datetime | None = None, **marks: Any) -> Record:
    record: Record = {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: content}, **marks}
    if at is not None:
        record[protocol.TIMESTAMP] = stamp(at)
    return record


def typed(at: datetime | None = None) -> Record:
    return user(generated.text(), at, **{protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN}})


def rider(at: datetime | None = None) -> Record:
    attachment = {
        protocol.TYPE: protocol.QUEUED_COMMAND,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.PROMPT: generated.text(),
    }
    record: Record = {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}
    if at is not None:
        record[protocol.TIMESTAMP] = stamp(at)
    return record


def feedback(body: str) -> Record:
    part = {protocol.TYPE: protocol.TEXT, protocol.TEXT: protocol.STOP_FEEDBACK_PREFIX + text_lines.LINE_END + body}
    return user([part], None, **{protocol.IS_META: True})


def result(identifier: str, text: str, at: datetime | None = None, is_error: bool = False) -> Record:
    part = {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: identifier,
        protocol.CONTENT: text,
        protocol.IS_ERROR: is_error,
    }
    return user([part], at)
