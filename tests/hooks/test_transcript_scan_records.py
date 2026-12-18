import json
from typing import Any

import pytest

from harness.hooks import transcript_scan as scan
from harness.shared import claude_code_protocol as protocol
from harness.shared import workspace_names
from harness.testing import generated
from tests.words import SPACE, folder, word

MARKDOWN_UPPER = workspace_names.MARKDOWN_SUFFIX.upper()


def recorded() -> list[BaseException]:
    return []


def output_path() -> str:
    return folder(word(), word() + protocol.OUTPUT_SUFFIX)


def call_block(name: str, call: str, tool_input: dict[str, Any]) -> dict[str, Any]:
    return {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: call,
        protocol.TOOL_NAME_FIELD: name,
        protocol.TOOL_INPUT_FIELD: tool_input,
    }


def result_block(call: str, text: str, is_error: bool) -> dict[str, Any]:
    return {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: call,
        protocol.CONTENT: text,
        protocol.IS_ERROR: is_error,
    }


def call_line(moment: int, block: dict[str, Any]) -> str:
    return json.dumps(
        {protocol.TYPE: protocol.ASSISTANT, protocol.TIMESTAMP: moment, protocol.MESSAGE: {protocol.CONTENT: [block]}}
    )


def result_line(block: dict[str, Any], tool_use_result: object) -> str:
    return json.dumps(
        {
            protocol.TYPE: protocol.USER,
            protocol.TOOL_USE_RESULT: tool_use_result,
            protocol.MESSAGE: {protocol.CONTENT: [block]},
        }
    )


def request_copy(*blocks: dict[str, Any]) -> str:
    return json.dumps(
        {
            protocol.TYPE: protocol.API_REQUEST_BLOB,
            protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: list(blocks)},
        }
    )


def request_line(moment: int, source: str) -> str:
    return json.dumps(
        {protocol.TYPE: protocol.API_REQUEST, protocol.TIMESTAMP: moment, protocol.QUERY_SOURCE: source},
        separators=protocol.RECORD_SEPARATORS,
    )


def copied_call(block: dict[str, Any]) -> str:
    return json.dumps(
        {
            protocol.TYPE: protocol.API_REQUEST_BLOB,
            protocol.MESSAGE: {protocol.ROLE: protocol.ASSISTANT, protocol.CONTENT: [block]},
        }
    )


def test_must_record_an_edit_held_only_in_a_request_copy_at_the_main_request_before_it() -> None:
    moment, target = generated.number(), folder(word(), word())
    edit = call_block(protocol.EDIT, word(), {protocol.FILE_PATH: target})
    found = scanned(request_line(moment, protocol.MAIN_THREAD_QUERY), copied_call(edit))
    assert found[scan.EDITS] == [[moment, target]]


def test_control_a_request_copy_of_an_edit_already_recorded_keeps_its_recorded_time() -> None:
    first, target = generated.number(), folder(word(), word())
    edit = call_block(protocol.EDIT, word(), {protocol.FILE_PATH: target})
    found = scanned(
        call_line(first, edit), request_line(first + generated.number(), protocol.MAIN_THREAD_QUERY), copied_call(edit)
    )
    assert found[scan.EDITS] == [[first, target]]


def test_must_retime_a_file_whose_second_edit_is_held_only_in_a_request_copy() -> None:
    first, second, target = generated.number(), generated.number(), folder(word(), word())
    edit = call_block(protocol.EDIT, word(), {protocol.FILE_PATH: target})
    again = call_block(protocol.EDIT, word(), {protocol.FILE_PATH: target})
    found = scanned(call_line(first, edit), request_line(second, protocol.MAIN_THREAD_QUERY), copied_call(again))
    assert found[scan.EDITS] == [[second, target]]


def test_control_a_request_from_another_thread_times_no_copied_edit() -> None:
    target = folder(word(), word())
    edit = call_block(protocol.EDIT, word(), {protocol.FILE_PATH: target})
    found = scanned(request_line(generated.number(), word()), copied_call(edit))
    assert found[scan.EDITS] == [[None, target]]


def test_control_a_request_copy_of_a_read_records_no_edit() -> None:
    read = call_block(protocol.READ, word(), {protocol.FILE_PATH: folder(word(), word())})
    found = scanned(request_line(generated.number(), protocol.MAIN_THREAD_QUERY), copied_call(read))
    assert found[scan.EDITS] == []


def shell_launch(call: str) -> dict[str, Any]:
    return call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word(), protocol.RUN_IN_BACKGROUND: True})


def test_must_record_a_background_launch_held_only_in_request_copies_with_its_task_and_output() -> None:
    call, task, output, moment = word(), word(), output_path(), generated.number()
    found = scanned(
        request_line(moment, protocol.MAIN_THREAD_QUERY),
        copied_call(shell_launch(call)),
        request_copy(result_block(call, background_text(task, output), False)),
    )
    assert (found[scan.GATES][call][protocol.TIMESTAMP], found[scan.RESULTS][call]) == (moment, [task, output])


def test_control_a_request_copy_of_a_launch_already_recorded_keeps_its_recorded_time() -> None:
    call, first = word(), generated.number()
    found = scanned(
        call_line(first, shell_launch(call)),
        request_line(first + generated.number(), protocol.MAIN_THREAD_QUERY),
        copied_call(shell_launch(call)),
    )
    assert found[scan.GATES][call][protocol.TIMESTAMP] == first


def test_control_a_copied_result_naming_an_output_but_no_task_waits_for_its_record() -> None:
    call = word()
    found = scanned(
        request_line(generated.number(), protocol.MAIN_THREAD_QUERY),
        copied_call(shell_launch(call)),
        request_copy(result_block(call, protocol.OUTPUT_WRITTEN + output_path(), False)),
    )
    assert call not in found[scan.RESULTS]


def test_must_read_the_task_a_background_launch_text_names() -> None:
    task = word()
    assert scan.launched_task({protocol.CONTENT: background_text(task, output_path())}) == task


def test_control_a_result_with_no_launch_text_names_no_task() -> None:
    assert scan.launched_task({protocol.CONTENT: word()}) is None


def agent_input(description: str, background: bool) -> dict[str, Any]:
    return {protocol.DESCRIPTION: description, protocol.PROMPT: word(), protocol.RUN_IN_BACKGROUND: background}


def async_result(agent: str, output: str) -> dict[str, Any]:
    return {protocol.IS_ASYNC: True, protocol.RESULT_AGENT_ID: agent, protocol.OUTPUT_FILE: output}


def refusal(tool: str) -> str:
    return protocol.PRE_TOOL_USE + protocol.EVENT_SEPARATOR + tool + protocol.HOOK_ERROR + SPACE + word()


def background_text(task: str, output: str) -> str:
    return protocol.BACKGROUND_LAUNCH_TEXT.format(task, output)


def scanned(*lines: str) -> dict[str, Any]:
    found = scan.empty_scan()
    for line in lines:
        scan.absorb(found, line, recorded().append)
    return found


def test_must_record_a_background_agent_as_running_work() -> None:
    call, moment, description = word(), generated.number(), word()
    found = scanned(call_line(moment, call_block(protocol.AGENT, call, agent_input(description, True))))
    assert found[scan.GATES][call] == {
        protocol.BLOCK_ID: call,
        protocol.TIMESTAMP: moment,
        protocol.COMMAND: scan.AGENT_COMMAND.format(tool=protocol.AGENT, description=description),
    }


def test_must_name_a_background_agent_with_no_description_by_its_tool() -> None:
    call, moment = word(), generated.number()
    tool_input = {protocol.PROMPT: word(), protocol.RUN_IN_BACKGROUND: True}
    found = scanned(call_line(moment, call_block(protocol.AGENT, call, tool_input)))
    assert found[scan.GATES][call][protocol.COMMAND] == protocol.AGENT


def test_must_read_no_text_from_a_result_that_is_neither_text_nor_parts() -> None:
    assert scan.result_text({protocol.CONTENT: generated.number()}) is None


def test_must_join_only_the_text_of_a_results_parts() -> None:
    first, second = word(), word()
    content = [{protocol.TEXT: first}, {protocol.TYPE: word()}, {protocol.TEXT: second}]
    assert scan.result_text({protocol.CONTENT: content}) == scan.RESULT_PART_JOIN.join((first, second))


def test_control_a_result_with_no_text_names_no_output_file() -> None:
    assert scan.output_file({protocol.CONTENT: generated.number()}) is None


def test_must_record_a_background_task_tool_as_running_work() -> None:
    call = word()
    found = scanned(call_line(generated.number(), call_block(protocol.TASK, call, agent_input(word(), True))))
    assert call in found[scan.GATES]


def test_control_a_foreground_agent_is_not_running_work() -> None:
    found = scanned(call_line(generated.number(), call_block(protocol.AGENT, word(), agent_input(word(), False))))
    assert found[scan.GATES] == {}


def test_control_another_tool_run_in_the_background_is_not_an_agent() -> None:
    found = scanned(call_line(generated.number(), call_block(protocol.READ, word(), agent_input(word(), True))))
    assert found[scan.GATES] == {}


def test_must_name_the_agent_id_and_the_output_file_an_async_result_records() -> None:
    call, agent, output = word(), word(), output_path()
    launch = call_line(generated.number(), call_block(protocol.AGENT, call, agent_input(word(), True)))
    result = result_line(result_block(call, word(), False), async_result(agent, output))
    assert scanned(launch, result)[scan.RESULTS][call] == [agent, output]


def test_must_name_no_output_file_for_an_async_result_recording_a_blank_one() -> None:
    call, agent = word(), word()
    launch = call_line(generated.number(), call_block(protocol.AGENT, call, agent_input(word(), True)))
    result = result_line(result_block(call, word(), False), async_result(agent, generated.blank()))
    assert scanned(launch, result)[scan.RESULTS][call] == [agent, None]


def test_control_a_synchronous_result_names_no_agent_task() -> None:
    call = word()
    launch = call_line(generated.number(), call_block(protocol.AGENT, call, agent_input(word(), True)))
    synchronous = {protocol.IS_ASYNC: False, protocol.RESULT_AGENT_ID: word()}
    result = result_line(result_block(call, word(), False), synchronous)
    assert scanned(launch, result)[scan.RESULTS][call] == [None, None]


def test_must_drop_a_launch_a_hook_refused() -> None:
    call = word()
    launch = call_line(generated.number(), call_block(protocol.AGENT, call, agent_input(word(), True)))
    result = result_line(result_block(call, refusal(protocol.AGENT), True), word())
    assert scanned(launch, result)[scan.GATES] == {}


def test_control_a_refusal_text_without_the_error_flag_drops_nothing() -> None:
    call = word()
    launch = call_line(generated.number(), call_block(protocol.AGENT, call, agent_input(word(), True)))
    result = result_line(result_block(call, refusal(protocol.AGENT), False), word())
    assert call in scanned(launch, result)[scan.GATES]


def test_must_name_the_task_a_notification_finishes() -> None:
    task = word()
    notice = protocol.NOTIFICATION_OPEN + protocol.NOTIFICATION_TASK_ID.format(task) + protocol.NOTIFICATION_CLOSE
    line = json.dumps({protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: notice}})
    assert scanned(line)[scan.FINISHED] == [task]


def test_must_finish_no_task_for_a_tool_result_quoting_its_notification() -> None:
    task = word()
    notice = protocol.NOTIFICATION_OPEN + protocol.NOTIFICATION_TASK_ID.format(task) + protocol.NOTIFICATION_CLOSE
    assert scanned(result_line(result_block(word(), notice, False), word()))[scan.FINISHED] == []


def task_stop(call: str, tool_input: dict[str, Any]) -> str:
    return call_line(generated.number(), call_block(protocol.TASK_STOP, call, tool_input))


def test_must_name_the_task_a_task_stop_stops_once_its_result_succeeded() -> None:
    task, call = word(), word()
    stopped = result_line(result_block(call, word(), False), word())
    assert scanned(task_stop(call, {protocol.TASK_ID: task}), stopped)[scan.STOPPED] == [task]


def test_must_leave_running_a_task_whose_stop_is_still_being_judged() -> None:
    assert scanned(task_stop(word(), {protocol.TASK_ID: word()}))[scan.STOPPED] == []


def test_must_leave_running_a_task_whose_stop_a_hook_refused() -> None:
    call = word()
    refused = result_line(result_block(call, refusal(protocol.TASK_STOP), True), word())
    assert scanned(task_stop(call, {protocol.TASK_ID: word()}), refused)[scan.STOPPED] == []


def test_control_a_task_stop_naming_no_task_stops_nothing() -> None:
    call = word()
    stopped = result_line(result_block(call, word(), False), word())
    assert scanned(task_stop(call, {}), stopped)[scan.STOPPED] == []


def test_must_finish_a_call_whose_result_only_a_request_copy_holds() -> None:
    call = word()
    launch = call_line(generated.number(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    assert scanned(launch, request_copy(result_block(call, word(), False)))[scan.RESULTS][call] == [None, None]


def test_control_a_call_with_no_result_anywhere_stays_unfinished() -> None:
    call = word()
    launch = call_line(generated.number(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    assert scanned(launch)[scan.RESULTS] == {}


def test_must_run_a_recorded_launch_under_the_task_its_copied_result_names() -> None:
    call, task, output = word(), word(), output_path()
    launch = call_line(generated.number(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    copy = request_copy(result_block(call, background_text(task, output), False))
    assert scanned(launch, copy)[scan.RESULTS] == {call: [task, output]}


def test_must_drop_a_launch_whose_refusal_only_a_request_copy_holds() -> None:
    call = word()
    launch = call_line(generated.number(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    copy = request_copy(result_block(call, refusal(protocol.POWERSHELL), True))
    assert scanned(launch, copy)[scan.GATES] == {}


def shape_line() -> str:
    return json.dumps(
        {protocol.TYPE: protocol.API_REQUEST_SHAPE, protocol.TIMESTAMP: generated.number()},
        separators=protocol.RECORD_SEPARATORS,
    )


def boundary_line() -> str:
    return json.dumps({protocol.TYPE: protocol.SYSTEM, protocol.SUBTYPE: protocol.COMPACT_BOUNDARY})


@pytest.mark.parametrize("resend", [shape_line, boundary_line])
def test_control_a_request_copy_resent_after_a_new_shape_or_a_compaction_adds_no_launch(resend: Any) -> None:
    copy = request_copy(call_block(protocol.POWERSHELL, word(), {protocol.COMMAND: word()}))
    assert scanned(request_line(generated.number(), protocol.MAIN_THREAD_QUERY), resend(), copy)[scan.GATES] == {}


def test_must_absorb_request_copies_again_once_the_next_main_request_ends_a_resend() -> None:
    call, moment = word(), generated.number()
    copy = request_copy(call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    found = scanned(shape_line(), request_line(moment, protocol.MAIN_THREAD_QUERY), copy)
    assert found[scan.GATES][call][protocol.TIMESTAMP] == moment


def test_must_forget_a_seen_call_once_two_main_requests_follow_it() -> None:
    launch = call_line(generated.number(), call_block(protocol.POWERSHELL, word(), {protocol.COMMAND: word()}))
    first = request_line(generated.number(), protocol.MAIN_THREAD_QUERY)
    second = request_line(generated.number(), protocol.MAIN_THREAD_QUERY)
    found = scanned(launch, first, second)
    assert (found[scan.SEEN_CALLS], found[scan.PRIOR_CALLS]) == ([], [])


def test_control_a_call_seen_before_the_last_main_request_is_still_remembered() -> None:
    call = word()
    launch = call_line(generated.number(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    found = scanned(launch, request_line(generated.number(), protocol.MAIN_THREAD_QUERY))
    assert found[scan.PRIOR_CALLS] == [call]


def test_control_a_call_seen_since_the_last_main_request_is_remembered() -> None:
    call = word()
    launch = call_line(generated.number(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    assert scanned(request_line(generated.number(), protocol.MAIN_THREAD_QUERY), launch)[scan.SEEN_CALLS] == [call]


def test_must_keep_a_background_launch_and_its_task_when_a_request_copy_repeats_both() -> None:
    call, moment, command, task, output = word(), generated.number(), word(), word(), output_path()
    launch_block = call_block(protocol.POWERSHELL, call, {protocol.COMMAND: command})
    launched = result_block(call, background_text(task, output), False)
    lines = call_line(moment, launch_block), result_line(launched, {protocol.BACKGROUND_TASK_ID: task})
    found = scanned(*lines, request_copy(launch_block, launched))
    assert [found[scan.GATES][call][protocol.TIMESTAMP], found[scan.RESULTS][call]] == [moment, [task, output]]


def test_control_a_request_copy_keeps_the_result_its_own_record_gave() -> None:
    call, task, output = word(), word(), output_path()
    launch = call_line(generated.number(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    own = result_line(result_block(call, background_text(task, output), False), {protocol.BACKGROUND_TASK_ID: task})
    found = scanned(launch, own, request_copy(result_block(call, word(), False)))
    assert found[scan.RESULTS][call] == [task, output]


def test_must_count_an_edit_of_a_file_that_is_not_markdown() -> None:
    moment, path = generated.number(), folder(word(), word())
    edit = call_line(moment, call_block(protocol.EDIT, word(), {protocol.FILE_PATH: path}))
    assert scanned(edit)[scan.EDITS] == [[moment, path]]


def test_must_keep_only_the_newest_edit_of_a_file() -> None:
    earlier, path = generated.number(), folder(word(), word())
    later = earlier + generated.number()
    first = call_line(earlier, call_block(protocol.EDIT, word(), {protocol.FILE_PATH: path}))
    second = call_line(later, call_block(protocol.EDIT, word(), {protocol.FILE_PATH: path}))
    assert scanned(first, second)[scan.EDITS] == [[later, path]]


def test_control_edits_of_two_files_are_both_kept() -> None:
    moment, path, other = generated.number(), folder(word(), word()), folder(word(), word())
    first = call_line(moment, call_block(protocol.EDIT, word(), {protocol.FILE_PATH: path}))
    second = call_line(moment, call_block(protocol.EDIT, word(), {protocol.FILE_PATH: other}))
    assert scanned(first, second)[scan.EDITS] == [[moment, path], [moment, other]]


def launched_and_answered(call: str) -> dict[str, Any]:
    task, output = word(), output_path()
    launch = call_line(generated.number(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    own = result_line(result_block(call, background_text(task, output), False), {protocol.BACKGROUND_TASK_ID: task})
    return scanned(launch, own)


def test_must_drop_a_call_and_its_result_once_its_only_judge_dropped_it() -> None:
    call, judge = word(), generated.hex_token()
    found = launched_and_answered(call)
    removed = scan.drop_calls(found, [call], judge)
    assert (call in found[scan.GATES], call in found[scan.RESULTS], removed, found[scan.PRUNED]) == (
        False,
        False,
        [call],
        True,
    )


def test_must_keep_a_call_until_every_counted_judge_dropped_it() -> None:
    call, first, second = word(), generated.hex_token(), generated.hex_token()
    found = launched_and_answered(call)
    scan.joined(found, first, len((first, second)), False)
    scan.joined(found, second, len((first, second)), False)
    removed = scan.drop_calls(found, [call], first)
    assert (call in found[scan.GATES], removed, found[scan.PRUNED]) == (True, [], False)


def test_control_a_call_both_counted_judges_dropped_leaves() -> None:
    call, first, second = word(), generated.hex_token(), generated.hex_token()
    found = launched_and_answered(call)
    scan.joined(found, first, len((first, second)), False)
    scan.joined(found, second, len((first, second)), False)
    scan.drop_calls(found, [call], first)
    removed = scan.drop_calls(found, [call], second)
    assert (call in found[scan.GATES], removed, scan.judges(found)[first]) == (False, [call], [])


def test_must_forget_the_least_recent_judge_past_the_kept_count() -> None:
    first, second, third = generated.hex_token(), generated.hex_token(), generated.hex_token()
    found = launched_and_answered(word())
    scan.joined(found, first, len((first, second)), False)
    scan.joined(found, second, len((first, second)), False)
    scan.joined(found, first, len((first, second)), False)
    scan.joined(found, third, len((first, second)), False)
    assert list(scan.judges(found)) == [first, third]


def test_must_forget_a_judge_idle_past_the_kept_advances() -> None:
    first, second = generated.hex_token(), generated.hex_token()
    found = launched_and_answered(word())
    scan.joined(found, first, len((first, second)), False)
    found[scan.ADVANCES] = scan.JUDGE_ADVANCES_KEPT
    scan.joined(found, second, len((first, second)), True)
    assert list(scan.judges(found)) == [second]


def test_control_a_judge_idle_for_exactly_the_kept_advances_stays_counted() -> None:
    first, second = generated.hex_token(), generated.hex_token()
    found = launched_and_answered(word())
    scan.joined(found, first, len((first, second)), False)
    found[scan.ADVANCES] = scan.JUDGE_ADVANCES_KEPT
    scan.joined(found, second, len((first, second)), False)
    assert list(scan.judges(found)) == [first, second]


def test_must_report_a_judge_read_changed_only_when_its_mark_moved() -> None:
    judge = generated.hex_token()
    found = launched_and_answered(word())
    first = scan.joined(found, judge, len((judge,)), False)
    again = scan.joined(found, judge, len((judge,)), False)
    moved = scan.joined(found, judge, len((judge,)), True)
    assert (first, again, moved) == (True, False, True)


def test_must_ask_for_a_fresh_read_only_for_a_judge_a_pruned_scan_never_counted() -> None:
    call, counted, stranger = word(), generated.hex_token(), generated.hex_token()
    found = launched_and_answered(call)
    scan.drop_calls(found, [call], counted)
    assert (scan.needs_fresh_read(found, stranger), scan.needs_fresh_read(found, counted)) == (True, False)


def test_control_an_unpruned_scan_needs_no_fresh_read() -> None:
    found = launched_and_answered(word())
    assert scan.needs_fresh_read(found, generated.hex_token()) is False


def test_must_count_a_notebook_edit_by_its_notebook_path() -> None:
    moment, path = generated.number(), folder(word(), word())
    edit = call_line(moment, call_block(protocol.NOTEBOOK_EDIT, word(), {protocol.NOTEBOOK_PATH: path}))
    assert scanned(edit)[scan.EDITS] == [[moment, path]]


@pytest.mark.parametrize("member", [workspace_names.MARKDOWN_SUFFIX, MARKDOWN_UPPER])
def test_control_an_edit_of_a_markdown_file_in_any_case_is_no_edit(member: str) -> None:
    path = folder(word(), word() + member)
    edit = call_line(generated.number(), call_block(protocol.WRITE, word(), {protocol.FILE_PATH: path}))
    assert scanned(edit)[scan.EDITS] == []


def test_control_a_line_with_no_needle_is_ignored() -> None:
    line = json.dumps(
        {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [{protocol.TYPE: protocol.TEXT}]}}
    )
    assert scanned(line) == scan.empty_scan()
