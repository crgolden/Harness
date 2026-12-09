import os

import pytest

from harness.hooks import artifact_check as gate
from harness.hooks import master_session, parking_lot_fields
from harness.shared import claude_code_protocol, messages
from harness.testing import generated
from tests.hooks.artifact_bench import (
    Bench,
    answered,
    data_call,
    entry,
    log_data,
    log_id,
    page_url,
    question_data,
    question_id,
    read,
    short_url,
    store_rows,
    uuid_url,
    words,
    write,
)

DEFERRED = (gate.DEFER, None)


def denied(problem: str | messages.Text) -> tuple[str, str]:
    return gate.DENY, gate.REASON.format(problem=problem)


def changed_page() -> messages.Text:
    render = messages.text(gate.RENDER_ACTION, script=gate.RENDER_SCRIPT)
    return messages.text(gate.CHANGED_PAGE, template=gate.TEMPLATE_NAME, render=render)


def already_answered(doc: str, answer: str) -> messages.Text:
    return messages.text(
        gate.ALREADY_ANSWERED,
        doc_id=doc,
        answer=answer,
        not_settled=messages.text(gate.NOT_SETTLED),
        short=gate.short_id(doc),
    )


def judge(bench: Bench, tool: str, tool_input: object) -> tuple[str, messages.Text | None]:
    return gate.evaluate(tool, tool_input, bench.session, bench.transcript, page=bench.page())


def test_control_an_input_that_is_no_object_defers() -> None:
    assert judge(Bench(), claude_code_protocol.ARTIFACT_DATA, generated.text()) == DEFERRED


def test_control_another_tool_defers() -> None:
    bench = Bench()
    assert (
        judge(bench, generated.uppercase_token(), write(bench.own(), parking_lot_fields.QUESTIONS, question_id(), None))
        == DEFERRED
    )


@pytest.mark.parametrize("file_tool", gate.FILE_TOOLS)
def test_must_deny_a_file_tool_edit_of_a_pages_state(file_tool: str) -> None:
    bench = Bench()
    path = os.path.join(bench.session_dir(bench.session), parking_lot_fields.STATE_FILE)
    assert judge(bench, file_tool, {claude_code_protocol.FILE_PATH: path}) == denied(gate.STATE_FILE_EDIT)


def test_must_deny_publishing_a_changed_page() -> None:
    bench = Bench()
    path = os.path.join(bench.files.temp, parking_lot_fields.PAGE_FILE)
    bench.write_template()
    bench.files.write_text(path, generated.text())
    assert judge(bench, claude_code_protocol.ARTIFACT, {claude_code_protocol.FILE_PATH: path}) == denied(changed_page())


def test_must_deny_deleting_a_recorded_page() -> None:
    bench = Bench()
    tool_input = {
        claude_code_protocol.ACTION: claude_code_protocol.ARTIFACT_DELETE,
        claude_code_protocol.ARTIFACT_URL: bench.own(),
    }
    assert judge(bench, claude_code_protocol.ARTIFACT, tool_input) == denied(gate.DELETED_PAGE)


def test_control_another_artifact_data_action_defers() -> None:
    bench = Bench()
    tool_input = {
        claude_code_protocol.ACTION: generated.lowercase_token(),
        claude_code_protocol.ARTIFACT_URL: bench.own(),
    }
    assert judge(bench, claude_code_protocol.ARTIFACT_DATA, tool_input) == DEFERRED


def test_control_a_write_to_a_store_no_session_recorded_defers() -> None:
    bench = Bench()
    tool_input = write(
        page_url(), parking_lot_fields.QUESTIONS, question_id(), {parking_lot_fields.ANSWER: generated.text()}
    )
    assert judge(bench, claude_code_protocol.ARTIFACT_DATA, tool_input) == DEFERRED


def test_must_deny_an_agent_setting_a_questions_answer() -> None:
    bench = Bench()
    tool_input = write(
        bench.own(),
        parking_lot_fields.QUESTIONS,
        question_id(),
        {parking_lot_fields.ANSWER: generated.text()},
        claude_code_protocol.ARTIFACT_UPDATE,
    )
    assert judge(bench, claude_code_protocol.ARTIFACT_DATA, tool_input) == denied(
        gate.ANSWER_WRITTEN.format(fields=parking_lot_fields.ANSWER)
    )


def test_control_a_well_formed_new_question_defers() -> None:
    bench = Bench()
    assert (
        judge(
            bench,
            claude_code_protocol.ARTIFACT_DATA,
            write(bench.own(), parking_lot_fields.QUESTIONS, question_id(), question_data()),
        )
        == DEFERRED
    )


def test_must_deny_a_well_formed_ledger_entry_written_to_a_peers_page() -> None:
    bench = Bench()
    mine, peer = bench.own(), bench.peer()
    expected = denied(gate.FOREIGN_PAGE.format(url=peer, mine=mine))
    assert judge(bench, claude_code_protocol.ARTIFACT_DATA, write(peer, gate.LOG, log_id(), log_data())) == expected


def test_must_deny_a_peers_page_written_through_its_uuid_spelling() -> None:
    bench, spelling = Bench(), uuid_url(generated.session_id())
    mine = bench.own()
    bench.record_page(generated.session_id(), short_url(gate.page_key(spelling)))
    expected = denied(gate.FOREIGN_PAGE.format(url=spelling, mine=mine))
    assert judge(bench, claude_code_protocol.ARTIFACT_DATA, write(spelling, gate.LOG, log_id(), log_data())) == expected


def test_must_deny_an_answer_written_through_the_uuid_spelling_of_this_sessions_page() -> None:
    bench, spelling = Bench(), uuid_url(generated.session_id())
    bench.record_page(bench.session, short_url(gate.page_key(spelling)))
    tool_input = write(
        spelling,
        parking_lot_fields.QUESTIONS,
        question_id(),
        {parking_lot_fields.ANSWER: generated.text()},
        claude_code_protocol.ARTIFACT_UPDATE,
    )
    assert judge(bench, claude_code_protocol.ARTIFACT_DATA, tool_input) == denied(
        gate.ANSWER_WRITTEN.format(fields=parking_lot_fields.ANSWER)
    )


def test_must_deny_a_peers_page_before_judging_its_shape() -> None:
    bench = Bench()
    mine, peer = bench.own(), bench.peer()
    tool_input = write(peer, parking_lot_fields.QUESTIONS, question_id(), {parking_lot_fields.ANSWER: generated.text()})
    assert judge(bench, claude_code_protocol.ARTIFACT_DATA, tool_input) == denied(
        gate.FOREIGN_PAGE.format(url=peer, mine=mine)
    )


def test_control_a_write_with_no_session_skips_the_peer_check() -> None:
    bench = Bench()
    tool_input = write(bench.peer(), gate.LOG, log_id(), log_data())
    assert gate.evaluate(claude_code_protocol.ARTIFACT_DATA, tool_input, None, None, page=bench.page()) == DEFERRED


def test_must_deny_a_write_the_page_already_holds() -> None:
    bench = Bench()
    tool_input = write(bench.own(), gate.LOG, log_id(), log_data())
    bench.write(data_call(tool_input))
    problem = gate.UNCHANGED_WRITE_PROBLEM.format(
        action=claude_code_protocol.ARTIFACT_SET, collection=gate.LOG, doc_id=tool_input[claude_code_protocol.DOC_ID]
    )
    assert judge(bench, claude_code_protocol.ARTIFACT_DATA, tool_input) == denied(problem)


def test_must_deny_resending_a_write_refused_in_dont_ask_mode() -> None:
    bench = Bench()
    tool_input = write(page_url(), gate.LOG, log_id(), log_data())
    bench.write(data_call(tool_input, gate.DONT_ASK_MARKER, True))
    document = gate.DOCUMENT_NAME.format(gate.LOG, tool_input[claude_code_protocol.DOC_ID])
    assert judge(bench, claude_code_protocol.ARTIFACT_DATA, tool_input) == denied(
        gate.REFUSED_RESEND_PROBLEM.format(document=document)
    )


def test_must_deny_the_masters_write_in_a_turn_the_operator_typed_nothing_in_first() -> None:
    bench = Bench()
    bench.environ[master_session.MASTER_SESSION_VARIABLE] = master_session.SET
    bench.holds = True
    tool_input = write(bench.peer(), gate.LOG, log_id(), log_data())
    assert judge(bench, claude_code_protocol.ARTIFACT_DATA, tool_input) == denied(gate.MASTER_TURN_PROBLEM)


def test_must_deny_a_batch_at_its_first_bad_entry() -> None:
    bench = Bench()
    writes = [
        entry(claude_code_protocol.ARTIFACT_SET, gate.LOG, log_id(), log_data()),
        entry(claude_code_protocol.ARTIFACT_DELETE, gate.LOG, log_id()),
    ]
    tool_input = {
        claude_code_protocol.ACTION: claude_code_protocol.ARTIFACT_BATCH,
        claude_code_protocol.ARTIFACT_URL: bench.own(),
        claude_code_protocol.WRITES: writes,
    }
    assert judge(bench, claude_code_protocol.ARTIFACT_DATA, tool_input) == denied(gate.DELETED_LOG)


def test_must_deny_a_new_question_asking_an_answered_one_again() -> None:
    bench, doc, run = Bench(), question_id(), words(gate.REPEAT_RUN_WORDS)
    url, row = bench.own(), answered(**{parking_lot_fields.QUESTION: run})
    bench.write(data_call(read(url), store_rows((doc, row))))
    tool_input = write(
        url, parking_lot_fields.QUESTIONS, question_id(), question_data(**{parking_lot_fields.QUESTION: run})
    )
    problem = already_answered(doc, row[parking_lot_fields.ANSWER])
    assert judge(bench, claude_code_protocol.ARTIFACT_DATA, tool_input) == denied(problem)


def test_must_deny_a_new_question_asking_a_withdrawn_one_again() -> None:
    bench, doc, run, reason = Bench(), question_id(), words(gate.REPEAT_RUN_WORDS), generated.text()
    url = bench.own()
    withdrawal = {parking_lot_fields.STATUS: parking_lot_fields.WITHDRAWN, parking_lot_fields.WITHDRAWN_REASON: reason}
    parked = data_call(
        write(url, parking_lot_fields.QUESTIONS, doc, question_data(**{parking_lot_fields.QUESTION: run}))
    )
    bench.write(
        parked
        + data_call(write(url, parking_lot_fields.QUESTIONS, doc, withdrawal, claude_code_protocol.ARTIFACT_UPDATE))
    )
    tool_input = write(
        url, parking_lot_fields.QUESTIONS, question_id(), question_data(**{parking_lot_fields.QUESTION: run})
    )
    problem = already_answered(doc, reason)
    assert judge(bench, claude_code_protocol.ARTIFACT_DATA, tool_input) == denied(problem)


def test_control_no_transcript_holds_a_new_question_against_nothing() -> None:
    bench, run = Bench(), words(gate.REPEAT_RUN_WORDS)
    url = bench.own()
    tool_input = write(
        url, parking_lot_fields.QUESTIONS, question_id(), question_data(**{parking_lot_fields.QUESTION: run})
    )
    assert (
        gate.evaluate(claude_code_protocol.ARTIFACT_DATA, tool_input, bench.session, None, page=bench.page())
        == DEFERRED
    )


def test_control_a_write_that_parks_no_question_reads_no_answers() -> None:
    bench = Bench()
    bench.write([])
    judge(bench, claude_code_protocol.ARTIFACT_DATA, write(bench.own(), gate.LOG, log_id(), log_data()))
    expected = [(gate.REFUSED_KIND, gate.WRITE_RESULT_NEEDLES), (gate.LANDED_KIND, gate.WRITE_RESULT_NEEDLES)]
    assert bench.folded == expected
