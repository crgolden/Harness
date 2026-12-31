from typing import Any, NamedTuple

import pytest

from harness.hooks import artifact_check as check
from harness.hooks import declaration_fields, master_session, parking_lot_fields
from harness.shared import artifact_db_calls, claude_code_protocol, messages
from harness.testing import generated
from harness.transcripts import handle, session
from tests.hooks import parked_bench
from tests.hooks.artifact_bench import (
    Bench,
    Cadence,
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
    write,
)


def unchanged(tool_input: dict[str, Any]) -> str:
    return check.UNCHANGED_WRITE_PROBLEM.format(
        action=tool_input[claude_code_protocol.ACTION],
        collection=tool_input[claude_code_protocol.COLLECTION],
        doc_id=tool_input[claude_code_protocol.DOC_ID],
    )


def test_must_refuse_a_write_the_page_already_holds() -> None:
    bench = Bench()
    tool_input = write(bench.own(), check.LOG, log_id(), log_data())
    bench.write(data_call(tool_input))
    assert check.unchanged_write_problem(tool_input, bench.transcript, bench.page()) == unchanged(tool_input)


def test_control_a_write_whose_result_was_an_error_never_landed() -> None:
    bench = Bench()
    tool_input = write(bench.own(), check.LOG, log_id(), log_data())
    bench.write(data_call(tool_input, is_error=True))
    assert check.unchanged_write_problem(tool_input, bench.transcript, bench.page()) is None


def test_control_a_changed_write_of_the_same_document_is_accepted() -> None:
    bench = Bench()
    url, doc = bench.own(), log_id()
    bench.write(data_call(write(url, check.LOG, doc, log_data())))
    assert check.unchanged_write_problem(write(url, check.LOG, doc, log_data()), bench.transcript, bench.page()) is None


def test_must_judge_a_write_against_the_newest_landed_write_of_its_document() -> None:
    bench = Bench()
    url, doc = bench.own(), log_id()
    first = write(url, check.LOG, doc, log_data())
    newest = write(url, check.LOG, doc, log_data(), claude_code_protocol.ARTIFACT_UPDATE)
    bench.write(data_call(first) + data_call(newest))
    assert [check.unchanged_write_problem(sent, bench.transcript, bench.page()) for sent in (first, newest)] == [
        None,
        unchanged(newest),
    ]


def test_control_a_landed_write_on_another_page_holds_nothing_here() -> None:
    bench = Bench()
    doc, data = log_id(), log_data()
    bench.write(data_call(write(page_url(), check.LOG, doc, data)))
    resent = write(bench.own(), check.LOG, doc, data)
    assert check.unchanged_write_problem(resent, bench.transcript, bench.page()) is None


def test_control_a_write_with_no_doc_id_is_never_keyed() -> None:
    assert (
        check.write_key(
            {
                claude_code_protocol.ACTION: claude_code_protocol.ARTIFACT_SET,
                claude_code_protocol.ARTIFACT_URL: page_url(),
                claude_code_protocol.COLLECTION: check.LOG,
            }
        )
        is None
    )


def test_control_a_delete_is_never_keyed() -> None:
    assert check.write_key(write(page_url(), check.LOG, log_id(), None, claude_code_protocol.ARTIFACT_DELETE)) is None


def test_must_refuse_a_resent_write_that_only_adds_a_version_pin() -> None:
    bench = Bench()
    tool_input = write(bench.own(), check.LOG, log_id(), log_data())
    bench.write(data_call(tool_input))
    pinned = {**tool_input, generated.lowercase_token(): generated.number()}
    assert check.unchanged_write_problem(pinned, bench.transcript, bench.page()) == unchanged(tool_input)


def test_control_no_transcript_holds_no_landed_writes() -> None:
    tool_input = write(page_url(), check.LOG, log_id(), log_data())
    assert check.unchanged_write_problem(tool_input, handle.EMPTY, Bench().page()) is None


def test_must_refuse_resending_a_write_refused_in_dont_ask_mode() -> None:
    bench = Bench()
    tool_input = write(bench.own(), check.LOG, log_id(), log_data())
    bench.write(data_call(tool_input, generated.text() + check.DONT_ASK_MARKER, True))
    document = check.DOCUMENT_NAME.format(check.LOG, tool_input[claude_code_protocol.DOC_ID])
    expected = check.REFUSED_RESEND_PROBLEM.format(document=document)
    assert check.refused_resend_problem(tool_input, bench.transcript, bench.page()) == expected


def test_control_a_read_of_the_collection_clears_the_refusal() -> None:
    bench = Bench()
    url = bench.own()
    tool_input = write(url, check.LOG, log_id(), log_data())
    refused = data_call(tool_input, check.DONT_ASK_MARKER, True)
    bench.write(refused + data_call(read(url, check.LOG)))
    assert check.refused_resend_problem(tool_input, bench.transcript, bench.page()) is None


def test_must_keep_a_refusal_whose_only_read_of_the_collection_came_before_it() -> None:
    bench = Bench()
    url = bench.own()
    tool_input = write(url, check.LOG, log_id(), log_data())
    bench.write(data_call(read(url, check.LOG)) + data_call(tool_input, check.DONT_ASK_MARKER, True))
    document = check.DOCUMENT_NAME.format(check.LOG, tool_input[claude_code_protocol.DOC_ID])
    expected = check.REFUSED_RESEND_PROBLEM.format(document=document)
    assert check.refused_resend_problem(tool_input, bench.transcript, bench.page()) == expected


def test_control_a_landed_write_of_the_document_clears_the_refusal() -> None:
    bench = Bench()
    tool_input = write(bench.own(), check.LOG, log_id(), log_data())
    bench.write(data_call(tool_input, check.DONT_ASK_MARKER, True) + data_call(tool_input))
    assert check.refused_resend_problem(tool_input, bench.transcript, bench.page()) is None


def test_control_a_read_of_another_collection_keeps_the_refusal() -> None:
    bench = Bench()
    url = bench.own()
    tool_input = write(url, check.LOG, log_id(), log_data())
    bench.write(data_call(tool_input, check.DONT_ASK_MARKER, True) + data_call(read(url, check.ASKS)))
    document = check.DOCUMENT_NAME.format(check.LOG, tool_input[claude_code_protocol.DOC_ID])
    expected = check.REFUSED_RESEND_PROBLEM.format(document=document)
    assert check.refused_resend_problem(tool_input, bench.transcript, bench.page()) == expected


def test_control_a_read_whose_result_was_an_error_keeps_the_refusal() -> None:
    bench = Bench()
    url = bench.own()
    tool_input = write(url, check.LOG, log_id(), log_data())
    failed_read = data_call(read(url, check.LOG), generated.text(), True)
    bench.write(data_call(tool_input, check.DONT_ASK_MARKER, True) + failed_read)
    document = check.DOCUMENT_NAME.format(check.LOG, tool_input[claude_code_protocol.DOC_ID])
    expected = check.REFUSED_RESEND_PROBLEM.format(document=document)
    assert check.refused_resend_problem(tool_input, bench.transcript, bench.page()) == expected


def test_control_another_error_is_no_dont_ask_refusal() -> None:
    bench = Bench()
    tool_input = write(bench.own(), check.LOG, log_id(), log_data())
    bench.write(data_call(tool_input, generated.text(), True))
    assert check.refused_resend_problem(tool_input, bench.transcript, bench.page()) is None


def test_must_key_each_document_of_a_batch() -> None:
    url, first, second = page_url(), log_id(), question_id()
    writes = [
        entry(claude_code_protocol.ARTIFACT_SET, check.LOG, first),
        entry(claude_code_protocol.ARTIFACT_DELETE, parking_lot_fields.QUESTIONS, second),
    ]
    keys = check.document_keys(
        {
            claude_code_protocol.ACTION: claude_code_protocol.ARTIFACT_BATCH,
            claude_code_protocol.ARTIFACT_URL: url,
            claude_code_protocol.WRITES: writes,
        }
    )
    page = artifact_db_calls.page_key(url)
    assert keys == [
        session.DocKey(check.LOG, first, page),
        session.DocKey(parking_lot_fields.QUESTIONS, second, page),
    ]


def test_control_no_transcript_owes_no_resend_refusal() -> None:
    tool_input = write(page_url(), check.LOG, log_id(), log_data())
    assert check.refused_resend_problem(tool_input, handle.EMPTY, Bench().page()) is None


def test_must_hold_the_masters_write_in_a_turn_the_operator_typed_nothing_in() -> None:
    bench = Bench()
    bench.environ[master_session.MASTER_SESSION_VARIABLE] = master_session.SET
    bench.holds = True
    tool_input = write(page_url(), check.LOG, log_id(), log_data())
    assert check.master_turn_problem(tool_input, bench.transcript, bench.page()) == messages.text(
        check.MASTER_TURN_PROBLEM
    )


def test_control_the_masters_write_in_a_typed_turn_is_not_held() -> None:
    bench = Bench()
    bench.environ[master_session.MASTER_SESSION_VARIABLE] = master_session.SET
    tool_input = write(page_url(), check.LOG, log_id(), log_data())
    assert check.master_turn_problem(tool_input, bench.transcript, bench.page()) is None


def test_control_another_sessions_write_is_not_held() -> None:
    bench = Bench()
    bench.holds = True
    tool_input = write(page_url(), check.LOG, log_id(), log_data())
    assert check.master_turn_problem(tool_input, bench.transcript, bench.page()) is None


def test_control_the_masters_read_is_not_held() -> None:
    bench = Bench()
    bench.environ[master_session.MASTER_SESSION_VARIABLE] = master_session.SET
    bench.holds = True
    assert check.master_turn_problem(read(page_url()), bench.transcript, bench.page()) is None


def test_must_read_an_answer_back_from_the_page_this_session_published() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    bench.write(bench.published(url) + data_call(read(url), store_rows((doc, row))))
    assert check.answered_rows(bench.transcript, bench.page()) == [(doc, row)]


def test_must_read_an_answer_back_from_the_page_this_session_recorded() -> None:
    bench, doc = Bench(), question_id()
    url, row = bench.own(), answered()
    bench.write(data_call(read(url), store_rows((doc, row))))
    assert check.answered_rows(bench.transcript, bench.page()) == [(doc, row)]


def test_control_an_answer_read_from_another_page_settles_nothing() -> None:
    bench = Bench()
    bench.own()
    bench.write(data_call(read(bench.peer()), store_rows((question_id(), answered()))))
    assert check.answered_rows(bench.transcript, bench.page()) == []


def test_must_add_the_answers_of_the_session_record_to_those_read_from_the_page() -> None:
    bench, doc, settled, waiting = Bench(), question_id(), question_id(), question_id()
    url, row, answer = bench.own(), answered(), parked_bench.recorded_answer(settled)
    bench.write(data_call(read(url), store_rows((doc, row))))
    held = parked_bench.recorded_question(settled)
    parked_bench.keep_record(
        bench.files,
        bench.adapters,
        bench.transcript,
        held,
        parked_bench.recorded_question(waiting),
        answers=(answer,),
    )
    recorded = {**held, **answer, parking_lot_fields.STATUS: parking_lot_fields.ANSWERED}
    assert check.answered_rows(bench.transcript, bench.page()) == [(doc, row), (settled, recorded)]


def test_control_no_recorded_page_and_no_publish_settles_nothing() -> None:
    bench = Bench()
    bench.write(data_call(read(page_url()), store_rows((question_id(), answered()))))
    assert check.answered_rows(bench.transcript, bench.page()) == []


def test_must_read_the_uuid_spelling_of_the_published_page_as_that_page() -> None:
    bench, doc, identifier = Bench(), question_id(), generated.session_id()
    row = answered()
    read_url = short_url(artifact_db_calls.page_key(uuid_url(identifier)))
    bench.write(bench.published(uuid_url(identifier)) + data_call(read(read_url), store_rows((doc, row))))
    assert check.answered_rows(bench.transcript, bench.page()) == [(doc, row)]


def test_control_an_open_row_carries_no_answer() -> None:
    bench, url = Bench(), page_url()
    row = answered(**{parking_lot_fields.STATUS: parking_lot_fields.OPEN})
    bench.write(bench.published(url) + data_call(read(url), store_rows((question_id(), row))))
    assert check.answered_rows(bench.transcript, bench.page()) == []


def test_control_a_blank_answer_carries_no_answer() -> None:
    bench, url = Bench(), page_url()
    row = answered(**{parking_lot_fields.ANSWER: generated.blank()})
    bench.write(bench.published(url) + data_call(read(url), store_rows((question_id(), row))))
    assert check.answered_rows(bench.transcript, bench.page()) == []


def test_control_an_answer_with_no_time_carries_no_answer() -> None:
    bench, url = Bench(), page_url()
    row = answered(**{parking_lot_fields.ANSWERED_AT: None})
    bench.write(bench.published(url) + data_call(read(url), store_rows((question_id(), row))))
    assert check.answered_rows(bench.transcript, bench.page()) == []


def test_control_a_read_naming_no_page_carries_no_answer() -> None:
    bench = Bench()
    bench.own()
    bench.write(data_call(read(None), store_rows((question_id(), answered()))))
    assert check.answered_rows(bench.transcript, bench.page()) == []


def test_control_a_read_of_another_collection_carries_no_answer() -> None:
    bench, url = Bench(), page_url()
    bench.write(bench.published(url) + data_call(read(url, check.ASKS), store_rows((question_id(), answered()))))
    assert check.answered_rows(bench.transcript, bench.page()) == []


def test_control_a_read_whose_result_was_an_error_carries_no_answer() -> None:
    bench, url = Bench(), page_url()
    bench.write(bench.published(url) + data_call(read(url), store_rows((question_id(), answered())), True))
    assert check.answered_rows(bench.transcript, bench.page()) == []


def test_must_hold_each_distinct_answer_once() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    rows = store_rows((doc, row))
    bench.write(bench.published(url) + data_call(read(url), rows) + data_call(read(url), rows))
    assert check.answered_rows(bench.transcript, bench.page()) == [(doc, row)]


def test_must_leave_out_a_question_this_session_wrote_an_answer_to() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    written = data_call(
        write(
            url,
            parking_lot_fields.QUESTIONS,
            doc,
            {parking_lot_fields.ANSWER: row[parking_lot_fields.ANSWER]},
            claude_code_protocol.ARTIFACT_UPDATE,
        )
    )
    bench.write(bench.published(url) + written + data_call(read(url), store_rows((doc, row))))
    assert check.answered_rows(bench.transcript, bench.page()) == []


def test_must_settle_an_answer_the_session_set_back_after_a_read_returned_it() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    read_back = data_call(read(url), store_rows((doc, row)))
    restated = data_call(write(url, parking_lot_fields.QUESTIONS, doc, row))
    bench.write(bench.published(url) + read_back + restated)
    assert check.answered_rows(bench.transcript, bench.page()) == [(doc, row)]


def test_must_leave_out_an_answer_read_from_another_page_and_set_back_on_this_one() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    elsewhere = data_call(read(page_url()), store_rows((doc, row)))
    restated = data_call(write(url, parking_lot_fields.QUESTIONS, doc, row))
    bench.write(bench.published(url) + elsewhere + restated + data_call(read(url), store_rows((doc, row))))
    assert check.answered_rows(bench.transcript, bench.page()) == []


def test_must_leave_out_a_question_whose_answer_was_edited_in_place() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    edit = {
        **entry(claude_code_protocol.STR_REPLACE, parking_lot_fields.QUESTIONS, doc),
        claude_code_protocol.ARTIFACT_FIELD: parking_lot_fields.ANSWER,
        claude_code_protocol.NEW_STR: row[parking_lot_fields.ANSWER],
    }
    edited = data_call(
        {
            claude_code_protocol.ACTION: claude_code_protocol.ARTIFACT_BATCH,
            claude_code_protocol.ARTIFACT_URL: url,
            claude_code_protocol.WRITES: [edit],
        }
    )
    bench.write(bench.published(url) + data_call(read(url), store_rows((doc, row))) + edited)
    assert check.answered_rows(bench.transcript, bench.page()) == []


def test_control_a_question_only_reworded_in_place_keeps_its_answer() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    edit = {
        **entry(claude_code_protocol.STR_REPLACE, parking_lot_fields.QUESTIONS, doc),
        claude_code_protocol.ARTIFACT_FIELD: parking_lot_fields.CONTEXT,
        claude_code_protocol.NEW_STR: generated.text(),
    }
    edited = data_call(
        {
            claude_code_protocol.ACTION: claude_code_protocol.ARTIFACT_BATCH,
            claude_code_protocol.ARTIFACT_URL: url,
            claude_code_protocol.WRITES: [edit],
        }
    )
    bench.write(bench.published(url) + edited + data_call(read(url), store_rows((doc, row))))
    assert check.answered_rows(bench.transcript, bench.page()) == [(doc, row)]


def test_must_leave_out_a_question_written_from_a_file() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    from_file = {
        **write(url, parking_lot_fields.QUESTIONS, doc, None),
        claude_code_protocol.FILE_PATH: generated.text(),
    }
    bench.write(bench.published(url) + data_call(from_file) + data_call(read(url), store_rows((doc, row))))
    assert check.answered_rows(bench.transcript, bench.page()) == []


def test_must_leave_out_an_answer_the_session_wrote_itself() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    written = write(
        url, parking_lot_fields.QUESTIONS, doc, {parking_lot_fields.ANSWERED_AT: row[parking_lot_fields.ANSWERED_AT]}
    )
    bench.write(bench.published(url) + data_call(written) + data_call(read(url), store_rows((doc, row))))
    assert check.answered_rows(bench.transcript, bench.page()) == []


def test_control_no_transcript_reads_no_answered_rows() -> None:
    assert check.answered_rows(handle.EMPTY, Bench().page()) == []


@pytest.mark.parametrize("read_action", check.READ_ACTIONS)
def test_must_hand_each_answer_and_its_time_once(read_action: str) -> None:
    bench, url = Bench(), page_url()
    first, second = answered(), answered()
    rows = store_rows((question_id(), first), (question_id(), second))
    bench.write(bench.published(url) + data_call(read(url, read_action=read_action), rows))
    expected = [
        (first[parking_lot_fields.ANSWERED_AT], first[parking_lot_fields.ANSWER]),
        (second[parking_lot_fields.ANSWERED_AT], second[parking_lot_fields.ANSWER]),
    ]
    assert check.page_answers(bench.transcript, bench.page()) == expected


def test_must_hand_one_answer_given_to_two_questions_once() -> None:
    bench, url = Bench(), page_url()
    row = answered()
    rows = store_rows((question_id(), row), (question_id(), row))
    bench.write(bench.published(url) + data_call(read(url), rows))
    assert check.page_answers(bench.transcript, bench.page()) == [
        (row[parking_lot_fields.ANSWERED_AT], row[parking_lot_fields.ANSWER])
    ]


def test_must_hand_each_answered_question_with_its_latest_read() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    option = generated.text()
    first, latest = answered(), {**answered(), check.OPTIONS: [option, generated.number()]}
    bench.write(
        bench.published(url)
        + data_call(read(url), store_rows((doc, first)))
        + data_call(read(url), store_rows((doc, latest)))
    )
    expected = {
        parking_lot_fields.ROW_ID: doc,
        parking_lot_fields.QUESTION: latest[parking_lot_fields.QUESTION],
        parking_lot_fields.ANSWERED_AT: latest[parking_lot_fields.ANSWERED_AT],
        parking_lot_fields.ANSWER: latest[parking_lot_fields.ANSWER],
        check.OPTIONS: [option],
    }
    assert check.page_questions(bench.transcript, bench.page()) == [expected]


def test_must_read_a_withdrawn_question_with_its_reason_as_its_answer() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    data, reason = question_data(), generated.text()
    withdrawal = {parking_lot_fields.STATUS: parking_lot_fields.WITHDRAWN, parking_lot_fields.WITHDRAWN_REASON: reason}
    bench.write(
        data_call(write(url, parking_lot_fields.QUESTIONS, doc, data))
        + data_call(write(url, parking_lot_fields.QUESTIONS, doc, withdrawal, claude_code_protocol.ARTIFACT_UPDATE))
    )
    assert check.withdrawn_rows(bench.transcript, bench.page()) == [(doc, {**data, parking_lot_fields.ANSWER: reason})]


def test_control_a_park_and_withdrawal_naming_no_document_are_no_row() -> None:
    bench, url = Bench(), page_url()
    withdrawal = {
        parking_lot_fields.STATUS: parking_lot_fields.WITHDRAWN,
        parking_lot_fields.WITHDRAWN_REASON: generated.text(),
    }
    bench.write(
        data_call(write(url, parking_lot_fields.QUESTIONS, None, question_data()))
        + data_call(write(url, parking_lot_fields.QUESTIONS, None, withdrawal, claude_code_protocol.ARTIFACT_UPDATE))
    )
    assert check.withdrawn_rows(bench.transcript, bench.page()) == []


def test_control_a_withdrawal_of_a_question_never_parked_here_is_no_row() -> None:
    bench, url = Bench(), page_url()
    withdrawal = {
        parking_lot_fields.STATUS: parking_lot_fields.WITHDRAWN,
        parking_lot_fields.WITHDRAWN_REASON: generated.text(),
    }
    bench.write(
        data_call(
            write(url, parking_lot_fields.QUESTIONS, question_id(), withdrawal, claude_code_protocol.ARTIFACT_UPDATE)
        )
    )
    assert check.withdrawn_rows(bench.transcript, bench.page()) == []


def test_control_a_withdrawal_with_no_reason_is_no_row() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    withdrawal = {
        parking_lot_fields.STATUS: parking_lot_fields.WITHDRAWN,
        parking_lot_fields.WITHDRAWN_REASON: generated.blank(),
    }
    bench.write(
        data_call(write(url, parking_lot_fields.QUESTIONS, doc, question_data()))
        + data_call(write(url, parking_lot_fields.QUESTIONS, doc, withdrawal, claude_code_protocol.ARTIFACT_UPDATE))
    )
    assert check.withdrawn_rows(bench.transcript, bench.page()) == []


def test_control_no_transcript_reads_no_withdrawals() -> None:
    assert check.withdrawn_rows(handle.EMPTY, Bench().page()) == []


class MadeWork(NamedTuple):
    bench: Bench
    repo: str
    item: str


def made_work_bench() -> MadeWork:
    bench, repo, item, named = Bench(), generated.repo_name(), generated.text(), generated.text()
    bench.cadence = Cadence(
        {repo: [{declaration_fields.ITEM: item + generated.blank(), declaration_fields.NAMED: named}]}
    )
    bench.made.add(named)
    return MadeWork(bench, repo, item)


def test_must_name_an_item_whose_named_files_were_edited_after_it_appeared() -> None:
    found = made_work_bench()
    bench, item = found.bench, found.item
    assert check.made_work_items(bench.transcript, bench.page()) == [item]


def test_must_ask_when_each_item_first_appeared() -> None:
    bench, repo, item = made_work_bench()
    check.made_work_items(bench.transcript, bench.page())
    assert bench.cadence.asked == [(repo, item)]


def test_must_read_the_edit_times_of_only_the_files_the_items_name() -> None:
    found = made_work_bench()
    bench = found.bench
    check.made_work_items(bench.transcript, bench.page())
    assert bench.cadence.items_asked == [list(bench.made)]


def test_control_an_item_the_judge_finds_unmade_is_no_made_work() -> None:
    bench = made_work_bench().bench
    bench.made.clear()
    assert check.made_work_items(bench.transcript, bench.page()) == []


def test_control_a_declaration_with_no_repos_names_no_made_work() -> None:
    bench = Bench()
    assert check.made_work_items(bench.transcript, bench.page()) == []


def test_control_no_transcript_names_no_made_work() -> None:
    bench = made_work_bench().bench
    assert check.made_work_items(handle.EMPTY, bench.page()) == []


def test_must_name_no_made_work_and_record_why_when_the_declaration_cannot_be_read() -> None:
    bench, failure = Bench(), OSError(generated.text())
    bench.cadence = Cadence(failure=failure)
    assert (check.made_work_items(bench.transcript, bench.page()), bench.errors) == ([], [failure])
