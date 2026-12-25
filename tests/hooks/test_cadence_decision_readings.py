from typing import Any

from harness.hooks import gate_cadence_check as check
from harness.shared import git_args
from harness.transcripts import handle
from tests import picks
from tests.hooks.cadence_bench import Bench
from tests.words import word

HEAD_QUERY = [git_args.REV_PARSE, git_args.HEAD]


class Deciding:
    def __init__(self, bench: Bench) -> None:
        self.bench = bench
        self.seen: list[object] = []
        self.handed: list[check.Cadence | None] = []

    def __call__(self, *arguments: Any, cadence: check.Cadence | None = None, **options: Any) -> check.Decision:
        self.handed.append(cadence)
        memo, statuses = self.bench.cadence.readings.memo, check.gate_status_module().DECISION_STATUSES
        self.seen.extend([None if memo is None else dict(memo), None if statuses is None else dict(statuses)])
        check.run_git(self.bench.checkout, HEAD_QUERY, cadence=self.bench.cadence)
        check.run_git(self.bench.checkout, HEAD_QUERY, cadence=self.bench.cadence)
        return check.DEFER, None


def decided(bench: Bench, deciding: Deciding) -> check.Decision:
    return check.timed_decide(word(), handle.EMPTY, cadence=bench.cadence, deciding=deciding)


def test_must_answer_a_repeated_git_query_once_within_one_decision() -> None:
    bench = Bench()
    decided(bench, Deciding(bench))
    assert bench.git.calls == [picks.first(bench.git.calls)]


def test_control_a_repeated_git_query_outside_a_decision_runs_each_time() -> None:
    bench = Bench()
    check.run_git(bench.checkout, HEAD_QUERY, cadence=bench.cadence)
    check.run_git(bench.checkout, HEAD_QUERY, cadence=bench.cadence)
    assert bench.git.calls == [picks.first(bench.git.calls), picks.first(bench.git.calls)]


def test_must_open_both_readings_for_the_decision() -> None:
    bench = Bench()
    deciding = Deciding(bench)
    decided(bench, deciding)
    assert deciding.seen == [{}, {}]


def test_must_close_both_readings_once_the_decision_ends() -> None:
    bench = Bench()
    decided(bench, Deciding(bench))
    assert (bench.cadence.readings.memo, check.gate_status_module().DECISION_STATUSES) == (None, None)


def test_must_hand_the_decision_its_cadence() -> None:
    bench = Bench()
    deciding = Deciding(bench)
    decided(bench, deciding)
    assert deciding.handed == [bench.cadence]
