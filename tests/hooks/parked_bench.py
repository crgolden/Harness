import json
import os
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.hooks import (
    artifact_call_log,
    parked_questions,
    parking_lot_fields,
    question_mentions,
    stop_tokens,
)
from harness.shared import artifact_db_calls, text_lines
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from tests.artifact_results import as_text, listed
from tests.fakes import FakeFiles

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


class Bench:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.transcript = os.path.join(self.files.temp, generated.file_name(protocol.TRANSCRIPT_SUFFIX))
        self.session = generated.session_id()
        self.page = generated.host()
        self.logged: list[Record] = []
        self.complete = False
        self.folded: list[tuple[str, tuple[bytes, ...]]] = []
        self.viewed: list[str] = []
        self.saved: dict[str, tuple[int, Any]] | None = None

    def parked(self) -> parked_questions.Parked:
        return parked_questions.Parked(
            files=self.files,
            fold=self.fold,
            view=self.view,
            log_complete=self.log_complete,
            logged_calls=self.logged_calls,
            session_of=self.session_of,
        )

    def fold(
        self,
        path: str,
        kind: str,
        needles: Sequence[bytes],
        initial: Callable[[], Any],
        step: parked_questions.Step,
        readers: parked_questions.Readers,
    ) -> Any:
        self.folded.append((kind, tuple(needles)))
        state = initial()
        for raw in self.files.read_lines(path):
            if any(needle.decode() in raw for needle in needles):
                state = step(state, json.loads(raw))
        return state

    def resumed_reads(self, records: list[Record], split: int) -> tuple[bool, Record]:
        self.saved = {}
        self.write(records[:split])
        self.reads()
        self.write(records)
        return self.reads()

    def view(
        self,
        path: str,
        kind: str,
        initial: Callable[[], Any],
        step: parked_questions.Step,
        readers: parked_questions.Readers,
    ) -> Any:
        self.viewed.append(kind)
        lines = self.files.read_lines(path)
        start, state = (self.saved or {}).get(kind, (text_lines.FILE_START, initial()))
        for raw in lines[start:]:
            state = step(state, json.loads(raw))
        if self.saved is not None:
            self.saved[kind] = (len(lines), json.loads(json.dumps(state)))
        return state

    def log_complete(self, session: str | None) -> bool:
        return self.complete and session == self.session

    def logged_calls(self, session: str) -> list[Record]:
        return self.logged if session == self.session else []

    def session_of(self, path: str | None) -> str | None:
        return self.session if path == self.transcript else None

    def write(self, records: list[Record]) -> None:
        self.files.write_text(
            self.transcript, text_lines.LINE_END.join(json.dumps(record) for record in records) + text_lines.LINE_END
        )

    def log(self, use_id: str, tool_input: Record, response: str, landed: datetime, is_error: bool = False) -> Record:
        logged = {
            artifact_call_log.ID: use_id,
            protocol.TOOL_NAME_FIELD: protocol.ARTIFACT_DATA,
            protocol.TOOL_INPUT_FIELD: tool_input,
            artifact_call_log.RESPONSE: response,
            artifact_call_log.AT: stamp(landed),
            artifact_call_log.COMPLETED_AT: stamp(landed),
            artifact_call_log.IS_ERROR: is_error,
        }
        self.logged.append(logged)
        return logged

    def reads(self) -> tuple[bool, Record]:
        return parked_questions.page_reads_this_turn(self.transcript, self.page, parked=self.parked())

    def reads_both_ways(self) -> tuple[tuple[bool, Record], tuple[bool, Record]]:
        self.complete = False
        folded = self.reads()
        self.complete = True
        return folded, self.reads()

    def writes(self) -> list[tuple[Record, str]]:
        return parked_questions.parked_writes(self.transcript, self.page, parked=self.parked())

    def questions(self) -> list[tuple[str, str]]:
        return parked_questions.parked_questions(self.transcript, self.page, parked=self.parked())


def use_id() -> str:
    return generated.lowercase_token()


def user(content: Any, at: datetime | None = None, **marks: Any) -> Record:
    record: Record = {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: content}, **marks}
    if at is not None:
        record[protocol.TIMESTAMP] = stamp(at)
    return record


def typed(at: datetime | None = None) -> Record:
    return user(generated.text(), at, **{protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN}})


def peer_turn(at: datetime | None = None) -> Record:
    return user(generated.text(), at, **{protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.PEER}})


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


def gate_feedback() -> Record:
    return feedback(stop_tokens.STOP_HOOK_MARK + generated.blank() + generated.text())


def call(identifier: str, tool_input: Record, at: datetime | None = None) -> Record:
    part = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.TOOL_NAME_FIELD: protocol.ARTIFACT_DATA,
        protocol.BLOCK_ID: identifier,
        protocol.TOOL_INPUT_FIELD: tool_input,
    }
    record: Record = {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [part]}}
    if at is not None:
        record[protocol.TIMESTAMP] = stamp(at)
    return record


def result(identifier: str, text: str, at: datetime | None = None, is_error: bool = False) -> Record:
    part = {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: identifier,
        protocol.CONTENT: text,
        protocol.IS_ERROR: is_error,
    }
    return user([part], at)


def park_input(page: str, document: str, question: str) -> Record:
    return {
        protocol.ACTION: protocol.ARTIFACT_SET,
        protocol.ARTIFACT_URL: page,
        protocol.COLLECTION: parking_lot_fields.QUESTIONS,
        protocol.DOC_ID: document,
        protocol.DOCUMENT_DATA: {
            parking_lot_fields.QUESTION: question,
            parking_lot_fields.STATUS: parking_lot_fields.OPEN,
        },
    }


def landed_park(page: str, document: str, question: str) -> list[Record]:
    identifier = use_id()
    return [call(identifier, park_input(page, document, question)), result(identifier, generated.text())]


def full_read(page: str) -> Record:
    return {
        protocol.ACTION: protocol.ARTIFACT_QUERY,
        protocol.ARTIFACT_URL: page,
        protocol.COLLECTION: parking_lot_fields.QUESTIONS,
        protocol.ARTIFACT_QUERY: {
            protocol.ARTIFACT_WHERE: [question_mentions.ANSWERED_FILTER],
            protocol.ARTIFACT_LIMIT: question_mentions.FULL_PAGE_LIMIT,
        },
    }


def incremental_read(page: str, since: datetime) -> Record:
    clause = [parking_lot_fields.ANSWERED_AT, artifact_db_calls.AFTER, stamp(since)]
    return {
        protocol.ACTION: protocol.ARTIFACT_QUERY,
        protocol.ARTIFACT_URL: page,
        protocol.COLLECTION: parking_lot_fields.QUESTIONS,
        protocol.ARTIFACT_QUERY: {
            protocol.ARTIFACT_WHERE: [question_mentions.ANSWERED_FILTER, clause],
            protocol.ARTIFACT_LIMIT: question_mentions.FULL_PAGE_LIMIT,
        },
    }


def documents(document: str, status: str, cursor: str | None = None) -> str:
    return as_text(listed([(document, {parking_lot_fields.STATUS: status})], cursor))


def read_records(identifier: str, tool_input: Record, answer: str, called: datetime, landed: datetime) -> list[Record]:
    return [call(identifier, tool_input, called), result(identifier, answer, landed)]
