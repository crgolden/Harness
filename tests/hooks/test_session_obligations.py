import dataclasses
import json
import os
from typing import Any

from harness.hooks import parked_questions, parking_lot_fields, session_obligations, session_start
from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words, session_home, text_lines
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.hooks.parked_bench import (
    Bench,
    Record,
    call,
    doc_id,
    documents,
    full_read,
    landed_park,
    moment,
    park_input,
    read_records,
    result,
    short,
    typed,
    use_id,
)


class Duties:
    def __init__(self) -> None:
        self.bench = Bench()
        self.folders = [os.path.join(self.bench.files.temp, generated.lowercase_token())]
        self.start: session.SessionStart | None = None
        self.allowed: set[str] = set()
        self.errors: list[BaseException] = []
        self.unreadable = False
        self.pushes_read: list[handle.Session] = []
        self.pages_read: list[handle.Session] = []
        self.questions_read: list[handle.Session] = []

    def obligations(self) -> session_obligations.Obligations:
        return session_obligations.Obligations(
            files=self.bench.files,
            parking_dirs=self.parking_dirs,
            parked=dataclasses.replace(
                self.bench.parked(), pushed=self.pushes, page_calls=self.page_calls, question_docs=self.question_docs
            ),
            newest_start=self.newest_start,
            payload_path=self.payload_path,
            record=self.errors.append,
        )

    def parking_dirs(self, session_id: str) -> list[str]:
        return self.folders if session_id == self.bench.session else []

    def pushes(self, transcript: handle.Session, short_id: str, current: str | None) -> bool:
        self.pushes_read.append(transcript)
        if self.unreadable:
            raise OSError(transcript)
        return self.bench.parked().pushed(transcript, short_id, current)

    def question_docs(
        self, transcript: handle.Session, page_url: str | None, decides: session.DocTest
    ) -> list[session.DocCall]:
        self.questions_read.append(transcript)
        return self.bench.parked().question_docs(transcript, page_url, decides)

    def page_calls(self, transcript: handle.Session, page_url: str | None) -> list[session.PageCall]:
        self.pages_read.append(transcript)
        return self.bench.parked().page_calls(transcript, page_url)

    def newest_start(self, transcript: handle.Session) -> session.SessionStart | None:
        return self.start if transcript == self.bench.transcript else None

    def payload_path(self, path: str) -> str | None:
        return path if path in self.allowed else None

    def saved(self) -> str:
        return os.path.join(self.bench.files.temp, generated.file_name(session_home.JSON_SUFFIX))

    def state(self, folder: str, text: str) -> None:
        self.bench.files.write_text(os.path.join(folder, parking_lot_fields.STATE_FILE), text)

    def recorded(self) -> str | None:
        return session_obligations.recorded_parking_url(self.bench.session, self.obligations())

    def decision(self, text: str | None) -> str | None:
        return session_obligations.unparked_start_decision(
            text, self.bench.transcript, self.bench.page, obligations=self.obligations()
        )

    def withdrawn(self) -> set[str]:
        return session_obligations.session_withdrawn_ids(
            self.bench.transcript, self.bench.page, obligations=self.obligations()
        )

    def pushed(self, short_id: str) -> bool:
        return session_obligations.pushed_question(self.bench.transcript, self.obligations())(short_id)

    def unpushed(self) -> list[str]:
        return session_obligations.unpushed_parked_ids(
            self.bench.transcript, self.bench.page, obligations=self.obligations()
        )


def state_text(url: Any) -> str:
    return json.dumps({parking_lot_fields.STATE_URL: url})


def start_record(saved: str | None, text: str) -> session.SessionStart:
    return session.SessionStart(moment(), saved, False, text)


def marked_line() -> str:
    return session_start.OPERATOR_ACTION + generated.blank() + generated.text()


def parked_context(page: str, line: str) -> list[Record]:
    tool_input = park_input(page, doc_id(), generated.text())
    tool_input[protocol.DOCUMENT_DATA][parking_lot_fields.CONTEXT] = line
    identifier = use_id()
    return [call(identifier, tool_input), result(identifier, generated.text())]


def withdrawal(page: str, document: str) -> Record:
    tool_input = park_input(page, document, generated.text())
    tool_input[protocol.ACTION] = protocol.ARTIFACT_UPDATE
    tool_input[protocol.DOCUMENT_DATA] = {parking_lot_fields.STATUS: parking_lot_fields.WITHDRAWN}
    return tool_input


def landed(tool_input: Record, is_error: bool = False) -> list[Record]:
    identifier = use_id()
    return [call(identifier, tool_input), result(identifier, generated.text(), is_error=is_error)]


def push(text: str) -> Record:
    part = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: generated.lowercase_token(),
        protocol.TOOL_NAME_FIELD: protocol.PUSH_NOTIFICATION,
        protocol.TOOL_INPUT_FIELD: {protocol.MESSAGE: text},
    }
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [part]}}


def answered_read(page: str, document: str) -> list[Record]:
    answer = documents(document, parking_lot_fields.ANSWERED)
    return read_records(use_id(), full_read(page), answer, moment(), moment())


def test_must_read_the_page_url_from_the_sessions_state_file() -> None:
    duties, url = Duties(), generated.host()
    duties.state(picks.first(duties.folders), state_text(url))
    assert duties.recorded() == url


def test_must_read_a_state_file_opening_with_a_byte_order_mark() -> None:
    duties, url = Duties(), generated.host()
    duties.state(picks.first(duties.folders), plain_words.BYTE_ORDER_MARK + state_text(url))
    assert duties.recorded() == url


def test_must_read_the_next_folder_past_an_unparsable_state() -> None:
    duties, url = Duties(), generated.host()
    duties.folders.append(os.path.join(duties.bench.files.temp, generated.lowercase_token()))
    duties.state(picks.first(duties.folders), generated.text())
    duties.state(picks.last(duties.folders), state_text(url))
    assert duties.recorded() == url


def test_control_a_session_with_no_state_file_has_no_page() -> None:
    assert Duties().recorded() is None


def test_control_a_state_with_no_url_has_no_page() -> None:
    duties = Duties()
    duties.state(picks.first(duties.folders), state_text(None))
    assert duties.recorded() is None


def test_must_read_a_parked_questions_words_from_its_question_and_context() -> None:
    question, context = generated.text(), generated.text()
    data = {parking_lot_fields.QUESTION: question, parking_lot_fields.CONTEXT: context}
    assert session_obligations.question_words(data) == plain_words.SPACE.join((question, context))


def test_control_a_parked_question_with_no_context_reads_its_question_alone() -> None:
    question = generated.text()
    assert session_obligations.question_words({parking_lot_fields.QUESTION: question}) == question


def test_control_a_withdrawal_naming_no_document_withdraws_nothing() -> None:
    duties = Duties()
    nameless = withdrawal(duties.bench.page, doc_id())
    del nameless[protocol.DOC_ID]
    duties.bench.write([typed(), *landed(nameless)])
    assert duties.withdrawn() == set()


def test_must_count_a_withdrawal_a_later_question_write_follows() -> None:
    duties, document = Duties(), doc_id()
    reworded = landed_park(duties.bench.page, document, generated.text())
    duties.bench.write([typed(), *landed(withdrawal(duties.bench.page, document)), *reworded])
    assert duties.withdrawn() == {document}


def test_control_no_start_text_owes_no_parked_decision() -> None:
    duties = Duties()
    assert (
        session_obligations.unparked_start_decision(None, duties.bench.transcript, obligations=duties.obligations())
        is None
    )


def test_control_a_state_that_is_no_mapping_has_no_page() -> None:
    duties = Duties()
    duties.state(picks.first(duties.folders), json.dumps([generated.host()]))
    assert duties.recorded() is None


def test_control_no_session_id_has_no_page() -> None:
    assert session_obligations.recorded_parking_url(None, Duties().obligations()) is None


def test_must_hand_back_the_start_and_its_own_text_when_nothing_was_saved() -> None:
    duties = Duties()
    start = start_record(None, generated.text())
    duties.start = start
    assert session_obligations.session_start_context(duties.bench.transcript, duties.obligations()) == (
        start,
        start.text,
    )


def test_must_read_a_saved_context_inside_an_allowed_folder() -> None:
    duties, text = Duties(), generated.text()
    saved = duties.saved()
    duties.bench.files.write_text(saved, text)
    duties.allowed.add(saved)
    duties.start = start_record(saved, generated.text())
    assert session_obligations.session_start_context(duties.bench.transcript, duties.obligations()) == (
        duties.start,
        text,
    )


def test_must_block_reading_a_saved_context_outside_every_allowed_folder() -> None:
    duties = Duties()
    saved = duties.saved()
    duties.bench.files.write_text(saved, generated.text())
    duties.start = start_record(saved, generated.text())
    assert session_obligations.session_start_context(duties.bench.transcript, duties.obligations()) == (None, None)


def test_control_a_session_with_no_start_context_has_none() -> None:
    duties = Duties()
    assert session_obligations.session_start_context(duties.bench.transcript, duties.obligations()) == (None, None)


def test_must_record_the_error_a_saved_read_raised_and_hand_back_none() -> None:
    duties = Duties()
    saved = duties.saved()
    duties.allowed.add(saved)
    duties.start = start_record(saved, generated.text())
    assert session_obligations.session_start_context(duties.bench.transcript, duties.obligations()) == (None, None)
    assert [type(error) for error in duties.errors] == [FileNotFoundError]


def test_must_return_a_marked_line_no_parked_question_quotes() -> None:
    duties, line = Duties(), marked_line()
    duties.bench.write([typed()])
    assert (
        duties.decision(generated.text() + text_lines.LINE_END + line + text_lines.LINE_END + generated.text()) == line
    )


def test_control_a_marked_line_a_parked_context_quotes_in_full_is_parked() -> None:
    duties, line = Duties(), marked_line()
    duties.bench.write(parked_context(duties.bench.page, line))
    assert duties.decision(generated.text() + text_lines.LINE_END + line) is None


def test_must_return_a_marked_line_a_parked_context_quotes_only_in_part() -> None:
    duties, line = Duties(), marked_line()
    duties.bench.write(parked_context(duties.bench.page, picks.last(line.split(session_start.OPERATOR_ACTION))))
    assert duties.decision(line) == line


def test_must_return_the_first_marked_line_no_parked_question_quotes() -> None:
    duties, parked, unparked = Duties(), marked_line(), marked_line()
    duties.bench.write(parked_context(duties.bench.page, parked))
    assert duties.decision(parked + text_lines.LINE_END + unparked) == unparked


def test_control_a_marker_inside_a_line_hands_over_nothing() -> None:
    duties = Duties()
    duties.bench.write([typed()])
    assert duties.decision(generated.text() + generated.blank() + marked_line()) is None


def test_control_a_context_with_no_marked_line_reads_no_parked_question() -> None:
    duties = Duties()
    duties.bench.write([typed()])
    assert (duties.decision(generated.text()), duties.questions_read) == (None, [])


def test_must_read_a_landed_withdrawal_as_withdrawn() -> None:
    duties, document = Duties(), doc_id()
    duties.bench.write(landed(withdrawal(duties.bench.page, document)))
    assert duties.withdrawn() == {document}


def test_control_a_withdrawal_that_errored_withdraws_nothing() -> None:
    duties = Duties()
    duties.bench.write(landed(withdrawal(duties.bench.page, doc_id()), is_error=True))
    assert duties.withdrawn() == set()


def test_control_a_withdrawal_with_no_result_withdraws_nothing() -> None:
    duties = Duties()
    duties.bench.write([call(use_id(), withdrawal(duties.bench.page, doc_id()))])
    assert duties.withdrawn() == set()


def test_must_read_every_withdrawal_a_landed_batch_writes() -> None:
    duties, first, second = Duties(), doc_id(), doc_id()
    writes = [withdrawal(duties.bench.page, first), withdrawal(duties.bench.page, second)]
    batch = {
        protocol.ACTION: protocol.ARTIFACT_BATCH,
        protocol.ARTIFACT_URL: duties.bench.page,
        protocol.WRITES: writes,
    }
    duties.bench.write(landed(batch))
    assert duties.withdrawn() == {first, second}


def test_control_an_open_status_withdraws_nothing() -> None:
    duties = Duties()
    duties.bench.write(landed(park_input(duties.bench.page, doc_id(), generated.text())))
    assert duties.withdrawn() == set()


def test_control_a_withdrawal_in_another_collection_withdraws_nothing() -> None:
    duties = Duties()
    written = withdrawal(duties.bench.page, doc_id())
    written[protocol.COLLECTION] = generated.lowercase_token()
    duties.bench.write(landed(written))
    assert duties.withdrawn() == set()


def test_control_a_withdrawal_on_another_page_withdraws_nothing() -> None:
    duties = Duties()
    duties.bench.write(landed(withdrawal(generated.host(), doc_id())))
    assert duties.withdrawn() == set()


def test_control_no_transcript_withdraws_nothing() -> None:
    duties = Duties()
    obligations = duties.obligations()
    assert session_obligations.session_withdrawn_ids(handle.EMPTY, duties.bench.page, obligations=obligations) == set()


def test_must_count_only_the_withdrawals_whose_result_landed() -> None:
    duties, kept, refused = Duties(), doc_id(), doc_id()
    kept_id, refused_id = use_id(), use_id()
    duties.bench.write(
        [
            call(kept_id, withdrawal(duties.bench.page, kept)),
            result(kept_id, generated.text()),
            call(refused_id, withdrawal(duties.bench.page, refused)),
            result(refused_id, generated.text(), is_error=True),
        ]
    )
    assert duties.withdrawn() == {kept}


def test_must_read_a_question_a_push_named_in_capitals_as_pushed() -> None:
    duties, document = Duties(), doc_id()
    duties.bench.write([push(short(document).upper() + generated.blank() + generated.text())])
    assert duties.pushed(short(document)) is True


def test_control_a_transcript_with_no_push_pushed_no_question() -> None:
    duties = Duties()
    duties.bench.write([typed()])
    assert duties.pushed(short(doc_id())) is False


def test_control_an_unreadable_transcript_pushed_no_question() -> None:
    duties = Duties()
    duties.unreadable = True
    assert duties.pushed(short(doc_id())) is False


def test_control_a_push_whose_input_is_no_mapping_pushed_no_question() -> None:
    duties, document = Duties(), doc_id()
    pushed = push(short(document) + generated.blank() + generated.text())
    picks.first(pushed[protocol.MESSAGE][protocol.CONTENT])[protocol.TOOL_INPUT_FIELD] = generated.text()
    duties.bench.write([pushed])
    assert duties.pushed(short(document)) is False


def test_must_owe_a_push_for_an_open_parked_question_no_push_named() -> None:
    duties, document = Duties(), doc_id()
    duties.bench.write(landed_park(duties.bench.page, document, generated.text()))
    assert duties.unpushed() == [short(document)]


def test_control_a_push_naming_the_question_pays_it() -> None:
    duties, document = Duties(), doc_id()
    named = push(short(document) + generated.blank() + generated.text())
    duties.bench.write([*landed_park(duties.bench.page, document, generated.text()), named])
    assert duties.unpushed() == []


def test_must_owe_a_push_naming_a_longer_question_number() -> None:
    duties, document = Duties(), doc_id()
    longer = push(short(document) + str(generated.number()) + generated.blank() + generated.text())
    duties.bench.write([*landed_park(duties.bench.page, document, generated.text()), longer])
    assert duties.unpushed() == [short(document)]


def test_control_a_question_a_read_shows_answered_owes_no_push() -> None:
    duties, document = Duties(), doc_id()
    duties.bench.write(
        [*landed_park(duties.bench.page, document, generated.text()), *answered_read(duties.bench.page, document)]
    )
    assert duties.unpushed() == []


def test_control_a_question_the_session_withdrew_owes_no_push() -> None:
    duties, document = Duties(), doc_id()
    duties.bench.write(
        [*landed_park(duties.bench.page, document, generated.text()), *landed(withdrawal(duties.bench.page, document))]
    )
    assert duties.unpushed() == []


def test_must_name_each_short_id_once() -> None:
    duties, document = Duties(), doc_id()
    twin = short(document) + parked_questions.ID_SEPARATOR + generated.lowercase_token()
    duties.bench.write(
        [
            *landed_park(duties.bench.page, document, generated.text()),
            *landed_park(duties.bench.page, twin, generated.text()),
        ]
    )
    assert duties.unpushed() == [short(document)]


def test_control_no_parked_question_owes_nothing_and_reads_nothing() -> None:
    duties = Duties()
    duties.bench.write([typed()])
    assert (duties.unpushed(), duties.pushes_read) == ([], [])


def test_must_owe_no_read_once_every_open_parked_question_was_pushed() -> None:
    duties, document = Duties(), doc_id()
    named = push(short(document) + generated.blank() + generated.text())
    duties.bench.write([*landed_park(duties.bench.page, document, generated.text()), named])
    duties.unpushed()
    assert duties.pages_read == []
