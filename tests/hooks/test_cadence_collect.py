import dataclasses
from typing import Any

import pytest

from harness.hooks import command_history, declaration_fields
from harness.hooks import gate_cadence_check as gate
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.hooks.cadence_bench import Bench
from tests.words import folder, line, word


def every_call(command: object) -> str:
    return gate.SCRIPT


def no_call(command: object) -> None:
    return None


def collected(
    transcripts: list[handle.Session], classifier: gate.Classifier, *, cadence: gate.Cadence
) -> list[dict[str, Any]]:
    ask = gate.history_ask(word(), folder(word()), None, cadence=cadence)
    return session.known(gate.history_gates(transcripts, classifier, ask, cadence=cadence))


def states(bench: Bench, transcript: handle.Session) -> list[tuple[str, str]]:
    gates = collected([transcript], every_call, cadence=bench.cadence)
    return [(found[command_history.GATE_ID], found[gate.STATE]) for found in gates]


def open_states(bench: Bench, *held: handle.Session) -> list[tuple[str, str]]:
    gates = session.known(gate.open_gates(list(held), every_call, cadence=bench.cadence))
    return [(found[command_history.GATE_ID], found[gate.STATE]) for found in gates]


def test_must_read_a_launch_with_no_result_as_pending() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.launch(transcript, bench.gate_command())
    assert states(bench, transcript) == [(call, declaration_fields.PENDING)]


def test_must_read_a_background_task_with_no_finish_as_running() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.launch(transcript, bench.gate_command())
    bench.background(transcript, call)
    assert states(bench, transcript) == [(call, gate.BACKGROUND)]


def test_must_read_a_finished_task_as_finished() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.launch(transcript, bench.gate_command())
    bench.finish(transcript, bench.background(transcript, call))
    assert states(bench, transcript) == [(call, gate.FINISHED)]


def test_must_read_a_foreground_result_naming_no_task_as_finished() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = finished_call(bench, transcript, bench.gate_command())
    assert states(bench, transcript) == [(call, gate.FINISHED)]


def test_must_read_a_stopped_task_as_finished_and_stopped() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.launch(transcript, bench.gate_command())
    task = bench.background(transcript, call)
    bench.stop(transcript, task)
    gates = collected([transcript], every_call, cadence=bench.cadence)
    assert (
        picks.first(gates)[gate.STATE],
        picks.first(gates)[command_history.STOPPED],
        picks.first(gates)[gate.GATE_TASK_ID],
    ) == (
        gate.FINISHED,
        True,
        task,
    )


def test_must_keep_each_launch_with_its_output_file() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.launch(transcript, bench.gate_command())
    output = folder(word(), word())
    bench.background(transcript, call, output)
    gates = collected([transcript], every_call, cadence=bench.cadence)
    assert picks.first(gates)[gate.OUTPUT_FILE] == output


def test_must_finish_a_task_whose_finish_another_transcript_of_the_session_holds() -> None:
    bench = Bench()
    transcript = bench.transcript()
    other = bench.transcript()
    call = bench.launch(transcript, bench.gate_command())
    bench.finish(other, bench.background(transcript, call))
    gates = collected([transcript, other], every_call, cadence=bench.cadence)
    assert picks.first(gates)[gate.STATE] == gate.FINISHED


def test_must_leave_out_a_launch_the_classifier_calls_no_gate() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, line(word(), word()))
    assert collected([transcript], no_call, cadence=bench.cadence) == []


def test_must_leave_out_finished_history_when_only_open_gates_are_asked() -> None:
    bench = Bench()
    transcript = bench.transcript()
    finished = bench.launch(transcript, bench.gate_command())
    bench.finish(transcript, bench.background(transcript, finished))
    running = bench.launch(transcript, bench.gate_command())
    bench.background(transcript, running)
    assert open_states(bench, transcript) == [(running, gate.BACKGROUND)]


def test_must_read_an_open_launch_with_no_result_as_pending() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.launch(transcript, bench.gate_command())
    assert open_states(bench, transcript) == [(call, declaration_fields.PENDING)]


def test_must_leave_out_an_open_gate_whose_finish_another_transcript_of_the_session_holds() -> None:
    bench = Bench()
    transcript = bench.transcript()
    other = bench.transcript()
    bench.finish(other, bench.background(transcript, bench.launch(transcript, bench.gate_command())))
    assert open_states(bench, transcript, other) == []


def test_must_leave_out_an_open_gate_a_stop_ended() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.stop(transcript, bench.background(transcript, bench.launch(transcript, bench.gate_command())))
    assert open_states(bench, transcript) == []


def test_must_name_the_caching_classifier_by_its_code_whatever_cadence_it_holds() -> None:
    bench = Bench()
    first = gate.scan_judges(gate.caching_classifier(cadence=Bench().cadence), bench.cadence)
    second = gate.scan_judges(gate.caching_classifier(cadence=Bench().cadence), bench.cadence)
    assert (first.gate_name, first.history_name) == (second.gate_name, second.history_name)


def test_must_ask_the_history_for_the_resolved_checkout_the_gate_command_runs() -> None:
    bench = Bench()
    command, checkout = bench.workspace_gate(generated.repo_name())
    ask = gate.history_ask(command, bench.workspace, None, cadence=bench.cadence)
    assert ask.checkout == bench.cadence.resolved(checkout)


def test_control_a_command_running_no_gate_asks_the_history_for_no_checkout() -> None:
    bench = Bench()
    assert gate.history_ask(line(word(), word()), bench.workspace, None, cadence=bench.cadence).checkout is None


def test_must_key_each_judged_launch_by_the_checkout_the_ask_names() -> None:
    bench = Bench()
    command, _ = bench.workspace_gate(generated.repo_name())
    ask = gate.history_ask(command, bench.workspace, None, cadence=bench.cadence)
    assert ask.checkout_of(command) == ask.checkout


def test_control_a_gate_of_another_checkout_is_keyed_apart() -> None:
    bench = Bench()
    command, _ = bench.workspace_gate(generated.repo_name())
    other, _ = bench.workspace_gate(generated.repo_name())
    ask = gate.history_ask(command, bench.workspace, None, cadence=bench.cadence)
    assert ask.checkout_of(other) != ask.checkout


def test_must_ask_the_history_for_gates_launched_by_the_running_gates_start() -> None:
    bench = Bench()
    command, _ = bench.workspace_gate(generated.repo_name())
    started = float(generated.number())
    assert gate.history_ask(command, bench.workspace, started, cadence=bench.cadence).before == started


def finished_call(bench: Bench, transcript: handle.Session, command: str) -> str:
    call = bench.launch(transcript, command)
    bench.scans[transcript][command_history.RESULTS][call] = [None, None]
    return call


def judged_no_gate(bench: Bench) -> str:
    command = line(word(), word())
    bench.not_gates.add(command)
    return command


def test_must_drop_a_finished_call_the_history_judge_calls_no_gate() -> None:
    bench = Bench()
    transcript = bench.transcript()
    finished_call(bench, transcript, judged_no_gate(bench))
    assert collected([transcript], every_call, cadence=bench.cadence) == []


def test_control_a_running_call_the_history_judge_calls_no_gate_is_kept() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.launch(transcript, judged_no_gate(bench))
    bench.background(transcript, call)
    assert open_states(bench, transcript) == [(call, gate.BACKGROUND)]


def history_of_every_call(command: object) -> bool:
    return True


def test_must_fold_apart_for_each_history_judge() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = finished_call(bench, transcript, judged_no_gate(bench))
    other = dataclasses.replace(bench.cadence, history_judge=history_of_every_call)
    dropped = collected([transcript], every_call, cadence=bench.cadence)
    kept = collected([transcript], every_call, cadence=other)
    assert (dropped, [found[command_history.GATE_ID] for found in kept]) == ([], [call])


@pytest.mark.parametrize(("first", "second"), [(every_call, no_call), (no_call, every_call)])
def test_must_keep_two_callers_classifiers_apart_over_one_transcript_in_either_order(
    first: gate.Classifier, second: gate.Classifier
) -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, bench.gate_command())
    first_seen = collected([transcript], first, cadence=bench.cadence)
    second_seen = collected([transcript], second, cadence=bench.cadence)
    assert (bool(first_seen), bool(second_seen)) == (first is every_call, second is every_call)
