import copy
import os

import pytest

from harness.hooks import declaration, declaration_fields, work_product_closure
from harness.hooks import gate_cadence_check as check
from harness.shared import claude_code_protocol, plain_words, text_lines, workspace_names
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks, words
from tests.hooks.cadence_bench import (
    SINGLE_QUOTE,
    Bench,
    BrokenDeclaration,
    powershell_command,
    powershell_script,
    python_command,
)
from tests.words import folder, line, word


def measuring() -> str:
    return line(check.GET_VERB + word(), word())


def status_poll(status_script: str = picks.first(check.STATUS_SCRIPTS)) -> str:
    return python_command(folder(word(), status_script + workspace_names.PYTHON_SUFFIX))


def queue_show() -> str:
    return powershell_command(folder(word(), check.GATE_QUEUE_SCRIPT), check.SHOW_SWITCH)


def shell_input(command: str) -> dict[str, str]:
    return {claude_code_protocol.COMMAND: command}


def read_input(path: str) -> dict[str, str]:
    return {claude_code_protocol.FILE_PATH: path}


def output_file() -> str:
    return folder(word(), word() + claude_code_protocol.OUTPUT_SUFFIX)


def polled_twice(bench: Bench) -> handle.Session:
    transcript = bench.transcript()
    bench.shell(transcript, measuring())
    bench.shell(transcript, queue_show())
    return transcript


def judged(
    bench: Bench, transcript: handle.Session, tool: str, tool_input: dict[str, str], outputs: list[str] | None
) -> object:
    return check.in_turn_poll(tool, tool_input, transcript, word(), bench.workspace, outputs, cadence=bench.cadence)


def refusal(item: str) -> str:
    return check.IN_TURN_POLL_REASON.format(
        count=check.IN_TURN_POLL_LIMIT, work=check.IN_TURN_POLL_WORK.format(item=item)
    )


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
    assert reason == check.IN_TURN_POLL_REASON.format(count=check.IN_TURN_POLL_LIMIT, work=check.IN_TURN_POLL_NO_WORK)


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
    command = shell_input(measuring())
    assert check.in_turn_poll(claude_code_protocol.POWERSHELL, command, handle.EMPTY, cadence=bench.cadence) is None


def test_control_the_timestamp_a_write_owes_is_no_measuring_call() -> None:
    bench = Bench()
    command = line(check.GET_VERB + check.DATE_NOUN, word())
    assert not check.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(command), [], bench.workspace, cadence=bench.cadence
    )


def test_must_read_each_measuring_command_as_a_measuring_call() -> None:
    bench = Bench()
    slot = powershell_command(folder(word(), check.GATE_SLOT_SCRIPT), check.STATUS_SWITCH)
    assert check.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(slot), [], bench.workspace, cadence=bench.cadence
    )
    assert check.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(queue_show()), [], bench.workspace, cadence=bench.cadence
    )
    assert check.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(status_poll()), [], bench.workspace, cadence=bench.cadence
    )
    test_path = line(check.TEST_PATH, word())
    assert check.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(test_path), [], bench.workspace, cadence=bench.cadence
    )
    measure = line(check.MEASURE_VERB + word(), word())
    assert check.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(measure), [], bench.workspace, cadence=bench.cadence
    )
    tasks = line(check.TASKLIST, word())
    assert check.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(tasks), [], bench.workspace, cadence=bench.cadence
    )


def test_must_read_a_session_script_that_only_measures_as_a_measuring_call() -> None:
    bench = Bench()
    script = bench.script(powershell_script(), measuring(), measuring())
    command = powershell_command(script)
    assert check.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(command), [], bench.workspace, cadence=bench.cadence
    )


@pytest.mark.parametrize("acting_verb", check.ACTING_VERBS)
def test_control_a_session_script_that_acts_is_no_measuring_call(acting_verb: str) -> None:
    bench = Bench()
    acting = line(acting_verb + "-" + word(), word())
    script = bench.script(powershell_script(), measuring(), acting)
    command = powershell_command(script)
    assert not check.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(command), [], bench.workspace, cadence=bench.cadence
    )


@pytest.mark.parametrize("acting_program", check.ACTING_PROGRAMS)
def test_control_a_session_script_that_runs_a_program_is_no_measuring_call(acting_program: str) -> None:
    bench = Bench()
    program = line(acting_program, word())
    script = bench.script(powershell_script(), measuring(), program)
    command = powershell_command(script)
    assert not check.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(command), [], bench.workspace, cadence=bench.cadence
    )


def test_must_ask_nothing_about_whether_a_script_that_measures_nothing_is_committed() -> None:
    bench = Bench()
    command = powershell_command(bench.script(powershell_script(), line(word(), word())))
    check.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(command), [], bench.workspace, cadence=bench.cadence
    )
    assert (bench.asked, bench.git_calls()) == ([], len(bench.asked))


def test_control_a_script_that_only_measures_is_asked_about() -> None:
    bench = Bench()
    script = bench.script(powershell_script(), measuring())
    check.measuring_call(
        claude_code_protocol.POWERSHELL,
        shell_input(powershell_command(script)),
        [],
        bench.workspace,
        cadence=bench.cadence,
    )
    assert script in [asked for asked, _ in bench.asked]


def test_control_a_committed_script_is_no_measuring_call() -> None:
    bench = Bench()
    script = bench.script(powershell_script(), measuring())
    bench.reviewed_paths.add(script)
    command = powershell_command(script)
    assert not check.measuring_call(
        claude_code_protocol.POWERSHELL, shell_input(command), [], bench.workspace, cadence=bench.cadence
    )


@pytest.mark.parametrize("resource_word", check.RESOURCE_WORDS)
@pytest.mark.parametrize("resource_sampler", check.RESOURCE_SAMPLERS)
def test_must_let_a_resource_sample_through_once_the_operator_asked_for_monitoring(
    resource_word: str, resource_sampler: str
) -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    bench.said.append(line(check.MONITOR_WORD, word(), resource_word))
    sample = line(resource_sampler, word())
    assert judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(sample), [output_file()]) is None
    assert bench.spoken_asks == [(transcript, check.MONITOR_WORD, None, False)]


@pytest.mark.parametrize("monitored_resource", check.MONITORED_RESOURCES)
@pytest.mark.parametrize("resource_sampler", check.RESOURCE_SAMPLERS)
def test_must_read_a_resource_named_before_the_monitoring_word_as_the_ask(
    monitored_resource: str, resource_sampler: str
) -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    bench.said.append(line(monitored_resource, word(), check.MONITOR_WORD))
    sample = line(resource_sampler, word())
    assert judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(sample), [output_file()]) is None


@pytest.mark.parametrize("resource_sampler", check.RESOURCE_SAMPLERS)
def test_control_a_resource_sample_nobody_asked_for_is_still_refused(resource_sampler: str) -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    bench.said.append(line(word(), word()))
    sample = line(resource_sampler, word())
    reason = judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(sample), [output_file()])
    assert reason == check.IN_TURN_POLL_REASON.format(count=check.IN_TURN_POLL_LIMIT, work=check.IN_TURN_POLL_NO_WORK)


@pytest.mark.parametrize("resource_word", check.RESOURCE_WORDS)
def test_control_another_measuring_call_is_still_refused_when_monitoring_was_asked(resource_word: str) -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    bench.said.append(line(check.MONITOR_WORD, word(), resource_word))
    reason = judged(bench, transcript, claude_code_protocol.POWERSHELL, shell_input(measuring()), [output_file()])
    assert reason == check.IN_TURN_POLL_REASON.format(count=check.IN_TURN_POLL_LIMIT, work=check.IN_TURN_POLL_NO_WORK)
    assert bench.spoken_asks == []


def test_must_name_the_first_undone_item() -> None:
    bench = Bench()
    transcript = bench.transcript()
    item = word()
    bench.open_item(transcript, word(), done=True)
    bench.open_item(transcript, item)
    assert check.next_open_item(transcript, cadence=bench.cadence) == item


def test_must_quote_an_item_on_one_line_with_its_double_quotes_made_single() -> None:
    bench = Bench()
    transcript = bench.transcript()
    first, second = word(), word()
    bench.open_item(transcript, words.QUOTE + first + words.QUOTE + text_lines.LINE_END + second)
    expected = SINGLE_QUOTE + first + SINGLE_QUOTE + plain_words.SPACE + second
    assert check.next_open_item(transcript, cadence=bench.cadence) == expected


def test_must_cut_an_item_longer_than_the_width_ending_it_with_an_ellipsis() -> None:
    bench = Bench()
    transcript = bench.transcript()
    long = generated.uppercase_token(generated.above(check.NEXT_ITEM_WIDTH))
    bench.open_item(transcript, long)
    expected = long[: check.NEXT_ITEM_WIDTH - len(check.ELLIPSIS)] + check.ELLIPSIS
    assert check.next_open_item(transcript, cadence=bench.cadence) == expected


def test_control_an_item_as_long_as_the_width_is_kept_whole() -> None:
    bench = Bench()
    transcript = bench.transcript()
    item = generated.uppercase_token(check.NEXT_ITEM_WIDTH)
    bench.open_item(transcript, item)
    assert check.next_open_item(transcript, cadence=bench.cadence) == item


def test_control_every_item_done_names_none() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.open_item(transcript, word(), done=True)
    assert check.next_open_item(transcript, cadence=bench.cadence) is None


def test_must_name_a_standing_item_that_waits_on_nothing() -> None:
    bench = Bench()
    transcript = bench.transcript()
    item = word()
    bench.open_item(transcript, word(), done=True)
    bench.standing_item(transcript, item, work_product_closure.OPERATOR_PEER)
    assert check.next_open_item(transcript, cadence=bench.cadence) == item


def test_must_name_an_open_repo_item_before_a_standing_one() -> None:
    bench = Bench()
    transcript = bench.transcript()
    item = word()
    bench.standing_item(transcript, word(), work_product_closure.OPERATOR_PEER)
    bench.open_item(transcript, item)
    assert check.next_open_item(transcript, cadence=bench.cadence) == item


@pytest.mark.parametrize("wait_field", [declaration_fields.AFTER, declaration_fields.PENDING])
def test_control_a_standing_item_that_waits_is_not_work_to_do_now(wait_field: str) -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.standing_item(transcript, word(), work_product_closure.OPERATOR_PEER, **{wait_field: word()})
    assert check.next_open_item(transcript, cadence=bench.cadence) is None


def test_control_a_standing_item_another_session_holds_is_not_work_to_do_now() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.standing_item(transcript, word(), generated.session_id())
    assert check.next_open_item(transcript, cadence=bench.cadence) is None


def test_control_a_done_standing_item_is_not_work_to_do_now() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.standing_item(transcript, word(), work_product_closure.OPERATOR_PEER, **{declaration_fields.DONE: True})
    assert check.next_open_item(transcript, cadence=bench.cadence) is None


def test_control_no_declaration_names_none() -> None:
    bench = Bench()
    assert check.next_open_item(bench.transcript(), cadence=bench.cadence) is None


def test_control_a_declaration_the_cli_did_not_write_names_none() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.open_item(transcript, word())
    reads = copy.replace(bench.cadence.declarations, view=unreadable)
    cadence = copy.replace(bench.cadence, declarations=reads)
    assert check.next_open_item(transcript, cadence=cadence) is None


@pytest.mark.parametrize("status_script", check.STATUS_SCRIPTS)
def test_must_find_the_same_status_poll_with_nothing_between_repeated(status_script: str) -> None:
    bench = Bench()
    transcript = opened(bench)
    poll = status_poll(status_script=status_script)
    bench.shell(transcript, poll)
    assert check.repeated_poll(poll, transcript, word(), cadence=bench.cadence)


def test_must_read_a_poll_respaced_or_recased_as_the_same_poll() -> None:
    bench = Bench()
    transcript = opened(bench)
    poll = status_poll()
    bench.shell(transcript, poll)
    assert check.repeated_poll(
        poll.upper().replace(plain_words.SPACE, plain_words.SPACE + plain_words.SPACE),
        transcript,
        word(),
        cadence=bench.cadence,
    )


def test_must_look_past_a_read_and_another_status_poll_to_the_same_poll() -> None:
    bench = Bench()
    transcript = opened(bench)
    poll = status_poll()
    bench.shell(transcript, poll)
    bench.called(transcript, claude_code_protocol.READ, read_input(folder(word(), word())))
    bench.shell(transcript, status_poll())
    assert check.repeated_poll(poll, transcript, word(), cadence=bench.cadence)


def test_control_a_different_poll_than_the_one_already_run_is_no_repeat() -> None:
    bench = Bench()
    transcript = opened(bench)
    bench.shell(transcript, status_poll())
    assert not check.repeated_poll(status_poll(), transcript, word(), cadence=bench.cadence)


def test_control_an_edit_since_the_last_poll_makes_it_new() -> None:
    bench = Bench()
    transcript = opened(bench)
    poll = status_poll()
    bench.shell(transcript, poll)
    bench.wrote(transcript, folder(word(), word()), word())
    assert not check.repeated_poll(poll, transcript, word(), cadence=bench.cadence)


def test_control_another_command_since_the_last_poll_makes_it_new() -> None:
    bench = Bench()
    transcript = opened(bench)
    poll = status_poll()
    bench.shell(transcript, poll)
    bench.shell(transcript, line(word(), word()))
    assert not check.repeated_poll(poll, transcript, word(), cadence=bench.cadence)


def test_control_an_operator_message_since_the_last_poll_makes_it_new() -> None:
    bench = Bench()
    transcript = opened(bench)
    poll = status_poll()
    bench.shell(transcript, poll)
    bench.spoke(transcript, word())
    assert not check.repeated_poll(poll, transcript, word(), cadence=bench.cadence)


def test_control_a_queued_command_since_the_last_poll_makes_it_new() -> None:
    bench = Bench()
    transcript = opened(bench)
    poll = status_poll()
    bench.shell(transcript, poll)
    bench.queued(transcript)
    assert not check.repeated_poll(poll, transcript, word(), cadence=bench.cadence)


def test_control_the_call_being_judged_is_no_earlier_poll() -> None:
    bench = Bench()
    transcript = opened(bench)
    poll = status_poll()
    call = bench.shell(transcript, poll)
    assert not check.repeated_poll(poll, transcript, call, cadence=bench.cadence)


def test_control_a_command_that_is_no_status_poll_is_never_repeated() -> None:
    bench = Bench()
    transcript = opened(bench)
    command = line(word(), word())
    call = bench.shell(transcript, command)
    assert not check.repeated_poll(command, transcript, call, cadence=bench.cadence)


def test_must_find_a_gate_slot_status_read_with_nothing_between_repeated() -> None:
    bench = Bench()
    transcript = opened(bench)
    poll = powershell_command(folder(word(), check.GATE_SLOT_SCRIPT), check.STATUS_SWITCH)
    bench.shell(transcript, poll)
    assert check.repeated_poll(poll, transcript, word(), cadence=bench.cadence)


@pytest.mark.parametrize("status_script", check.STATUS_SCRIPTS)
def test_control_a_command_naming_a_status_script_as_an_argument_runs_no_poll(status_script: str) -> None:
    bench = Bench()
    transcript = opened(bench)
    command = line(word(), folder(word(), status_script + workspace_names.PYTHON_SUFFIX))
    bench.shell(transcript, command)
    assert not check.repeated_poll(command, transcript, word(), cadence=bench.cadence)


def test_control_a_poll_with_no_transcript_is_never_repeated() -> None:
    bench = Bench()
    assert not check.repeated_poll(status_poll(), handle.EMPTY, word(), cadence=bench.cadence)


def user_record(content: object, meta: bool = False, origin: str | None = None) -> dict[str, object]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.USER,
        claude_code_protocol.IS_META: meta,
        claude_code_protocol.ORIGIN: {claude_code_protocol.ORIGIN_KIND: origin},
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: content},
    }


def typed(text: str) -> dict[str, object]:
    return user_record(text, origin=claude_code_protocol.HUMAN)


def opened(bench: Bench) -> handle.Session:
    transcript = bench.transcript()
    bench.lines.setdefault(transcript, []).append(typed(word()))
    return transcript


def test_must_list_no_activity_from_before_the_newest_input() -> None:
    bench = Bench()
    transcript = opened(bench)
    before, after = folder(word(), word()), folder(word(), word())
    bench.called(transcript, claude_code_protocol.READ, read_input(before))
    bench.lines[transcript].append(typed(word()))
    call = bench.called(transcript, claude_code_protocol.READ, read_input(after))
    assert check.recent_activity(transcript, cadence=bench.cadence) == [
        session.CalledWith(call, claude_code_protocol.READ, read_input(after))
    ]


def test_must_keep_only_the_newest_activity_up_to_its_limit() -> None:
    bench = Bench()
    transcript = opened(bench)
    called = [
        bench.called(transcript, claude_code_protocol.READ, read_input(folder(word(), word())))
        for _ in range(check.RECENT_ACTIVITY_LIMIT + generated.count())
    ]
    found = check.recent_activity(transcript, cadence=bench.cadence)
    assert (len(found), picks.first(found).id) == (check.RECENT_ACTIVITY_LIMIT, picks.last(called))
