import dataclasses
import functools
import json
import os

import pytest

from harness.hooks import declaration
from harness.hooks import gate_cadence_check as gate
from harness.shared import claude_code_protocol, json_fields, text_lines, workspace_names
from harness.testing import generated
from tests import picks, words
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.cadence_bench import (
    SINGLE_QUOTE,
    Bench,
    BrokenDeclaration,
    powershell_command,
    powershell_script,
    python_command,
)
from tests.words import SPACE, folder, line, word


def measuring() -> str:
    return line(gate.GET_VERB + word(), word())


def status_poll(status_script: str = picks.first(gate.STATUS_SCRIPTS)) -> str:
    return python_command(folder(word(), status_script + workspace_names.PYTHON_SUFFIX))


def queue_show() -> str:
    return powershell_command(folder(word(), gate.GATE_QUEUE_SCRIPT), gate.SHOW_SWITCH)


def shell_input(command: str) -> dict[str, str]:
    return {claude_code_protocol.COMMAND: command}


def read_input(path: str) -> dict[str, str]:
    return {claude_code_protocol.FILE_PATH: path}


def output_file() -> str:
    return folder(word(), word() + claude_code_protocol.OUTPUT_SUFFIX)


def polled_twice(bench: Bench) -> str:
    transcript = bench.transcript()
    bench.shell(transcript, measuring())
    bench.shell(transcript, queue_show())
    return transcript


def judged(bench: Bench, transcript: str, tool: str, tool_input: dict[str, str], outputs: list[str] | None) -> object:
    return gate.in_turn_poll(tool, tool_input, transcript, word(), bench.workspace, outputs, cadence=bench.cadence)


def refusal(item: str) -> str:
    return gate.IN_TURN_POLL_REASON.format(count=gate.IN_TURN_POLL_LIMIT, work=gate.IN_TURN_POLL_WORK.format(item=item))


def unreadable(path: str) -> dict[str, object]:
    raise BrokenDeclaration(path)


def test_must_refuse_a_third_measuring_call_while_its_own_run_goes_naming_the_next_item() -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    item = word()
    bench.open_item(transcript, item)
    reason = judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(measuring()), [output_file()])
    assert reason == refusal(item)


def test_control_a_second_measuring_call_is_let_through() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.shell(transcript, measuring())
    assert judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(measuring()), [output_file()]) is None


def test_control_a_working_call_between_ends_the_streak() -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    bench.wrote(transcript, folder(word(), word()), word())
    assert judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(measuring()), [output_file()]) is None


def test_must_keep_the_streak_past_a_declaration_cli_call_between() -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    bench.shell(transcript, python_command(folder(word(), declaration.PROG), word()))
    item = word()
    bench.open_item(transcript, item)
    reason = judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(measuring()), [output_file()])
    assert reason == refusal(item)


@pytest.mark.parametrize("reading", [declaration.SHOW, declaration.OPEN])
def test_control_a_declaration_read_between_ends_the_streak(reading: str) -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    bench.shell(transcript, python_command(folder(word(), declaration.PROG), reading))
    bench.open_item(transcript, word())
    assert judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(measuring()), [output_file()]) is None


def test_control_another_script_call_between_ends_the_streak() -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    bench.shell(transcript, python_command(folder(word(), word() + workspace_names.PYTHON_SUFFIX), word()))
    bench.open_item(transcript, word())
    assert judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(measuring()), [output_file()]) is None


def test_control_an_operator_message_between_ends_the_streak() -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    bench.spoke(transcript, word())
    assert judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(measuring()), [output_file()]) is None


def test_control_a_queued_command_between_ends_the_streak() -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    bench.queued(transcript)
    assert judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(measuring()), [output_file()]) is None


def test_control_with_nothing_of_its_own_running_any_poll_is_let_through() -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    assert judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(measuring()), []) is None


def test_must_refuse_a_read_of_the_running_tasks_output_after_two_polls() -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    item = word()
    bench.open_item(transcript, item)
    output = output_file()
    assert judged(bench, transcript, claude_code_protocol.READ, read_input(output), [output]) == refusal(item)


def test_must_refuse_a_read_of_the_running_tasks_folder_after_two_polls() -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    item = word()
    bench.open_item(transcript, item)
    output = os.path.join(
        folder(word(), claude_code_protocol.TASKS_FOLDER), word() + claude_code_protocol.OUTPUT_SUFFIX
    )
    reason = judged(bench, transcript, claude_code_protocol.READ, read_input(os.path.dirname(output)), [output])
    assert reason == refusal(item)


def test_control_a_read_naming_no_task_output_is_no_poll() -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    path = folder(word(), word())
    assert judged(bench, transcript, claude_code_protocol.READ, read_input(path), [output_file()]) is None


def test_must_find_its_own_running_task_when_none_is_handed() -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    item = word()
    bench.open_item(transcript, item)
    output = output_file()
    bench.running_task(transcript, output)
    assert judged(bench, transcript, claude_code_protocol.READ, read_input(output), None) == refusal(item)


def test_must_name_the_waiting_line_when_no_item_is_open() -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    reason = judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(measuring()), [output_file()])
    assert reason == gate.IN_TURN_POLL_REASON.format(count=gate.IN_TURN_POLL_LIMIT, work=gate.IN_TURN_POLL_NO_WORK)


def test_control_a_command_that_measures_nothing_is_no_poll() -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    assert (
        judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(line(word(), word())), [output_file()])
        is None
    )


def test_control_another_tool_is_never_a_poll() -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    edit = read_input(output_file())
    assert judged(bench, transcript, claude_code_protocol.EDIT, edit, [edit[claude_code_protocol.FILE_PATH]]) is None


def test_control_a_call_with_no_transcript_is_never_judged() -> None:
    bench = Bench()
    assert (
        gate.in_turn_poll(claude_code_protocol.POWERSHELL, shell_input(measuring()), None, cadence=bench.cadence)
        is None
    )


def test_control_the_timestamp_a_write_owes_is_no_measuring_call() -> None:
    bench = Bench()
    command = line(gate.GET_VERB + gate.DATE_NOUN, word())
    assert not gate.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(command), [], bench.workspace, cadence=bench.cadence
    )


def test_must_read_each_measuring_command_as_a_measuring_call() -> None:
    bench = Bench()
    slot = powershell_command(folder(word(), gate.GATE_SLOT_SCRIPT), gate.STATUS_SWITCH)
    assert gate.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(slot), [], bench.workspace, cadence=bench.cadence
    )
    assert gate.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(queue_show()), [], bench.workspace, cadence=bench.cadence
    )
    assert gate.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(status_poll()), [], bench.workspace, cadence=bench.cadence
    )
    test_path = line(gate.TEST_PATH, word())
    assert gate.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(test_path), [], bench.workspace, cadence=bench.cadence
    )
    measure = line(gate.MEASURE_VERB + word(), word())
    assert gate.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(measure), [], bench.workspace, cadence=bench.cadence
    )
    tasks = line(gate.TASKLIST, word())
    assert gate.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(tasks), [], bench.workspace, cadence=bench.cadence
    )


def test_must_read_a_session_script_that_only_measures_as_a_measuring_call() -> None:
    bench = Bench()
    script = bench.script(powershell_script(), measuring(), measuring())
    command = powershell_command(script)
    assert gate.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(command), [], bench.workspace, cadence=bench.cadence
    )


@pytest.mark.parametrize("acting_verb", gate.ACTING_VERBS)
def test_control_a_session_script_that_acts_is_no_measuring_call(acting_verb: str) -> None:
    bench = Bench()
    acting = line(acting_verb + "-" + word(), word())
    script = bench.script(powershell_script(), measuring(), acting)
    command = powershell_command(script)
    assert not gate.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(command), [], bench.workspace, cadence=bench.cadence
    )


@pytest.mark.parametrize("acting_program", gate.ACTING_PROGRAMS)
def test_control_a_session_script_that_runs_a_program_is_no_measuring_call(acting_program: str) -> None:
    bench = Bench()
    program = line(acting_program, word())
    script = bench.script(powershell_script(), measuring(), program)
    command = powershell_command(script)
    assert not gate.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(command), [], bench.workspace, cadence=bench.cadence
    )


def test_control_a_committed_script_is_no_measuring_call() -> None:
    bench = Bench()
    script = bench.script(powershell_script(), measuring())
    bench.reviewed_paths.add(script)
    command = powershell_command(script)
    assert not gate.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(command), [], bench.workspace, cadence=bench.cadence
    )


@pytest.mark.parametrize("resource_word", gate.RESOURCE_WORDS)
@pytest.mark.parametrize("resource_sampler", gate.RESOURCE_SAMPLERS)
def test_must_let_a_resource_sample_through_once_the_operator_asked_for_monitoring(
    resource_word: str, resource_sampler: str
) -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    bench.said.append(line(gate.MONITOR_WORD, word(), resource_word))
    sample = line(resource_sampler, word())
    assert judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(sample), [output_file()]) is None
    assert bench.spoken_asks == [(transcript, None, False)]


@pytest.mark.parametrize("monitored_resource", gate.MONITORED_RESOURCES)
@pytest.mark.parametrize("resource_sampler", gate.RESOURCE_SAMPLERS)
def test_must_read_a_resource_named_before_the_monitoring_word_as_the_ask(
    monitored_resource: str, resource_sampler: str
) -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    bench.said.append(line(monitored_resource, word(), gate.MONITOR_WORD))
    sample = line(resource_sampler, word())
    assert judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(sample), [output_file()]) is None


@pytest.mark.parametrize("resource_sampler", gate.RESOURCE_SAMPLERS)
def test_control_a_resource_sample_nobody_asked_for_is_still_refused(resource_sampler: str) -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    bench.said.append(line(word(), word()))
    sample = line(resource_sampler, word())
    reason = judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(sample), [output_file()])
    assert reason == gate.IN_TURN_POLL_REASON.format(count=gate.IN_TURN_POLL_LIMIT, work=gate.IN_TURN_POLL_NO_WORK)


@pytest.mark.parametrize("resource_word", gate.RESOURCE_WORDS)
def test_control_another_measuring_call_is_still_refused_when_monitoring_was_asked(resource_word: str) -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    bench.said.append(line(gate.MONITOR_WORD, word(), resource_word))
    reason = judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(measuring()), [output_file()])
    assert reason == gate.IN_TURN_POLL_REASON.format(count=gate.IN_TURN_POLL_LIMIT, work=gate.IN_TURN_POLL_NO_WORK)
    assert bench.spoken_asks == []


def test_must_name_the_first_undone_item() -> None:
    bench = Bench()
    transcript = bench.transcript()
    item = word()
    bench.open_item(transcript, word(), done=True)
    bench.open_item(transcript, item)
    assert gate.next_open_item(transcript, cadence=bench.cadence) == item


def test_must_quote_an_item_on_one_line_with_its_double_quotes_made_single() -> None:
    bench = Bench()
    transcript = bench.transcript()
    first, second = word(), word()
    bench.open_item(transcript, words.QUOTE + first + words.QUOTE + text_lines.LINE_END + second)
    expected = SINGLE_QUOTE + first + SINGLE_QUOTE + SPACE + second
    assert gate.next_open_item(transcript, cadence=bench.cadence) == expected


def test_must_cut_an_item_longer_than_the_width_ending_it_with_an_ellipsis() -> None:
    bench = Bench()
    transcript = bench.transcript()
    long = generated.uppercase_token(generated.above(gate.NEXT_ITEM_WIDTH))
    bench.open_item(transcript, long)
    expected = long[: gate.NEXT_ITEM_WIDTH - len(gate.ELLIPSIS)] + gate.ELLIPSIS
    assert gate.next_open_item(transcript, cadence=bench.cadence) == expected


def test_control_an_item_as_long_as_the_width_is_kept_whole() -> None:
    bench = Bench()
    transcript = bench.transcript()
    item = generated.uppercase_token(gate.NEXT_ITEM_WIDTH)
    bench.open_item(transcript, item)
    assert gate.next_open_item(transcript, cadence=bench.cadence) == item


def test_control_every_item_done_names_none() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.open_item(transcript, word(), done=True)
    assert gate.next_open_item(transcript, cadence=bench.cadence) is None


def test_control_no_declaration_names_none() -> None:
    bench = Bench()
    assert gate.next_open_item(bench.transcript(), cadence=bench.cadence) is None


def test_control_a_declaration_the_cli_did_not_write_names_none() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.open_item(transcript, word())
    reads = dataclasses.replace(bench.cadence.declarations, view=unreadable)
    cadence = dataclasses.replace(bench.cadence, declarations=reads)
    assert gate.next_open_item(transcript, cadence=cadence) is None


@pytest.mark.parametrize("status_script", gate.STATUS_SCRIPTS)
def test_must_find_the_same_status_poll_with_nothing_between_repeated(status_script: str) -> None:
    bench = Bench()
    transcript = bench.transcript()
    poll = status_poll(status_script=status_script)
    bench.shell(transcript, poll)
    assert gate.repeated_poll(poll, transcript, word(), cadence=bench.cadence)
    assert bench.folds == [(transcript, gate.RECENT_KIND)]


def test_must_read_a_poll_respaced_or_recased_as_the_same_poll() -> None:
    bench = Bench()
    transcript = bench.transcript()
    poll = status_poll()
    bench.shell(transcript, poll)
    assert gate.repeated_poll(poll.upper().replace(SPACE, SPACE + SPACE), transcript, word(), cadence=bench.cadence)


def test_must_look_past_a_read_and_another_status_poll_to_the_same_poll() -> None:
    bench = Bench()
    transcript = bench.transcript()
    poll = status_poll()
    bench.shell(transcript, poll)
    bench.called(transcript, claude_code_protocol.READ, read_input(folder(word(), word())))
    bench.shell(transcript, status_poll())
    assert gate.repeated_poll(poll, transcript, word(), cadence=bench.cadence)


def test_control_a_different_poll_than_the_one_already_run_is_no_repeat() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.shell(transcript, status_poll())
    assert not gate.repeated_poll(status_poll(), transcript, word(), cadence=bench.cadence)


def test_control_an_edit_since_the_last_poll_makes_it_new() -> None:
    bench = Bench()
    transcript = bench.transcript()
    poll = status_poll()
    bench.shell(transcript, poll)
    bench.wrote(transcript, folder(word(), word()), word())
    assert not gate.repeated_poll(poll, transcript, word(), cadence=bench.cadence)


def test_control_another_command_since_the_last_poll_makes_it_new() -> None:
    bench = Bench()
    transcript = bench.transcript()
    poll = status_poll()
    bench.shell(transcript, poll)
    bench.shell(transcript, line(word(), word()))
    assert not gate.repeated_poll(poll, transcript, word(), cadence=bench.cadence)


def test_control_an_operator_message_since_the_last_poll_makes_it_new() -> None:
    bench = Bench()
    transcript = bench.transcript()
    poll = status_poll()
    bench.shell(transcript, poll)
    bench.spoke(transcript, word())
    assert not gate.repeated_poll(poll, transcript, word(), cadence=bench.cadence)


def test_control_a_queued_command_since_the_last_poll_makes_it_new() -> None:
    bench = Bench()
    transcript = bench.transcript()
    poll = status_poll()
    bench.shell(transcript, poll)
    bench.queued(transcript)
    assert not gate.repeated_poll(poll, transcript, word(), cadence=bench.cadence)


def test_control_the_call_being_judged_is_no_earlier_poll() -> None:
    bench = Bench()
    transcript = bench.transcript()
    poll = status_poll()
    call = bench.shell(transcript, poll)
    assert not gate.repeated_poll(poll, transcript, call, cadence=bench.cadence)


def test_control_a_command_that_is_no_status_poll_is_never_repeated() -> None:
    bench = Bench()
    transcript = bench.transcript()
    command = line(word(), word())
    bench.shell(transcript, command)
    assert not gate.repeated_poll(command, transcript, word(), cadence=bench.cadence)
    assert bench.folds == []


def test_must_find_a_gate_slot_status_read_with_nothing_between_repeated() -> None:
    bench = Bench()
    transcript = bench.transcript()
    poll = powershell_command(folder(word(), gate.GATE_SLOT_SCRIPT), gate.STATUS_SWITCH)
    bench.shell(transcript, poll)
    assert gate.repeated_poll(poll, transcript, word(), cadence=bench.cadence)


@pytest.mark.parametrize("status_script", gate.STATUS_SCRIPTS)
def test_control_a_command_naming_a_status_script_as_an_argument_runs_no_poll(status_script: str) -> None:
    bench = Bench()
    transcript = bench.transcript()
    command = line(word(), folder(word(), status_script + workspace_names.PYTHON_SUFFIX))
    bench.shell(transcript, command)
    assert not gate.repeated_poll(command, transcript, word(), cadence=bench.cadence)


def test_control_a_poll_with_no_transcript_is_never_repeated() -> None:
    bench = Bench()
    assert not gate.repeated_poll(status_poll(), None, word(), cadence=bench.cadence)


def user_record(content: object, meta: bool = False, origin: str | None = None) -> dict[str, object]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.USER,
        claude_code_protocol.IS_META: meta,
        claude_code_protocol.ORIGIN: {claude_code_protocol.ORIGIN_KIND: origin},
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: content},
    }


def attachment(kind: str) -> dict[str, object]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.ATTACHMENT,
        claude_code_protocol.ATTACHMENT: {claude_code_protocol.TYPE: kind},
    }


def typed(text: str) -> dict[str, object]:
    return user_record(text, origin=claude_code_protocol.HUMAN)


def text_block() -> dict[str, str]:
    return {claude_code_protocol.TYPE: claude_code_protocol.TEXT, claude_code_protocol.TEXT: word()}


def result_block() -> dict[str, str]:
    return {claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT, claude_code_protocol.TOOL_USE_ID: word()}


def test_must_read_a_queue_operation_as_input() -> None:
    assert gate.took_input({claude_code_protocol.TYPE: gate.QUEUE_OPERATION})


def test_must_read_a_queued_command_attachment_as_input() -> None:
    assert gate.took_input(attachment(claude_code_protocol.QUEUED_COMMAND))


def test_must_read_a_prompt_the_operator_typed_as_input() -> None:
    assert gate.took_input(typed(word()))


def test_control_a_harness_attachment_is_no_input() -> None:
    assert not gate.took_input(attachment(word()))


def test_must_read_a_message_as_input_in_blocks_or_as_a_string() -> None:
    assert gate.took_input(user_record([text_block()]))
    assert gate.took_input(user_record(word()))


def test_control_a_record_of_tool_results_alone_is_no_input() -> None:
    assert not gate.took_input(user_record([result_block(), result_block()]))


def test_must_read_tool_results_beside_a_message_as_input() -> None:
    assert gate.took_input(user_record([result_block(), text_block()]))


def test_control_a_meta_record_of_no_input_origin_is_no_input() -> None:
    assert not gate.took_input(user_record([text_block()], meta=True))
    assert not gate.took_input(user_record([text_block()], meta=True, origin=claude_code_protocol.AUTO_CONTINUATION))


def test_must_read_a_meta_record_another_origin_sent_as_input() -> None:
    assert gate.took_input(user_record([text_block()], meta=True, origin=claude_code_protocol.PEER))


def test_must_read_a_record_not_marked_meta_as_input_whatever_its_origin() -> None:
    assert gate.took_input(user_record([text_block()], origin=claude_code_protocol.AUTO_CONTINUATION))


def test_must_start_the_activity_fold_at_a_line_the_operator_typed() -> None:
    assert gate.starts_at_input(json.dumps(typed(word())).encode()) is True


def test_control_a_line_quoting_the_human_origin_starts_nothing() -> None:
    quoted = {
        claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.TEXT: claude_code_protocol.HUMAN,
    }
    assert gate.starts_at_input(json.dumps(quoted).encode()) is False


def test_control_an_unparsable_line_starts_no_activity_fold() -> None:
    assert gate.starts_at_input(json.dumps(claude_code_protocol.HUMAN).encode() + word().encode()) is False


def test_must_ask_for_the_activity_fold_to_restart_at_the_newest_input() -> None:
    bench = Bench()
    gate.recent_activity(bench.transcript(), cadence=bench.cadence)
    restart = picks.first(bench.restarts)
    assert (restart.groups, restart.starts) == (gate.INPUT_START_GROUPS, gate.starts_at_input)


def test_must_fold_no_activity_from_before_the_newest_input_through_the_live_fold() -> None:
    bench, files = Bench(), FakeFiles()
    transcript = bench.transcript()
    before, after = folder(word(), word()), folder(word(), word())
    bench.called(transcript, claude_code_protocol.READ, read_input(before))
    bench.lines[transcript].append(typed(word()))
    bench.called(transcript, claude_code_protocol.READ, read_input(after))
    files.write_text(
        transcript,
        "".join(
            json.dumps(record, separators=json_fields.COMPACT_SEPARATORS) + text_lines.LINE_END
            for record in bench.lines[transcript]
        ),
    )
    live = dataclasses.replace(bench.cadence, fold=functools.partial(gate.live_fold, adapters=fake_adapters(files)))
    activity = list(gate.recent_activity(transcript, cadence=live))
    newest, oldest = activity
    read = picks.first(gate.other_tool_uses(newest, None))[gate.BLOCK_INPUT].get(claude_code_protocol.FILE_PATH)
    assert (read, oldest.get(claude_code_protocol.TYPE)) == (after, gate.QUEUE_OPERATION)


def test_control_an_assistant_record_is_no_input() -> None:
    assert not gate.took_input({claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT})


def test_must_keep_only_the_newest_activity_up_to_its_limit() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.called(transcript, claude_code_protocol.READ, read_input(folder(word(), word())))
    bench.lines[transcript] = bench.lines[transcript] * generated.above(
        gate.RECENT_ACTIVITY_LIMIT, gate.RECENT_ACTIVITY_LIMIT + generated.count()
    )
    assert len(gate.recent_activity(transcript, cadence=bench.cadence)) == gate.RECENT_ACTIVITY_LIMIT


def test_must_keep_only_the_input_keys_a_poll_judges() -> None:
    bench = Bench()
    transcript = bench.transcript()
    path = folder(word(), word())
    edit = {claude_code_protocol.FILE_PATH: path, word(): word()}
    bench.called(transcript, claude_code_protocol.EDIT, edit)
    kept = picks.first(
        picks.first(gate.recent_activity(transcript, cadence=bench.cadence))[claude_code_protocol.MESSAGE][
            claude_code_protocol.CONTENT
        ]
    )[gate.BLOCK_INPUT]
    assert kept == read_input(path)
