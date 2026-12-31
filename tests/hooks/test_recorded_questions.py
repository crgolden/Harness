import json
import os

from harness.hooks import (
    parked_questions,
    parking_lot_fields,
    recorded_questions,
    session_obligations,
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
    landed_park,
    moment,
    recorded_answer,
    recorded_question,
    stamp,
    typed,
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


def test_must_count_a_recorded_question_as_parked_with_no_page_write() -> None:
    bench, question = Bench(), recorded_question(doc_id())
    bench.write([typed()])
    bench.keep_record(question)
    asked = question[parking_lot_fields.QUESTION]
    assert parked_questions.is_parked(asked, bench.transcript, None, parked=bench.parked()) is True


def test_control_a_question_only_on_the_page_is_not_parked_once_a_record_exists() -> None:
    bench, document, asked = Bench(), doc_id(), generated.text()
    bench.write(landed_park(bench.page, document, asked))
    before = [doc for _, doc in bench.questions()]
    bench.keep_record()
    assert (before, bench.questions()) == ([document], [])


def test_must_know_every_status_with_no_read_of_a_page() -> None:
    bench, document = Bench(), doc_id()
    bench.write([typed()])
    bench.keep_record(recorded_question(document), answers=(recorded_answer(document),))
    assert bench.reads() == (True, {document: parking_lot_fields.ANSWERED})


def test_must_read_a_recorded_withdrawal_as_withdrawn() -> None:
    bench, dropped = Bench(), doc_id()
    bench.write([typed()])
    bench.keep_record(recorded_question(dropped, withdrawn_at=stamp(moment())), recorded_question(doc_id()))
    assert session_obligations.session_withdrawn_ids(bench.transcript, obligations=bench.adapters) == {dropped}


def session_started() -> Record:
    attachment = {
        protocol.TYPE: protocol.HOOK_ADDITIONAL_CONTEXT,
        protocol.HOOK_EVENT: protocol.SESSION_START,
        protocol.CONTENT: [generated.text()],
    }
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}


def test_must_let_a_session_with_a_record_stop_with_no_page() -> None:
    bench = Bench()
    workspace = {session_home.WORKSPACE_VARIABLE: os.path.join(bench.files.temp, generated.lowercase_token())}
    bench.adapters = fake_adapters(bench.files, environ={**generated_environ(bench.files), **workspace})
    bench.write([session_started()])
    before = stop_check.start_obligations(None, bench.transcript, None, adapters=bench.adapters)
    bench.keep_record()
    after = stop_check.start_obligations(None, bench.transcript, None, adapters=bench.adapters)
    assert (before, after) == ((True, None), (False, None))


def test_must_take_the_record_before_the_page_as_the_question_place() -> None:
    bench = Bench()
    session_id = session.session_id(bench.transcript)
    page_folder = picks.first(session_home.parking_dirs(session_id, adapters=bench.adapters))
    bench.files.write_text(
        os.path.join(page_folder, parking_lot_fields.STATE_FILE),
        json.dumps({parking_lot_fields.STATE_URL: bench.page}),
    )
    on_page = session_obligations.question_place(session_id, adapters=bench.adapters)
    bench.keep_record()
    assert (on_page, session_obligations.question_place(session_id, adapters=bench.adapters)) == (
        bench.page,
        place(bench),
    )
