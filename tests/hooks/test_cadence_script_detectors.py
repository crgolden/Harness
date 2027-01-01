import os

import pytest

from harness.hooks import browser_wait, command_history
from harness.hooks import gate_cadence_check as check
from harness.shared import claude_code_protocol, claude_temp, messages, pytest_args, utc_marks, workspace_names
from harness.testing import generated
from tests import picks
from tests.hooks.cadence_bench import (
    ASSIGN,
    CLOSE_CALL,
    CLOSE_LIST,
    DOT,
    OPEN_CALL,
    OPEN_LIST,
    VARIABLE,
    Bench,
    call,
    import_line,
    launch,
    powershell_command,
    powershell_script,
    source,
)
from tests.words import folder, line, quoted, word

STATIC_MEMBER = "::"
BLOCK_OPEN = "{"
BLOCK_CLOSE = "}"
COMMENT = "#"
COMMENT_BLOCK_OPEN = "<#"
COMMENT_BLOCK_CLOSE = "#>"
HERE_STRING_OPEN = "@'"
HERE_STRING_CLOSE = "'@"
OPTION = "-"


def waited(path: str, call: str) -> messages.Text:
    return messages.text(
        check.WAIT_REASON, script=os.path.basename(path), call=call, settle_seconds=browser_wait.SETTLE_PAUSE_SECONDS
    )


def matched(*lines: str) -> str:
    wait = check.wait_call(source(*lines))
    assert wait is not None
    return wait.group().strip()


def waits(*lines: str) -> bool:
    return check.wait_call(source(*lines)) is not None


def work() -> str:
    return line(word(), word())


def variable() -> str:
    return VARIABLE + word()


def pause(seconds: object) -> str:
    return line(picks.first(check.POWERSHELL_SLEEPS), str(seconds))


def settling() -> int:
    return generated.at_most(browser_wait.SETTLE_PAUSE_SECONDS)


def past_settling() -> int:
    return generated.above(browser_wait.SETTLE_PAUSE_SECONDS)


def assigned(name: str, value: str) -> str:
    return name + ASSIGN + value


def exit_wait(name: str, suffix: str | None = None) -> str:
    waited = name + DOT + check.WAIT_FOR_EXIT
    return call(waited if suffix is None else waited + suffix)


def gh_run_watch() -> str:
    return line(check.GH_CLI, command_history.RUN_WORD, check.WATCH_WORD, word())


def test_must_find_a_process_wait() -> None:
    assert matched(work(), line(check.WAIT_PROCESS, word())) == check.WAIT_PROCESS


@pytest.mark.parametrize("handle_wait", check.HANDLE_WAITS)
def test_must_find_each_handle_wait_with_or_without_its_suffix(handle_wait: str) -> None:
    handle = handle_wait
    assert matched(call(handle, word())) == handle
    assert matched(call(handle + check.HANDLE_WAIT_SUFFIX, word())) == handle + check.HANDLE_WAIT_SUFFIX


def test_must_find_a_pid_wait() -> None:
    assert matched(call(check.OS_WAITPID, word())) == check.OS_WAITPID + OPEN_CALL


@pytest.mark.parametrize("process_lookup", check.PROCESS_LOOKUPS)
def test_must_find_a_process_looked_up_and_waited_on_in_one_line(process_lookup: str) -> None:
    lookup = line(process_lookup, word())
    assert waits(exit_wait(lookup))


@pytest.mark.parametrize("process_lookup", check.PROCESS_LOOKUPS)
def test_must_find_a_process_looked_up_on_one_line_and_waited_on_the_next(process_lookup: str) -> None:
    name = variable()
    lookup = assigned(name, line(process_lookup, word()))
    assert matched(lookup, exit_wait(name)) == name + DOT + check.WAIT_FOR_EXIT + OPEN_CALL


@pytest.mark.parametrize("process_lookup", check.PROCESS_LOOKUPS)
def test_must_find_a_looked_up_process_waited_on_asynchronously(process_lookup: str) -> None:
    name = variable()
    lookup = assigned(name, line(process_lookup, word()))
    expected = name + DOT + check.WAIT_FOR_EXIT + check.ASYNC_SUFFIX + OPEN_CALL
    assert matched(lookup, exit_wait(name, check.ASYNC_SUFFIX)) == expected


def test_control_a_wait_on_a_process_the_script_started_is_no_wait() -> None:
    name = variable()
    assert not waits(assigned(name, line(check.START_PROCESS, word())), exit_wait(name))


@pytest.mark.parametrize("process_lookup", check.PROCESS_LOOKUPS)
def test_control_a_lookup_beside_a_started_childs_wait_keys_on_the_waited_name(process_lookup: str) -> None:
    looked, started = variable(), variable()
    lookup = assigned(looked, line(process_lookup, word()))
    assert not waits(lookup, assigned(started, line(check.START_PROCESS, word())), exit_wait(started))


@pytest.mark.parametrize("process_lookup", check.PROCESS_LOOKUPS)
def test_control_a_script_that_only_reads_a_process_state_is_no_wait(process_lookup: str) -> None:
    name = variable()
    lookup = assigned(name, line(process_lookup, word()))
    assert not waits(lookup, name + DOT + word())


def test_must_find_a_ci_run_watch() -> None:
    assert matched(work(), gh_run_watch()) == line(check.GH_CLI, command_history.RUN_WORD, check.WATCH_WORD)


def test_must_find_a_pull_request_checks_watch() -> None:
    checks = line(check.GH_CLI, check.PR_WORD, check.CHECKS_WORD, word(), check.WATCH_OPTION)
    assert matched(checks) == checks


def test_must_find_a_deployment_wait() -> None:
    deployment = line(check.AZ_CLI, word(), word(), check.WAIT_WORD)
    assert matched(deployment, line(OPTION + OPTION + word(), word())) == deployment


def test_must_find_a_ci_wait_handed_to_a_launcher_as_an_argument_list() -> None:
    assert waits(launch(quoted(check.GH_CLI), quoted(command_history.RUN_WORD), quoted(check.WATCH_WORD)))
    checks = (check.GH_CLI, check.PR_WORD, check.CHECKS_WORD, word(), check.WATCH_OPTION)
    assert waits(launch(*map(quoted, checks)))


def test_must_judge_a_ci_wait_written_in_a_string_by_its_text() -> None:
    assert waits(call(word(), quoted(gh_run_watch())))


def test_control_one_read_of_a_runs_state_is_no_wait() -> None:
    assert not waits(line(check.GH_CLI, command_history.RUN_WORD, word(), word()))


def test_control_wait_as_an_arguments_tail_is_no_deployment_wait() -> None:
    assert not waits(line(check.AZ_CLI, word(), OPTION + OPTION + word() + OPTION + check.WAIT_WORD))


@pytest.mark.parametrize("loop_statement", check.LOOP_STATEMENTS)
@pytest.mark.parametrize("loop_head", check.LOOP_HEADS)
def test_must_find_a_sleep_in_each_kind_of_loop(loop_statement: str, loop_head: str) -> None:
    statement = line(loop_statement, OPEN_CALL + variable() + CLOSE_CALL, BLOCK_OPEN)
    head = call(loop_head, variable()) + BLOCK_OPEN
    block = line(check.DO_WORD, BLOCK_OPEN)
    assert matched(statement, pause(settling()), BLOCK_CLOSE) == picks.first(check.POWERSHELL_SLEEPS)
    assert matched(head, pause(settling()), BLOCK_CLOSE) == picks.first(check.POWERSHELL_SLEEPS)
    assert matched(block, pause(settling()), BLOCK_CLOSE) == picks.first(check.POWERSHELL_SLEEPS)


def test_must_find_two_short_pauses_a_wait() -> None:
    assert waits(work(), pause(settling()), work(), pause(settling()))


@pytest.mark.parametrize("watched_state_word", check.WATCHED_STATE_WORDS)
def test_must_find_a_short_pause_beside_watched_state_a_wait(watched_state_word: str) -> None:
    assert waits(line(word(), watched_state_word), pause(settling()), work())
    assert waits(line(word(), word() + claude_code_protocol.OUTPUT_SUFFIX), pause(settling()), work())
    assert waits(
        line(word(), pytest_args.TEST_PREFIX + word() + workspace_names.PYTHON_SUFFIX), pause(settling()), work()
    )


def test_must_find_a_short_pause_beside_a_gate_queue_under_any_state_root_a_wait() -> None:
    queue = os.path.join(word(), word(), claude_temp.GATE_QUEUE_RECORD)
    assert waits(line(word(), queue), pause(settling()), work())


def test_control_one_pause_as_long_as_the_settle_bound_beside_work_is_no_wait() -> None:
    assert not waits(work(), pause(browser_wait.SETTLE_PAUSE_SECONDS), work())


def test_must_find_a_pause_past_the_settle_bound_a_wait() -> None:
    assert waits(work(), pause(past_settling()), work())


def test_must_find_a_pause_whose_length_is_read_at_run_time_a_wait() -> None:
    assert waits(work(), line(picks.first(check.POWERSHELL_SLEEPS), variable()), work())


def test_must_find_a_script_whose_only_work_is_one_pause_a_wait() -> None:
    assert waits(import_line(word()), call(picks.first(check.PYTHON_SLEEPS), str(settling())))


@pytest.mark.parametrize("millisecond_unit", check.MILLISECOND_UNITS)
def test_must_read_a_pause_in_milliseconds_by_its_unit(millisecond_unit: str) -> None:
    milliseconds = OPTION + millisecond_unit
    within = line(picks.first(check.POWERSHELL_SLEEPS), milliseconds, str(utc_marks.MILLISECONDS_PER_SECOND))
    past = line(
        picks.first(check.POWERSHELL_SLEEPS),
        milliseconds,
        str(past_settling() * utc_marks.MILLISECONDS_PER_SECOND),
    )
    assert not waits(work(), within, work())
    assert waits(work(), past, work())


@pytest.mark.parametrize("second_unit", check.SECOND_UNITS)
def test_control_a_pause_given_in_seconds_by_its_unit_is_no_wait(second_unit: str) -> None:
    seconds = OPTION + second_unit
    assert not waits(work(), line(picks.first(check.POWERSHELL_SLEEPS), seconds, str(settling())), work())


def test_control_a_short_python_pause_between_two_commands_is_no_wait() -> None:
    assert not waits(work(), call(picks.first(check.PYTHON_SLEEPS), str(settling())), work())


def test_must_find_a_shell_sleep_past_the_settle_bound_a_wait() -> None:
    assert waits(work(), line(check.SHELL_SLEEP, str(past_settling())), work())
    assert waits(work(), call(check.SHELL_SLEEP, variable()), work())


def test_must_find_a_timeout_with_nothing_else_to_do_a_wait() -> None:
    assert matched(line(check.TIMEOUT_COMMAND, check.TIMEOUT_SWITCH, str(generated.number()))) == line(
        check.TIMEOUT_COMMAND, check.TIMEOUT_SWITCH
    )


@pytest.mark.parametrize("ping_count", check.PING_COUNTS)
def test_must_find_a_ping_used_as_a_timer_a_wait(ping_count: str) -> None:
    timer = line(check.PING_COMMAND, ping_count, str(past_settling()), word())
    assert waits(work(), timer, work())


@pytest.mark.parametrize("static_sleep", check.STATIC_SLEEPS)
@pytest.mark.parametrize("powershell_sleep", check.POWERSHELL_SLEEPS)
@pytest.mark.parametrize("python_sleep", check.PYTHON_SLEEPS)
def test_must_find_every_sleep_whose_length_is_read_at_run_time(
    static_sleep: tuple[str, ...], powershell_sleep: str, python_sleep: str
) -> None:
    owner, member = static_sleep
    static = OPEN_LIST + owner + CLOSE_LIST + STATIC_MEMBER + call(member, variable())
    assert waits(work(), static, work())
    assert waits(work(), call(check.THREAD_SLEEP, variable()), work())
    assert waits(work(), line(powershell_sleep, variable()), work())
    assert waits(work(), call(python_sleep, variable()), work())


def test_control_a_script_with_no_sleep_is_no_wait() -> None:
    assert not waits(work(), work())


def test_must_refuse_a_session_script_that_waits_naming_the_wait() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), work(), line(check.WAIT_PROCESS, word()))
    reason = check.script_abuse(powershell_command(path), bench.workspace, cadence=bench.cadence)
    assert reason == waited(path, check.WAIT_PROCESS)


def test_control_a_reviewed_script_that_waits_is_its_own_repos_judgment() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), work(), line(check.WAIT_PROCESS, word()))
    bench.reviewed_paths.add(path)
    assert check.script_abuse(powershell_command(path), bench.workspace, cadence=bench.cadence) is None


def test_control_a_wait_named_only_in_a_comment_is_stripped_before_the_script_is_judged() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), work(), line(COMMENT, gh_run_watch()))
    assert check.script_abuse(powershell_command(path), bench.workspace, cadence=bench.cadence) is None


def test_control_a_one_shot_read_of_a_finished_tasks_output_is_no_wait() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), line(word(), word() + claude_code_protocol.OUTPUT_SUFFIX))
    assert check.script_abuse(powershell_command(path), bench.workspace, cadence=bench.cadence) is None


def test_must_refuse_a_bare_command_that_blocks_on_a_ci_run() -> None:
    bench = Bench()
    watch = line(check.GH_CLI, command_history.RUN_WORD, check.WATCH_WORD)
    reason = check.script_abuse(line(watch, word()), bench.workspace, cadence=bench.cadence)
    assert reason == check.COMMAND_WAIT_REASON.format(call=watch)


def test_must_refuse_a_bare_command_that_blocks_on_a_deployment() -> None:
    bench = Bench()
    deployment = line(check.AZ_CLI, word(), check.WAIT_WORD)
    reason = check.script_abuse(deployment, bench.workspace, cadence=bench.cadence)
    assert reason == check.COMMAND_WAIT_REASON.format(call=deployment)


def test_must_refuse_a_bare_ci_run_watch_through_its_executable_name() -> None:
    bench = Bench()
    watch = line(check.GH_CLI + check.EXE_SUFFIX, command_history.RUN_WORD, check.WATCH_WORD)
    reason = check.script_abuse(line(watch, word()), bench.workspace, cadence=bench.cadence)
    assert reason == check.COMMAND_WAIT_REASON.format(call=watch)


def test_must_refuse_a_bare_pull_request_checks_watch() -> None:
    bench = Bench()
    checks = line(check.GH_CLI, check.PR_WORD, check.CHECKS_WORD, word(), check.WATCH_OPTION)
    reason = check.script_abuse(checks, bench.workspace, cadence=bench.cadence)
    assert reason == check.COMMAND_WAIT_REASON.format(call=checks)


def test_control_bare_pull_request_checks_without_watch_reads_once() -> None:
    bench = Bench()
    checks = line(check.GH_CLI, check.PR_WORD, check.CHECKS_WORD, word())
    assert check.script_abuse(checks, bench.workspace, cadence=bench.cadence) is None


def test_must_refuse_a_bare_ci_run_watch_behind_the_call_operator() -> None:
    bench = Bench()
    watch = line(check.CALL_OPERATOR, check.GH_CLI, command_history.RUN_WORD, check.WATCH_WORD)
    reason = check.script_abuse(line(watch, word()), bench.workspace, cadence=bench.cadence)
    assert reason == check.COMMAND_WAIT_REASON.format(call=watch)


def test_must_refuse_a_bare_ci_run_watch_through_a_quoted_full_path() -> None:
    bench = Bench()
    watch = line(quoted(folder(word(), check.GH_CLI + check.EXE_SUFFIX)), command_history.RUN_WORD, check.WATCH_WORD)
    reason = check.script_abuse(line(watch, word()), bench.workspace, cadence=bench.cadence)
    assert reason == check.COMMAND_WAIT_REASON.format(call=watch)


def test_must_refuse_a_bare_ci_run_watch_handed_to_the_command_shell() -> None:
    bench = Bench()
    watch = line(check.CMD_SHELL, check.CMD_RUN_SWITCH, check.GH_CLI, command_history.RUN_WORD, check.WATCH_WORD)
    reason = check.script_abuse(line(watch, word()), bench.workspace, cadence=bench.cadence)
    assert reason == check.COMMAND_WAIT_REASON.format(call=watch)


def test_control_a_ci_wait_inside_a_comment_block_is_stripped_before_the_script_is_judged() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), COMMENT_BLOCK_OPEN, gh_run_watch(), COMMENT_BLOCK_CLOSE, work())
    assert check.script_abuse(powershell_command(path), bench.workspace, cadence=bench.cadence) is None


def test_must_judge_a_ci_wait_inside_a_here_string_since_it_is_no_comment() -> None:
    bench = Bench()
    opening = variable() + ASSIGN + HERE_STRING_OPEN
    path = bench.script(powershell_script(), opening, gh_run_watch(), HERE_STRING_CLOSE, work())
    reason = check.script_abuse(powershell_command(path), bench.workspace, cadence=bench.cadence)
    watch = line(check.GH_CLI, command_history.RUN_WORD, check.WATCH_WORD)
    assert reason == waited(path, watch)


def test_control_a_command_that_only_mentions_a_ci_wait_in_its_text_runs_none() -> None:
    bench = Bench()
    assert check.script_abuse(line(word(), quoted(gh_run_watch())), bench.workspace, cadence=bench.cadence) is None
