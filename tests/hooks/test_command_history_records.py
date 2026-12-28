import copy
from datetime import UTC, datetime
from typing import Any

import pytest

from harness.hooks import command_history as scan
from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words, utc_marks, workspace_names
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from harness.transcripts import handle, session
from tests.fakes import FakeFiles, fake_adapters
from tests.transcript_records import compact_lines
from tests.transcripts import transcript_fixtures
from tests.words import folder, word

type Record = dict[str, Any]

MARKDOWN_UPPER = workspace_names.MARKDOWN_SUFFIX.upper()


def accepted(command: object) -> bool:
    return True


def refused(command: object) -> bool:
    return False


def judges(gate: scan.Judge = accepted, history: scan.Judge = accepted) -> scan.Judges:
    return scan.Judges(gate=gate, history=history, gate_name=word(), history_name=word())


def moment() -> str:
    return utc_marks.record_stamp(datetime.fromtimestamp(generated.number(), UTC))


def output_path() -> str:
    return folder(word(), word() + protocol.OUTPUT_SUFFIX)


def call_block(name: str, call: str, tool_input: Record) -> Record:
    return {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: call,
        protocol.TOOL_NAME_FIELD: name,
        protocol.TOOL_INPUT_FIELD: tool_input,
    }


def result_block(call: str, text: str, is_error: bool) -> Record:
    return {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: call,
        protocol.CONTENT: text,
        protocol.IS_ERROR: is_error,
    }


def call_line(at: str, block: Record) -> Record:
    return {protocol.TYPE: protocol.ASSISTANT, protocol.TIMESTAMP: at, protocol.MESSAGE: {protocol.CONTENT: [block]}}


def result_line(block: Record, tool_use_result: object) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.TOOL_USE_RESULT: tool_use_result,
        protocol.MESSAGE: {protocol.CONTENT: [block]},
    }


def request_copy(*blocks: Record) -> Record:
    return {
        protocol.TYPE: protocol.API_REQUEST_BLOB,
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: list(blocks)},
    }


def request_line(at: str, source: str) -> Record:
    return {protocol.TYPE: protocol.API_REQUEST, protocol.TIMESTAMP: at, protocol.QUERY_SOURCE: source}


def copied_call(block: Record) -> Record:
    return {
        protocol.TYPE: protocol.API_REQUEST_BLOB,
        protocol.MESSAGE: {protocol.ROLE: protocol.ASSISTANT, protocol.CONTENT: [block]},
    }


def written(*records: Record) -> tuple[handle.Session, Adapters]:
    files, path = FakeFiles(), transcript_fixtures.placed(folder(word()), word())
    transcript_fixtures.write_bytes(files, path, compact_lines(*records))
    return path, fake_adapters(files)


def no_checkout(command: str) -> None:
    return None


def keyed_by_command(command: str) -> str:
    return command


ANY_CHECKOUT = scan.HistoryAsk(no_checkout, refused, None, None)


def history_by(
    given: scan.Judges, held: handle.Session, adapters: Adapters, ask: scan.HistoryAsk = ANY_CHECKOUT
) -> dict[str, Any]:
    found = scan.history_scan(held, given, ask, transcripts=adapters)
    assert isinstance(found, dict)
    return found


def history(given: scan.Judges, *records: Record) -> dict[str, Any]:
    return history_by(given, *written(*records))


def scanned_by(given: scan.Judges, *records: Record) -> dict[str, Any]:
    held, adapters = written(*records)
    settled = history_by(given, held, adapters)
    running = scan.open_gate_scan(held, given, transcripts=adapters)
    assert isinstance(running, dict)
    return {
        scan.GATES: {**settled[scan.GATES], **running[scan.GATES]},
        scan.RESULTS: {**settled[scan.RESULTS], **running[scan.RESULTS]},
    }


def scanned(*records: Record) -> dict[str, Any]:
    return scanned_by(judges(), *records)


def edits_of(target: str, *records: Record) -> list[scan.Edit] | session.Unavailable:
    held, adapters = written(*records)
    return scan.edits_named(held, target, transcripts=adapters)


def instant() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def stamped(at: datetime) -> str:
    return utc_marks.record_stamp(at)


def test_must_record_an_edit_held_only_in_a_request_copy_at_the_main_request_before_it() -> None:
    at, target = instant(), folder(word(), word())
    edit = call_block(protocol.EDIT, word(), {protocol.FILE_PATH: target})
    found = edits_of(target, request_line(stamped(at), protocol.MAIN_THREAD_QUERY), copied_call(edit))
    assert found == [(at.timestamp(), target)]


def test_control_a_request_copy_of_an_edit_already_recorded_keeps_its_recorded_time() -> None:
    first, target = instant(), folder(word(), word())
    edit = call_block(protocol.EDIT, word(), {protocol.FILE_PATH: target})
    records = call_line(stamped(first), edit), request_line(moment(), protocol.MAIN_THREAD_QUERY), copied_call(edit)
    assert edits_of(target, *records) == [(first.timestamp(), target)]


def test_must_time_a_second_edit_held_only_in_a_request_copy_at_its_main_request() -> None:
    first, second, target = instant(), instant(), folder(word(), word())
    edit = call_block(protocol.EDIT, word(), {protocol.FILE_PATH: target})
    again = call_block(protocol.EDIT, word(), {protocol.FILE_PATH: target})
    records = call_line(stamped(first), edit), request_line(stamped(second), protocol.MAIN_THREAD_QUERY)
    found = edits_of(target, *records, copied_call(again))
    assert found == [(first.timestamp(), target), (second.timestamp(), target)]


def test_control_a_request_from_another_thread_times_no_copied_edit() -> None:
    target = folder(word(), word())
    edit = call_block(protocol.EDIT, word(), {protocol.FILE_PATH: target})
    assert edits_of(target, request_line(moment(), word()), copied_call(edit)) == []


def test_control_a_request_copy_of_a_read_records_no_edit() -> None:
    target = folder(word(), word())
    read = call_block(protocol.READ, word(), {protocol.FILE_PATH: target})
    assert edits_of(target, request_line(moment(), protocol.MAIN_THREAD_QUERY), copied_call(read)) == []


def test_must_answer_only_the_edits_after_the_moment_asked() -> None:
    earlier = generated.number()
    later, target = earlier + generated.number(), folder(word(), word())
    first = call_line(stamped(datetime.fromtimestamp(earlier, UTC)), edit_block(target))
    second = call_line(stamped(datetime.fromtimestamp(later, UTC)), edit_block(target))
    held, adapters = written(first, second)
    assert scan.edits_since(held, earlier, transcripts=adapters) == [(later, target)]


def edit_block(target: str) -> Record:
    return call_block(protocol.EDIT, word(), {protocol.FILE_PATH: target})


def format_call(target: str, at: datetime) -> Record:
    command = plain_words.SPACE.join((scan.RUFF, scan.FORMAT_WORD, target))
    return call_line(stamped(at), call_block(protocol.POWERSHELL, word(), {protocol.COMMAND: command}))


def test_must_count_a_format_run_as_an_edit_of_the_path_it_names() -> None:
    at, target = instant(), folder(word(), word())
    assert edits_of(target, format_call(target, at)) == [(at.timestamp(), target)]


def test_must_answer_a_shell_edit_again_from_its_stored_verdict() -> None:
    at, target = instant(), folder(word(), word())
    held, adapters = written(format_call(target, at))
    scan.edits_named(held, target, transcripts=adapters)
    assert scan.edits_named(held, target, transcripts=adapters) == [(at.timestamp(), target)]


def test_must_answer_a_shell_edit_once_when_asked_twice_inside_one_read() -> None:
    at, target = instant(), folder(word(), word())
    held, adapters = written(format_call(target, at))
    with session.one_read():
        scan.edits_named(held, target, transcripts=adapters)
        assert scan.edits_named(held, target, transcripts=adapters) == [(at.timestamp(), target)]


def shell_launch(call: str) -> Record:
    return call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word(), protocol.RUN_IN_BACKGROUND: True})


def background_text(task: str, output: str) -> str:
    return protocol.BACKGROUND_LAUNCH_TEXT.format(task, output)


def test_must_record_a_background_launch_held_only_in_request_copies_with_its_task_and_output() -> None:
    call, task, output, at = word(), word(), output_path(), moment()
    found = scanned(
        request_line(at, protocol.MAIN_THREAD_QUERY),
        copied_call(shell_launch(call)),
        request_copy(result_block(call, background_text(task, output), False)),
    )
    assert (found[scan.GATES][call][scan.LAUNCHED_AT], found[scan.RESULTS][call]) == (at, [task, output])


def test_control_a_request_copy_of_a_launch_already_recorded_keeps_its_recorded_time() -> None:
    call, first = word(), moment()
    found = scanned(
        call_line(first, shell_launch(call)),
        request_line(moment(), protocol.MAIN_THREAD_QUERY),
        copied_call(shell_launch(call)),
    )
    assert found[scan.GATES][call][scan.LAUNCHED_AT] == first


def test_must_read_the_task_and_output_a_background_launch_text_names() -> None:
    call, task, output = word(), word(), output_path()
    launch = call_line(moment(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    found = scanned(launch, result_line(result_block(call, background_text(task, output), False), None))
    assert found[scan.RESULTS][call] == [task, output]


def test_control_a_result_with_no_launch_text_names_no_task() -> None:
    call = word()
    launch = call_line(moment(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    assert scanned(launch, result_line(result_block(call, word(), False), None))[scan.RESULTS][call] == [None, None]


def agent_input(description: str, background: bool) -> Record:
    return {protocol.DESCRIPTION: description, protocol.PROMPT: word(), protocol.RUN_IN_BACKGROUND: background}


def async_result(agent: str, output: str) -> Record:
    return {protocol.IS_ASYNC: True, protocol.RESULT_AGENT_ID: agent, protocol.OUTPUT_FILE: output}


def refusal(tool: str) -> str:
    return protocol.PRE_TOOL_USE + protocol.EVENT_SEPARATOR + tool + protocol.HOOK_ERROR + plain_words.SPACE + word()


def test_must_record_a_background_agent_as_running_work() -> None:
    call, at, description = word(), moment(), word()
    found = scanned(call_line(at, call_block(protocol.AGENT, call, agent_input(description, True))))
    assert found[scan.GATES][call] == {
        scan.GATE_ID: call,
        scan.LAUNCHED_AT: at,
        scan.GATE_COMMAND: scan.AGENT_COMMAND.format(tool=protocol.AGENT, description=description),
        scan.HISTORY: False,
    }


def test_must_name_a_background_agent_with_no_description_by_its_tool() -> None:
    call = word()
    tool_input = {protocol.PROMPT: word(), protocol.RUN_IN_BACKGROUND: True}
    found = scanned(call_line(moment(), call_block(protocol.AGENT, call, tool_input)))
    assert found[scan.GATES][call][scan.GATE_COMMAND] == protocol.AGENT


def test_must_record_a_background_task_tool_as_running_work() -> None:
    call = word()
    found = scanned(call_line(moment(), call_block(protocol.TASK, call, agent_input(word(), True))))
    assert call in found[scan.GATES]


def test_control_a_foreground_agent_is_not_running_work() -> None:
    found = scanned(call_line(moment(), call_block(protocol.AGENT, word(), agent_input(word(), False))))
    assert found[scan.GATES] == {}


def test_control_another_tool_run_in_the_background_is_not_an_agent() -> None:
    found = scanned(call_line(moment(), call_block(protocol.READ, word(), agent_input(word(), True))))
    assert found[scan.GATES] == {}


def test_must_name_the_agent_id_and_the_output_file_an_async_result_records() -> None:
    call, agent, output = word(), word(), output_path()
    launch = call_line(moment(), call_block(protocol.AGENT, call, agent_input(word(), True)))
    result = result_line(result_block(call, word(), False), async_result(agent, output))
    assert scanned(launch, result)[scan.RESULTS][call] == [agent, output]


def test_must_name_no_output_file_for_an_async_result_recording_a_blank_one() -> None:
    call, agent = word(), word()
    launch = call_line(moment(), call_block(protocol.AGENT, call, agent_input(word(), True)))
    result = result_line(result_block(call, word(), False), async_result(agent, generated.blank()))
    assert scanned(launch, result)[scan.RESULTS][call] == [agent, None]


def test_control_a_synchronous_result_names_no_agent_task() -> None:
    call = word()
    launch = call_line(moment(), call_block(protocol.AGENT, call, agent_input(word(), True)))
    synchronous = {protocol.IS_ASYNC: False, protocol.RESULT_AGENT_ID: word()}
    result = result_line(result_block(call, word(), False), synchronous)
    assert scanned(launch, result)[scan.RESULTS][call] == [None, None]


def test_must_drop_a_launch_a_hook_refused() -> None:
    call = word()
    launch = call_line(moment(), call_block(protocol.AGENT, call, agent_input(word(), True)))
    result = result_line(result_block(call, refusal(protocol.AGENT), True), word())
    assert scanned(launch, result)[scan.GATES] == {}


def test_control_a_refusal_text_without_the_error_flag_drops_nothing() -> None:
    call = word()
    launch = call_line(moment(), call_block(protocol.AGENT, call, agent_input(word(), True)))
    result = result_line(result_block(call, refusal(protocol.AGENT), False), word())
    assert call in scanned(launch, result)[scan.GATES]


def notice_of(task: str) -> str:
    return protocol.NOTIFICATION_OPEN + protocol.NOTIFICATION_TASK_ID.format(task) + protocol.NOTIFICATION_CLOSE


def launched_task(task: str) -> tuple[Record, Record]:
    call = word()
    return shell_call(call), own_result(call, task)


def task_scanned(task: str, *records: Record) -> dict[str, Any]:
    held, adapters = written(*launched_task(task), *records)
    found = scan.task_gate_scan(held, task, judges(), transcripts=adapters)
    assert isinstance(found, dict)
    return found


def test_must_name_the_task_a_notification_finishes() -> None:
    task = word()
    record = {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: notice_of(task)}}
    assert task_scanned(task, record)[scan.FINISHED] == [task]


def test_must_finish_no_task_for_a_tool_result_quoting_its_notification() -> None:
    task = word()
    assert task_scanned(task, result_line(result_block(word(), notice_of(task), False), word()))[scan.FINISHED] == []


def task_stop(call: str, tool_input: Record) -> Record:
    return call_line(moment(), call_block(protocol.TASK_STOP, call, tool_input))


def test_must_name_the_task_a_task_stop_stops_once_its_result_succeeded() -> None:
    task, call = word(), word()
    stopped = result_line(result_block(call, word(), False), word())
    assert task_scanned(task, task_stop(call, {protocol.TASK_ID: task}), stopped)[scan.STOPPED] == [task]


def test_must_leave_running_a_task_whose_stop_is_still_being_judged() -> None:
    task = word()
    assert task_scanned(task, task_stop(word(), {protocol.TASK_ID: task}))[scan.STOPPED] == []


def test_must_leave_running_a_task_whose_stop_a_hook_refused() -> None:
    task, call = word(), word()
    refused_stop = result_line(result_block(call, refusal(protocol.TASK_STOP), True), word())
    assert task_scanned(task, task_stop(call, {protocol.TASK_ID: task}), refused_stop)[scan.STOPPED] == []


def test_control_a_task_stop_naming_no_task_stops_nothing() -> None:
    task, call = word(), word()
    stopped = result_line(result_block(call, word(), False), word())
    assert task_scanned(task, task_stop(call, {}), stopped)[scan.STOPPED] == []


def test_must_finish_a_call_whose_result_only_a_request_copy_holds() -> None:
    call = word()
    launch = call_line(moment(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    assert scanned(launch, request_copy(result_block(call, word(), False)))[scan.RESULTS][call] == [None, None]


def test_control_a_call_with_no_result_anywhere_stays_unfinished() -> None:
    call = word()
    launch = call_line(moment(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    assert scanned(launch)[scan.RESULTS] == {}


def test_must_run_a_recorded_launch_under_the_task_its_copied_result_names() -> None:
    call, task, output = word(), word(), output_path()
    launch = call_line(moment(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    copy = request_copy(result_block(call, background_text(task, output), False))
    assert scanned(launch, copy)[scan.RESULTS] == {call: [task, output]}


def test_must_drop_a_launch_whose_refusal_only_a_request_copy_holds() -> None:
    call = word()
    launch = call_line(moment(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    copy = request_copy(result_block(call, refusal(protocol.POWERSHELL), True))
    assert scanned(launch, copy)[scan.GATES] == {}


def shape_line() -> Record:
    return {protocol.TYPE: protocol.API_REQUEST_SHAPE, protocol.TIMESTAMP: moment()}


def boundary_line() -> Record:
    return {protocol.TYPE: protocol.SYSTEM, protocol.SUBTYPE: protocol.COMPACT_BOUNDARY}


@pytest.mark.parametrize("resend", [shape_line, boundary_line])
def test_control_a_request_copy_resent_after_a_new_shape_or_a_compaction_adds_no_launch(resend: Any) -> None:
    copy = copied_call(call_block(protocol.POWERSHELL, word(), {protocol.COMMAND: word()}))
    assert scanned(request_line(moment(), protocol.MAIN_THREAD_QUERY), resend(), copy)[scan.GATES] == {}


def test_must_absorb_request_copies_again_once_the_next_main_request_ends_a_resend() -> None:
    call, at = word(), moment()
    copy = copied_call(call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    found = scanned(shape_line(), request_line(at, protocol.MAIN_THREAD_QUERY), copy)
    assert found[scan.GATES][call][scan.LAUNCHED_AT] == at


def test_must_keep_a_background_launch_and_its_task_when_a_request_copy_repeats_both() -> None:
    call, at, command, task, output = word(), moment(), word(), word(), output_path()
    launch_block = call_block(protocol.POWERSHELL, call, {protocol.COMMAND: command})
    launched = result_block(call, background_text(task, output), False)
    records = call_line(at, launch_block), result_line(launched, {protocol.BACKGROUND_TASK_ID: task})
    found = scanned(*records, request_copy(launch_block, launched))
    assert [found[scan.GATES][call][scan.LAUNCHED_AT], found[scan.RESULTS][call]] == [at, [task, output]]


def test_control_a_request_copy_keeps_the_result_its_own_record_gave() -> None:
    call, task, output = word(), word(), output_path()
    launch = call_line(moment(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))
    own = result_line(result_block(call, background_text(task, output), False), {protocol.BACKGROUND_TASK_ID: task})
    found = scanned(launch, own, request_copy(result_block(call, word(), False)))
    assert found[scan.RESULTS][call] == [task, output]


def test_must_count_an_edit_of_a_file_that_is_not_markdown() -> None:
    at, path = instant(), folder(word(), word())
    assert edits_of(path, call_line(stamped(at), edit_block(path))) == [(at.timestamp(), path)]


def test_must_keep_every_edit_of_a_file() -> None:
    earlier, later, path = instant(), instant(), folder(word(), word())
    first, second = call_line(stamped(earlier), edit_block(path)), call_line(stamped(later), edit_block(path))
    assert edits_of(path, first, second) == [(earlier.timestamp(), path), (later.timestamp(), path)]


def test_control_an_edit_of_another_file_is_no_edit_of_the_file_asked() -> None:
    path, other = folder(word(), word()), folder(word(), word())
    assert edits_of(path, call_line(moment(), edit_block(other))) == []


def shell_call(call: str) -> Record:
    return call_line(moment(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: word()}))


def own_result(call: str, task: str | None = None) -> Record:
    named = task or word()
    block = result_block(call, background_text(named, output_path()), False)
    return result_line(block, {protocol.BACKGROUND_TASK_ID: named})


def test_must_keep_no_call_its_gate_judge_refuses() -> None:
    call = word()
    found = scanned_by(judges(gate=refused), shell_call(call), own_result(call))
    assert (found[scan.GATES], found[scan.RESULTS]) == ({}, {})


def test_control_a_call_its_gate_judge_accepts_is_kept_with_its_result() -> None:
    call = word()
    found = scanned_by(judges(), shell_call(call), own_result(call))
    assert (call in found[scan.GATES], call in found[scan.RESULTS]) == (True, True)


def test_must_leave_out_of_history_a_call_the_history_judge_refuses() -> None:
    call = word()
    assert history(judges(history=refused), shell_call(call), own_result(call))[scan.GATES] == {}


def test_control_a_call_the_history_judge_accepts_is_history() -> None:
    call = word()
    found = history(judges(), shell_call(call), own_result(call))
    assert found[scan.GATES][call][scan.HISTORY] is True


def judged_twice(first: scan.Judges, second: scan.Judges, *records: Record) -> dict[str, Any]:
    held, adapters = written(*records)
    history_by(first, held, adapters)
    return history_by(second, held, adapters)


def test_must_keep_the_verdicts_each_judge_gave_a_launch_when_its_code_changes_under_its_name() -> None:
    call, first = word(), judges()
    second = copy.replace(first, gate=refused, history=refused)
    assert call in judged_twice(first, second, shell_call(call), own_result(call))[scan.GATES]


def test_control_a_gate_judge_of_another_name_judges_a_launch_again() -> None:
    call, first = word(), judges()
    second = copy.replace(first, gate=refused, gate_name=word())
    assert judged_twice(first, second, shell_call(call), own_result(call))[scan.GATES] == {}


def test_control_a_history_judge_of_another_name_judges_a_kept_launch_again() -> None:
    call, first = word(), judges()
    second = copy.replace(first, history=refused, history_name=word())
    assert judged_twice(first, second, shell_call(call), own_result(call))[scan.GATES] == {}


def test_must_answer_from_the_verdicts_kept_as_each_command_ran() -> None:
    call, first = word(), judges()
    held, adapters = written(shell_call(call), own_result(call))
    scan.keep_judged(held, first, ANY_CHECKOUT, (), transcripts=adapters)
    second = copy.replace(first, gate=refused, history=refused)
    assert list(history_by(second, held, adapters)[scan.GATES]) == [call]


def test_control_a_command_never_judged_as_it_ran_is_judged_when_asked() -> None:
    call = word()
    held, adapters = written(shell_call(call), own_result(call))
    refusing = judges(gate=refused, history=refused)
    assert history_by(refusing, held, adapters)[scan.GATES] == {}


def no_target(_call: session.ToolCall) -> tuple[str, ...]:
    return ()


def test_must_answer_the_shell_edits_kept_as_each_command_ran() -> None:
    at, target = instant(), folder(word(), word())
    held, adapters = written(format_call(target, at))
    scan.keep_judged(held, judges(), ANY_CHECKOUT, (scan.EDIT_JUDGING,), transcripts=adapters)
    judging = scan.EDIT_JUDGING._replace(targets_of=no_target)
    found = session.known(session.edits_named(held, target, judging, transcripts=adapters))
    assert [edit.target for edit in found] == [target]


def test_control_a_shell_edit_never_kept_is_judged_when_asked() -> None:
    target = folder(word(), word())
    held, adapters = written(format_call(target, instant()))
    judging = scan.EDIT_JUDGING._replace(targets_of=no_target)
    assert session.edits_named(held, target, judging, transcripts=adapters) == []


def test_must_answer_only_the_newest_settled_gate_when_no_checkout_is_asked() -> None:
    newer, older = word(), word()
    held, adapters = written(shell_call(older), own_result(older), shell_call(newer), own_result(newer))
    assert list(history_by(judges(), held, adapters)[scan.GATES]) == [newer]


def test_must_settle_no_history_with_a_probe() -> None:
    call = word()
    held, adapters = written(shell_call(call), own_result(call))
    probes = scan.HistoryAsk(no_checkout, accepted, None, None)
    assert history_by(judges(), held, adapters, probes)[scan.GATES] == {}


def command_call(call: str, command: str) -> Record:
    return call_line(moment(), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: command}))


def test_must_answer_the_newest_gate_of_the_asked_checkout_beside_the_newest_of_any() -> None:
    asked, other, command = word(), word(), word()
    records = command_call(asked, command), own_result(asked), command_call(other, word()), own_result(other)
    held, adapters = written(*records)
    ask = scan.HistoryAsk(keyed_by_command, refused, command, None)
    assert set(history_by(judges(), held, adapters, ask)[scan.GATES]) == {asked, other}


def test_control_a_checkout_no_gate_ran_adds_only_the_newest_of_any() -> None:
    call = word()
    held, adapters = written(command_call(call, word()), own_result(call))
    ask = scan.HistoryAsk(keyed_by_command, refused, word(), None)
    assert list(history_by(judges(), held, adapters, ask)[scan.GATES]) == [call]


def timed_call(call: str, command: str, at: datetime) -> Record:
    return call_line(stamped(at), call_block(protocol.POWERSHELL, call, {protocol.COMMAND: command}))


def test_must_answer_the_newest_gate_of_the_checkout_launched_by_the_moment_asked() -> None:
    earlier, launched, command = word(), word(), word()
    started = generated.number()
    first = timed_call(earlier, command, datetime.fromtimestamp(started, UTC))
    second = timed_call(launched, command, datetime.fromtimestamp(started + generated.number(), UTC))
    held, adapters = written(first, own_result(earlier), second, own_result(launched))
    ask = scan.HistoryAsk(keyed_by_command, refused, command, float(started))
    assert set(history_by(judges(), held, adapters, ask)[scan.GATES]) == {earlier, launched}


def test_must_not_keep_the_result_of_a_call_the_scan_does_not_track() -> None:
    call = word()
    read = call_line(moment(), call_block(protocol.READ, call, {protocol.FILE_PATH: word()}))
    assert scanned(read, own_result(call))[scan.RESULTS] == {}


def test_must_count_a_notebook_edit_by_its_notebook_path() -> None:
    at, path = instant(), folder(word(), word())
    edit = call_line(stamped(at), call_block(protocol.NOTEBOOK_EDIT, word(), {protocol.NOTEBOOK_PATH: path}))
    assert edits_of(path, edit) == [(at.timestamp(), path)]


@pytest.mark.parametrize("member", [workspace_names.MARKDOWN_SUFFIX, MARKDOWN_UPPER])
def test_control_an_edit_of_a_markdown_file_in_any_case_is_no_edit(member: str) -> None:
    path = folder(word(), word() + member)
    edit = call_line(moment(), call_block(protocol.WRITE, word(), {protocol.FILE_PATH: path}))
    assert edits_of(path, edit) == []


def test_control_a_record_making_no_call_scans_nothing() -> None:
    record = {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [{protocol.TYPE: protocol.TEXT}]}}
    assert scanned(record) == {scan.GATES: {}, scan.RESULTS: {}}
