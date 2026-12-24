import pytest

from harness.hooks import artifact_check as gate
from harness.hooks import parking_lot_fields
from harness.shared import artifact_db_calls, messages, session_home, utc_marks
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from tests import picks
from tests.hooks.artifact_bench import (
    Bench,
    chat_ask_data,
    chat_ask_id,
    entry,
    goal_data,
    instant,
    log_data,
    log_id,
    question_data,
    question_id,
    reply_data,
)


def test_control_a_complete_reply_is_accepted() -> None:
    assert gate.reply_problem(reply_data()) is None


def test_must_refuse_a_reply_with_no_text() -> None:
    assert gate.reply_problem(reply_data(**{gate.REPLY: generated.blank()})) == messages.text(gate.NO_REPLY)


def test_must_refuse_an_unmeasured_replied_at() -> None:
    typed = generated.text()
    assert gate.reply_problem(reply_data(**{gate.REPLIEDAT: typed})) == gate.UNMEASURED_REPLIED_AT.format(value=typed)


def test_must_refuse_a_reply_whose_status_is_not_replied() -> None:
    status = generated.lowercase_token()
    assert gate.reply_problem(reply_data(**{parking_lot_fields.STATUS: status})) == gate.REPLY_STATUS.format(
        status=status
    )


def test_must_refuse_deleting_an_ask() -> None:
    assert gate.ask_problem(protocol.ARTIFACT_DELETE, chat_ask_id(), None, None) == messages.text(gate.DELETED_ASK)


def test_control_a_string_replace_of_the_reply_is_accepted() -> None:
    assert gate.ask_problem(protocol.STR_REPLACE, chat_ask_id(), None, gate.REPLY) is None


@pytest.mark.parametrize("member", [parking_lot_fields.QUESTION, gate.ASKEDAT, gate.SOURCE, gate.READ_AT])
def test_must_refuse_a_string_replace_of_any_other_field(member: str) -> None:
    field = member
    assert gate.ask_problem(protocol.STR_REPLACE, chat_ask_id(), None, field) == gate.ASK_FIELD_EDIT.format(field=field)


def test_must_refuse_ask_data_that_cannot_be_read() -> None:
    assert gate.ask_problem(protocol.ARTIFACT_UPDATE, chat_ask_id(), None, None) == messages.text(gate.UNREADABLE_ASK)


def test_must_judge_a_set_as_a_chat_ask() -> None:
    doc = generated.lowercase_token()
    assert gate.ask_problem(protocol.ARTIFACT_SET, doc, chat_ask_data(), None) == gate.BAD_CHAT_ASK_ID.format(id=doc)


def test_must_refuse_an_update_touching_a_field_other_than_the_reply() -> None:
    field = generated.lowercase_token()
    data = reply_data(**{field: generated.text()})
    assert gate.ask_problem(protocol.ARTIFACT_UPDATE, chat_ask_id(), data, None) == gate.ASK_FIELDS_TOUCHED.format(
        fields=field
    )


def test_must_judge_an_update_as_a_reply() -> None:
    data = reply_data(**{gate.REPLY: None})
    assert gate.ask_problem(protocol.ARTIFACT_UPDATE, chat_ask_id(), data, None) == messages.text(gate.NO_REPLY)


def test_control_a_complete_update_reply_is_accepted() -> None:
    assert gate.ask_problem(protocol.ARTIFACT_UPDATE, chat_ask_id(), reply_data(), None) is None


def test_control_a_complete_chat_ask_is_accepted() -> None:
    assert gate.chat_ask_problem(chat_ask_id(), chat_ask_data()) is None


def test_must_refuse_a_chat_ask_id_not_shaped_cn_slug() -> None:
    doc = question_id()
    assert gate.chat_ask_problem(doc, chat_ask_data()) == gate.BAD_CHAT_ASK_ID.format(id=doc)


def test_must_refuse_a_chat_ask_from_another_source() -> None:
    data = chat_ask_data(**{gate.SOURCE: generated.lowercase_token()})
    assert gate.chat_ask_problem(chat_ask_id(), data) == messages.text(gate.CHAT_ASK_SHAPE)


def test_must_refuse_a_chat_ask_with_no_question() -> None:
    data = chat_ask_data(**{parking_lot_fields.QUESTION: generated.blank()})
    assert gate.chat_ask_problem(chat_ask_id(), data) == messages.text(gate.CHAT_ASK_SHAPE)


def test_must_refuse_a_chat_ask_with_an_unmeasured_asked_at() -> None:
    typed = generated.text()
    data = chat_ask_data(**{gate.ASKEDAT: typed})
    assert gate.chat_ask_problem(chat_ask_id(), data) == gate.CHAT_ASK_TIME.format(value=typed)


def test_must_refuse_a_chat_ask_marking_itself_read() -> None:
    data = chat_ask_data(**{gate.READ_AT: instant()})
    assert gate.chat_ask_problem(chat_ask_id(), data) == messages.text(gate.READ_AT_WRITTEN)


def test_must_judge_a_chat_asks_reply() -> None:
    data = chat_ask_data(**{parking_lot_fields.STATUS: generated.lowercase_token()})
    assert gate.chat_ask_problem(chat_ask_id(), data) == gate.REPLY_STATUS.format(
        status=data[parking_lot_fields.STATUS]
    )


def test_must_refuse_deleting_a_ledger_entry() -> None:
    assert gate.log_problem(protocol.ARTIFACT_DELETE, log_id(), None) == messages.text(gate.DELETED_LOG)


def test_control_a_ledger_update_is_not_judged() -> None:
    assert gate.log_problem(protocol.ARTIFACT_UPDATE, generated.lowercase_token(), None) is None


def test_must_refuse_ledger_data_that_cannot_be_read() -> None:
    assert gate.log_problem(protocol.ARTIFACT_SET, log_id(), None) == messages.text(gate.UNREADABLE_LOG)


def test_must_refuse_a_ledger_id_not_shaped_nn_slug() -> None:
    doc = question_id()
    assert gate.log_problem(protocol.ARTIFACT_SET, doc, log_data()) == gate.BAD_LOG_ID.format(id=doc)


def test_must_refuse_a_ledger_id_with_one_digit() -> None:
    doc = picks.first(str(generated.number())) + gate.ID_SEPARATOR + generated.lowercase_token()
    assert gate.log_problem(protocol.ARTIFACT_SET, doc, log_data()) == gate.BAD_LOG_ID.format(id=doc)


def test_must_refuse_a_ledger_entry_missing_its_text_naming_each_field() -> None:
    data = log_data(**{gate.SUMMARY: None, gate.EVIDENCE: generated.blank()})
    expected = gate.MISSING_LOG_FIELDS.format(fields=gate.LIST_JOIN.join(gate.LOG_TEXT_FIELDS))
    assert gate.log_problem(protocol.ARTIFACT_SET, log_id(), data) == expected


def test_must_refuse_an_unmeasured_ledger_time() -> None:
    typed = generated.text()
    assert gate.log_problem(
        protocol.ARTIFACT_SET, log_id(), log_data(**{gate.LOG_AT: typed})
    ) == gate.UNMEASURED_LOG_AT.format(value=typed)


def test_control_a_complete_ledger_entry_is_accepted() -> None:
    assert gate.log_problem(protocol.ARTIFACT_SET, log_id(), log_data()) is None


def test_control_a_zulu_instant_is_measured() -> None:
    measured = instant().replace(utc_marks.UTC_OFFSET, utc_marks.ZULU)
    assert gate.log_problem(protocol.ARTIFACT_SET, log_id(), log_data(**{gate.LOG_AT: measured})) is None


def test_control_deleting_a_commit_message_is_accepted() -> None:
    bench = Bench()
    assert gate.commit_problem(protocol.ARTIFACT_DELETE, generated.repo_name(), {}, bench.page()) is None


def test_control_the_written_commit_message_is_accepted() -> None:
    bench, repo, data = Bench(), generated.repo_name(), {generated.lowercase_token(): generated.text()}
    bench.message(repo, data)
    assert gate.commit_problem(protocol.ARTIFACT_SET, repo, {protocol.DOCUMENT_DATA: data}, bench.page()) is None


def test_must_refuse_a_commit_message_parking_lot_did_not_write() -> None:
    bench, repo = Bench(), generated.repo_name()
    bench.message(repo, {generated.lowercase_token(): generated.text()})
    data = {generated.lowercase_token(): generated.text()}
    expected = gate.NOT_WRITTEN_MESSAGE.format(key=repo)
    assert gate.commit_problem(protocol.ARTIFACT_SET, repo, {protocol.DOCUMENT_DATA: data}, bench.page()) == expected


def test_must_refuse_a_commit_message_written_for_another_repo() -> None:
    bench, repo, data = Bench(), generated.repo_name(), {generated.lowercase_token(): generated.text()}
    bench.message(generated.repo_name(), data)
    expected = gate.NOT_WRITTEN_MESSAGE.format(key=repo)
    assert gate.commit_problem(protocol.ARTIFACT_SET, repo, {protocol.DOCUMENT_DATA: data}, bench.page()) == expected


def test_must_refuse_a_commit_message_that_is_no_object() -> None:
    bench, repo = Bench(), generated.repo_name()
    expected = gate.NOT_WRITTEN_MESSAGE.format(key=repo)
    assert (
        gate.commit_problem(protocol.ARTIFACT_SET, repo, {protocol.DOCUMENT_DATA: generated.text()}, bench.page())
        == expected
    )


def test_control_a_session_write_other_than_the_goal_is_not_judged() -> None:
    assert gate.session_problem(protocol.ARTIFACT_SET, generated.lowercase_token(), None) is None


def test_control_a_goal_update_is_not_judged() -> None:
    assert gate.session_problem(protocol.ARTIFACT_UPDATE, gate.GOAL_DOC, None) is None


def test_must_refuse_a_goal_missing_its_fields_naming_each() -> None:
    expected = gate.MISSING_GOAL_FIELDS.format(fields=gate.LIST_JOIN.join(gate.SESSION_TEXT_FIELDS))
    assert gate.session_problem(protocol.ARTIFACT_SET, gate.GOAL_DOC, None) == expected


def test_must_refuse_an_unmeasured_goal_time() -> None:
    typed = generated.text()
    data = goal_data(**{gate.SET_AT: typed})
    assert gate.session_problem(protocol.ARTIFACT_SET, gate.GOAL_DOC, data) == gate.UNMEASURED_SET_AT.format(
        value=typed
    )


def test_control_a_complete_goal_is_accepted() -> None:
    assert gate.session_problem(protocol.ARTIFACT_SET, gate.GOAL_DOC, goal_data()) is None


def test_must_refuse_any_write_sending_its_data_as_a_file() -> None:
    path = generated.file_name(session_home.JSON_SUFFIX)
    written = entry(protocol.ARTIFACT_SET, gate.LOG, log_id(), log_data(), **{protocol.FILE_PATH: path})
    assert gate.entry_problem(written, Bench().page()) == messages.text(gate.FILE_PATH_WRITE)


def test_must_refuse_a_collection_the_page_does_not_read() -> None:
    collection = generated.lowercase_token()
    expected = gate.UNREAD_COLLECTION.format(
        collections=gate.LIST_JOIN.join(gate.PAGE_COLLECTIONS), collection=collection
    )
    assert (
        gate.entry_problem(entry(protocol.ARTIFACT_SET, collection, log_id(), log_data()), Bench().page()) == expected
    )


def test_must_judge_a_question_entry_by_the_question_rules() -> None:
    doc = generated.lowercase_token()
    written = entry(protocol.ARTIFACT_SET, parking_lot_fields.QUESTIONS, doc, question_data())
    assert gate.entry_problem(written, Bench().page()) == gate.BAD_QUESTION_ID.format(id=doc)


def test_must_judge_a_question_edit_in_place_by_its_field() -> None:
    written = entry(
        protocol.STR_REPLACE,
        parking_lot_fields.QUESTIONS,
        question_id(),
        None,
        **{protocol.ARTIFACT_FIELD: parking_lot_fields.ANSWER},
    )
    assert gate.entry_problem(written, Bench().page()) == gate.EDITED_IN_PLACE.format(field=parking_lot_fields.ANSWER)


def test_must_hand_a_question_entry_the_made_work() -> None:
    item = generated.text()
    written = entry(
        protocol.ARTIFACT_SET,
        parking_lot_fields.QUESTIONS,
        question_id(),
        question_data(**{parking_lot_fields.QUESTION: item}),
    )
    expected = gate.MADE_WORK_QUESTION_PROBLEM.format(item=item[: gate.MADE_WORK_ITEM_WIDTH])
    assert gate.entry_problem(written, Bench().page(), None, [item]) == expected


def test_must_judge_an_ask_entry_by_the_ask_rules() -> None:
    assert gate.entry_problem(
        entry(protocol.ARTIFACT_DELETE, gate.ASKS, chat_ask_id()), Bench().page()
    ) == messages.text(gate.DELETED_ASK)


def test_must_judge_an_ask_edit_in_place_by_its_field() -> None:
    written = entry(
        protocol.STR_REPLACE, gate.ASKS, chat_ask_id(), reply_data(), **{protocol.ARTIFACT_FIELD: gate.SOURCE}
    )
    assert gate.entry_problem(written, Bench().page()) == gate.ASK_FIELD_EDIT.format(field=gate.SOURCE)


def test_must_judge_a_ledger_entry_by_the_ledger_rules() -> None:
    assert gate.entry_problem(entry(protocol.ARTIFACT_DELETE, gate.LOG, log_id()), Bench().page()) == messages.text(
        gate.DELETED_LOG
    )


def test_must_judge_a_commit_entry_by_the_commit_rule() -> None:
    repo = generated.repo_name()
    written = entry(
        protocol.ARTIFACT_SET, parking_lot_fields.COMMITS, repo, {generated.lowercase_token(): generated.text()}
    )
    assert gate.entry_problem(written, Bench().page()) == gate.NOT_WRITTEN_MESSAGE.format(key=repo)


def test_must_judge_a_session_entry_by_the_goal_rule() -> None:
    written = entry(
        protocol.ARTIFACT_SET, gate.SESSION_COLLECTION, gate.GOAL_DOC, goal_data(**{parking_lot_fields.STATUS: None})
    )
    expected = gate.MISSING_GOAL_FIELDS.format(fields=parking_lot_fields.STATUS)
    assert gate.entry_problem(written, Bench().page()) == expected


def test_control_a_goal_entry_that_is_no_object_reads_as_missing_fields() -> None:
    written = entry(protocol.ARTIFACT_SET, gate.SESSION_COLLECTION, gate.GOAL_DOC, generated.text())
    expected = gate.MISSING_GOAL_FIELDS.format(fields=gate.LIST_JOIN.join(gate.SESSION_TEXT_FIELDS))
    assert gate.entry_problem(written, Bench().page()) == expected


def test_must_read_an_entrys_inline_object() -> None:
    data = {generated.lowercase_token(): generated.text()}
    assert gate.document({protocol.DOCUMENT_DATA: data}) == data


def test_control_inline_data_that_is_no_object_is_no_document() -> None:
    assert gate.document({protocol.DOCUMENT_DATA: generated.text()}) is None


def test_must_list_each_object_write_of_a_batch() -> None:
    first, second = (
        entry(protocol.ARTIFACT_SET, gate.LOG, log_id()),
        entry(protocol.ARTIFACT_DELETE, gate.ASKS, chat_ask_id()),
    )
    tool_input = {protocol.ACTION: protocol.ARTIFACT_BATCH, protocol.WRITES: [first, generated.text(), second]}
    assert artifact_db_calls.write_entries(tool_input) == [first, second]


def test_control_a_batch_with_no_list_holds_no_writes() -> None:
    assert (
        artifact_db_calls.write_entries({protocol.ACTION: protocol.ARTIFACT_BATCH, protocol.WRITES: generated.text()})
        == []
    )


def test_must_read_a_single_write_from_its_own_fields() -> None:
    doc, data, path = log_id(), log_data(), generated.file_name(session_home.JSON_SUFFIX)
    tool_input = {
        protocol.ACTION: protocol.ARTIFACT_UPDATE,
        protocol.COLLECTION: gate.LOG,
        protocol.DOC_ID: doc,
        protocol.DOCUMENT_DATA: data,
        protocol.FILE_PATH: path,
        protocol.ARTIFACT_URL: generated.text(),
    }
    expected = {
        protocol.WRITE_OP: protocol.ARTIFACT_UPDATE,
        protocol.COLLECTION: gate.LOG,
        protocol.DOC_ID: doc,
        protocol.DOCUMENT_DATA: data,
        protocol.FILE_PATH: path,
        protocol.ARTIFACT_FIELD: None,
        protocol.NEW_STR: None,
    }
    assert artifact_db_calls.write_entries(tool_input) == [expected]
