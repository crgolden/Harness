import os
from collections.abc import Callable
from typing import Any

import pytest

from harness.hooks import gate_cadence_check as check
from harness.shared import claude_code_protocol
from harness.testing import generated
from harness.transcripts import handle
from tests.hooks.cadence_bench import Bench
from tests.transcripts import transcript_fixtures
from tests.words import folder, word


def output_file() -> str:
    return folder(word(), word() + claude_code_protocol.OUTPUT_SUFFIX)


def result_record(block: dict[str, Any], tool_use_result: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.USER,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [block]},
        claude_code_protocol.TOOL_USE_RESULT: tool_use_result,
    }


def result_block(content: str, is_error: bool = False) -> dict[str, Any]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT,
        claude_code_protocol.TOOL_USE_ID: generated.hex_token(),
        claude_code_protocol.CONTENT: content,
        claude_code_protocol.IS_ERROR: is_error,
    }


def notification(task: str) -> str:
    return (
        claude_code_protocol.NOTIFICATION_OPEN
        + claude_code_protocol.NOTIFICATION_TASK_ID.format(task)
        + claude_code_protocol.NOTIFICATION_CLOSE
    )


def queued_operation(task: str) -> dict[str, Any]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.QUEUE_OPERATION,
        claude_code_protocol.CONTENT: notification(task),
    }


def queued_attachment(task: str) -> dict[str, Any]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.ATTACHMENT,
        claude_code_protocol.ATTACHMENT: {
            claude_code_protocol.TYPE: claude_code_protocol.QUEUED_COMMAND,
            claude_code_protocol.PROMPT: notification(task),
        },
    }


def user_message(task: str) -> dict[str, Any]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.USER,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: notification(task)},
    }


NOTIFICATION_CHANNELS = (queued_operation, queued_attachment, user_message)


def stopped(bench: Bench, transcript: handle.Session, task: str, is_error: bool) -> None:
    call = generated.hex_token()
    stop = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.BLOCK_ID: call,
        claude_code_protocol.TOOL_NAME_FIELD: claude_code_protocol.TASK_STOP,
        claude_code_protocol.TOOL_INPUT_FIELD: {claude_code_protocol.TASK_ID: task},
    }
    bench.recorded(transcript, claude_code_protocol.ASSISTANT, stop, word())
    answer = result_block(word(), is_error) | {claude_code_protocol.TOOL_USE_ID: call}
    bench.lines[transcript].append(result_record(answer))


def subagent_transcript(bench: Bench, transcript: handle.Session) -> handle.Session:
    helper = transcript_fixtures.subagent(transcript, word())
    return transcript_fixtures.write_bytes(bench.files, helper, generated.text().encode())


def test_must_drop_a_task_whose_output_went_stale_with_no_notice() -> None:
    bench = Bench()
    transcript = bench.transcript()
    now = generated.number()
    bench.running_task(transcript, output_file(), now - check.BACKGROUND_STALE_SECONDS - generated.number())
    assert check.running_outputs(transcript, now, cadence=bench.cadence) == []


def test_control_a_task_whose_output_is_at_the_limit_is_running() -> None:
    bench = Bench()
    transcript = bench.transcript()
    now = generated.number()
    output = output_file()
    bench.running_task(transcript, output, now - check.BACKGROUND_STALE_SECONDS)
    assert check.running_outputs(transcript, now, cadence=bench.cadence) == [output]


def test_control_a_task_whose_output_file_is_gone_is_not_running() -> None:
    bench = Bench()
    transcript = bench.transcript()
    output = output_file()
    bench.running_task(transcript, output)
    bench.files.remove(output)
    assert check.running_outputs(transcript, cadence=bench.cadence) == []


def test_must_list_the_output_of_each_of_its_own_background_tasks_still_running() -> None:
    bench = Bench()
    transcript = bench.transcript()
    output = output_file()
    bench.running_task(transcript, output)
    assert check.running_outputs(transcript, cadence=bench.cadence) == [output]


@pytest.mark.parametrize("channel", NOTIFICATION_CHANNELS)
def test_must_drop_a_task_its_notification_reports_finished(channel: Callable[[str], dict[str, Any]]) -> None:
    bench = Bench()
    transcript = bench.transcript()
    task = bench.running_task(transcript, output_file())
    bench.lines[transcript].append(channel(task))
    assert check.running_outputs(transcript, cadence=bench.cadence) == []


def test_must_leave_a_task_running_when_a_tool_result_only_quotes_its_notification() -> None:
    bench = Bench()
    transcript = bench.transcript()
    output = output_file()
    task = bench.running_task(transcript, output)
    bench.lines[transcript].append(result_record(result_block(word() + notification(task))))
    assert check.running_outputs(transcript, cadence=bench.cadence) == [output]


def test_must_leave_a_task_running_when_a_tool_result_opens_with_its_notification() -> None:
    bench = Bench()
    transcript = bench.transcript()
    output = output_file()
    task = bench.running_task(transcript, output)
    bench.lines[transcript].append(result_record(result_block(notification(task))))
    assert check.running_outputs(transcript, cadence=bench.cadence) == [output]


def test_control_a_notification_of_another_task_leaves_it_running() -> None:
    bench = Bench()
    transcript = bench.transcript()
    output = output_file()
    bench.running_task(transcript, output)
    bench.lines[transcript].append(queued_operation(generated.hex_token()))
    assert check.running_outputs(transcript, cadence=bench.cadence) == [output]


def test_must_drop_a_task_a_subagent_launched_once_the_session_hears_it_finished() -> None:
    bench = Bench()
    transcript = bench.transcript()
    task = bench.running_task(subagent_transcript(bench, transcript), output_file())
    bench.lines.setdefault(transcript, []).append(queued_operation(task))
    assert check.running_outputs(transcript, cadence=bench.cadence) == []


def test_control_a_running_task_a_subagent_launched_is_listed() -> None:
    bench = Bench()
    transcript = bench.transcript()
    output = output_file()
    bench.running_task(subagent_transcript(bench, transcript), output)
    assert check.running_outputs(transcript, cadence=bench.cadence) == [output]


def test_must_drop_a_task_a_stop_ended() -> None:
    bench = Bench()
    transcript = bench.transcript()
    stopped(bench, transcript, bench.running_task(transcript, output_file()), is_error=False)
    assert check.running_outputs(transcript, cadence=bench.cadence) == []


def test_control_a_stop_that_failed_leaves_the_task_running() -> None:
    bench = Bench()
    transcript = bench.transcript()
    output = output_file()
    stopped(bench, transcript, bench.running_task(transcript, output), is_error=True)
    assert check.running_outputs(transcript, cadence=bench.cadence) == [output]


def test_must_list_a_background_agent_known_by_its_agent_id() -> None:
    bench = Bench()
    transcript = bench.transcript()
    output = output_file()
    agent = {
        claude_code_protocol.RESULT_AGENT_ID: generated.hex_token(),
        claude_code_protocol.IS_ASYNC: True,
        claude_code_protocol.OUTPUT_FILE: output,
    }
    now = generated.number()
    bench.files.write_text(output, generated.text())
    bench.files.stamps[os.path.normpath(output)] = now
    bench.lines.setdefault(transcript, []).append(result_record(result_block(word()), agent))
    assert check.running_outputs(transcript, now, cadence=bench.cadence) == [output]


def test_control_a_launch_a_hook_refused_is_never_running() -> None:
    bench = Bench()
    transcript = bench.transcript()
    refusal = (
        claude_code_protocol.PRE_TOOL_USE
        + claude_code_protocol.EVENT_SEPARATOR
        + word()
        + claude_code_protocol.HOOK_ERROR
        + claude_code_protocol.OUTPUT_WRITTEN
        + output_file()
    )
    refused = result_record(result_block(refusal, is_error=True), {claude_code_protocol.BACKGROUND_TASK_ID: word()})
    bench.lines.setdefault(transcript, []).append(refused)
    assert check.running_outputs(transcript, cadence=bench.cadence) == []


def copied_launch(bench: Bench, transcript: handle.Session, task: str, output: str, call: str) -> None:
    bench.files.write_text(output, generated.text())
    bench.files.stamps[os.path.normpath(output)] = generated.number()
    launch = result_block(claude_code_protocol.BACKGROUND_LAUNCH_TEXT.format(task, output))
    block = launch | {claude_code_protocol.TOOL_USE_ID: call}
    copy = {
        claude_code_protocol.TYPE: claude_code_protocol.API_REQUEST_BLOB,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [block]},
    }
    bench.lines.setdefault(transcript, []).append(copy)


def test_must_list_a_launch_held_only_in_a_request_copy() -> None:
    bench = Bench()
    transcript = bench.transcript()
    output = output_file()
    copied_launch(bench, transcript, generated.hex_token(), output, generated.hex_token())
    now = bench.files.stamps[os.path.normpath(output)]
    assert check.running_outputs(transcript, now, cadence=bench.cadence) == [output]


def test_control_a_request_copy_of_a_launch_already_notified_is_not_running() -> None:
    bench = Bench()
    transcript = bench.transcript()
    output = output_file()
    task, call = generated.hex_token(), generated.hex_token()
    copied_launch(bench, transcript, task, output, call)
    bench.lines[transcript].append(queued_operation(task))
    copied_launch(bench, transcript, task, output, call)
    now = bench.files.stamps[os.path.normpath(output)]
    assert check.running_outputs(transcript, now, cadence=bench.cadence) == []


def test_control_a_foreground_result_with_no_task_is_never_running() -> None:
    bench = Bench()
    transcript = bench.transcript()
    block = result_block(claude_code_protocol.OUTPUT_WRITTEN + output_file())
    bench.lines.setdefault(transcript, []).append(result_record(block))
    assert check.running_outputs(transcript, cadence=bench.cadence) == []
