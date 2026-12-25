import pytest

from harness.hooks import artifact_check as check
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
    assert check.reply_problem(reply_data()) is None


def test_must_refuse_a_reply_with_no_text() -> None:
    assert check.reply_problem(reply_data(**{check.REPLY: generated.blank()})) == messages.text(check.NO_REPLY)


def test_must_refuse_an_unmeasured_replied_at() -> None:
    typed = generated.text()
    assert check.reply_problem(reply_data(**{check.REPLIEDAT: typed})) == check.UNMEASURED_REPLIED_AT.format(
        value=typed
    )


def test_must_refuse_a_reply_whose_status_is_not_replied() -> None:
    status = generated.lowercase_token()
    assert check.reply_problem(reply_data(**{parking_lot_fields.STATUS: status})) == check.REPLY_STATUS.format(
        status=status
    )


def test_must_refuse_deleting_an_ask() -> None:
    assert check.ask_problem(protocol.ARTIFACT_DELETE, chat_ask_id(), None, None) == messages.text(check.DELETED_ASK)


def test_control_a_string_replace_of_the_reply_is_accepted() -> None:
    assert check.ask_problem(protocol.STR_REPLACE, chat_ask_id(), None, check.REPLY) is None


@pytest.mark.parametrize("member", [parking_lot_fields.QUESTION, check.ASKEDAT, check.SOURCE, check.READ_AT])
def test_must_refuse_a_string_replace_of_any_other_field(member: str) -> None:
    field = member
    assert check.ask_problem(protocol.STR_REPLACE, chat_ask_id(), None, field) == check.ASK_FIELD_EDIT.format(
        field=field
    )


def test_must_refuse_ask_data_that_cannot_be_read() -> None:
    assert check.ask_problem(protocol.ARTIFACT_UPDATE, chat_ask_id(), None, None) == messages.text(check.UNREADABLE_ASK)


def test_must_judge_a_set_as_a_chat_ask() -> None:
    doc = generated.lowercase_token()
    assert check.ask_problem(protocol.ARTIFACT_SET, doc, chat_ask_data(), None) == check.BAD_CHAT_ASK_ID.format(id=doc)


def test_must_refuse_an_update_touching_a_field_other_than_the_reply() -> None:
    field = generated.lowercase_token()
    data = reply_data(**{field: generated.text()})
    assert check.ask_problem(protocol.ARTIFACT_UPDATE, chat_ask_id(), data, None) == check.ASK_FIELDS_TOUCHED.format(
        fields=field
    )


def test_must_judge_an_update_as_a_reply() -> None:
    data = reply_data(**{check.REPLY: None})
    assert check.ask_problem(protocol.ARTIFACT_UPDATE, chat_ask_id(), data, None) == messages.text(check.NO_REPLY)


def test_control_a_complete_update_reply_is_accepted() -> None:
    assert check.ask_problem(protocol.ARTIFACT_UPDATE, chat_ask_id(), reply_data(), None) is None


def test_control_a_complete_chat_ask_is_accepted() -> None:
    assert check.chat_ask_problem(chat_ask_id(), chat_ask_data()) is None


def test_must_refuse_a_chat_ask_id_not_shaped_cn_slug() -> None:
    doc = question_id()
    assert check.chat_ask_problem(doc, chat_ask_data()) == check.BAD_CHAT_ASK_ID.format(id=doc)


def test_must_refuse_a_chat_ask_from_another_source() -> None:
    data = chat_ask_data(**{check.SOURCE: generated.lowercase_token()})
    assert check.chat_ask_problem(chat_ask_id(), data) == messages.text(check.CHAT_ASK_SHAPE)


def test_must_refuse_a_chat_ask_with_no_question() -> None:
    data = chat_ask_data(**{parking_lot_fields.QUESTION: generated.blank()})
    assert check.chat_ask_problem(chat_ask_id(), data) == messages.text(check.CHAT_ASK_SHAPE)


def test_must_refuse_a_chat_ask_with_an_unmeasured_asked_at() -> None:
    typed = generated.text()
    data = chat_ask_data(**{check.ASKEDAT: typed})
    assert check.chat_ask_problem(chat_ask_id(), data) == check.CHAT_ASK_TIME.format(value=typed)


def test_must_refuse_a_chat_ask_marking_itself_read() -> None:
    data = chat_ask_data(**{check.READ_AT: instant()})
    assert check.chat_ask_problem(chat_ask_id(), data) == messages.text(check.READ_AT_WRITTEN)


def test_must_judge_a_chat_asks_reply() -> None:
    data = chat_ask_data(**{parking_lot_fields.STATUS: generated.lowercase_token()})
    assert check.chat_ask_problem(chat_ask_id(), data) == check.REPLY_STATUS.format(
        status=data[parking_lot_fields.STATUS]
    )


def test_must_refuse_deleting_a_ledger_entry() -> None:
    assert check.log_problem(protocol.ARTIFACT_DELETE, log_id(), None) == messages.text(check.DELETED_LOG)


def test_control_a_ledger_update_is_not_judged() -> None:
    assert check.log_problem(protocol.ARTIFACT_UPDATE, generated.lowercase_token(), None) is None


def test_must_refuse_ledger_data_that_cannot_be_read() -> None:
    assert check.log_problem(protocol.ARTIFACT_SET, log_id(), None) == messages.text(check.UNREADABLE_LOG)


def test_must_refuse_a_ledger_id_not_shaped_nn_slug() -> None:
    doc = question_id()
    assert check.log_problem(protocol.ARTIFACT_SET, doc, log_data()) == check.BAD_LOG_ID.format(id=doc)


def test_must_refuse_a_ledger_id_with_one_digit() -> None:
    doc = picks.first(str(generated.number())) + check.ID_SEPARATOR + generated.lowercase_token()
    assert check.log_problem(protocol.ARTIFACT_SET, doc, log_data()) == check.BAD_LOG_ID.format(id=doc)


def test_must_refuse_a_ledger_entry_missing_its_text_naming_each_field() -> None:
    data = log_data(**{check.SUMMARY: None, check.EVIDENCE: generated.blank()})
    expected = check.MISSING_LOG_FIELDS.format(fields=check.LIST_JOIN.join(check.LOG_TEXT_FIELDS))
    assert check.log_problem(protocol.ARTIFACT_SET, log_id(), data) == expected


def test_must_refuse_an_unmeasured_ledger_time() -> None:
    typed = generated.text()
    assert check.log_problem(
        protocol.ARTIFACT_SET, log_id(), log_data(**{check.LOG_AT: typed})
    ) == check.UNMEASURED_LOG_AT.format(value=typed)


def test_control_a_complete_ledger_entry_is_accepted() -> None:
    assert check.log_problem(protocol.ARTIFACT_SET, log_id(), log_data()) is None


def test_control_a_zulu_instant_is_measured() -> None:
    measured = instant().replace(utc_marks.UTC_OFFSET, utc_marks.ZULU)
    assert check.log_problem(protocol.ARTIFACT_SET, log_id(), log_data(**{check.LOG_AT: measured})) is None


def test_control_deleting_a_commit_message_is_accepted() -> None:
    bench = Bench()
    assert check.commit_problem(protocol.ARTIFACT_DELETE, generated.repo_name(), {}, bench.page()) is None


def test_control_the_written_commit_message_is_accepted() -> None:
    bench, repo, data = Bench(), generated.repo_name(), {generated.lowercase_token(): generated.text()}
    bench.message(repo, data)
    assert check.commit_problem(protocol.ARTIFACT_SET, repo, {protocol.DOCUMENT_DATA: data}, bench.page()) is None


def test_must_refuse_a_commit_message_parking_lot_did_not_write() -> None:
    bench, repo = Bench(), generated.repo_name()
    bench.message(repo, {generated.lowercase_token(): generated.text()})
    data = {generated.lowercase_token(): generated.text()}
    expected = check.NOT_WRITTEN_MESSAGE.format(key=repo)
    assert check.commit_problem(protocol.ARTIFACT_SET, repo, {protocol.DOCUMENT_DATA: data}, bench.page()) == expected


def test_must_refuse_a_commit_message_written_for_another_repo() -> None:
    bench, repo, data = Bench(), generated.repo_name(), {generated.lowercase_token(): generated.text()}
    bench.message(generated.repo_name(), data)
    expected = check.NOT_WRITTEN_MESSAGE.format(key=repo)
    assert check.commit_problem(protocol.ARTIFACT_SET, repo, {protocol.DOCUMENT_DATA: data}, bench.page()) == expected


def test_must_refuse_a_commit_message_that_is_no_object() -> None:
    bench, repo = Bench(), generated.repo_name()
    expected = check.NOT_WRITTEN_MESSAGE.format(key=repo)
    assert (
        check.commit_problem(protocol.ARTIFACT_SET, repo, {protocol.DOCUMENT_DATA: generated.text()}, bench.page())
        == expected
    )


def test_control_a_session_write_other_than_the_goal_is_not_judged() -> None:
    assert check.session_problem(protocol.ARTIFACT_SET, generated.lowercase_token(), None) is None


def test_control_a_goal_update_is_not_judged() -> None:
    assert check.session_problem(protocol.ARTIFACT_UPDATE, check.GOAL_DOC, None) is None


def test_must_refuse_a_goal_missing_its_fields_naming_each() -> None:
    expected = check.MISSING_GOAL_FIELDS.format(fields=check.LIST_JOIN.join(check.SESSION_TEXT_FIELDS))
    assert check.session_problem(protocol.ARTIFACT_SET, check.GOAL_DOC, None) == expected


def test_must_refuse_an_unmeasured_goal_time() -> None:
    typed = generated.text()
    data = goal_data(**{check.SET_AT: typed})
    assert check.session_problem(protocol.ARTIFACT_SET, check.GOAL_DOC, data) == check.UNMEASURED_SET_AT.format(
        value=typed
    )


def test_control_a_complete_goal_is_accepted() -> None:
    assert check.session_problem(protocol.ARTIFACT_SET, check.GOAL_DOC, goal_data()) is None


def test_must_refuse_any_write_sending_its_data_as_a_file() -> None:
    path = generated.file_name(session_home.JSON_SUFFIX)
    written = entry(protocol.ARTIFACT_SET, check.LOG, log_id(), log_data(), **{protocol.FILE_PATH: path})
    assert check.entry_problem(written, Bench().page()) == messages.text(check.FILE_PATH_WRITE)


def test_must_refuse_a_collection_the_page_does_not_read() -> None:
    collection = generated.lowercase_token()
    expected = check.UNREAD_COLLECTION.format(
        collections=check.LIST_JOIN.join(check.PAGE_COLLECTIONS), collection=collection
    )
    assert (
        check.entry_problem(entry(protocol.ARTIFACT_SET, collection, log_id(), log_data()), Bench().page()) == expected
    )


def test_must_judge_a_question_entry_by_the_question_rules() -> None:
    doc = generated.lowercase_token()
    written = entry(protocol.ARTIFACT_SET, parking_lot_fields.QUESTIONS, doc, question_data())
    assert check.entry_problem(written, Bench().page()) == check.BAD_QUESTION_ID.format(id=doc)


def test_must_judge_a_question_edit_in_place_by_its_field() -> None:
    written = entry(
        protocol.STR_REPLACE,
        parking_lot_fields.QUESTIONS,
        question_id(),
        None,
        **{protocol.ARTIFACT_FIELD: parking_lot_fields.ANSWER},
    )
    assert check.entry_problem(written, Bench().page()) == check.EDITED_IN_PLACE.format(field=parking_lot_fields.ANSWER)


def test_must_hand_a_question_entry_the_made_work() -> None:
    item = generated.text()
    written = entry(
        protocol.ARTIFACT_SET,
        parking_lot_fields.QUESTIONS,
        question_id(),
        question_data(**{parking_lot_fields.QUESTION: item}),
    )
    expected = check.MADE_WORK_QUESTION_PROBLEM.format(item=item[: check.MADE_WORK_ITEM_WIDTH])
    assert check.entry_problem(written, Bench().page(), None, [item]) == expected


def test_must_judge_an_ask_entry_by_the_ask_rules() -> None:
    assert check.entry_problem(
        entry(protocol.ARTIFACT_DELETE, check.ASKS, chat_ask_id()), Bench().page()
    ) == messages.text(check.DELETED_ASK)


def test_must_judge_an_ask_edit_in_place_by_its_field() -> None:
    written = entry(
        protocol.STR_REPLACE, check.ASKS, chat_ask_id(), reply_data(), **{protocol.ARTIFACT_FIELD: check.SOURCE}
    )
    assert check.entry_problem(written, Bench().page()) == check.ASK_FIELD_EDIT.format(field=check.SOURCE)


def test_must_judge_a_ledger_entry_by_the_ledger_rules() -> None:
    assert check.entry_problem(entry(protocol.ARTIFACT_DELETE, check.LOG, log_id()), Bench().page()) == messages.text(
        check.DELETED_LOG
    )


def test_must_judge_a_commit_entry_by_the_commit_rule() -> None:
    repo = generated.repo_name()
    written = entry(
        protocol.ARTIFACT_SET, parking_lot_fields.COMMITS, repo, {generated.lowercase_token(): generated.text()}
    )
    assert check.entry_problem(written, Bench().page()) == check.NOT_WRITTEN_MESSAGE.format(key=repo)


def test_must_judge_a_session_entry_by_the_goal_rule() -> None:
    written = entry(
        protocol.ARTIFACT_SET, check.SESSION_COLLECTION, check.GOAL_DOC, goal_data(**{parking_lot_fields.STATUS: None})
    )
    expected = check.MISSING_GOAL_FIELDS.format(fields=parking_lot_fields.STATUS)
    assert check.entry_problem(written, Bench().page()) == expected


def test_control_a_goal_entry_that_is_no_object_reads_as_missing_fields() -> None:
    written = entry(protocol.ARTIFACT_SET, check.SESSION_COLLECTION, check.GOAL_DOC, generated.text())
    expected = check.MISSING_GOAL_FIELDS.format(fields=check.LIST_JOIN.join(check.SESSION_TEXT_FIELDS))
    assert check.entry_problem(written, Bench().page()) == expected


def test_must_read_an_entrys_inline_object() -> None:
    data = {generated.lowercase_token(): generated.text()}
    assert check.document({protocol.DOCUMENT_DATA: data}) == data


def test_control_inline_data_that_is_no_object_is_no_document() -> None:
    assert check.document({protocol.DOCUMENT_DATA: generated.text()}) is None


def test_must_list_each_object_write_of_a_batch() -> None:
    first, second = (
        entry(protocol.ARTIFACT_SET, check.LOG, log_id()),
        entry(protocol.ARTIFACT_DELETE, check.ASKS, chat_ask_id()),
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
        protocol.COLLECTION: check.LOG,
        protocol.DOC_ID: doc,
        protocol.DOCUMENT_DATA: data,
        protocol.FILE_PATH: path,
        protocol.ARTIFACT_URL: generated.text(),
    }
    expected = {
        protocol.WRITE_OP: protocol.ARTIFACT_UPDATE,
        protocol.COLLECTION: check.LOG,
        protocol.DOC_ID: doc,
        protocol.DOCUMENT_DATA: data,
        protocol.FILE_PATH: path,
        protocol.ARTIFACT_FIELD: None,
        protocol.NEW_STR: None,
    }
    assert artifact_db_calls.write_entries(tool_input) == [expected]
