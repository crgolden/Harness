import os

from harness.hooks import gate_cadence_check as gate
from harness.hooks import transcript_scan
from harness.shared import claude_code_protocol, claude_temp, messages, pytest_args, utc_marks, workspace_names
from harness.testing import generated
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
        gate.WAIT_REASON, script=os.path.basename(path), call=call, settle_seconds=gate.SETTLE_PAUSE_SECONDS
    )


def matched(*lines: str) -> str:
    wait = gate.wait_call(source(*lines))
    assert wait is not None
    return wait.group(0).strip()


def waits(*lines: str) -> bool:
    return gate.wait_call(source(*lines)) is not None


def work() -> str:
    return line(word(), word())


def variable() -> str:
    return VARIABLE + word()


def pause(seconds: object) -> str:
    return line(gate.POWERSHELL_SLEEPS[0], str(seconds))


def assigned(name: str, value: str) -> str:
    return name + ASSIGN + value


def exit_wait(name: str, suffix: str | None = None) -> str:
    waited = name + DOT + gate.WAIT_FOR_EXIT
    return call(waited if suffix is None else waited + suffix)


def gh_run_watch() -> str:
    return line(gate.GH_CLI, transcript_scan.RUN_WORD, gate.WATCH_WORD, word())


def test_must_find_a_process_wait() -> None:
    assert matched(work(), line(gate.WAIT_PROCESS, word())) == gate.WAIT_PROCESS


def test_must_find_each_handle_wait_with_or_without_its_suffix() -> None:
    handle = generated.one_of(gate.HANDLE_WAITS)
    assert matched(call(handle, word())) == handle
    assert matched(call(handle + gate.HANDLE_WAIT_SUFFIX, word())) == handle + gate.HANDLE_WAIT_SUFFIX


def test_must_find_a_pid_wait() -> None:
    assert matched(call(gate.OS_WAITPID, word())) == gate.OS_WAITPID + OPEN_CALL


def test_must_find_a_process_looked_up_and_waited_on_in_one_line() -> None:
    lookup = line(generated.one_of(gate.PROCESS_LOOKUPS), word())
    assert waits(exit_wait(lookup))


def test_must_find_a_process_looked_up_on_one_line_and_waited_on_the_next() -> None:
    name = variable()
    lookup = assigned(name, line(generated.one_of(gate.PROCESS_LOOKUPS), word()))
    assert matched(lookup, exit_wait(name)) == name + DOT + gate.WAIT_FOR_EXIT + OPEN_CALL


def test_must_find_a_looked_up_process_waited_on_asynchronously() -> None:
    name = variable()
    lookup = assigned(name, line(generated.one_of(gate.PROCESS_LOOKUPS), word()))
    expected = name + DOT + gate.WAIT_FOR_EXIT + gate.ASYNC_SUFFIX + OPEN_CALL
    assert matched(lookup, exit_wait(name, gate.ASYNC_SUFFIX)) == expected


def test_control_a_wait_on_a_process_the_script_started_is_no_wait() -> None:
    name = variable()
    assert not waits(assigned(name, line(gate.START_PROCESS, word())), exit_wait(name))


def test_control_a_lookup_beside_a_started_childs_wait_keys_on_the_waited_name() -> None:
    looked, started = variable(), variable()
    lookup = assigned(looked, line(generated.one_of(gate.PROCESS_LOOKUPS), word()))
    assert not waits(lookup, assigned(started, line(gate.START_PROCESS, word())), exit_wait(started))


def test_control_a_script_that_only_reads_a_process_state_is_no_wait() -> None:
    name = variable()
    lookup = assigned(name, line(generated.one_of(gate.PROCESS_LOOKUPS), word()))
    assert not waits(lookup, name + DOT + word())


def test_must_find_a_ci_run_watch() -> None:
    assert matched(work(), gh_run_watch()) == line(gate.GH_CLI, transcript_scan.RUN_WORD, gate.WATCH_WORD)


def test_must_find_a_pull_request_checks_watch() -> None:
    checks = line(gate.GH_CLI, gate.PR_WORD, gate.CHECKS_WORD, word(), gate.WATCH_OPTION)
    assert matched(checks) == checks


def test_must_find_a_deployment_wait() -> None:
    deployment = line(gate.AZ_CLI, word(), word(), gate.WAIT_WORD)
    assert matched(deployment, line(OPTION + OPTION + word(), word())) == deployment


def test_must_find_a_ci_wait_handed_to_a_launcher_as_an_argument_list() -> None:
    assert waits(launch(quoted(gate.GH_CLI), quoted(transcript_scan.RUN_WORD), quoted(gate.WATCH_WORD)))
    checks = (gate.GH_CLI, gate.PR_WORD, gate.CHECKS_WORD, word(), gate.WATCH_OPTION)
    assert waits(launch(*map(quoted, checks)))


def test_must_judge_a_ci_wait_written_in_a_string_by_its_text() -> None:
    assert waits(call(word(), quoted(gh_run_watch())))


def test_control_one_read_of_a_runs_state_is_no_wait() -> None:
    assert not waits(line(gate.GH_CLI, transcript_scan.RUN_WORD, word(), word()))


def test_control_wait_as_an_arguments_tail_is_no_deployment_wait() -> None:
    assert not waits(line(gate.AZ_CLI, word(), OPTION + OPTION + word() + OPTION + gate.WAIT_WORD))


def test_must_find_a_sleep_in_each_kind_of_loop() -> None:
    statement = line(generated.one_of(gate.LOOP_STATEMENTS), OPEN_CALL + variable() + CLOSE_CALL, BLOCK_OPEN)
    head = call(generated.one_of(gate.LOOP_HEADS), variable()) + BLOCK_OPEN
    block = line(gate.DO_WORD, BLOCK_OPEN)
    assert matched(statement, pause(1), BLOCK_CLOSE) == gate.POWERSHELL_SLEEPS[0]
    assert matched(head, pause(1), BLOCK_CLOSE) == gate.POWERSHELL_SLEEPS[0]
    assert matched(block, pause(1), BLOCK_CLOSE) == gate.POWERSHELL_SLEEPS[0]


def test_must_find_two_short_pauses_a_wait() -> None:
    assert waits(work(), pause(1), work(), pause(1))


def test_must_find_a_short_pause_beside_watched_state_a_wait() -> None:
    assert waits(line(word(), generated.one_of(gate.WATCHED_STATE_WORDS)), pause(1), work())
    assert waits(line(word(), word() + claude_code_protocol.OUTPUT_SUFFIX), pause(1), work())
    assert waits(line(word(), pytest_args.TEST_PREFIX + word() + workspace_names.PYTHON_SUFFIX), pause(1), work())


def test_must_find_a_short_pause_beside_a_gate_queue_under_any_state_root_a_wait() -> None:
    queue = os.path.join(word(), word(), claude_temp.GATE_QUEUE_RECORD)
    assert waits(line(word(), queue), pause(1), work())


def test_control_one_pause_as_long_as_the_settle_bound_beside_work_is_no_wait() -> None:
    assert not waits(work(), pause(gate.SETTLE_PAUSE_SECONDS), work())


def test_must_find_a_pause_past_the_settle_bound_a_wait() -> None:
    assert waits(work(), pause(gate.SETTLE_PAUSE_SECONDS + 1), work())


def test_must_find_a_pause_whose_length_is_read_at_run_time_a_wait() -> None:
    assert waits(work(), line(gate.POWERSHELL_SLEEPS[0], variable()), work())


def test_must_find_a_script_whose_only_work_is_one_pause_a_wait() -> None:
    assert waits(import_line(word()), call(gate.PYTHON_SLEEPS[0], str(1)))


def test_must_read_a_pause_in_milliseconds_by_its_unit() -> None:
    milliseconds = OPTION + generated.one_of(gate.MILLISECOND_UNITS)
    within = line(gate.POWERSHELL_SLEEPS[0], milliseconds, str(utc_marks.MILLISECONDS_PER_SECOND))
    past = line(
        gate.POWERSHELL_SLEEPS[0],
        milliseconds,
        str((gate.SETTLE_PAUSE_SECONDS + 1) * utc_marks.MILLISECONDS_PER_SECOND),
    )
    assert not waits(work(), within, work())
    assert waits(work(), past, work())


def test_control_a_pause_given_in_seconds_by_its_unit_is_no_wait() -> None:
    seconds = OPTION + generated.one_of(gate.SECOND_UNITS)
    assert not waits(work(), line(gate.POWERSHELL_SLEEPS[0], seconds, str(1)), work())


def test_control_a_short_python_pause_between_two_commands_is_no_wait() -> None:
    assert not waits(work(), call(gate.PYTHON_SLEEPS[0], str(1)), work())


def test_must_find_a_shell_sleep_past_the_settle_bound_a_wait() -> None:
    assert waits(work(), line(gate.SHELL_SLEEP, str(gate.SETTLE_PAUSE_SECONDS + 1)), work())
    assert waits(work(), call(gate.SHELL_SLEEP, variable()), work())


def test_must_find_a_timeout_with_nothing_else_to_do_a_wait() -> None:
    assert matched(line(gate.TIMEOUT_COMMAND, gate.TIMEOUT_SWITCH, str(1))) == line(
        gate.TIMEOUT_COMMAND, gate.TIMEOUT_SWITCH
    )


def test_must_find_a_ping_used_as_a_timer_a_wait() -> None:
    timer = line(gate.PING_COMMAND, generated.one_of(gate.PING_COUNTS), str(gate.SETTLE_PAUSE_SECONDS + 1), word())
    assert waits(work(), timer, work())


def test_must_find_every_sleep_whose_length_is_read_at_run_time() -> None:
    owner, member = generated.one_of(gate.STATIC_SLEEPS)
    static = OPEN_LIST + owner + CLOSE_LIST + STATIC_MEMBER + call(member, variable())
    assert waits(work(), static, work())
    assert waits(work(), call(gate.THREAD_SLEEP, variable()), work())
    assert waits(work(), line(generated.one_of(gate.POWERSHELL_SLEEPS), variable()), work())
    assert waits(work(), call(generated.one_of(gate.PYTHON_SLEEPS), variable()), work())


def test_control_a_script_with_no_sleep_is_no_wait() -> None:
    assert not waits(work(), work())


def test_must_refuse_a_session_script_that_waits_naming_the_wait() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), work(), line(gate.WAIT_PROCESS, word()))
    reason = gate.script_abuse(powershell_command(path), bench.workspace, cadence=bench.cadence)
    assert reason == waited(path, gate.WAIT_PROCESS)


def test_control_a_reviewed_script_that_waits_is_its_own_repos_judgment() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), work(), line(gate.WAIT_PROCESS, word()))
    bench.reviewed_paths.add(path)
    assert gate.script_abuse(powershell_command(path), bench.workspace, cadence=bench.cadence) is None


def test_control_a_wait_named_only_in_a_comment_is_stripped_before_the_script_is_judged() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), work(), line(COMMENT, gh_run_watch()))
    assert gate.script_abuse(powershell_command(path), bench.workspace, cadence=bench.cadence) is None


def test_control_a_one_shot_read_of_a_finished_tasks_output_is_no_wait() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), line(word(), word() + claude_code_protocol.OUTPUT_SUFFIX))
    assert gate.script_abuse(powershell_command(path), bench.workspace, cadence=bench.cadence) is None


def test_must_refuse_a_bare_command_that_blocks_on_a_ci_run() -> None:
    bench = Bench()
    watch = line(gate.GH_CLI, transcript_scan.RUN_WORD, gate.WATCH_WORD)
    reason = gate.script_abuse(line(watch, word()), bench.workspace, cadence=bench.cadence)
    assert reason == gate.COMMAND_WAIT_REASON.format(call=watch)


def test_must_refuse_a_bare_command_that_blocks_on_a_deployment() -> None:
    bench = Bench()
    deployment = line(gate.AZ_CLI, word(), gate.WAIT_WORD)
    reason = gate.script_abuse(deployment, bench.workspace, cadence=bench.cadence)
    assert reason == gate.COMMAND_WAIT_REASON.format(call=deployment)


def test_must_refuse_a_bare_ci_run_watch_through_its_executable_name() -> None:
    bench = Bench()
    watch = line(gate.GH_CLI + gate.EXE_SUFFIX, transcript_scan.RUN_WORD, gate.WATCH_WORD)
    reason = gate.script_abuse(line(watch, word()), bench.workspace, cadence=bench.cadence)
    assert reason == gate.COMMAND_WAIT_REASON.format(call=watch)


def test_must_refuse_a_bare_pull_request_checks_watch() -> None:
    bench = Bench()
    checks = line(gate.GH_CLI, gate.PR_WORD, gate.CHECKS_WORD, word(), gate.WATCH_OPTION)
    reason = gate.script_abuse(checks, bench.workspace, cadence=bench.cadence)
    assert reason == gate.COMMAND_WAIT_REASON.format(call=checks)


def test_control_bare_pull_request_checks_without_watch_reads_once() -> None:
    bench = Bench()
    checks = line(gate.GH_CLI, gate.PR_WORD, gate.CHECKS_WORD, word())
    assert gate.script_abuse(checks, bench.workspace, cadence=bench.cadence) is None


def test_must_refuse_a_bare_ci_run_watch_behind_the_call_operator() -> None:
    bench = Bench()
    watch = line(gate.CALL_OPERATOR, gate.GH_CLI, transcript_scan.RUN_WORD, gate.WATCH_WORD)
    reason = gate.script_abuse(line(watch, word()), bench.workspace, cadence=bench.cadence)
    assert reason == gate.COMMAND_WAIT_REASON.format(call=watch)


def test_must_refuse_a_bare_ci_run_watch_through_a_quoted_full_path() -> None:
    bench = Bench()
    watch = line(quoted(folder(word(), gate.GH_CLI + gate.EXE_SUFFIX)), transcript_scan.RUN_WORD, gate.WATCH_WORD)
    reason = gate.script_abuse(line(watch, word()), bench.workspace, cadence=bench.cadence)
    assert reason == gate.COMMAND_WAIT_REASON.format(call=watch)


def test_must_refuse_a_bare_ci_run_watch_handed_to_the_command_shell() -> None:
    bench = Bench()
    watch = line(gate.CMD_SHELL, gate.CMD_RUN_SWITCH, gate.GH_CLI, transcript_scan.RUN_WORD, gate.WATCH_WORD)
    reason = gate.script_abuse(line(watch, word()), bench.workspace, cadence=bench.cadence)
    assert reason == gate.COMMAND_WAIT_REASON.format(call=watch)


def test_control_a_ci_wait_inside_a_comment_block_is_stripped_before_the_script_is_judged() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), COMMENT_BLOCK_OPEN, gh_run_watch(), COMMENT_BLOCK_CLOSE, work())
    assert gate.script_abuse(powershell_command(path), bench.workspace, cadence=bench.cadence) is None


def test_must_judge_a_ci_wait_inside_a_here_string_since_it_is_no_comment() -> None:
    bench = Bench()
    opening = variable() + ASSIGN + HERE_STRING_OPEN
    path = bench.script(powershell_script(), opening, gh_run_watch(), HERE_STRING_CLOSE, work())
    reason = gate.script_abuse(powershell_command(path), bench.workspace, cadence=bench.cadence)
    watch = line(gate.GH_CLI, transcript_scan.RUN_WORD, gate.WATCH_WORD)
    assert reason == waited(path, watch)


def test_control_a_command_that_only_mentions_a_ci_wait_in_its_text_runs_none() -> None:
    bench = Bench()
    assert gate.script_abuse(line(word(), quoted(gh_run_watch())), bench.workspace, cadence=bench.cadence) is None
