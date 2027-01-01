import copy
import os

from harness.hooks import parked_questions, parking_lot_fields, session_obligations, start_lines
from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words, session_home, text_lines
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.hooks.parked_bench import (
    Bench,
    Record,
    doc_id,
    moment,
    recorded_answer,
    recorded_question,
    short,
    stamp,
    typed,
)


class Duties:
    def __init__(self) -> None:
        self.bench = Bench()
        self.start: session.SessionStart | None = None
        self.allowed: set[str] = set()
        self.errors: list[BaseException] = []
        self.unreadable = False
        self.pushes_read: list[handle.Session] = []
        self.questions_read: list[handle.Session] = []

    def obligations(self) -> session_obligations.Obligations:
        return session_obligations.Obligations(
            files=self.bench.files,
            parked=copy.replace(self.bench.parked(), pushed=self.pushes, recorded=self.recorded),
            newest_start=self.newest_start,
            payload_path=self.payload_path,
            record=self.errors.append,
        )

    def recorded(self, transcript: handle.Session) -> list[Record] | None:
        self.questions_read.append(transcript)
        return self.bench.parked().recorded(transcript)

    def pushes(self, transcript: handle.Session, short_id: str, current: str | None) -> bool:
        self.pushes_read.append(transcript)
        if self.unreadable:
            raise OSError(transcript)
        return self.bench.parked().pushed(transcript, short_id, current)

    def newest_start(self, transcript: handle.Session) -> session.SessionStart | None:
        return self.start if transcript == self.bench.transcript else None

    def payload_path(self, path: str) -> str | None:
        return path if path in self.allowed else None

    def saved(self) -> str:
        return os.path.join(self.bench.files.temp, generated.file_name(session_home.JSON_SUFFIX))

    def decision(self, text: str | None) -> str | None:
        return session_obligations.unparked_start_decision(text, self.bench.transcript, obligations=self.obligations())

    def pushed(self, short_id: str) -> bool:
        return session_obligations.pushed_question(self.bench.transcript, self.obligations())(short_id)

    def unpushed(self) -> list[str]:
        return session_obligations.unpushed_parked_ids(self.bench.transcript, obligations=self.obligations())


def start_record(saved: str | None, text: str) -> session.SessionStart:
    return session.SessionStart(moment(), saved, text)


def marked_line() -> str:
    return start_lines.OPERATOR_ACTION + generated.blank() + generated.text()


def quoting(line: str) -> Record:
    return {**recorded_question(doc_id()), parking_lot_fields.CONTEXT: line}


def push(text: str) -> Record:
    part = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: generated.lowercase_token(),
        protocol.TOOL_NAME_FIELD: protocol.PUSH_NOTIFICATION,
        protocol.TOOL_INPUT_FIELD: {protocol.MESSAGE: text},
    }
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [part]}}


def test_must_read_a_parked_questions_words_from_its_question_and_context() -> None:
    question, context = generated.text(), generated.text()
    data = {parking_lot_fields.QUESTION: question, parking_lot_fields.CONTEXT: context}
    assert session_obligations.question_words(data) == plain_words.SPACE.join((question, context))


def test_control_a_parked_question_with_no_context_reads_its_question_alone() -> None:
    question = generated.text()
    assert session_obligations.question_words({parking_lot_fields.QUESTION: question}) == question


def test_control_no_start_text_owes_no_parked_decision() -> None:
    duties = Duties()
    assert (
        session_obligations.unparked_start_decision(None, duties.bench.transcript, obligations=duties.obligations())
        is None
    )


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
    duties.bench.keep_record(quoting(line))
    assert duties.decision(generated.text() + text_lines.LINE_END + line) is None


def test_must_return_a_marked_line_a_parked_context_quotes_only_in_part() -> None:
    duties, line = Duties(), marked_line()
    duties.bench.keep_record(quoting(picks.last(line.split(start_lines.OPERATOR_ACTION))))
    assert duties.decision(line) == line


def test_must_return_the_first_marked_line_no_parked_question_quotes() -> None:
    duties, parked, unparked = Duties(), marked_line(), marked_line()
    duties.bench.keep_record(quoting(parked))
    assert duties.decision(parked + text_lines.LINE_END + unparked) == unparked


def test_control_a_marker_inside_a_line_hands_over_nothing() -> None:
    duties = Duties()
    duties.bench.write([typed()])
    assert duties.decision(generated.text() + generated.blank() + marked_line()) is None


def test_control_a_context_with_no_marked_line_reads_no_parked_question() -> None:
    duties = Duties()
    duties.bench.write([typed()])
    assert (duties.decision(generated.text()), duties.questions_read) == (None, [])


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
    duties.bench.keep_record(recorded_question(document))
    duties.bench.write([typed()])
    assert duties.unpushed() == [short(document)]


def test_control_a_push_naming_the_question_pays_it() -> None:
    duties, document = Duties(), doc_id()
    duties.bench.keep_record(recorded_question(document))
    duties.bench.write([push(short(document) + generated.blank() + generated.text())])
    assert duties.unpushed() == []


def test_must_owe_a_push_naming_a_longer_question_number() -> None:
    duties, document = Duties(), doc_id()
    duties.bench.keep_record(recorded_question(document))
    duties.bench.write([push(short(document) + str(generated.number()) + generated.blank() + generated.text())])
    assert duties.unpushed() == [short(document)]


def test_control_an_answered_question_owes_no_push() -> None:
    duties, document = Duties(), doc_id()
    duties.bench.keep_record(recorded_question(document), answers=(recorded_answer(document),))
    duties.bench.write([typed()])
    assert duties.unpushed() == []


def test_control_a_question_the_session_withdrew_owes_no_push() -> None:
    duties = Duties()
    duties.bench.keep_record(recorded_question(doc_id(), withdrawn_at=stamp(moment())))
    duties.bench.write([typed()])
    assert duties.unpushed() == []


def test_must_name_each_short_id_once() -> None:
    duties, document = Duties(), doc_id()
    twin = short(document) + parked_questions.ID_SEPARATOR + generated.lowercase_token()
    duties.bench.keep_record(recorded_question(document), recorded_question(twin))
    duties.bench.write([typed()])
    assert duties.unpushed() == [short(document)]


def test_control_no_parked_question_owes_nothing_and_reads_nothing() -> None:
    duties = Duties()
    duties.bench.write([typed()])
    assert (duties.unpushed(), duties.pushes_read) == ([], [])
