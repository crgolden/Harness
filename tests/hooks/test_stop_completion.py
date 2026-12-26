from typing import Any

from harness.hooks import stop_check as check
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import bound, fake_adapters
from tests.hooks.stop_bench import FakeCadence, Raising, Recorder
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, word


class Bench:
    def __init__(self) -> None:
        self.transcript = transcript_fixtures.placed(folder(word()), generated.session_id())
        self.cadence: Any = FakeCadence()
        self.declared: Any = Recorder(None)
        self.cache: dict[Any, Any] = {}
        self.caches = Recorder(self.cache)
        self.closure: Any = Recorder(None)
        self.root = Recorder(folder(word()))
        self.errors: list[BaseException] = []

    @property
    def completion(self) -> check.Completion:
        return check.Completion(
            cadence_module=lambda: self.cadence,
            declaration_problem=self.declared,
            decision_cache=self.caches,
            done_problem=self.closure,
            workspace_root=self.root,
            record=self.errors.append,
        )

    def problem(self, workspace: str | None = None) -> str | None:
        return check.completion_work_product_problem(self.transcript, workspace, completion=self.completion)


def test_must_build_the_live_bundle_from_the_module_readers() -> None:
    adapters = fake_adapters()
    reads = check.process_completion(adapters)
    loader, declared = reads.cadence_module, reads.declaration_problem
    assert (
        bound(loader),
        bound(declared),
        reads.decision_cache,
    ) == (
        (check.cadence_module, dict(adapters=adapters)),
        (check.declaration_problem, dict(stamp=adapters)),
        check.decision_cache,
    )


def test_control_no_transcript_owes_nothing_and_reads_nothing() -> None:
    bench = Bench()
    found = check.completion_work_product_problem(handle.EMPTY, completion=bench.completion)
    assert (found, bench.declared.asked) == (None, False)


def test_control_no_cadence_hook_owes_nothing() -> None:
    bench = Bench()
    bench.cadence = None
    assert (bench.problem(), bench.declared.asked) == (None, False)


def test_must_name_the_repo_and_the_declaration_problem() -> None:
    bench = Bench()
    repo, reason = generated.repo_name(), line(word(), word())
    bench.declared.answer = (repo, reason)
    assert bench.problem() == check.DECLARATION_PROBLEM_LINE.format(repo=repo, problem=reason)


def test_must_judge_no_closure_beside_a_declaration_problem() -> None:
    bench = Bench()
    bench.declared.answer = (generated.repo_name(), word())
    bench.problem()
    assert bench.closure.asked is False


def test_must_hand_the_declaration_check_the_cadence_transcript_and_named_workspace() -> None:
    bench, workspace = Bench(), folder(word())
    bench.problem(workspace)
    assert bench.declared.args == (bench.cadence, bench.transcript, workspace)


def test_must_judge_the_workspace_root_when_none_is_named() -> None:
    bench = Bench()
    bench.problem()
    assert picks.last(bench.declared.args) == bench.root.answer


def test_must_lead_the_closure_problem_with_its_mark() -> None:
    bench = Bench()
    bench.closure.answer = line(word(), word())
    assert bench.problem() == check.CLOSURE_PROBLEM_LEAD + bench.closure.answer


def test_must_hand_the_closure_the_cadence_transcript_workspace_and_both_caches() -> None:
    bench, workspace = Bench(), folder(word())
    bench.problem(workspace)
    assert (bench.closure.args, bench.closure.kwargs) == (
        (bench.cadence, bench.transcript, workspace),
        dict(cache=bench.cache, held_edits=bench.cache),
    )


def test_must_take_the_decision_s_git_and_edits_caches() -> None:
    bench = Bench()
    bench.problem()
    assert [picks.first(args) for args, _ in bench.caches.calls] == [check.GIT_STATE, check.SESSION_EDITS]


def test_control_a_closed_work_product_owes_nothing() -> None:
    bench = Bench()
    assert bench.problem() is None


def test_must_record_a_check_that_raised_and_owe_nothing() -> None:
    bench, raising = Bench(), Raising()
    bench.closure = raising
    found = bench.problem()
    assert (found, str(picks.first(bench.errors))) == (None, raising.message)
