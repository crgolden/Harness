import dataclasses
import functools
import json
import os
import types
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import cast

import pytest

from harness.hooks import declaration_fields, transcript_scan
from harness.hooks import gate_cadence_check as gate
from harness.shared import claude_code_protocol, env_names, workspace_names
from harness.testing import generated
from tests import picks
from tests.hooks.cadence_bench import Bench
from tests.words import folder, line, word


def every_call(command: object) -> str:
    return gate.SCRIPT


def no_call(command: object) -> None:
    return None


def states(bench: Bench, transcript: str, unfinished_only: bool = False) -> list[tuple[str, str]]:
    gates, _ = gate.collect([transcript], every_call, unfinished_only, cadence=bench.cadence)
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
    call = finished_call(bench, transcript, bench.gate_command())
    assert states(bench, transcript) == [(call, gate.FINISHED)]


def test_must_read_a_stopped_task_as_finished_and_stopped() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.launch(transcript, bench.gate_command())
    task = bench.background(transcript, call)
    bench.stop(transcript, task)
    gates, _ = gate.collect([transcript], every_call, cadence=bench.cadence)
    assert (
        picks.first(gates)[gate.STATE],
        picks.first(gates)[transcript_scan.STOPPED],
        picks.first(gates)[gate.GATE_TASK_ID],
    ) == (
        gate.FINISHED,
        True,
        task,
    )


def test_must_keep_each_launch_with_its_transcript_and_output_file() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.launch(transcript, bench.gate_command())
    output = folder(word(), word())
    bench.background(transcript, call, output)
    gates, _ = gate.collect([transcript], every_call, cadence=bench.cadence)
    assert (picks.first(gates)[gate.TRANSCRIPT], picks.first(gates)[gate.OUTPUT_FILE]) == (transcript, output)


def test_must_finish_a_task_whose_finish_another_transcript_of_the_session_holds() -> None:
    bench = Bench()
    transcript = bench.transcript()
    other = bench.transcript()
    call = bench.launch(transcript, bench.gate_command())
    bench.finish(other, bench.background(transcript, call))
    gates, _ = gate.collect([transcript, other], every_call, cadence=bench.cadence)
    assert picks.first(gates)[gate.STATE] == gate.FINISHED


def test_must_leave_out_a_launch_the_classifier_calls_no_gate() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, line(word(), word()))
    assert picks.first(gate.collect([transcript], no_call, cadence=bench.cadence)) == []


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
    assert picks.second(gate.collect([transcript], every_call, cadence=bench.cadence)) == [
        (moment.timestamp(), target)
    ]


def test_must_drop_an_edit_whose_time_cannot_be_read() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.edit(transcript, word(), folder(word(), word()))
    assert picks.second(gate.collect([transcript], every_call, cadence=bench.cadence)) == []


def test_must_judge_each_launch_once_for_a_folded_scan() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, bench.gate_command())
    judged: list[object] = []
    gate.collect([transcript], judged.append, cadence=bench.cadence)
    gate.collect([transcript], judged.append, cadence=bench.cadence)
    assert judged == [picks.first(judged)]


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
        gate.collect([transcript], classifier, cadence=bench.cadence)

    collected()
    collected()
    assert judged == [picks.first(judged)]


def test_must_key_the_caching_classifier_by_its_code_whatever_cadence_it_holds() -> None:
    bench = Bench()
    first = gate.scan_judges(gate.caching_classifier(cadence=Bench().cadence), bench.cadence)
    second = gate.scan_judges(gate.caching_classifier(cadence=Bench().cadence), bench.cadence)
    assert first.name == second.name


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

    gate.collect([transcript], counting, cadence=bench.cadence)
    gates, _ = gate.collect([transcript], refusing, cadence=bench.cadence)
    assert (second, gates) == ([picks.first(second)], [])


def launched_in(bench: Bench, transcript: str) -> list[str]:
    launched = [bench.gate_command() for _ in range(generated.count())]
    for command in launched:
        bench.launch(transcript, command)
    return launched


def collected_by_each(bench: Bench, transcript: str, classifiers: Sequence[gate.Classifier]) -> None:
    for classifier in classifiers:
        gate.collect([transcript], classifier, cadence=bench.cadence)


def test_must_judge_each_launch_once_per_classifier_while_classifiers_alternate() -> None:
    bench = Bench()
    transcript = bench.transcript()
    launched = launched_in(bench, transcript)
    first: list[object] = []
    second: list[object] = []

    def counting(command: object) -> str:
        first.append(command)
        return gate.SCRIPT

    def refusing(command: object) -> None:
        second.append(command)

    collected_by_each(bench, transcript, (counting, refusing, counting, refusing))
    assert (sorted(map(str, first)), sorted(map(str, second))) == (sorted(launched), sorted(launched))


def test_must_judge_only_the_launch_added_since_the_last_collect_of_each_classifier() -> None:
    bench = Bench()
    transcript = bench.transcript()
    launched_in(bench, transcript)
    judged: list[object] = []

    def refusing(command: object) -> None:
        return None

    gate.collect([transcript], judged.append, cadence=bench.cadence)
    gate.collect([transcript], refusing, cadence=bench.cadence)
    judged.clear()
    added = bench.gate_command()
    bench.launch(transcript, added)
    gate.collect([transcript], judged.append, cadence=bench.cadence)
    assert judged == [added]


def finished_call(bench: Bench, transcript: str, command: str) -> str:
    call = bench.launch(transcript, command)
    bench.scans[transcript][transcript_scan.RESULTS][call] = [None, None]
    return call


def judged_no_gate(bench: Bench) -> str:
    command = line(word(), word())
    bench.not_gates.add(command)
    return command


def test_must_drop_a_finished_call_the_history_judge_calls_no_gate() -> None:
    bench = Bench()
    transcript = bench.transcript()
    finished_call(bench, transcript, judged_no_gate(bench))
    gates, _ = gate.collect([transcript], every_call, cadence=bench.cadence)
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
    dropped, _ = gate.collect([transcript], every_call, cadence=bench.cadence)
    kept, _ = gate.collect([transcript], every_call, cadence=other)
    assert (dropped, [found[claude_code_protocol.BLOCK_ID] for found in kept]) == ([], [call])


def test_must_judge_each_launch_once_per_history_judge_while_history_judges_alternate() -> None:
    bench = Bench()
    transcript = bench.transcript()
    launched = launched_in(bench, transcript)
    judged: list[object] = []

    def counting(command: object) -> bool:
        judged.append(command)
        return True

    def recounting(command: object) -> bool:
        judged.append(command)
        return True

    first = dataclasses.replace(bench.cadence, history_judge=counting)
    second = dataclasses.replace(bench.cadence, history_judge=recounting)
    for cadence in (first, second, first, second):
        gate.collect([transcript], every_call, cadence=cadence)
    assert sorted(map(str, judged)) == sorted(launched + launched)


@pytest.mark.parametrize(("first", "second"), [(every_call, no_call), (no_call, every_call)])
def test_must_keep_two_callers_classifiers_apart_over_one_transcript_in_either_order(
    first: gate.Classifier, second: gate.Classifier
) -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, bench.gate_command())
    first_seen, _ = gate.collect([transcript], first, cadence=bench.cadence)
    second_seen, _ = gate.collect([transcript], second, cadence=bench.cadence)
    assert (bool(first_seen), bool(second_seen)) == (first is every_call, second is every_call)


def test_must_name_a_partial_classifier_by_the_function_it_wraps() -> None:
    assert gate.classifier_name(functools.partial(every_call)) == gate.classifier_name(every_call)


def test_control_two_classifiers_get_two_names() -> None:
    assert gate.classifier_name(every_call) != gate.classifier_name(no_call)


def renamed_as(classifier: gate.Classifier, name: str) -> gate.Classifier:
    function = cast(types.FunctionType, classifier)
    copy = types.FunctionType(function.__code__, function.__globals__)
    copy.__qualname__ = name
    return copy


def verdicts_after(change: Callable[[Bench], None]) -> tuple[bool, bool]:
    bench = Bench()
    bench.skill_bootstrap(word(), word())
    transcript = bench.transcript()
    judged = bench.launch(transcript, bench.gate_command())
    gate.collect([transcript], every_call, cadence=bench.cadence)
    change(bench)
    added = bench.launch(transcript, bench.gate_command())
    seen, _ = gate.collect([transcript], renamed_as(no_call, every_call.__qualname__), cadence=bench.cadence)
    found = {launch[claude_code_protocol.BLOCK_ID] for launch in seen}
    return judged in found, added in found


def skill_map(bench: Bench) -> str:
    return os.path.join(bench.workspace, bench.environ[env_names.HARNESS_SKILL_COMMANDS])


def unchanged(bench: Bench) -> None:
    return None


def step_data_named(bench: Bench) -> None:
    bench.environ[env_names.HARNESS_GATE_STEP_DATA] = word()


def map_rewritten(bench: Bench) -> None:
    bench.files.write_text(skill_map(bench), json.dumps({word(): {word(): [word()]}}))


def test_must_keep_the_verdict_a_classifier_gave_before_its_code_changed() -> None:
    assert picks.first(verdicts_after(unchanged)) is True


def test_control_a_call_first_seen_after_the_code_changed_is_judged_by_the_code_now() -> None:
    assert picks.last(verdicts_after(unchanged)) is False


def test_must_keep_a_judged_calls_verdict_when_the_step_data_setting_changed() -> None:
    assert picks.first(verdicts_after(step_data_named)) is True


def test_must_keep_a_judged_calls_verdict_when_the_skill_commands_map_changed() -> None:
    assert picks.first(verdicts_after(map_rewritten)) is True


def test_control_a_call_first_seen_after_the_map_changed_is_judged_by_the_classifier_now() -> None:
    assert picks.last(verdicts_after(map_rewritten)) is False
