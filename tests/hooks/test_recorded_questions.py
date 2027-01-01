import json
import os

from harness.hooks import (
    parked_questions,
    parking_lot_fields,
    recorded_questions,
    signed_words,
    stop_check,
)
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, session_home
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import fake_adapters, generated_environ
from tests.hooks.parked_bench import (
    Bench,
    Record,
    doc_id,
    moment,
    recorded_answer,
    recorded_question,
    stamp,
)


def found(bench: Bench) -> list[recorded_questions.Doc] | None:
    return recorded_questions.of_transcript(bench.transcript, adapters=bench.adapters)


def place(bench: Bench) -> str | None:
    return recorded_questions.recorded_place(session.session_id(bench.transcript), adapters=bench.adapters)


def test_must_read_each_recorded_question_with_its_status() -> None:
    bench, waiting, settled, dropped = Bench(), doc_id(), doc_id(), doc_id()
    bench.keep_record(
        recorded_question(waiting),
        recorded_question(settled),
        recorded_question(dropped, withdrawn_at=stamp(moment())),
        answers=(recorded_answer(settled),),
    )
    docs = found(bench)
    assert docs is not None
    assert recorded_questions.statuses(docs) == {
        waiting: parking_lot_fields.OPEN,
        settled: parking_lot_fields.ANSWERED,
        dropped: parking_lot_fields.WITHDRAWN,
    }


def test_must_carry_the_operators_answer_on_its_question() -> None:
    bench, document = Bench(), doc_id()
    question, answer = recorded_question(document), recorded_answer(document)
    bench.keep_record(question, answers=(answer,))
    assert found(bench) == [{**question, **answer, parking_lot_fields.STATUS: parking_lot_fields.ANSWERED}]


def test_control_an_answer_a_script_wrote_leaves_its_question_open() -> None:
    bench, question = Bench(), recorded_question(doc_id())
    answer = recorded_answer(question[parking_lot_fields.ROW_ID])
    bench.keep_record(question)
    folder = recorded_questions.records_folder(claude_temp.account_root_of(bench.adapters))
    path = recorded_questions.operator_path(folder, session.session_id(bench.transcript))
    bench.files.write_text(path, json.dumps({parking_lot_fields.ANSWERED: [{**question, **answer}]}))
    assert found(bench) == [{**question, parking_lot_fields.STATUS: parking_lot_fields.OPEN}]


def test_must_take_the_question_from_what_the_operator_signed() -> None:
    bench, question = Bench(), recorded_question(doc_id())
    bench.keep_record(question, answers=(recorded_answer(question[parking_lot_fields.ROW_ID]),))
    folder = recorded_questions.records_folder(claude_temp.account_root_of(bench.adapters))
    path = recorded_questions.record_path(folder, session.session_id(bench.transcript))
    swapped = {**question, parking_lot_fields.QUESTION: generated.text()}
    bench.files.write_text(path, json.dumps({parking_lot_fields.QUESTIONS: [swapped]}))
    docs = found(bench)
    assert docs is not None
    shown = {name: picks.first(docs)[name] for name in signed_words.ABOUT_FIELDS}
    assert shown == {name: question[name] for name in signed_words.ABOUT_FIELDS}


def test_control_an_answer_to_no_recorded_question_adds_none() -> None:
    bench = Bench()
    bench.keep_record(answers=(recorded_answer(doc_id()),))
    assert found(bench) == []


def test_control_a_session_with_no_record_has_no_recorded_questions() -> None:
    assert found(Bench()) is None


def test_control_no_transcript_has_no_recorded_questions() -> None:
    assert recorded_questions.of_transcript(handle.EMPTY, adapters=Bench().adapters) is None


def test_must_name_the_record_as_the_place_once_it_exists() -> None:
    bench = Bench()
    bench.keep_record()
    folder = recorded_questions.records_folder(claude_temp.account_root_of(bench.adapters))
    assert place(bench) == os.path.join(folder, session.session_id(bench.transcript) + session_home.JSON_SUFFIX)


def test_control_a_session_with_no_record_has_no_place() -> None:
    assert place(Bench()) is None


def test_control_no_session_has_no_place() -> None:
    assert recorded_questions.recorded_place(None, adapters=Bench().adapters) is None


def test_must_count_a_recorded_question_as_parked() -> None:
    bench, question = Bench(), recorded_question(doc_id())
    bench.keep_record(question)
    asked = question[parking_lot_fields.QUESTION]
    assert parked_questions.is_parked(asked, bench.transcript, parked=bench.parked()) is True


def test_must_know_the_status_of_every_recorded_question() -> None:
    bench, document = Bench(), doc_id()
    bench.keep_record(recorded_question(document), answers=(recorded_answer(document),))
    statuses = parked_questions.question_statuses(bench.transcript, parked=bench.parked())
    assert statuses == {document: parking_lot_fields.ANSWERED}


def test_control_a_session_with_no_record_has_no_status() -> None:
    bench = Bench()
    assert parked_questions.question_statuses(bench.transcript, parked=bench.parked()) == {}


def test_must_list_only_the_answered_questions_as_answered() -> None:
    bench, settled = Bench(), doc_id()
    bench.keep_record(recorded_question(settled), recorded_question(doc_id()), answers=(recorded_answer(settled),))
    docs = recorded_questions.answered(bench.transcript, adapters=bench.adapters)
    assert recorded_questions.statuses(docs) == {settled: parking_lot_fields.ANSWERED}


def keep_docs(bench: Bench, record: Record, operator: Record) -> None:
    folder = recorded_questions.records_folder(claude_temp.account_root_of(bench.adapters))
    session_id = session.session_id(bench.transcript)
    bench.files.write_text(recorded_questions.record_path(folder, session_id), json.dumps(record))
    bench.files.write_text(recorded_questions.operator_path(folder, session_id), json.dumps(operator))


def handed_row() -> Record:
    return {
        parking_lot_fields.ROW_ID: generated.lowercase_token(),
        recorded_questions.TO_SESSION_ID: generated.session_id(),
        recorded_questions.HANDED_AT: stamp(moment()),
    }


def taken_row(row: Record, session_id: str) -> Record:
    return {
        parking_lot_fields.ROW_ID: row[parking_lot_fields.ROW_ID],
        recorded_questions.SESSION_ID: session_id,
        recorded_questions.TAKEN_AT: stamp(moment()),
    }


def test_must_say_when_a_hand_off_was_taken() -> None:
    bench, row = Bench(), handed_row()
    taken = taken_row(row, session.session_id(bench.transcript))
    keep_docs(bench, {recorded_questions.HANDOFFS: [row]}, {recorded_questions.HANDOFFS: [taken]})
    expected = {**row, recorded_questions.TAKEN_AT: taken[recorded_questions.TAKEN_AT]}
    assert recorded_questions.handoffs(bench.transcript, adapters=bench.adapters) == [expected]


def test_control_another_sessions_taken_hand_off_leaves_this_one_untaken() -> None:
    bench, row = Bench(), handed_row()
    taken = taken_row(row, generated.session_id())
    keep_docs(bench, {recorded_questions.HANDOFFS: [row]}, {recorded_questions.HANDOFFS: [taken]})
    expected = {**row, recorded_questions.TAKEN_AT: None}
    assert recorded_questions.handoffs(bench.transcript, adapters=bench.adapters) == [expected]


def test_control_a_session_with_no_record_handed_nothing_off() -> None:
    bench = Bench()
    assert recorded_questions.handoffs(bench.transcript, adapters=bench.adapters) == []


def test_must_say_when_each_report_was_produced() -> None:
    bench, name, produced = Bench(), generated.lowercase_token(), stamp(moment())
    row = {parking_lot_fields.ROW_ID: name, recorded_questions.PRODUCED_AT: produced}
    keep_docs(bench, {recorded_questions.REPORTS: [row]}, {})
    session_id = session.session_id(bench.transcript)
    assert recorded_questions.report_times(session_id, adapters=bench.adapters) == {name: produced}


def test_control_a_session_with_no_record_has_no_report() -> None:
    bench = Bench()
    session_id = session.session_id(bench.transcript)
    assert recorded_questions.report_times(session_id, adapters=bench.adapters) == {}


def session_started() -> Record:
    attachment = {
        protocol.TYPE: protocol.HOOK_ADDITIONAL_CONTEXT,
        protocol.HOOK_EVENT: protocol.SESSION_START,
        protocol.CONTENT: [generated.text()],
    }
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}


def test_must_let_a_session_with_a_record_stop() -> None:
    bench = Bench()
    workspace = {session_home.WORKSPACE_VARIABLE: os.path.join(bench.files.temp, generated.lowercase_token())}
    bench.adapters = fake_adapters(bench.files, environ={**generated_environ(bench.files), **workspace})
    bench.write([session_started()])
    before = stop_check.start_obligations(None, bench.transcript, adapters=bench.adapters)
    bench.keep_record()
    after = stop_check.start_obligations(None, bench.transcript, adapters=bench.adapters)
    assert (before, after) == ((True, None), (False, None))
