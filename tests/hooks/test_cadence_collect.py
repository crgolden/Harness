import dataclasses
import functools
import json
import os
import types
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any, cast

import pytest

from harness.hooks import declaration_fields, transcript_scan
from harness.hooks import gate_cadence_check as gate
from harness.shared import claude_code_protocol, code_digest, env_names, workspace_names
from harness.testing import generated
from tests import picks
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
    bench.background(transcript, call)
    gates, _ = gate.collect([transcript], every_call, cache_root=folder(word()), cadence=bench.cadence)
    output = picks.second(bench.scans[transcript][transcript_scan.RESULTS][call])
    assert (picks.first(gates)[gate.TRANSCRIPT], picks.first(gates)[gate.OUTPUT_FILE]) == (transcript, output)


def test_must_finish_a_task_whose_finish_another_transcript_of_the_session_holds() -> None:
    bench = Bench()
    transcript = bench.transcript()
    other = bench.transcript()
    call = bench.launch(transcript, bench.gate_command())
    bench.finish(other, bench.background(transcript, call))
    gates, _ = gate.collect([transcript, other], every_call, cache_root=folder(word()), cadence=bench.cadence)
    assert picks.first(gates)[gate.STATE] == gate.FINISHED


def test_must_leave_out_a_launch_the_classifier_calls_no_gate() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, line(word(), word()))
    assert picks.first(gate.collect([transcript], no_call, cache_root=folder(word()), cadence=bench.cadence)) == []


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
    assert picks.second(gate.collect([transcript], every_call, cache_root=folder(word()), cadence=bench.cadence)) == [
        (moment.timestamp(), target)
    ]


def test_must_drop_an_edit_whose_time_cannot_be_read() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.edit(transcript, word(), folder(word(), word()))
    assert picks.second(gate.collect([transcript], every_call, cache_root=folder(word()), cadence=bench.cadence)) == []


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
        gate.collect([transcript], classifier, cache_root=folder(word()), cadence=bench.cadence)

    collected()
    collected()
    assert judged == [picks.first(judged)]


def test_must_key_the_caching_classifier_by_its_code_whatever_cadence_it_holds() -> None:
    bench, name = Bench(), word()
    scans: dict[str, dict[str, Any]] = {}
    first = gate.ClassifiedCalls(scans, gate.caching_classifier(cadence=Bench().cadence), name, bench.cadence)
    second = gate.ClassifiedCalls(scans, gate.caching_classifier(cadence=Bench().cadence), name, bench.cadence)
    assert first.by == second.by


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
    assert (second, gates) == ([picks.first(second)], [])


def launched_in(bench: Bench, transcript: str) -> list[str]:
    launched = [bench.gate_command() for _ in range(generated.count())]
    for command in launched:
        bench.launch(transcript, command)
    return launched


def collected_by_each(bench: Bench, transcript: str, classifiers: Sequence[gate.Classifier]) -> None:
    for classifier in classifiers:
        gate.collect([transcript], classifier, cache_root=folder(word()), cadence=bench.cadence)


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

    gate.collect([transcript], judged.append, cache_root=folder(word()), cadence=bench.cadence)
    gate.collect([transcript], refusing, cache_root=folder(word()), cadence=bench.cadence)
    judged.clear()
    added = bench.gate_command()
    bench.launch(transcript, added)
    gate.collect([transcript], judged.append, cache_root=folder(word()), cadence=bench.cadence)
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
    call = finished_call(bench, transcript, judged_no_gate(bench))
    gates, _ = gate.collect([transcript], every_call, cache_root=folder(word()), cadence=bench.cadence)
    assert (gates, call in bench.scans[transcript][transcript_scan.GATES]) == ([], False)


def test_control_a_running_call_the_history_judge_calls_no_gate_is_kept() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.launch(transcript, judged_no_gate(bench))
    bench.background(transcript, call)
    assert states(bench, transcript) == [(call, gate.BACKGROUND)]


def test_must_drop_a_dropped_calls_verdict_from_every_classifier() -> None:
    bench = Bench()
    transcript = bench.transcript()
    call = bench.launch(transcript, judged_no_gate(bench))
    cache = folder(word())
    gate.collect([transcript], every_call, cache_root=cache, cadence=bench.cadence)
    bench.scans[transcript][transcript_scan.RESULTS][call] = [None, None]
    gate.collect([transcript], no_call, cache_root=cache, cadence=bench.cadence)
    held = bench.scans[transcript][gate.CLASSIFIED_KEY]
    assert [verdicts for verdicts in held.values() if call in verdicts] == []


def test_must_save_a_scan_a_prune_changed() -> None:
    bench = Bench()
    transcript = bench.transcript()
    finished_call(bench, transcript, judged_no_gate(bench))
    bench.unread.discard(transcript)
    cache = folder(word())
    gate.collect([transcript], every_call, cache_root=cache, cadence=bench.cadence)
    assert bench.saved == [(cache, transcript)]


def test_must_rescan_a_transcript_pruned_by_judges_that_never_counted_this_one() -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.scans[transcript][transcript_scan.PRUNED] = True
    bench.scans[transcript][transcript_scan.DROPPED_BY] = {generated.hex_token(): []}
    gate.collect([transcript], every_call, cache_root=folder(word()), cadence=bench.cadence)
    assert bench.fresh_reads == [transcript]


def test_control_a_transcript_pruned_with_this_judge_counted_is_not_rescanned() -> None:
    bench = Bench()
    transcript = bench.transcript()
    finished_call(bench, transcript, judged_no_gate(bench))
    cache = folder(word())
    gate.collect([transcript], every_call, cache_root=cache, cadence=bench.cadence)
    bench.launch(transcript, bench.gate_command())
    gate.collect([transcript], every_call, cache_root=cache, cadence=bench.cadence)
    assert (bench.fresh_reads, bench.scans[transcript][transcript_scan.PRUNED]) == ([], True)


def judge_apart(bench: Bench, command: object) -> bool:
    return bench.judge_history(command)


def judge_beside(bench: Bench, command: object) -> bool:
    return bench.judge_history(command)


def judged_apart(bench: Bench) -> gate.Cadence:
    return dataclasses.replace(bench.cadence, history_judge=functools.partial(judge_apart, bench))


def judged_beside(bench: Bench) -> gate.Cadence:
    return dataclasses.replace(bench.cadence, history_judge=functools.partial(judge_beside, bench))


def collected_then_finished(bench: Bench, transcript: str, cache: str, cadence: gate.Cadence) -> None:
    gate.collect([transcript], every_call, cache_root=cache, cadence=cadence)
    finished_call(bench, transcript, judged_no_gate(bench))


def test_must_rescan_once_when_two_history_judges_alternate() -> None:
    bench = Bench()
    transcript = bench.transcript()
    finished_call(bench, transcript, judged_no_gate(bench))
    cache, other = folder(word()), judged_apart(bench)
    collected_then_finished(bench, transcript, cache, bench.cadence)
    collected_then_finished(bench, transcript, cache, other)
    collected_then_finished(bench, transcript, cache, bench.cadence)
    collected_then_finished(bench, transcript, cache, other)
    collected_then_finished(bench, transcript, cache, bench.cadence)
    assert bench.fresh_reads == [transcript]


def test_control_a_third_history_judge_rescans_once_more() -> None:
    bench = Bench()
    transcript = bench.transcript()
    finished_call(bench, transcript, judged_no_gate(bench))
    cache, other = folder(word()), judged_apart(bench)
    collected_then_finished(bench, transcript, cache, bench.cadence)
    collected_then_finished(bench, transcript, cache, other)
    collected_then_finished(bench, transcript, cache, bench.cadence)
    collected_then_finished(bench, transcript, cache, other)
    collected_then_finished(bench, transcript, cache, judged_beside(bench))
    assert bench.fresh_reads == [transcript, transcript]


def test_must_keep_a_call_one_history_judge_dropped_for_a_judge_that_has_not() -> None:
    bench = Bench()
    transcript = bench.transcript()
    cache, other = folder(word()), judged_apart(bench)
    gate.collect([transcript], every_call, cache_root=cache, cadence=other)
    call = finished_call(bench, transcript, judged_no_gate(bench))
    gate.collect([transcript], every_call, cache_root=cache, cadence=bench.cadence)
    assert call in bench.scans[transcript][transcript_scan.GATES]


def test_must_drop_a_call_a_judge_idle_past_the_kept_advances_never_dropped() -> None:
    bench = Bench()
    transcript = bench.transcript()
    cache = folder(word())
    gate.collect([transcript], every_call, cache_root=cache, cadence=judged_apart(bench))
    bench.scans[transcript][transcript_scan.ADVANCES] = transcript_scan.JUDGE_ADVANCES_KEPT
    call = finished_call(bench, transcript, judged_no_gate(bench))
    gate.collect([transcript], every_call, cache_root=cache, cadence=bench.cadence)
    assert call not in bench.scans[transcript][transcript_scan.GATES]


def test_control_a_call_every_history_judge_dropped_leaves_the_scan() -> None:
    bench = Bench()
    transcript = bench.transcript()
    cache, other = folder(word()), judged_apart(bench)
    gate.collect([transcript], every_call, cache_root=cache, cadence=other)
    call = finished_call(bench, transcript, judged_no_gate(bench))
    gate.collect([transcript], every_call, cache_root=cache, cadence=bench.cadence)
    gate.collect([transcript], every_call, cache_root=cache, cadence=other)
    assert call not in bench.scans[transcript][transcript_scan.GATES]


def test_must_drop_the_oldest_classifiers_verdicts_past_the_kept_count() -> None:
    bench, path = Bench(), folder(word())
    stale: dict[str, dict[str, bool]] = {generated.session_id(): {} for _ in range(gate.CLASSIFIERS_KEPT)}
    oldest = picks.first(stale)
    scans: dict[str, dict[str, Any]] = {path: {gate.CLASSIFIED_KEY: dict(stale)}}
    gate.ClassifiedCalls(scans, every_call, gate.HISTORY_CLASSIFIER, bench.cadence).verdicts(path)
    held = scans[path][gate.CLASSIFIED_KEY]
    assert (oldest in held, len(held)) == (False, gate.CLASSIFIERS_KEPT)


def test_control_a_classifiers_verdicts_read_last_outlive_a_new_classifier() -> None:
    bench, path = Bench(), folder(word())
    scans: dict[str, dict[str, Any]] = {}
    used = gate.ClassifiedCalls(scans, every_call, gate.HISTORY_CLASSIFIER, bench.cadence)
    stale: dict[str, dict[str, bool]] = {generated.session_id(): {} for _ in range(gate.CLASSIFIERS_KEPT)}
    scans[path] = {gate.CLASSIFIED_KEY: {used.by: {}, **stale}}
    used.verdicts(path)
    gate.ClassifiedCalls(scans, no_call, gate.HISTORY_CLASSIFIER, bench.cadence).verdicts(path)
    assert used.by in scans[path][gate.CLASSIFIED_KEY]


def classified_call(path: str) -> dict[str, Any]:
    return {gate.TRANSCRIPT: path, claude_code_protocol.COMMAND: word()}


CALLER = gate.classifier_name(every_call)


@pytest.mark.parametrize(
    ("first", "second"),
    [(gate.HISTORY_CLASSIFIER, CALLER), (CALLER, gate.HISTORY_CLASSIFIER)],
)
def test_must_keep_each_classifiers_verdicts_apart_in_either_order(first: str, second: str) -> None:
    bench, path, call_id = Bench(), folder(word()), word()
    scans: dict[str, dict[str, Any]] = {path: {}}
    call = classified_call(path)
    judged = gate.ClassifiedCalls(scans, every_call, first, bench.cadence).verdict(call_id, call)
    other = gate.ClassifiedCalls(scans, no_call, second, bench.cadence).verdict(call_id, call)
    assert (judged, other) == (True, False)


@pytest.mark.parametrize(("first", "second"), [(every_call, no_call), (no_call, every_call)])
def test_must_keep_two_callers_classifiers_apart_over_one_cache_in_either_order(
    first: gate.Classifier, second: gate.Classifier
) -> None:
    bench = Bench()
    transcript = bench.transcript()
    bench.launch(transcript, bench.gate_command())
    cache = folder(word())
    first_seen, _ = gate.collect([transcript], first, cache_root=cache, cadence=bench.cadence)
    second_seen, _ = gate.collect([transcript], second, cache_root=cache, cadence=bench.cadence)
    assert (bool(first_seen), bool(second_seen)) == (first is every_call, second is every_call)


def test_must_name_a_partial_classifier_by_the_function_it_wraps() -> None:
    assert gate.classifier_name(functools.partial(every_call)) == gate.classifier_name(every_call)


def test_control_two_classifiers_get_two_names() -> None:
    assert gate.classifier_name(every_call) != gate.classifier_name(no_call)


def renamed_as(classifier: gate.Classifier, module: str, name: str) -> gate.Classifier:
    function = cast(types.FunctionType, classifier)
    copy = types.FunctionType(function.__code__, {**function.__globals__, code_digest.MODULE_NAME: module})
    copy.__qualname__ = name
    return copy


def test_must_judge_a_call_again_when_the_classifier_code_changed() -> None:
    bench, path, call_id = Bench(), folder(word()), word()
    module, name = code_digest.PACKAGE_PREFIX + generated.lowercase_token(), generated.lowercase_token()
    scans: dict[str, dict[str, Any]] = {path: {}}
    call = classified_call(path)
    gate.ClassifiedCalls(scans, renamed_as(every_call, module, name), CALLER, bench.cadence).verdict(call_id, call)
    changed = renamed_as(no_call, module, name)
    assert gate.ClassifiedCalls(scans, changed, CALLER, bench.cadence).verdict(call_id, call) is False


def verdict_after(change: Callable[[Bench], None]) -> bool | None:
    bench, path, call_id = Bench(), folder(word()), word()
    bench.skill_bootstrap(word(), word())
    scans: dict[str, dict[str, Any]] = {path: {}}
    call = classified_call(path)
    gate.ClassifiedCalls(scans, every_call, CALLER, bench.cadence).verdict(call_id, call)
    change(bench)
    same_name = renamed_as(no_call, every_call.__module__, every_call.__qualname__)
    return gate.ClassifiedCalls(scans, same_name, CALLER, bench.cadence).verdict(call_id, call)


def skill_map(bench: Bench) -> str:
    return os.path.join(bench.workspace, bench.environ[env_names.HARNESS_SKILL_COMMANDS])


def step_data_named(bench: Bench) -> None:
    bench.environ[env_names.HARNESS_GATE_STEP_DATA] = word()


def map_rewritten(bench: Bench) -> None:
    bench.files.write_text(skill_map(bench), json.dumps({word(): {word(): [word()]}}))


def map_written_again(bench: Bench) -> None:
    bench.files.write_text(skill_map(bench), bench.files.read_text(skill_map(bench)))


def test_must_judge_a_call_again_when_the_step_data_setting_changed() -> None:
    assert verdict_after(step_data_named) is False


def test_must_judge_a_call_again_when_the_skill_commands_map_changed() -> None:
    assert verdict_after(map_rewritten) is False


def test_control_a_skill_commands_map_written_with_its_same_text_keeps_the_verdict() -> None:
    assert verdict_after(map_written_again) is True


def test_control_a_call_judged_under_the_same_key_is_not_judged_again() -> None:
    bench, path, call_id = Bench(), folder(word()), word()
    scans: dict[str, dict[str, Any]] = {path: {}}
    call = classified_call(path)
    gate.ClassifiedCalls(scans, every_call, CALLER, bench.cadence).verdict(call_id, call)
    same_name = renamed_as(no_call, every_call.__module__, every_call.__qualname__)
    assert gate.ClassifiedCalls(scans, same_name, CALLER, bench.cadence).verdict(call_id, call) is True
