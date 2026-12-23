import json
from datetime import UTC, datetime, timezone

from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words, utc_marks
from harness.testing import generated
from harness.transcripts import columns
from tests import picks
from tests.transcript_records import Record, assistant, compact_line, tool_result, tool_use, user
from tests.words import word


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def row(record: Record, start: int | None = None) -> columns.Row:
    return columns.row_of(compact_line(record), generated.count() if start is None else start)


def test_must_name_a_tool_use_by_its_id_role_and_tool() -> None:
    tool_id, name = generated.lowercase_token(), protocol.READ
    assert row(tool_use(name, tool_id=tool_id)).calls == (columns.Call(tool_id, columns.CallRole.USE, name),)


def test_control_a_tool_use_quoted_in_a_user_record_is_no_call_beside_its_result() -> None:
    answered = generated.lowercase_token()
    record = tool_result(tool_id=answered)
    record[protocol.MESSAGE][protocol.CONTENT].append(
        picks.first(tool_use(protocol.READ, tool_id=generated.lowercase_token())[protocol.MESSAGE][protocol.CONTENT])
    )
    assert [(call.tool_use_id, call.role) for call in row(record).calls] == [(answered, columns.CallRole.RESULT)]


def test_must_take_only_the_text_parts_of_content() -> None:
    first, second = word(), word()
    text = protocol.TEXT
    content = [
        {protocol.TYPE: text, text: first},
        word(),
        {protocol.TYPE: word(), text: word()},
        {protocol.TYPE: text, text: second},
    ]
    assert columns.content_texts(content) == [first, second]


def test_must_take_content_that_is_text_whole() -> None:
    said = word()
    assert columns.content_texts(said) == [said]


def test_control_content_that_is_neither_text_nor_a_list_has_no_text_parts() -> None:
    assert columns.content_texts(generated.number()) == []


def test_must_keep_typed_rejection_feedback_up_to_the_last_note() -> None:
    feedback = word() + protocol.REJECTION_NOTE + " " + word()
    result = protocol.REJECTION_RESULT + protocol.REJECTION_SAID + feedback + protocol.REJECTION_NOTE + " " + word()
    assert columns.said_in_rejection(result) == feedback


def test_must_index_a_db_tool_use_under_its_artifact_name() -> None:
    record = tool_use(protocol.DB_LIST, {protocol.DB_SLUG: word(), protocol.COLLECTION: word()})
    assert picks.first(row(record).calls).name == protocol.ARTIFACT_DATA


def test_must_count_a_changing_tool_use_as_work_on_the_request() -> None:
    call = picks.first(row(tool_use(protocol.EDIT, {protocol.FILE_PATH: word()})).calls)
    assert (call.is_work, call.works_request) == (True, True)


def test_control_a_page_write_is_work_but_not_on_the_request() -> None:
    call = picks.first(row(tool_use(protocol.ARTIFACT_DATA, {protocol.ACTION: protocol.ARTIFACT_SET})).calls)
    assert (call.is_work, call.works_request) == (True, False)


def test_must_count_a_result_failed_by_any_true_error_mark() -> None:
    block = {protocol.TYPE: protocol.TOOL_RESULT, protocol.IS_ERROR: word()}
    assert columns.failed(block) is True


def test_control_a_result_with_no_error_mark_has_not_failed() -> None:
    assert columns.failed({protocol.TYPE: protocol.TOOL_RESULT, protocol.CONTENT: word()}) is False


def test_must_find_every_result_a_user_line_carries() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    record = tool_result(tool_id=first)
    record[protocol.MESSAGE][protocol.CONTENT].append(
        {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: second, protocol.CONTENT: word()}
    )
    assert row(record).calls == (
        columns.Call(first, columns.CallRole.RESULT),
        columns.Call(second, columns.CallRole.RESULT),
    )


def test_must_keep_the_type_origin_uuid_and_start_of_an_operator_line() -> None:
    record, start = user(word()), generated.count()
    found = row(record, start)
    kept = (found.start, found.type, found.origin_kind, found.uuid)
    assert kept == (start, protocol.USER, protocol.HUMAN, record[protocol.UUID])


def test_must_take_the_origin_from_a_queued_attachment() -> None:
    record = {
        protocol.TYPE: protocol.ATTACHMENT,
        protocol.ATTACHMENT: {
            protocol.TYPE: protocol.QUEUED_COMMAND,
            protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        },
    }
    found = row(record)
    assert (found.attachment_type, found.origin_kind) == (protocol.QUEUED_COMMAND, protocol.HUMAN)


def test_must_mark_a_meta_line() -> None:
    assert row({**user(word()), protocol.IS_META: True}).is_meta is True


def test_control_a_line_without_the_meta_mark_is_not_meta() -> None:
    assert row(user(word())).is_meta is False


def test_must_mark_a_compaction_summary() -> None:
    assert row({**user(word()), protocol.IS_COMPACT_SUMMARY: True}).is_compact_summary is True


def test_control_a_line_without_the_summary_mark_is_no_summary() -> None:
    assert row(user(word())).is_compact_summary is False


def test_must_keep_a_queue_operation_and_its_reason() -> None:
    operation, reason = word(), word()
    record = {
        protocol.TYPE: protocol.QUEUE_OPERATION,
        protocol.OPERATION: operation,
        protocol.OPERATION_REASON: reason,
    }
    found = row(record)
    assert (found.operation, found.operation_reason) == (operation, reason)


def test_must_keep_the_hook_event_an_attachment_names() -> None:
    event = word()
    record = {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: {protocol.HOOK_EVENT: event}}
    assert row(record).hook_event == event


def test_control_a_line_naming_no_hook_event_keeps_none() -> None:
    assert row(user(word())).hook_event is None


def test_must_mark_a_line_carrying_a_tool_result_block_whatever_its_record_level_result() -> None:
    assert row(tool_result()).carries_result is True


def test_control_a_record_level_result_without_a_tool_result_block_is_unmarked() -> None:
    assert row({**user(word()), protocol.TOOL_USE_RESULT: {}}).carries_result is False


def test_must_mark_a_line_answering_a_question_prompt_whatever_tool_it_names() -> None:
    answered = {protocol.QUESTION_PROMPTS: [word()], protocol.QUESTION_ANSWERS: {word(): word()}}
    assert row({protocol.TYPE: protocol.USER, protocol.TOOL_USE_RESULT: answered}).answers_question is True


def rejected_with(said: str) -> Record:
    result = protocol.REJECTION_RESULT + plain_words.SPACE + protocol.REJECTION_SAID + plain_words.SPACE + said
    return {protocol.TYPE: protocol.USER, protocol.TOOL_USE_RESULT: result}


def test_must_mark_a_line_whose_tool_use_result_carries_rejection_words() -> None:
    assert row(rejected_with(word())).says_on_rejection is True


def test_control_a_rejection_with_nothing_typed_carries_no_rejection_words() -> None:
    assert row(rejected_with(generated.blank())).says_on_rejection is False


def test_control_a_tool_use_result_holding_no_question_prompts_answers_none() -> None:
    answered = {protocol.QUESTION_PROMPTS: word(), protocol.QUESTION_ANSWERS: {word(): word()}}
    assert row({protocol.TYPE: protocol.USER, protocol.TOOL_USE_RESULT: answered}).answers_question is False


def test_must_mark_a_result_line_carrying_a_text_block() -> None:
    record = tool_result()
    record[protocol.MESSAGE][protocol.CONTENT].append({protocol.TYPE: protocol.TEXT, protocol.TEXT: word()})
    assert row(record).has_text is True


def test_control_a_bare_result_line_carries_no_text() -> None:
    assert row(tool_result()).has_text is False


def test_must_mark_a_failed_result() -> None:
    tool_id = generated.lowercase_token()
    record = tool_result(tool_id=tool_id)
    picks.first(record[protocol.MESSAGE][protocol.CONTENT])[protocol.IS_ERROR] = True
    assert row(record).calls == (columns.Call(tool_id, columns.CallRole.RESULT, is_error=True),)


def test_control_a_result_without_the_error_mark_is_no_failure() -> None:
    tool_id = generated.lowercase_token()
    assert row(tool_result(tool_id=tool_id)).calls == (columns.Call(tool_id, columns.CallRole.RESULT),)


def launch_result(tool_use_result: Record) -> columns.Call:
    record = tool_result()
    record[protocol.TOOL_USE_RESULT] = tool_use_result
    return picks.first(row(record).calls)


def test_must_mark_a_result_carrying_a_background_task_as_starting_a_task() -> None:
    call = launch_result({protocol.BACKGROUND_TASK_ID: generated.lowercase_token()})
    assert (call.starts_task, call.starts_agent) == (True, False)


def test_must_mark_a_result_launching_an_agent_as_starting_an_agent() -> None:
    call = launch_result({protocol.IS_ASYNC: True, protocol.RESULT_AGENT_ID: generated.lowercase_token()})
    assert (call.starts_task, call.starts_agent) == (False, True)


def test_must_mark_a_result_resuming_an_agent_as_starting_an_agent() -> None:
    call = launch_result({protocol.RESUMED_AGENT_ID: generated.lowercase_token()})
    assert (call.starts_task, call.starts_agent) == (False, True)


def test_control_a_result_carrying_no_launch_starts_nothing() -> None:
    call = launch_result({})
    assert (call.starts_task, call.starts_agent) == (False, False)


def test_control_a_launch_a_hook_refused_starts_nothing() -> None:
    refusal = protocol.PRE_TOOL_USE + protocol.EVENT_SEPARATOR + word() + protocol.HOOK_ERROR + word()
    record = tool_result(refusal)
    record[protocol.TOOL_USE_RESULT] = {protocol.BACKGROUND_TASK_ID: word()}
    picks.first(record[protocol.MESSAGE][protocol.CONTENT])[protocol.IS_ERROR] = True
    call = picks.first(row(record).calls)
    assert (call.hook_refused, call.starts_task, call.starts_agent) == (True, False, False)


def test_must_read_a_zulu_timestamp_as_a_utc_instant() -> None:
    at = moment()
    stamp = at.isoformat().replace(utc_marks.UTC_OFFSET, utc_marks.ZULU)
    assert row({**assistant(word()), protocol.TIMESTAMP: stamp}).timestamp == at


def test_must_read_an_offset_timestamp_as_the_same_utc_instant() -> None:
    at = moment()
    shifted = at.astimezone(timezone.max)
    found = row({**assistant(word()), protocol.TIMESTAMP: shifted.isoformat()}).timestamp
    assert str(found) == str(at)


def test_must_read_a_timestamp_with_no_zone_as_utc() -> None:
    at = moment()
    assert row({**assistant(word()), protocol.TIMESTAMP: at.replace(tzinfo=None).isoformat()}).timestamp == at


def test_control_a_timestamp_that_is_no_instant_is_none() -> None:
    assert row({**assistant(word()), protocol.TIMESTAMP: word()}).timestamp is None


def test_must_keep_a_line_that_is_no_json_object_as_a_typeless_row() -> None:
    line = json.dumps([word()]).encode()
    assert columns.row_of(line, generated.count()).type is None


def test_must_keep_a_line_that_is_no_utf8_as_a_typeless_row() -> None:
    line = bytes([generated.non_ascii_byte()])
    found = columns.row_of(line, generated.count())
    assert (found.type, found.length) == (None, len(line))


def test_control_a_record_line_is_never_typeless() -> None:
    assert row(assistant(word())).type == protocol.ASSISTANT


def test_must_mark_a_line_that_does_not_parse_as_unparsed() -> None:
    assert columns.row_of(bytes([generated.non_ascii_byte()]), generated.count()).unparsed


def test_control_a_blank_line_or_a_record_is_never_unparsed() -> None:
    blank = generated.blank().encode()
    assert (columns.row_of(blank, generated.count()).unparsed, row(assistant(word())).unparsed) == (False, False)


def advisor_use(name: str = protocol.ADVISOR_TOOL) -> Record:
    return {protocol.TYPE: protocol.SERVER_TOOL_USE, protocol.TOOL_NAME_FIELD: name}


def answering(response: str, *blocks: Record) -> Record:
    return {
        protocol.TYPE: protocol.ASSISTANT,
        protocol.MESSAGE: {protocol.BLOCK_ID: response, protocol.CONTENT: list(blocks)},
    }


def text_of(text: str) -> Record:
    return {protocol.TYPE: protocol.TEXT, protocol.TEXT: text}


def test_must_mark_a_line_whose_response_calls_the_advisor() -> None:
    assert row(answering(word(), text_of(word()), advisor_use())).calls_advisor is True


def test_control_a_server_tool_of_another_name_is_no_advisor_call() -> None:
    assert row(answering(word(), advisor_use(word()))).calls_advisor is False


def test_control_a_client_tool_named_advisor_is_no_advisor_call() -> None:
    assert row(tool_use(protocol.ADVISOR_TOOL)).calls_advisor is False


def test_must_take_the_response_id_from_the_message() -> None:
    response = generated.lowercase_token()
    assert columns.response_id(answering(response)) == response


def test_control_a_message_with_no_id_has_no_response_id() -> None:
    assert columns.response_id(assistant(word())) is None


def test_must_take_only_the_texts_written_before_the_advisor_call() -> None:
    first, second = word(), word()
    record = answering(word(), text_of(first), text_of(second), advisor_use(), text_of(word()))
    assert columns.texts_before_advisor(record) == [first, second]
