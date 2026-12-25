import os
from datetime import UTC, datetime

from harness.hooks import command_history
from harness.hooks import gate_cadence_check as check
from harness.shared import exit_codes
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.hooks.cadence_bench import Bench, CountingFiles, launched
from tests.words import folder, word


def iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def launch(command: str, at: float, stopped: bool = False) -> dict[str, object]:
    return {**launched(generated.hex_token(), command, iso(at)), command_history.STOPPED: stopped}


def later(seconds: float) -> float:
    return seconds + generated.number()


class OperatorTimes:
    def __init__(self, *times: float) -> None:
        self.times = list(times)
        self.asks: list[float] = []

    def __call__(self, at: float) -> bool:
        self.asks.append(at)
        return any(moment > at for moment in self.times)


def planted(bench: Bench, *edits: check.Edit) -> handle.Session:
    transcript = bench.transcript()
    for at, target in edits:
        bench.edit(transcript, iso(at), target)
    return transcript


def checkout_gate(bench: Bench) -> tuple[str, str]:
    command, checkout = bench.workspace_gate(generated.repo_name())
    bench.repo(checkout)
    return command, checkout


def finished(bench: Bench, checkout: str, started: float) -> None:
    bench.record(checkout, {check.STARTED_AT: iso(started), check.COMPLETED_AT: iso(later(started))})


def test_must_ask_before_repeating_a_gate_that_ran_on_the_unchanged_tree() -> None:
    bench = Bench()
    command, checkout = checkout_gate(bench)
    launched = generated.number()
    finished(bench, checkout, later(launched))
    assert check.rerun_decision(
        command, bench.workspace, [launch(command, launched)], planted(bench), cadence=bench.cadence
    ) == (
        check.ASK,
        check.GATE_PROTOCOL_ASK_HEAD + check.UNCHANGED_REASON.format(timestamp=check.launch_moment(launched)),
    )


def test_must_ask_before_repeating_a_launch_when_no_record_says_whether_it_ran() -> None:
    bench = Bench()
    command, _ = checkout_gate(bench)
    launched = generated.number()
    assert check.rerun_decision(
        command, bench.workspace, [launch(command, launched)], planted(bench), cadence=bench.cadence
    ) == (
        check.ASK,
        check.GATE_PROTOCOL_ASK_HEAD + check.UNCHANGED_REASON.format(timestamp=check.launch_moment(launched)),
    )


def test_must_name_the_newest_launch_of_the_checkout_in_the_ask() -> None:
    bench = Bench()
    command, _ = checkout_gate(bench)
    first = generated.number()
    second = later(first)
    prior = [launch(command, second), launch(command, first)]
    assert check.rerun_decision(command, bench.workspace, prior, planted(bench), cadence=bench.cadence) == (
        check.ASK,
        check.GATE_PROTOCOL_ASK_HEAD + check.UNCHANGED_REASON.format(timestamp=check.launch_moment(second)),
    )


def test_control_a_launch_that_never_took_the_gate_slot_is_no_gate_to_repeat() -> None:
    bench = Bench()
    command, checkout = checkout_gate(bench)
    started = generated.number()
    finished(bench, checkout, started)
    prior = [launch(command, later(started))]
    assert (
        picks.first(check.rerun_decision(command, bench.workspace, prior, planted(bench), cadence=bench.cadence))
        == check.DEFER
    )


def test_control_a_gate_that_started_and_never_finished_is_finished_by_a_launch() -> None:
    bench = Bench()
    command, checkout = checkout_gate(bench)
    launched = generated.number()
    bench.record(checkout, {check.STARTED_AT: iso(later(launched))})
    assert check.rerun_decision(
        command, bench.workspace, [launch(command, launched)], planted(bench), cadence=bench.cadence
    ) == (
        check.DEFER,
        None,
    )


def test_control_an_edit_in_the_checkout_after_the_last_gate_lets_it_run() -> None:
    bench = Bench()
    command, checkout = checkout_gate(bench)
    launched = generated.number()
    edits = planted(bench, (later(launched), os.path.join(checkout, word())))
    assert picks.first(
        check.rerun_decision(command, bench.workspace, [launch(command, launched)], edits, cadence=bench.cadence)
    ) == (check.DEFER)


def test_must_ask_when_the_only_later_edit_is_outside_the_checkout() -> None:
    bench = Bench()
    command, _ = checkout_gate(bench)
    launched = generated.number()
    edits = planted(bench, (later(launched), folder(word(), word())))
    assert picks.first(
        check.rerun_decision(command, bench.workspace, [launch(command, launched)], edits, cadence=bench.cadence)
    ) == (check.ASK)


def test_control_an_edit_outside_an_unchanged_checkout_is_resolved_before_the_ask() -> None:
    files = CountingFiles()
    bench = Bench(files)
    command, _ = checkout_gate(bench)
    launched = generated.number()
    outside = folder(word(), word())
    edits = planted(bench, (later(launched), outside))
    decided = check.rerun_decision(command, bench.workspace, [launch(command, launched)], edits, cadence=bench.cadence)
    assert (picks.first(decided), outside in files.resolutions) == (check.ASK, True)


def test_must_settle_on_a_newer_commit_without_resolving_the_later_edits() -> None:
    files = CountingFiles()
    bench = Bench(files)
    command, _ = checkout_gate(bench)
    launched = generated.number()
    outside = folder(word(), word())
    edits = planted(bench, (later(launched), outside))
    bench.replies[check.LOG] = (exit_codes.SUCCEEDED, str(int(later(launched))))
    decided = check.rerun_decision(command, bench.workspace, [launch(command, launched)], edits, cadence=bench.cadence)
    assert (picks.first(decided), outside in files.resolutions) == (check.DEFER, False)


def test_must_settle_on_an_edit_spelled_in_the_checkout_without_resolving_the_others() -> None:
    files = CountingFiles()
    bench = Bench(files)
    command, checkout = checkout_gate(bench)
    launched = generated.number()
    outside = folder(word(), word())
    edits = planted(bench, (later(launched), outside), (later(launched), os.path.join(checkout, word())))
    decided = check.rerun_decision(command, bench.workspace, [launch(command, launched)], edits, cadence=bench.cadence)
    assert (picks.first(decided), outside in files.resolutions) == (check.DEFER, False)


def test_control_an_edit_naming_no_absolute_path_after_the_last_gate_lets_it_run() -> None:
    bench = Bench()
    command, _ = checkout_gate(bench)
    launched = generated.number()
    edits = planted(bench, (later(launched), word()))
    assert picks.first(
        check.rerun_decision(command, bench.workspace, [launch(command, launched)], edits, cadence=bench.cadence)
    ) == (check.DEFER)


def test_control_an_edit_naming_no_path_after_the_last_gate_lets_it_run() -> None:
    bench = Bench()
    command, _ = checkout_gate(bench)
    launched = generated.number()
    edits = planted(bench, (later(launched), None))
    assert picks.first(
        check.rerun_decision(command, bench.workspace, [launch(command, launched)], edits, cadence=bench.cadence)
    ) == (check.DEFER)


def test_control_an_edit_before_the_last_hook_changes_nothing() -> None:
    bench = Bench()
    command, checkout = checkout_gate(bench)
    edited = generated.number()
    prior = [launch(command, later(edited))]
    edits = planted(bench, (edited, os.path.join(checkout, word())))
    assert picks.first(check.rerun_decision(command, bench.workspace, prior, edits, cadence=bench.cadence)) == check.ASK


def test_control_a_head_git_committed_after_the_last_gate_lets_it_run() -> None:
    bench = Bench()
    command, _ = checkout_gate(bench)
    launched = generated.number()
    bench.replies[check.LOG] = (exit_codes.SUCCEEDED, str(int(later(launched))))
    assert picks.first(
        check.rerun_decision(
            command, bench.workspace, [launch(command, launched)], planted(bench), cadence=bench.cadence
        )
    ) == (check.DEFER)


def test_control_an_operator_message_after_the_last_gate_lets_it_run() -> None:
    bench = Bench()
    command, _ = checkout_gate(bench)
    launched = generated.number()
    prior = [launch(command, launched)]
    assert (
        picks.first(
            check.rerun_decision(
                command, bench.workspace, prior, planted(bench), OperatorTimes(later(launched)), cadence=bench.cadence
            )
        )
        == check.DEFER
    )


def test_must_not_read_the_operator_times_when_an_edit_after_the_last_launch_lets_it_run() -> None:
    bench = Bench()
    command, checkout = checkout_gate(bench)
    launched = generated.number()
    edits = planted(bench, (later(launched), os.path.join(checkout, word())))
    times = OperatorTimes(later(launched))
    decided = check.rerun_decision(
        command, bench.workspace, [launch(command, launched)], edits, times, cadence=bench.cadence
    )
    assert (picks.first(decided), times.asks) == (check.DEFER, [])


def test_control_an_unchanged_tree_reads_the_operator_times_once() -> None:
    bench = Bench()
    command, _ = checkout_gate(bench)
    launched = generated.number()
    times = OperatorTimes(later(launched))
    decided = check.rerun_decision(
        command, bench.workspace, [launch(command, launched)], planted(bench), times, cadence=bench.cadence
    )
    assert (picks.first(decided), times.asks) == (check.DEFER, [launched])


def test_control_a_first_gate_of_a_checkout_after_a_gate_of_another_is_no_rerun() -> None:
    bench = Bench()
    command, _ = checkout_gate(bench)
    other, _ = checkout_gate(bench)
    prior = [launch(other, generated.number())]
    assert (
        picks.first(check.rerun_decision(command, bench.workspace, prior, planted(bench), cadence=bench.cadence))
        == check.DEFER
    )


def test_control_a_first_worktree_gate_after_a_gate_of_its_main_checkout_is_no_rerun() -> None:
    bench = Bench()
    main_command, main = checkout_gate(bench)
    command, _ = bench.worktree_gate(main)
    prior = [launch(main_command, generated.number())]
    assert (
        picks.first(check.rerun_decision(command, bench.workspace, prior, planted(bench), cadence=bench.cadence))
        == check.DEFER
    )


def test_must_ask_before_repeating_the_worktrees_own_gate_on_its_unchanged_tree() -> None:
    bench = Bench()
    _, main = checkout_gate(bench)
    command, _ = bench.worktree_gate(main)
    launched = generated.number()
    assert check.rerun_decision(
        command, bench.workspace, [launch(command, launched)], planted(bench), cadence=bench.cadence
    ) == (
        check.ASK,
        check.GATE_PROTOCOL_ASK_HEAD + check.UNCHANGED_REASON.format(timestamp=check.launch_moment(launched)),
    )


def test_control_an_edit_in_the_main_checkout_is_no_change_to_its_worktree() -> None:
    bench = Bench()
    _, main = checkout_gate(bench)
    command, _ = bench.worktree_gate(main)
    launched = generated.number()
    edits = planted(bench, (later(launched), os.path.join(main, word())))
    assert picks.first(
        check.rerun_decision(command, bench.workspace, [launch(command, launched)], edits, cadence=bench.cadence)
    ) == (check.ASK)


def test_must_ask_before_relaunching_the_checkout_whose_gate_this_session_stopped() -> None:
    bench = Bench()
    command, _ = checkout_gate(bench)
    stopped = launch(command, generated.number(), stopped=True)
    assert check.rerun_decision(command, bench.workspace, [stopped], planted(bench), cadence=bench.cadence) == (
        check.ASK,
        check.GATE_PROTOCOL_ASK_HEAD + check.STOPPED_REASON.format(command=command),
    )


def test_must_still_ask_when_the_operator_wrote_only_before_the_stopped_launch() -> None:
    bench = Bench()
    command, _ = checkout_gate(bench)
    wrote = generated.number()
    stopped = launch(command, later(wrote), stopped=True)
    assert check.rerun_decision(
        command, bench.workspace, [stopped], planted(bench), OperatorTimes(wrote), cadence=bench.cadence
    ) == (
        check.ASK,
        check.GATE_PROTOCOL_ASK_HEAD + check.STOPPED_REASON.format(command=command),
    )


def test_control_a_stopped_gate_the_operator_wrote_after_the_launch_of_relaunches_without_asking() -> None:
    bench = Bench()
    command, _ = checkout_gate(bench)
    launched = generated.number()
    stopped = launch(command, launched, stopped=True)
    assert picks.first(
        check.rerun_decision(
            command, bench.workspace, [stopped], planted(bench), OperatorTimes(later(launched)), cadence=bench.cadence
        )
    ) == (check.DEFER)


def test_control_a_stopped_gate_of_another_checkout_holds_nothing_this_one_could_fold_in() -> None:
    bench = Bench()
    command, _ = checkout_gate(bench)
    other, _ = checkout_gate(bench)
    stopped = launch(other, generated.number(), stopped=True)
    assert (
        picks.first(check.rerun_decision(command, bench.workspace, [stopped], planted(bench), cadence=bench.cadence))
        == check.DEFER
    )


def test_control_a_finished_gate_after_a_stopped_one_is_the_relaunch_judged() -> None:
    bench = Bench()
    command, checkout = checkout_gate(bench)
    stopped_at = generated.number()
    relaunched_at = later(stopped_at)
    prior = [launch(command, relaunched_at), launch(command, stopped_at, stopped=True)]
    edits = planted(bench, (later(relaunched_at), os.path.join(checkout, word())))
    assert check.rerun_decision(command, bench.workspace, prior, edits, cadence=bench.cadence) == (
        check.DEFER,
        None,
    )


def test_must_ask_before_relaunching_a_stopped_gate_script_outside_the_workspace() -> None:
    bench = Bench()
    command = bench.gate_command()
    stopped = launch(command, generated.number(), stopped=True)
    assert check.rerun_decision(command, bench.workspace, [stopped], planted(bench), cadence=bench.cadence) == (
        check.ASK,
        check.GATE_PROTOCOL_ASK_HEAD + check.STOPPED_REASON.format(command=command),
    )
