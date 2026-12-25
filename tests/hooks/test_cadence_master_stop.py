from dataclasses import dataclass

from harness.hooks import gate_cadence_check as check
from harness.hooks import invoke_hook_dispatcher as dispatcher
from harness.hooks import master_session
from harness.shared import claude_code_protocol
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.hooks.cadence_bench import Bench
from tests.words import folder, line, word

MASTER = {master_session.MASTER_SESSION_VARIABLE: master_session.SET}
OTHER_SESSION: dict[str, str] = {}


@dataclass(frozen=True)
class RunningGate:
    bench: Bench
    transcript: handle.Session
    command: str
    task: str


def running_gate() -> RunningGate:
    bench = Bench()
    transcript = bench.transcript()
    command = bench.gate_command()
    task = bench.background(transcript, bench.launch(transcript, command))
    return RunningGate(bench, transcript, command, task)


def stop_of(task: object) -> dict[str, object]:
    return {claude_code_protocol.TASK_ID: task}


def test_must_block_the_master_stopping_its_running_gate() -> None:
    run = running_gate()
    assert check.master_gate_stop_decision(stop_of(run.task), run.transcript, MASTER, cadence=run.bench.cadence) == (
        check.DENY,
        check.GATE_PROTOCOL_HEAD + check.MASTER_GATE_STOP_REASON.format(command=run.command),
    )


def test_must_block_the_master_stopping_its_running_gate_named_by_shell_id() -> None:
    run = running_gate()
    decided = check.master_gate_stop_decision(
        {check.SHELL_ID: run.task}, run.transcript, MASTER, cadence=run.bench.cadence
    )
    assert picks.first(decided) == check.DENY


def test_control_another_session_may_stop_its_running_gate() -> None:
    run = running_gate()
    decided = check.master_gate_stop_decision(
        stop_of(run.task), run.transcript, OTHER_SESSION, cadence=run.bench.cadence
    )
    assert decided == (check.DEFER, None)


def test_control_the_master_may_stop_a_task_that_is_no_gate() -> None:
    run = running_gate()
    stop = stop_of(generated.hex_token())
    assert (
        picks.first(check.master_gate_stop_decision(stop, run.transcript, MASTER, cadence=run.bench.cadence))
        == check.DEFER
    )


def test_control_the_master_may_stop_a_running_command_that_is_no_gate() -> None:
    bench = Bench()
    transcript = bench.transcript()
    task = bench.background(transcript, bench.launch(transcript, line(word(), word())))
    assert (
        picks.first(check.master_gate_stop_decision(stop_of(task), transcript, MASTER, cadence=bench.cadence))
        == check.DEFER
    )


def test_control_the_master_stopping_a_finished_gate_defers() -> None:
    run = running_gate()
    run.bench.finish(run.transcript, run.task)
    assert picks.first(
        check.master_gate_stop_decision(stop_of(run.task), run.transcript, MASTER, cadence=run.bench.cadence)
    ) == (check.DEFER)


def test_must_block_the_master_stop_whose_own_record_already_marks_the_gate_stopped() -> None:
    run = running_gate()
    run.bench.stop(run.transcript, run.task)
    assert picks.first(
        check.master_gate_stop_decision(stop_of(run.task), run.transcript, MASTER, cadence=run.bench.cadence)
    ) == (check.DENY)


def test_control_the_master_stopping_with_no_task_named_defers() -> None:
    run = running_gate()
    assert picks.first(
        check.master_gate_stop_decision(stop_of(None), run.transcript, MASTER, cadence=run.bench.cadence)
    ) == (check.DEFER)


def test_control_the_master_stopping_with_no_input_defers() -> None:
    run = running_gate()
    assert (
        picks.first(check.master_gate_stop_decision(None, run.transcript, MASTER, cadence=run.bench.cadence))
        == check.DEFER
    )


def test_control_the_master_stopping_with_no_transcript_on_disk_defers() -> None:
    run = running_gate()
    missing = handle.named(folder(word(), word()))
    assert picks.first(
        check.master_gate_stop_decision(stop_of(run.task), missing, MASTER, cadence=run.bench.cadence)
    ) == (check.DEFER)


def test_control_the_master_stopping_with_no_transcript_named_defers() -> None:
    run = running_gate()
    assert (
        picks.first(check.master_gate_stop_decision(stop_of(run.task), handle.EMPTY, MASTER, cadence=run.bench.cadence))
        == check.DEFER
    )


def test_must_route_a_taskstop_to_the_cadence_check() -> None:
    assert dispatcher.INVOKE_GATE_CADENCE_CHECK in dict(
        dispatcher.applicable(dispatcher.PRE_CHECKS, claude_code_protocol.TASK_STOP)
    )
