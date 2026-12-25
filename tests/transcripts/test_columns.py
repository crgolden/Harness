import json
import os
from datetime import UTC, datetime, timezone

from harness.shared import artifact_db_calls, hook_marks, plain_words, stop_tokens, text_lines, utc_marks
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from harness.transcripts import columns
from tests import picks
from tests.hooks import artifact_bench
from tests.transcript_records import Record, assistant, compact_line, goal_status, signed, tool_result, tool_use, user
from tests.words import drive, word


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


def launch_record(tool_id: str, task: str) -> Record:
    record = tool_result(tool_id=tool_id)
    record[protocol.TOOL_USE_RESULT] = {protocol.BACKGROUND_TASK_ID: task}
    return record


def test_must_keep_the_task_a_result_launches_as_a_native_fact() -> None:
    tool_id, task = generated.lowercase_token(), generated.lowercase_token()
    found = columns.native_of(launch_record(tool_id, task)).tasks
    assert [(held.task, held.tool_use_id, held.agent) for held in found] == [(task, tool_id, False)]


def test_must_keep_the_task_a_request_copy_of_a_launch_holds() -> None:
    tool_id, task = generated.lowercase_token(), generated.lowercase_token()
    copy = {**launch_record(tool_id, task), protocol.TYPE: protocol.API_REQUEST_BLOB}
    assert [found.task for found in columns.native_of(copy).tasks] == [task]


def test_control_a_launch_quoted_in_an_assistant_record_keeps_no_task() -> None:
    quoted = {
        **launch_record(generated.lowercase_token(), generated.lowercase_token()),
        protocol.TYPE: protocol.ASSISTANT,
    }
    assert columns.native_of(quoted).tasks == ()


def test_control_a_result_launching_nothing_keeps_no_task() -> None:
    assert columns.native_of(tool_result()).tasks == ()


def test_must_target_the_task_a_stop_names() -> None:
    task = generated.lowercase_token()
    record = tool_use(protocol.TASK_STOP, {protocol.TASK_ID: generated.blank() + task + generated.blank()})
    assert [block.target for block in columns.native_of(record).blocks] == [task]


def test_must_key_an_edited_file_by_its_folded_name() -> None:
    path = os.path.join(drive(), word(), word().upper())
    record = tool_use(protocol.EDIT, {protocol.FILE_PATH: path})
    assert [block.target_name for block in columns.native_of(record).blocks] == [columns.spelled_name(path)]


def test_must_key_a_file_by_its_name_whatever_folder_holds_it() -> None:
    name = word()
    first, second = os.path.join(drive(), word(), name), os.path.join(drive(), word(), word(), name)
    assert columns.spelled_name(first) == columns.spelled_name(second)


def test_control_a_call_naming_no_file_keys_no_name() -> None:
    record = tool_use(protocol.TASK_STOP, {protocol.TASK_ID: generated.lowercase_token()})
    assert [block.target_name for block in columns.native_of(record).blocks] == [None]


def test_must_hand_back_the_input_path_as_the_call_spelled_it() -> None:
    path = generated.blank() + os.path.join(drive(), word().upper()) + generated.blank()
    assert columns.named_path({protocol.NOTEBOOK_PATH: path}) == path


def test_control_a_blank_input_path_names_no_path() -> None:
    assert columns.named_path({protocol.FILE_PATH: generated.blank()}) is None


def test_must_read_each_task_a_notice_names() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    notified = first + columns.TASK_JOIN + columns.TASK_JOIN + second + columns.TASK_JOIN
    assert columns.notice_tasks(notified) == (first, second)


def test_control_no_notice_names_no_task() -> None:
    assert columns.notice_tasks(None) == ()


def test_must_read_every_task_id_a_text_tags() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    text = word() + protocol.NOTIFICATION_TASK_ID.format(first) + word() + protocol.NOTIFICATION_TASK_ID.format(second)
    assert columns.task_ids(text) == [first, second]


def test_control_an_empty_or_unclosed_task_tag_names_no_task() -> None:
    text = columns.TASK_ID_OPEN + columns.TASK_ID_CLOSE + columns.TASK_ID_OPEN + word()
    assert columns.task_ids(text) == []


def test_must_read_a_task_whose_running_status_follows_on_its_line() -> None:
    task = generated.lowercase_token()
    text = protocol.NOTIFICATION_TASK_ID.format(task) + word() + columns.RUNNING_MARK
    assert columns.running_task_ids(text) == [task]


def test_control_a_running_status_on_a_later_line_marks_no_task_running() -> None:
    text = protocol.NOTIFICATION_TASK_ID.format(word()) + text_lines.LINE_END + columns.RUNNING_MARK
    assert columns.running_task_ids(text) == []


def refusal_block(text: str, failed: bool) -> Record:
    block: Record = picks.first(tool_result(text)[protocol.MESSAGE][protocol.CONTENT])
    block[protocol.IS_ERROR] = failed
    return block


def test_must_read_the_tool_and_reason_of_a_hook_refusal() -> None:
    reason = word()
    text = (
        generated.blank() + columns.HOOK_REFUSAL_OPEN + protocol.EDIT + protocol.HOOK_ERROR + generated.blank() + reason
    )
    assert columns.hook_refusal(refusal_block(text, True)) == columns.HookRefusal(protocol.EDIT, reason)


def test_control_a_refusal_naming_a_tool_of_two_words_is_no_hook_refusal() -> None:
    text = columns.HOOK_REFUSAL_OPEN + word() + plain_words.SPACE + word() + protocol.HOOK_ERROR + word()
    assert columns.hook_refusal(refusal_block(text, True)) is None


def test_control_refusal_words_on_a_result_that_did_not_fail_are_no_hook_refusal() -> None:
    text = columns.HOOK_REFUSAL_OPEN + protocol.EDIT + protocol.HOOK_ERROR + word()
    assert columns.hook_refusal(refusal_block(text, False)) is None


def peer_attribute(name: str, value: str) -> str:
    return generated.blank() + protocol.TAG_ATTRIBUTE.format(name, value)


def peer_block(head: str, body: str) -> str:
    return protocol.PEER_MESSAGE_OPEN + head + protocol.TAG_CLOSE + body + columns.PEER_MESSAGE_CLOSE


def test_must_read_the_address_name_and_body_of_every_peer_block() -> None:
    address, name, body, other = word(), word(), word(), word()
    head = peer_attribute(protocol.PEER_FROM_ATTRIBUTE, address) + peer_attribute(protocol.PEER_NAME_ATTRIBUTE, name)
    text = (
        peer_block(head, generated.blank() + body)
        + word()
        + peer_block(peer_attribute(protocol.PEER_FROM_ATTRIBUTE, other), body)
    )
    assert columns.peer_block_texts(text) == [(address, name, body), (other, None, body)]


def test_must_read_a_padded_sender_address_stripped() -> None:
    address, body = word(), word()
    padded = generated.blank() + address + generated.blank()
    text = peer_block(peer_attribute(protocol.PEER_FROM_ATTRIBUTE, padded), body)
    assert columns.peer_block_texts(text) == [(address, None, body)]


def test_control_a_blank_sender_address_holds_no_message() -> None:
    text = peer_block(peer_attribute(protocol.PEER_FROM_ATTRIBUTE, generated.blank()), word())
    assert columns.peer_block_texts(text) == []


def test_control_a_peer_block_with_no_sender_or_no_close_holds_no_message() -> None:
    nameless = peer_block(peer_attribute(protocol.PEER_NAME_ATTRIBUTE, word()), word())
    unclosed = protocol.PEER_MESSAGE_OPEN + peer_attribute(protocol.PEER_FROM_ATTRIBUTE, word()) + protocol.TAG_CLOSE
    assert columns.peer_block_texts(nameless + unclosed + word()) == []


def test_must_read_a_lowercase_label_joined_by_an_underscore_from_a_signature() -> None:
    label = generated.lowercase_token() + columns.WORD_UNDERSCORE + generated.lowercase_token()
    assert columns.signature_label(signed(label)) == label


def test_control_a_label_holding_a_digit_names_no_kind() -> None:
    assert columns.signature_label(signed(generated.lowercase_token() + str(generated.number()))) is None


def local_command(content: str) -> Record:
    return {
        protocol.TYPE: protocol.SYSTEM,
        protocol.SUBTYPE: protocol.LOCAL_COMMAND,
        protocol.UUID: generated.lowercase_token(),
        protocol.CONTENT: content,
    }


def test_must_read_a_goal_clear_command_spaced_any_way_as_clearing_the_goal() -> None:
    content = generated.blank() + generated.blank().join(columns.GOAL_CLEAR_PARTS) + generated.blank()
    assert columns.clears_goal(local_command(content)) is True


def test_control_a_goal_command_with_another_argument_clears_nothing() -> None:
    arguments = protocol.COMMAND_ARGS_OPEN + word() + protocol.COMMAND_ARGS_CLOSE
    content = protocol.GOAL_COMMAND_LINE + protocol.GOAL_MESSAGE_LINE + arguments
    assert columns.clears_goal(local_command(content)) is False


def test_control_a_goal_clear_followed_by_more_words_clears_nothing() -> None:
    content = plain_words.SPACE.join((*columns.GOAL_CLEAR_PARTS, word()))
    assert columns.clears_goal(local_command(content)) is False


def test_must_read_the_output_file_a_launch_text_names() -> None:
    path = os.path.join(drive(), word()) + protocol.OUTPUT_SUFFIX
    assert columns.written_output(word() + protocol.OUTPUT_WRITTEN + path + plain_words.SPACE + word()) == path


def test_control_an_output_suffix_on_a_later_line_names_no_file() -> None:
    text = protocol.OUTPUT_WRITTEN + word() + text_lines.LINE_END + word() + protocol.OUTPUT_SUFFIX
    assert columns.written_output(text) is None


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


def text_of(text: str) -> Record:
    return {protocol.TYPE: protocol.TEXT, protocol.TEXT: text}


def queue_record(operation: str, content: str | None = None) -> Record:
    record: Record = {protocol.TYPE: protocol.QUEUE_OPERATION, protocol.OPERATION: operation}
    if content is not None:
        record[protocol.CONTENT] = content
    return record


def test_must_take_the_text_an_operator_line_typed() -> None:
    text = word()
    assert columns.plain_content(user(text)) == text


def test_must_read_a_message_riding_a_tool_result_as_its_rider() -> None:
    text = word()
    record = tool_result()
    record[protocol.MESSAGE][protocol.CONTENT].append(text_of(text))
    assert columns.rider_said(record) == text


def test_control_a_bare_tool_result_carries_no_rider() -> None:
    assert not columns.rider_said(tool_result())


def test_must_mark_a_met_goal_record_as_deciding_the_goal() -> None:
    assert row(goal_status(met=True, condition=generated.blank())).decides_goal is True


def test_must_mark_an_unmet_goal_with_a_condition_as_deciding_the_goal() -> None:
    assert row(goal_status(met=False, condition=word())).decides_goal is True


def test_control_an_unmet_goal_with_a_blank_condition_decides_nothing() -> None:
    assert row(goal_status(met=False, condition=generated.blank())).decides_goal is False


def test_must_take_a_goal_status_s_condition_stripped() -> None:
    condition = word()
    assert (
        columns.goal_condition(goal_status(met=False, condition=generated.blank() + condition + generated.blank()))
        == condition
    )


def test_control_a_blank_goal_condition_is_none() -> None:
    assert columns.goal_condition(goal_status(met=True, condition=generated.blank())) is None


def test_control_a_record_that_is_no_goal_status_has_no_condition() -> None:
    assert columns.goal_condition(user(word())) is None


def test_must_take_whether_a_goal_status_is_met() -> None:
    assert (
        columns.goal_met(goal_status(met=True, condition=word())),
        columns.goal_met(goal_status(met=False, condition=word())),
    ) == (True, False)


def test_control_a_record_that_is_no_goal_status_has_no_met_mark() -> None:
    assert columns.goal_met(user(word())) is None


def test_must_take_the_command_id_a_record_carries() -> None:
    command = generated.lowercase_token()
    assert columns.command_uuid({**user(word()), protocol.COMMAND_UUID: command}) == command


def test_control_a_record_with_no_command_id_has_none() -> None:
    assert columns.command_uuid(user(word())) is None


def test_must_fold_the_case_and_spacing_of_a_spoken_text() -> None:
    first, second = word(), word()
    spoken = generated.blank() + first.upper() + generated.blank() + second + generated.blank()
    assert columns.spoken_key(spoken) == plain_words.SPACE.join((first, second))


def test_must_target_a_push_notification_by_its_spoken_message() -> None:
    message = word().upper() + generated.blank() + word()
    record = tool_use(protocol.PUSH_NOTIFICATION, {protocol.MESSAGE: message})
    assert [block.target for block in columns.native_of(record).blocks] == [columns.spoken_key(message)]


def test_control_another_tool_with_a_message_is_targeted_by_its_input() -> None:
    peer = generated.lowercase_token()
    record = tool_use(protocol.SEND_MESSAGE, {protocol.SEND_TO: peer, protocol.MESSAGE: word().upper()})
    assert [block.target for block in columns.native_of(record).blocks] == [peer]


def test_must_read_a_peer_message_open_ending_its_word_as_harness_written() -> None:
    text = generated.blank() + protocol.PEER_MESSAGE_OPEN + plain_words.SPACE + word()
    assert columns.peer_message_text(text) is True


def test_control_a_peer_message_open_running_into_a_longer_word_is_no_peer_message() -> None:
    assert columns.peer_message_text(protocol.PEER_MESSAGE_OPEN + columns.WORD_UNDERSCORE + word()) is False


def test_must_find_a_peer_message_opening_anywhere_in_a_text() -> None:
    text = word() + plain_words.SPACE + protocol.PEER_MESSAGE_OPEN + plain_words.SPACE + word()
    assert columns.holds_peer_message(text) is True


def test_control_a_text_whose_every_peer_open_runs_into_a_longer_word_holds_no_peer_message() -> None:
    text = word() + protocol.PEER_MESSAGE_OPEN + columns.WORD_UNDERSCORE + word()
    assert columns.holds_peer_message(text) is False


def test_control_a_text_with_no_peer_open_holds_no_peer_message() -> None:
    assert columns.holds_peer_message(word()) is False


def test_must_read_stop_feedback_opening_on_the_stop_hook_mark_as_the_gate_writing() -> None:
    text = protocol.STOP_FEEDBACK_PREFIX + generated.blank() + hook_marks.STOP_HOOK_MARK + word()
    assert columns.stop_gate_written(text) is True


def test_control_stop_feedback_opening_on_other_words_is_not_the_gate_writing() -> None:
    assert columns.stop_gate_written(protocol.STOP_FEEDBACK_PREFIX + word()) is False


def test_control_the_stop_hook_mark_past_the_opening_is_not_the_gate_writing() -> None:
    assert columns.stop_gate_written(word() + hook_marks.STOP_HOOK_MARK) is False


def test_must_open_any_turn_on_a_peer_message_line() -> None:
    record = {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: protocol.PEER_MESSAGE_OPEN}}
    assert row(record).opens_any_turn is True


def test_must_open_any_turn_on_an_operator_line() -> None:
    assert row(user(word())).opens_any_turn is True


def test_control_a_tool_result_opens_no_turn() -> None:
    assert row(tool_result()).opens_any_turn is False


def absorbed(content: str) -> Record:
    record = queue_record(protocol.REMOVE, content)
    record[protocol.OPERATION_REASON] = protocol.ABSORBED_MID_TURN
    return record


def test_must_mark_an_absorbed_goal_line_as_pinning_the_goal() -> None:
    pinned = stop_tokens.GOAL_TOKEN + stop_tokens.TOKEN_COLON + generated.blank() + word()
    assert (columns.absorbed_said(absorbed(pinned)), row(absorbed(pinned)).pins_goal) == (pinned, True)


def test_control_an_absorbed_line_without_the_goal_token_pins_nothing() -> None:
    assert row(absorbed(word())).pins_goal is False


def test_must_take_each_text_a_request_surfaces_in_its_order() -> None:
    first, second = word(), word()
    blocks = [text_of(protocol.MID_TURN_PREFIX + text + protocol.MID_TURN_SUFFIX) for text in (first, second)]
    record = {
        protocol.TYPE: protocol.API_REQUEST_BLOB,
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: blocks},
    }
    assert columns.surfaced_said(record) == [first, second]


def test_control_the_surfacing_words_in_a_user_record_surface_nothing() -> None:
    assert row(user(protocol.MID_TURN_PREFIX + word() + protocol.MID_TURN_SUFFIX)).surfaces_mid_turn is False


def data_use(tool_input: Record) -> Record:
    return tool_use(protocol.ARTIFACT_DATA, tool_input, generated.lowercase_token())


def test_must_keep_one_write_row_per_batch_entry_with_the_fields_each_names() -> None:
    url, data = artifact_bench.page_url(), {word(): word(), word(): word()}
    first = artifact_bench.entry(protocol.ARTIFACT_SET, word(), word(), data)
    second = {
        **artifact_bench.entry(protocol.STR_REPLACE, word(), word()),
        protocol.ARTIFACT_FIELD: word(),
    }
    batch = {protocol.ACTION: protocol.ARTIFACT_BATCH, protocol.ARTIFACT_URL: url, protocol.WRITES: [first, second]}
    found = [(doc.kind, doc.page, doc.collection, doc.doc, doc.fields) for doc in columns.record_docs(data_use(batch))]
    page = artifact_db_calls.page_key(url)
    assert found == [
        (columns.DocKind.WRITE, page, first[protocol.COLLECTION], first[protocol.DOC_ID], tuple(sorted(data))),
        (
            columns.DocKind.WRITE,
            page,
            second[protocol.COLLECTION],
            second[protocol.DOC_ID],
            (second[protocol.ARTIFACT_FIELD],),
        ),
    ]


def test_must_keep_a_read_with_its_page_and_collection() -> None:
    url, collection = artifact_bench.page_url(), word()
    found = picks.first(columns.record_docs(data_use(artifact_bench.read(url, collection))))
    assert (found.kind, found.page, found.collection) == (
        columns.DocKind.READ,
        artifact_db_calls.page_key(url),
        collection,
    )


def test_control_a_tool_that_is_no_page_tool_keeps_no_doc_row() -> None:
    assert columns.record_docs(tool_use(protocol.READ, {protocol.FILE_PATH: word()})) == ()


def result_kinds(record: Record) -> list[tuple[str, bool | None]]:
    return [(doc.kind, doc.is_error) for doc in columns.record_docs(record)]


def test_must_keep_a_result_row_and_a_publish_row_for_every_result() -> None:
    assert result_kinds(tool_result(word())) == [(columns.DocKind.RESULT, False), (columns.DocKind.PUBLISHED, False)]


def test_must_mark_every_row_of_a_failed_result() -> None:
    record = tool_result(word())
    picks.first(record[protocol.MESSAGE][protocol.CONTENT])[protocol.IS_ERROR] = True
    assert result_kinds(record) == [(columns.DocKind.RESULT, True), (columns.DocKind.PUBLISHED, True)]


def test_must_keep_each_document_a_read_result_returns_with_its_version() -> None:
    doc, data = word(), {word(): word()}
    found = [
        (row.doc, row.version)
        for row in columns.record_docs(tool_result(artifact_bench.store_rows((doc, data))))
        if row.kind == columns.DocKind.FOUND
    ]
    assert found == [(doc, columns.version_of(columns.canonical(data)))]


def test_must_keep_each_page_a_publish_result_names() -> None:
    url = artifact_bench.page_url()
    found = [
        row.page
        for row in columns.record_docs(tool_result(word() + plain_words.SPACE + url))
        if row.kind == columns.DocKind.PUBLISHED
    ]
    assert found == [None, artifact_db_calls.page_key(url)]


def test_control_a_result_naming_no_call_keeps_no_doc_row() -> None:
    record = tool_result(word())
    picks.first(record[protocol.MESSAGE][protocol.CONTENT]).pop(protocol.TOOL_USE_ID)
    assert columns.record_docs(record) == ()
