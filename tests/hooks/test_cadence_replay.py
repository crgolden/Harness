import copy
import dataclasses
import functools
from collections.abc import Sequence
from typing import Any

from harness.hooks import gate_cadence_check as gate
from harness.hooks import transcript_scan
from harness.testing import generated
from tests.hooks.cadence_bench import Bench
from tests.words import folder, line, word


class ReplayingBench(Bench):
    def __init__(self) -> None:
        super().__init__()
        self.written: dict[str, dict[str, dict[str, Any]]] = {}
        self.answered: dict[str, dict[str, list[Any]]] = {}
        self.history_judged: list[object] = []

    def launch(self, transcript: str, command: str) -> str:
        call = super().launch(transcript, command)
        self.written.setdefault(transcript, {})[call] = copy.deepcopy(
            self.scans[transcript][transcript_scan.GATES][call]
        )
        return call

    def finished(self, transcript: str, command: str) -> str:
        call = self.launch(transcript, command)
        self.scans[transcript][transcript_scan.RESULTS][call] = [None, None]
        self.answered.setdefault(transcript, {})[call] = [None, None]
        return call

    def judge_history(self, command: object) -> bool:
        self.history_judged.append(command)
        return super().judge_history(command)

    def read_scan(self, path: str, cache_root: str, *, fresh: bool = False) -> tuple[dict[str, Any], bool]:
        scan, read_new = super().read_scan(path, cache_root, fresh=fresh)
        if fresh:
            scan[transcript_scan.GATES].update(copy.deepcopy(self.written.get(path, {})))
            scan[transcript_scan.RESULTS].update(copy.deepcopy(self.answered.get(path, {})))
        return scan, read_new


def judge_apart(bench: Bench, command: object) -> bool:
    return bench.judge_history(command)


def judge_beside(bench: Bench, command: object) -> bool:
    return bench.judge_history(command)


def judged_by(bench: Bench, judge: Any) -> gate.Cadence:
    return dataclasses.replace(bench.cadence, history_judge=functools.partial(judge, bench))


def no_gate_finished(bench: ReplayingBench, transcript: str) -> str:
    command = line(word(), word())
    bench.not_gates.add(command)
    return bench.finished(transcript, command)


def launched_in(bench: ReplayingBench, transcript: str) -> list[str]:
    launched = [bench.gate_command() for _ in range(generated.count())]
    for command in launched:
        bench.launch(transcript, command)
    return launched


def no_call(command: object) -> None:
    return None


def collected_under(
    transcript: str, cache: str, cadences: Sequence[gate.Cadence], classifier: gate.Classifier = no_call
) -> None:
    for cadence in cadences:
        gate.collect([transcript], classifier, cache_root=cache, cadence=cadence)


def replayed_bench() -> tuple[ReplayingBench, str, str]:
    bench = ReplayingBench()
    transcript = bench.transcript()
    no_gate_finished(bench, transcript)
    return bench, transcript, folder(word())


def test_must_judge_no_replayed_call_again_once_two_history_judges_alternate() -> None:
    bench, transcript, cache = replayed_bench()
    other = judged_by(bench, judge_apart)
    collected_under(transcript, cache, (bench.cadence, other, bench.cadence, other))
    judged, reads = len(bench.history_judged), list(bench.fresh_reads)
    collected_under(transcript, cache, (bench.cadence, other))
    assert (len(bench.history_judged), bench.fresh_reads) == (judged, reads)


def test_control_a_third_history_judge_judges_the_replayed_call_again() -> None:
    bench, transcript, cache = replayed_bench()
    other = judged_by(bench, judge_apart)
    collected_under(transcript, cache, (bench.cadence, other, bench.cadence, other))
    judged, reads = len(bench.history_judged), len(bench.fresh_reads)
    collected_under(transcript, cache, (judged_by(bench, judge_beside),))
    assert (len(bench.history_judged) > judged, len(bench.fresh_reads) > reads) == (True, True)


def test_must_judge_each_launch_once_while_history_judges_alternate_over_a_replayed_scan() -> None:
    bench, transcript, cache = replayed_bench()
    launched = launched_in(bench, transcript)
    judged: list[object] = []

    def counting(command: object) -> None:
        judged.append(command)

    other = judged_by(bench, judge_apart)
    collected_under(transcript, cache, (bench.cadence, other, bench.cadence, other, bench.cadence, other), counting)
    assert (sorted(map(str, judged)), bench.fresh_reads) == (sorted(launched), [transcript])


def test_control_a_classifier_keyed_apart_judges_every_replayed_launch_again() -> None:
    bench, transcript, cache = replayed_bench()
    launched = launched_in(bench, transcript)
    judged: list[object] = []

    def counting(command: object) -> None:
        judged.append(command)

    def recounting(command: object) -> None:
        judged.append(command)

    collected_under(transcript, cache, (bench.cadence,), counting)
    collected_under(transcript, cache, (judged_by(bench, judge_apart),), recounting)
    assert sorted(map(str, judged)) == sorted(launched + launched)
