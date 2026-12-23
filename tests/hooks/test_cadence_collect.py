import dataclasses
import functools
from datetime import UTC, datetime
from typing import Any

import pytest

from harness.hooks import command_history, declaration_fields
from harness.hooks import gate_cadence_check as gate
from harness.shared import workspace_names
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
    transcripts: list[handle.Session],
    classifier: gate.Classifier,
    unfinished_only: bool = False,
    *,
    cadence: gate.Cadence,
) -> tuple[list[dict[str, Any]], list[gate.Edit]]:
    return session.known(gate.collect(transcripts, classifier, unfinished_only, cadence=cadence))


def states(bench: Bench, transcript: handle.Session, unfinished_only: bool = False) -> list[tuple[str, str]]:
    gates, _ = collected([transcript], every_call, unfinished_only, cadence=bench.cadence)
    return [(found[command_history.GATE_ID], found[gate.STATE]) for found in gates]


def a_moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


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
    gates, _ = collected([transcript], every_call, cadence=bench.cadence)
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
    gates, _ = collected([transcript], every_call, cadence=bench.cadence)
    assert picks.first(gates)[gate.OUTPUT_FILE] == output


def test_must_finish_a_task_whose_finish_another_transcript_of_the_session_holds() -> None:
    bench = Bench()
    transcript = bench.transcript()
    other = bench.transcript()
    call = bench.launch(transcript, bench.gate_command())
    bench.finish(other, bench.background(transcript, call))
    gates, _ = collected([transcript, other], every_call, cadence=bench.cadence)
    assert picks.first(gates)[gate.STATE] == gate.FINISHED


def test_must_leave_out_a_launch_the_classifier_calls_no_gate() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, line(word(), word()))
    assert picks.first(collected([transcript], no_call, cadence=bench.cadence)) == []


def test_must_leave_out_finished_history_when_only_unfinished_calls_are_asked() -> None:
    bench = Bench()
    transcript = bench.transcript()
    finished = bench.launch(transcript, bench.gate_command())
    bench.finish(transcript, bench.background(transcript, finished))
    running = bench.launch(transcript, bench.gate_command())
    bench.background(transcript, running)
    assert states(bench, transcript, unfinished_only=True) == [(running, gate.BACKGROUND)]


def test_must_stamp_each_edit_with_its_recorded_time() -> None:
    bench = Bench()
    transcript = bench.transcript()
    moment = a_moment()
    target = folder(word(), generated.file_name(workspace_names.PYTHON_SUFFIX))
    bench.edit(transcript, moment.isoformat(), target)
    assert picks.second(collected([transcript], every_call, cadence=bench.cadence)) == [(moment.timestamp(), target)]


def test_must_drop_an_edit_whose_time_cannot_be_read() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.edit(transcript, word(), folder(word(), word()))
    assert picks.second(collected([transcript], every_call, cadence=bench.cadence)) == []


def test_must_name_the_caching_classifier_by_its_code_whatever_cadence_it_holds() -> None:
    bench = Bench()
    first = gate.scan_judges(gate.caching_classifier(cadence=Bench().cadence), bench.cadence)
    second = gate.scan_judges(gate.caching_classifier(cadence=Bench().cadence), bench.cadence)
    assert (first.gate_name, first.history_name) == (second.gate_name, second.history_name)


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
    gates, _ = collected([transcript], every_call, cadence=bench.cadence)
    assert gates == []


def test_control_a_running_call_the_history_judge_calls_no_gate_is_kept() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.launch(transcript, judged_no_gate(bench))
    bench.background(transcript, call)
    assert states(bench, transcript) == [(call, gate.BACKGROUND)]


def history_of_every_call(command: object) -> bool:
    return True


def test_must_fold_apart_for_each_history_judge() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = finished_call(bench, transcript, judged_no_gate(bench))
    other = dataclasses.replace(bench.cadence, history_judge=history_of_every_call)
    dropped, _ = collected([transcript], every_call, cadence=bench.cadence)
    kept, _ = collected([transcript], every_call, cadence=other)
    assert (dropped, [found[command_history.GATE_ID] for found in kept]) == ([], [call])


@pytest.mark.parametrize(("first", "second"), [(every_call, no_call), (no_call, every_call)])
def test_must_keep_two_callers_classifiers_apart_over_one_transcript_in_either_order(
    first: gate.Classifier, second: gate.Classifier
) -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, bench.gate_command())
    first_seen, _ = collected([transcript], first, cadence=bench.cadence)
    second_seen, _ = collected([transcript], second, cadence=bench.cadence)
    assert (bool(first_seen), bool(second_seen)) == (first is every_call, second is every_call)


def test_must_name_a_partial_classifier_by_the_function_it_wraps() -> None:
    assert gate.classifier_name(functools.partial(every_call)) == gate.classifier_name(every_call)


def test_control_two_classifiers_get_two_names() -> None:
    assert gate.classifier_name(every_call) != gate.classifier_name(no_call)
