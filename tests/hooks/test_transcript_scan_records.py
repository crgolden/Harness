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


def test_control_a_request_copy_never_finishes_a_background_launch() -> None:
    call = word()
    launch = call_line(generated.number(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    copy = request_copy(result_block(call, background_text(word(), output_path()), False))
    assert scanned(launch, copy)[scan.RESULTS] == {}


def test_must_drop_a_launch_whose_refusal_only_a_request_copy_holds() -> None:
    call = word()
    launch = call_line(generated.number(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    copy = request_copy(result_block(call, refusal(protocol.POWERSHELL), True))
    assert scanned(launch, copy)[scan.GATES] == {}


def test_control_a_request_copy_adds_no_launch() -> None:
    copy = request_copy(call_block(protocol.POWERSHELL, word(), {protocol.COMMAND: word()}))
    assert scanned(copy)[scan.GATES] == {}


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


def test_must_drop_a_call_and_its_result_naming_the_judge_that_dropped_it() -> None:
    call, task, output, judge = word(), word(), output_path(), generated.hex_token()
    launch = call_line(generated.number(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    own = result_line(result_block(call, background_text(task, output), False), {protocol.BACKGROUND_TASK_ID: task})
    found = scanned(launch, own)
    scan.drop_calls(found, [call], judge)
    assert (call in found[scan.GATES], call in found[scan.RESULTS], found[scan.PRUNED_UNDER]) == (False, False, judge)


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
