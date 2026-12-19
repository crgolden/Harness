from typing import NamedTuple

import pytest

from harness.hooks import artifact_check as gate
from harness.hooks import declaration_fields, master_session, parking_lot_fields
from harness.shared import claude_code_protocol, messages
from harness.testing import generated
from tests.fakes import narrowed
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


def test_must_refuse_a_write_the_page_already_holds() -> None:
    bench = Bench()
    tool_input = write(bench.own(), gate.LOG, log_id(), log_data())
    bench.write(data_call(tool_input))
    expected = gate.UNCHANGED_WRITE_PROBLEM.format(
        action=claude_code_protocol.ARTIFACT_SET, collection=gate.LOG, doc_id=tool_input[claude_code_protocol.DOC_ID]
    )
    assert (
        gate.unchanged_write_problem(tool_input, gate.landed_write_fingerprints(bench.transcript, bench.page()))
        == expected
    )


def test_control_a_write_whose_result_was_an_error_never_landed() -> None:
    bench = Bench()
    tool_input = write(bench.own(), gate.LOG, log_id(), log_data())
    bench.write(data_call(tool_input, is_error=True))
    assert gate.landed_write_fingerprints(bench.transcript, bench.page()) == {}


def test_control_a_changed_write_of_the_same_document_is_accepted() -> None:
    bench = Bench()
    url, doc = bench.own(), log_id()
    bench.write(data_call(write(url, gate.LOG, doc, log_data())))
    landed = gate.landed_write_fingerprints(bench.transcript, bench.page())
    assert gate.unchanged_write_problem(write(url, gate.LOG, doc, log_data()), landed) is None


def test_must_keep_the_newest_landed_write_of_a_document() -> None:
    bench = Bench()
    url, doc = bench.own(), log_id()
    newest = write(url, gate.LOG, doc, log_data(), claude_code_protocol.ARTIFACT_UPDATE)
    bench.write(data_call(write(url, gate.LOG, doc, log_data())) + data_call(newest))
    landed = gate.landed_write_fingerprints(bench.transcript, bench.page())
    assert landed == {gate.write_key(newest): gate.write_fingerprint(newest)}


def test_control_a_write_with_no_doc_id_is_never_keyed() -> None:
    assert (
        gate.write_key(
            {
                claude_code_protocol.ACTION: claude_code_protocol.ARTIFACT_SET,
                claude_code_protocol.ARTIFACT_URL: page_url(),
                claude_code_protocol.COLLECTION: gate.LOG,
            }
        )
        is None
    )


def test_control_a_delete_is_never_keyed() -> None:
    assert gate.write_key(write(page_url(), gate.LOG, log_id(), None, claude_code_protocol.ARTIFACT_DELETE)) is None


def test_must_fingerprint_a_write_without_its_version_pin() -> None:
    tool_input = write(page_url(), gate.LOG, log_id(), log_data())
    pinned = {**tool_input, generated.lowercase_token(): generated.number()}
    assert gate.write_fingerprint(pinned) == gate.write_fingerprint(tool_input)


def test_control_no_transcript_holds_no_landed_writes() -> None:
    bench = Bench()
    assert gate.landed_write_fingerprints(bench.transcript, bench.page()) == {}


def test_must_fold_landed_writes_by_their_kind_and_needles() -> None:
    bench = Bench()
    bench.write(data_call(write(bench.own(), gate.LOG, log_id(), log_data())))
    gate.landed_write_fingerprints(bench.transcript, bench.page())
    assert bench.folded == [(gate.LANDED_KIND, gate.WRITE_RESULT_NEEDLES)]


def test_must_refuse_resending_a_write_refused_in_dont_ask_mode() -> None:
    bench = Bench()
    tool_input = write(bench.own(), gate.LOG, log_id(), log_data())
    bench.write(data_call(tool_input, generated.text() + gate.DONT_ASK_MARKER, True))
    document = gate.DOCUMENT_NAME.format(gate.LOG, tool_input[claude_code_protocol.DOC_ID])
    expected = gate.REFUSED_RESEND_PROBLEM.format(document=document)
    assert gate.refused_resend_problem(tool_input, bench.transcript, bench.page()) == expected


def test_control_a_read_of_the_collection_clears_the_refusal() -> None:
    bench = Bench()
    url = bench.own()
    tool_input = write(url, gate.LOG, log_id(), log_data())
    refused = data_call(tool_input, gate.DONT_ASK_MARKER, True)
    bench.write(refused + data_call(read(url, gate.LOG)))
    assert gate.refused_resend_problem(tool_input, bench.transcript, bench.page()) is None


def test_control_a_landed_write_of_the_document_clears_the_refusal() -> None:
    bench = Bench()
    tool_input = write(bench.own(), gate.LOG, log_id(), log_data())
    bench.write(data_call(tool_input, gate.DONT_ASK_MARKER, True) + data_call(tool_input))
    assert gate.refused_resend_problem(tool_input, bench.transcript, bench.page()) is None


def test_control_a_read_of_another_collection_keeps_the_refusal() -> None:
    bench = Bench()
    url = bench.own()
    tool_input = write(url, gate.LOG, log_id(), log_data())
    bench.write(data_call(tool_input, gate.DONT_ASK_MARKER, True) + data_call(read(url, gate.ASKS)))
    assert gate.refused_documents(bench.transcript, bench.page()) == set(gate.document_keys(tool_input))


def test_control_another_error_is_no_dont_ask_refusal() -> None:
    bench = Bench()
    tool_input = write(bench.own(), gate.LOG, log_id(), log_data())
    bench.write(data_call(tool_input, generated.text(), True))
    assert gate.refused_resend_problem(tool_input, bench.transcript, bench.page()) is None


def test_must_key_each_document_of_a_batch() -> None:
    url, first, second = page_url(), log_id(), question_id()
    writes = [
        entry(claude_code_protocol.ARTIFACT_SET, gate.LOG, first),
        entry(claude_code_protocol.ARTIFACT_DELETE, parking_lot_fields.QUESTIONS, second),
    ]
    keys = gate.document_keys(
        {
            claude_code_protocol.ACTION: claude_code_protocol.ARTIFACT_BATCH,
            claude_code_protocol.ARTIFACT_URL: url,
            claude_code_protocol.WRITES: writes,
        }
    )
    assert keys == [
        gate.KEY_SEPARATOR.join((narrowed(gate.page_key(url), str), gate.LOG, first)),
        gate.KEY_SEPARATOR.join((narrowed(gate.page_key(url), str), parking_lot_fields.QUESTIONS, second)),
    ]


def test_control_no_transcript_path_owes_no_resend_refusal() -> None:
    tool_input = write(page_url(), gate.LOG, log_id(), log_data())
    assert gate.refused_resend_problem(tool_input, None, Bench().page()) is None


def test_must_hold_the_masters_write_in_a_turn_the_operator_typed_nothing_in() -> None:
    bench = Bench()
    bench.environ[master_session.MASTER_SESSION_VARIABLE] = master_session.SET
    bench.holds = True
    tool_input = write(page_url(), gate.LOG, log_id(), log_data())
    assert gate.master_turn_problem(tool_input, bench.transcript, bench.page()) == messages.text(
        gate.MASTER_TURN_PROBLEM
    )


def test_control_the_masters_write_in_a_typed_turn_is_not_held() -> None:
    bench = Bench()
    bench.environ[master_session.MASTER_SESSION_VARIABLE] = master_session.SET
    tool_input = write(page_url(), gate.LOG, log_id(), log_data())
    assert gate.master_turn_problem(tool_input, bench.transcript, bench.page()) is None


def test_control_another_sessions_write_is_not_held() -> None:
    bench = Bench()
    bench.holds = True
    tool_input = write(page_url(), gate.LOG, log_id(), log_data())
    assert gate.master_turn_problem(tool_input, bench.transcript, bench.page()) is None


def test_control_the_masters_read_is_not_held() -> None:
    bench = Bench()
    bench.environ[master_session.MASTER_SESSION_VARIABLE] = master_session.SET
    bench.holds = True
    assert gate.master_turn_problem(read(page_url()), bench.transcript, bench.page()) is None


def test_must_read_an_answer_back_from_the_page_this_session_published() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    bench.write(bench.published(url) + data_call(read(url), store_rows((doc, row))))
    assert gate.answered_rows(bench.transcript, bench.page()) == [(doc, row)]


def test_must_read_an_answer_back_from_the_page_this_session_recorded() -> None:
    bench, doc = Bench(), question_id()
    url, row = bench.own(), answered()
    bench.write(data_call(read(url), store_rows((doc, row))))
    assert gate.answered_rows(bench.transcript, bench.page()) == [(doc, row)]


def test_control_an_answer_read_from_another_page_settles_nothing() -> None:
    bench = Bench()
    bench.own()
    bench.write(data_call(read(bench.peer()), store_rows((question_id(), answered()))))
    assert gate.answered_rows(bench.transcript, bench.page()) == []


def test_control_no_recorded_page_and_no_publish_settles_nothing() -> None:
    bench = Bench()
    bench.write(data_call(read(page_url()), store_rows((question_id(), answered()))))
    assert gate.answered_rows(bench.transcript, bench.page()) == []


def test_must_read_the_uuid_spelling_of_the_published_page_as_that_page() -> None:
    bench, doc, identifier = Bench(), question_id(), generated.session_id()
    row = answered()
    read_url = short_url(gate.page_key(uuid_url(identifier)))
    bench.write(bench.published(uuid_url(identifier)) + data_call(read(read_url), store_rows((doc, row))))
    assert gate.answered_rows(bench.transcript, bench.page()) == [(doc, row)]


def test_control_an_open_row_carries_no_answer() -> None:
    bench, url = Bench(), page_url()
    row = answered(**{parking_lot_fields.STATUS: parking_lot_fields.OPEN})
    bench.write(bench.published(url) + data_call(read(url), store_rows((question_id(), row))))
    assert gate.answered_rows(bench.transcript, bench.page()) == []


def test_control_a_blank_answer_carries_no_answer() -> None:
    bench, url = Bench(), page_url()
    row = answered(**{parking_lot_fields.ANSWER: generated.blank()})
    bench.write(bench.published(url) + data_call(read(url), store_rows((question_id(), row))))
    assert gate.answered_rows(bench.transcript, bench.page()) == []


def test_control_an_answer_with_no_time_carries_no_answer() -> None:
    bench, url = Bench(), page_url()
    row = answered(**{parking_lot_fields.ANSWERED_AT: None})
    bench.write(bench.published(url) + data_call(read(url), store_rows((question_id(), row))))
    assert gate.answered_rows(bench.transcript, bench.page()) == []


def test_control_a_read_naming_no_page_carries_no_answer() -> None:
    bench = Bench()
    bench.own()
    bench.write(data_call(read(None), store_rows((question_id(), answered()))))
    assert gate.answered_rows(bench.transcript, bench.page()) == []


def test_control_a_read_of_another_collection_carries_no_answer() -> None:
    bench, url = Bench(), page_url()
    bench.write(bench.published(url) + data_call(read(url, gate.ASKS), store_rows((question_id(), answered()))))
    assert gate.answered_rows(bench.transcript, bench.page()) == []


def test_control_a_read_whose_result_was_an_error_carries_no_answer() -> None:
    bench, url = Bench(), page_url()
    bench.write(bench.published(url) + data_call(read(url), store_rows((question_id(), answered())), True))
    assert gate.answered_rows(bench.transcript, bench.page()) == []


def test_must_hold_each_distinct_answer_once() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    rows = store_rows((doc, row))
    bench.write(bench.published(url) + data_call(read(url), rows) + data_call(read(url), rows))
    assert gate.answered_rows(bench.transcript, bench.page()) == [(doc, row)]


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
    assert gate.answered_rows(bench.transcript, bench.page()) == []


def test_must_settle_an_answer_the_session_set_back_after_a_read_returned_it() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    read_back = data_call(read(url), store_rows((doc, row)))
    restated = data_call(write(url, parking_lot_fields.QUESTIONS, doc, row))
    bench.write(bench.published(url) + read_back + restated)
    assert gate.answered_rows(bench.transcript, bench.page()) == [(doc, row)]


def test_must_leave_out_an_answer_read_from_another_page_and_set_back_on_this_one() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    elsewhere = data_call(read(page_url()), store_rows((doc, row)))
    restated = data_call(write(url, parking_lot_fields.QUESTIONS, doc, row))
    bench.write(bench.published(url) + elsewhere + restated + data_call(read(url), store_rows((doc, row))))
    assert gate.answered_rows(bench.transcript, bench.page()) == []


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
    assert gate.answered_rows(bench.transcript, bench.page()) == []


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
    assert gate.answered_rows(bench.transcript, bench.page()) == [(doc, row)]


def test_must_leave_out_a_question_written_from_a_file() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    from_file = {
        **write(url, parking_lot_fields.QUESTIONS, doc, None),
        claude_code_protocol.FILE_PATH: generated.text(),
    }
    bench.write(bench.published(url) + data_call(from_file) + data_call(read(url), store_rows((doc, row))))
    assert gate.answered_rows(bench.transcript, bench.page()) == []


def test_must_read_the_same_answers_from_a_complete_call_log() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    bench.complete = True
    bench.log(claude_code_protocol.ARTIFACT, {claude_code_protocol.FILE_PATH: parking_lot_fields.PAGE_FILE}, url)
    bench.log(claude_code_protocol.ARTIFACT_DATA, read(url), store_rows((doc, row)))
    assert gate.answered_rows(bench.transcript, bench.page()) == [(doc, row)]


def test_control_an_incomplete_call_log_is_not_read() -> None:
    bench, url = Bench(), page_url()
    bench.log(claude_code_protocol.ARTIFACT, {claude_code_protocol.FILE_PATH: parking_lot_fields.PAGE_FILE}, url)
    bench.log(claude_code_protocol.ARTIFACT_DATA, read(url), store_rows((question_id(), answered())))
    assert gate.answered_rows(bench.transcript, bench.page()) == []


def test_must_leave_out_an_answer_the_call_log_shows_written() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    row = answered()
    bench.complete = True
    bench.log(claude_code_protocol.ARTIFACT, {claude_code_protocol.FILE_PATH: parking_lot_fields.PAGE_FILE}, url)
    bench.log(
        claude_code_protocol.ARTIFACT_DATA,
        write(
            url,
            parking_lot_fields.QUESTIONS,
            doc,
            {parking_lot_fields.ANSWERED_AT: row[parking_lot_fields.ANSWERED_AT]},
        ),
        url,
    )
    bench.log(claude_code_protocol.ARTIFACT_DATA, read(url), store_rows((doc, row)))
    assert gate.answered_rows(bench.transcript, bench.page()) == []


def test_control_an_errored_logged_read_carries_no_answer() -> None:
    bench, url = Bench(), page_url()
    bench.complete = True
    bench.log(claude_code_protocol.ARTIFACT, {claude_code_protocol.FILE_PATH: parking_lot_fields.PAGE_FILE}, url)
    bench.log(claude_code_protocol.ARTIFACT_DATA, read(url), store_rows((question_id(), answered())), True)
    assert gate.answered_rows(bench.transcript, bench.page()) == []


def test_must_fold_answered_rows_by_their_kind_and_needles() -> None:
    bench = Bench()
    gate.answered_rows(bench.transcript, bench.page())
    assert bench.folded == [(gate.ANSWERED_ROWS_KIND, gate.ANSWERED_NEEDLES)]


def test_must_fold_no_transcript_for_answers_while_the_call_log_is_complete() -> None:
    bench = Bench()
    bench.complete = True
    gate.answered_rows(bench.transcript, bench.page())
    assert bench.folded == []


def test_control_no_transcript_reads_no_answered_rows() -> None:
    assert gate.answered_rows(None, Bench().page()) == []


@pytest.mark.parametrize("read_action", gate.READ_ACTIONS)
def test_must_hand_each_answer_and_its_time_once(read_action: str) -> None:
    bench, url = Bench(), page_url()
    first, second = answered(), answered()
    rows = store_rows((question_id(), first), (question_id(), second))
    bench.write(bench.published(url) + data_call(read(url, read_action=read_action), rows))
    expected = [
        (first[parking_lot_fields.ANSWERED_AT], first[parking_lot_fields.ANSWER]),
        (second[parking_lot_fields.ANSWERED_AT], second[parking_lot_fields.ANSWER]),
    ]
    assert gate.page_answers(bench.transcript, bench.page()) == expected


def test_must_hand_one_answer_given_to_two_questions_once() -> None:
    bench, url = Bench(), page_url()
    row = answered()
    rows = store_rows((question_id(), row), (question_id(), row))
    bench.write(bench.published(url) + data_call(read(url), rows))
    assert gate.page_answers(bench.transcript, bench.page()) == [
        (row[parking_lot_fields.ANSWERED_AT], row[parking_lot_fields.ANSWER])
    ]


def test_must_hand_each_answered_question_with_its_latest_read() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    option = generated.text()
    first, latest = answered(), {**answered(), gate.OPTIONS: [option, generated.number()]}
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
        gate.OPTIONS: [option],
    }
    assert gate.page_questions(bench.transcript, bench.page()) == [expected]


def test_must_read_a_withdrawn_question_with_its_reason_as_its_answer() -> None:
    bench, url, doc = Bench(), page_url(), question_id()
    data, reason = question_data(), generated.text()
    withdrawal = {parking_lot_fields.STATUS: parking_lot_fields.WITHDRAWN, parking_lot_fields.WITHDRAWN_REASON: reason}
    bench.write(
        data_call(write(url, parking_lot_fields.QUESTIONS, doc, data))
        + data_call(write(url, parking_lot_fields.QUESTIONS, doc, withdrawal, claude_code_protocol.ARTIFACT_UPDATE))
    )
    assert gate.withdrawn_rows(bench.transcript, bench.page()) == [(doc, {**data, parking_lot_fields.ANSWER: reason})]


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
    assert gate.withdrawn_rows(bench.transcript, bench.page()) == []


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
    assert gate.withdrawn_rows(bench.transcript, bench.page()) == []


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
    assert gate.withdrawn_rows(bench.transcript, bench.page()) == []


def test_must_fold_withdrawals_through_their_own_reader() -> None:
    bench = Bench()
    gate.withdrawn_rows(bench.transcript, bench.page())
    assert (bench.folded, bench.fold_steps) == (
        [(gate.WITHDRAWN_ROWS_KIND, gate.ARTIFACT_NEEDLES)],
        [(gate.WITHDRAWN_ROWS_KIND, gate.fresh_withdrawn_state, gate.withdrawn_step)],
    )


def test_control_no_transcript_reads_no_withdrawals() -> None:
    assert gate.withdrawn_rows(None, Bench().page()) == []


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
    assert gate.made_work_items(bench.transcript, bench.page()) == [item]


def test_must_ask_when_each_item_first_appeared() -> None:
    bench, repo, item = made_work_bench()
    gate.made_work_items(bench.transcript, bench.page())
    assert bench.cadence.asked == [(repo, item)]


def test_control_an_item_the_judge_finds_unmade_is_no_made_work() -> None:
    bench = made_work_bench().bench
    bench.made.clear()
    assert gate.made_work_items(bench.transcript, bench.page()) == []


def test_control_a_declaration_with_no_repos_names_no_made_work() -> None:
    bench = Bench()
    assert gate.made_work_items(bench.transcript, bench.page()) == []


def test_control_no_transcript_names_no_made_work() -> None:
    bench = made_work_bench().bench
    assert gate.made_work_items(None, bench.page()) == []


def test_must_name_no_made_work_and_record_why_when_the_declaration_cannot_be_read() -> None:
    bench, failure = Bench(), OSError(generated.text())
    bench.cadence = Cadence(failure=failure)
    assert (gate.made_work_items(bench.transcript, bench.page()), bench.errors) == ([], [failure])
