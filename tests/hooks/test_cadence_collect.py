import functools
from datetime import UTC, datetime
from typing import Any, cast

import pytest

from harness.hooks import declaration_fields, transcript_scan
from harness.hooks import gate_cadence_check as gate
from harness.shared import claude_code_protocol, workspace_names
from harness.testing import generated
from tests.hooks.cadence_bench import Bench
from tests.words import folder, line, word


def every_call(command: object) -> str:
    return gate.SCRIPT


def no_call(command: object) -> None:
    return None


def states(bench: Bench, transcript: str, unfinished_only: bool = False) -> list[tuple[str, str]]:
    gates, _ = gate.collect([transcript], every_call, unfinished_only, cache_root=folder(word()), cadence=bench.cadence)
    return [(found[claude_code_protocol.BLOCK_ID], found[gate.STATE]) for found in gates]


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
    call = bench.launch(transcript, bench.gate_command())
    bench.scans[transcript][transcript_scan.RESULTS][call] = [None, None]
    assert states(bench, transcript) == [(call, gate.FINISHED)]


def test_must_read_a_stopped_task_as_finished_and_stopped() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.launch(transcript, bench.gate_command())
    task = bench.background(transcript, call)
    bench.stop(transcript, task)
    gates, _ = gate.collect([transcript], every_call, cache_root=folder(word()), cadence=bench.cadence)
    assert (gates[0][gate.STATE], gates[0][transcript_scan.STOPPED], gates[0][gate.GATE_TASK_ID]) == (
        gate.FINISHED,
        True,
        task,
    )


def test_must_keep_each_launch_with_its_transcript_and_output_file() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.launch(transcript, bench.gate_command())
    bench.background(transcript, call)
    gates, _ = gate.collect([transcript], every_call, cache_root=folder(word()), cadence=bench.cadence)
    output = bench.scans[transcript][transcript_scan.RESULTS][call][1]
    assert (gates[0][gate.TRANSCRIPT], gates[0][gate.OUTPUT_FILE]) == (transcript, output)


def test_must_finish_a_task_whose_finish_another_transcript_of_the_session_holds() -> None:
    bench = Bench()
    transcript = bench.transcript()
    other = bench.transcript()
    call = bench.launch(transcript, bench.gate_command())
    bench.finish(other, bench.background(transcript, call))
    gates, _ = gate.collect([transcript, other], every_call, cache_root=folder(word()), cadence=bench.cadence)
    assert gates[0][gate.STATE] == gate.FINISHED


def test_must_leave_out_a_launch_the_classifier_calls_no_gate() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, line(word(), word()))
    assert gate.collect([transcript], no_call, cache_root=folder(word()), cadence=bench.cadence)[0] == []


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
    assert gate.collect([transcript], every_call, cache_root=folder(word()), cadence=bench.cadence)[1] == [
        (moment.timestamp(), target)
    ]


def test_must_drop_an_edit_whose_time_cannot_be_read() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.edit(transcript, word(), folder(word(), word()))
    assert gate.collect([transcript], every_call, cache_root=folder(word()), cadence=bench.cadence)[1] == []


def test_must_write_a_scan_that_read_new_bytes_and_gained_a_verdict_once() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, bench.gate_command())
    cache = folder(word())
    gate.collect([transcript], every_call, cache_root=cache, cadence=bench.cadence)
    assert bench.saved == [(cache, transcript)]


def test_control_a_scan_with_nothing_new_is_not_written() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, bench.gate_command())
    cache = folder(word())
    gate.collect([transcript], every_call, cache_root=cache, cadence=bench.cadence)
    gate.collect([transcript], every_call, cache_root=cache, cadence=bench.cadence)
    assert bench.saved == [(cache, transcript)]


def test_must_demand_a_cache_root_of_every_collect_caller() -> None:
    bench = Bench()
    collect = cast(Any, gate.collect)
    transcripts = [bench.transcript()]
    with pytest.raises(TypeError):
        collect(transcripts, every_call, cadence=bench.cadence)


def test_must_save_one_transcripts_scan_that_read_new_bytes() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, bench.gate_command())
    cache = folder(word())
    gate.scanned(transcript, cache, cadence=bench.cadence)
    assert bench.saved == [(cache, transcript)]


def test_control_one_transcripts_scan_with_nothing_new_is_not_saved_again() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, bench.gate_command())
    cache = folder(word())
    gate.scanned(transcript, cache, cadence=bench.cadence)
    gate.scanned(transcript, cache, cadence=bench.cadence)
    assert bench.saved == [(cache, transcript)]


def test_must_judge_each_launch_once_for_a_cached_scan() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, bench.gate_command())
    judged: list[object] = []
    gate.collect([transcript], judged.append, cache_root=folder(word()), cadence=bench.cadence)
    gate.collect([transcript], judged.append, cache_root=folder(word()), cadence=bench.cadence)
    assert len(judged) == 1


def test_must_judge_each_launch_once_for_a_classifier_bound_to_a_new_cadence() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, bench.gate_command())
    judged: list[object] = []

    def counting(command: object, *, cadence: object) -> str:
        judged.append(command)
        return gate.SCRIPT

    def collected() -> None:
        classifier = functools.partial(counting, cadence=Bench().cadence)
        gate.collect([transcript], classifier, cache_root=folder(word()), cadence=bench.cadence)

    collected()
    collected()
    assert len(judged) == 1


def test_control_a_classifier_of_other_code_judges_every_launch_again() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, bench.gate_command())
    first: list[object] = []
    second: list[object] = []

    def counting(command: object) -> str:
        first.append(command)
        return gate.SCRIPT

    def refusing(command: object) -> None:
        second.append(command)

    gate.collect([transcript], counting, cache_root=folder(word()), cadence=bench.cadence)
    gates, _ = gate.collect([transcript], refusing, cache_root=folder(word()), cadence=bench.cadence)
    assert (len(second), gates) == (1, [])
