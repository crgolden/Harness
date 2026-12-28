import inspect
import os
import types
from collections.abc import Iterable, Iterator

import pytest

from harness.hooks import parking_lot_commits
from harness.hooks import stop_check as check
from harness.shared import gate_status
from harness.testing import generated
from tests import picks
from tests.fakes import fake_adapters
from tests.hooks import items_bench
from tests.hooks import test_stop_peer_waits as peer_waits
from tests.hooks import test_stop_queued_gate as queued_gate
from tests.hooks.stop_bench import Recorder
from tests.words import word


@pytest.fixture(autouse=True)
def no_decision() -> Iterator[None]:
    check.DECISION_STATE.clear()
    yield
    check.DECISION_STATE.clear()


def untimed(module: types.ModuleType, names: Iterable[str]) -> list[str]:
    return [name for name in names if inspect.unwrap(getattr(module, name)) is getattr(module, name)]


def read_twice(landing: Recorder) -> None:
    repo, workspace, session = generated.repo_name(), word(), generated.session_id()
    checkout, adapters = os.path.join(workspace, repo), fake_adapters()
    check.decision_landing_state(repo, workspace, session, checkout, adapters=adapters, landing=landing)
    check.decision_landing_state(repo, workspace, session, checkout, adapters=adapters, landing=landing)


def test_a_decision_shares_one_cache_of_each_kind() -> None:
    check.DECISION_STATE[check.DECIDING] = True
    assert check.decision_cache(check.GIT_STATE) is check.decision_cache(check.GIT_STATE)


def test_control_outside_a_decision_every_cache_is_fresh() -> None:
    assert check.decision_cache(check.GIT_STATE) is not check.decision_cache(check.GIT_STATE)


def test_a_decision_reads_a_checkouts_landing_state_once() -> None:
    check.DECISION_STATE[check.DECIDING] = True
    landing = Recorder((gate_status.GREEN_CURRENT, generated.text(), []))
    read_twice(landing)
    assert landing.calls == [landing.last_call]


def test_control_outside_a_decision_every_landing_state_read_runs() -> None:
    landing = Recorder((gate_status.GREEN_CURRENT, generated.text(), []))
    read_twice(landing)
    assert landing.calls == [landing.last_call, landing.last_call]


def refused_queued_line() -> Recorder:
    measured, peer, closure = peer_waits.Bench(), generated.session_id(), Recorder(word())
    measured.closure = closure
    measured.item(generated.repo_name(), **peer_waits.peer_wait(peer))
    text, found = peer_waits.queued_line(peer), queued_gate.bench()
    measured.queued(text)
    check.unaccepted_wait_claim(
        text,
        False,
        measured.transcript,
        workspace=measured.workspace,
        queues=found.queues,
        waits=queued_gate.waits_of(found),
        peer_waits=measured.waits,
    )
    return closure


def test_a_decision_judges_a_queued_lines_peer_waits_once() -> None:
    check.DECISION_STATE[check.DECIDING] = True
    closure = refused_queued_line()
    assert [args for args, _ in closure.calls] == [closure.args]


def test_control_outside_a_decision_a_queued_lines_peer_waits_are_judged_each_time() -> None:
    closure = refused_queued_line()
    assert [args for args, _ in closure.calls] == [closure.args, closure.args]


def workable_twice() -> items_bench.Bench:
    bench = items_bench.Bench()
    bench.cadence.declare({word(): [(word(), False)]})
    check.workable_item_or_holds(bench.transcript, items=bench.items)
    check.workable_item_or_holds(bench.transcript, items=bench.items)
    return bench


def test_a_decision_finds_its_workable_item_once() -> None:
    check.DECISION_STATE[check.DECIDING] = True
    bench = workable_twice()
    assert bench.gating.calls == [bench.gating.last_call]


def test_control_outside_a_decision_the_workable_item_is_found_each_time() -> None:
    bench = workable_twice()
    assert [picks.first(args) for args, _ in bench.gating.calls] == [bench.transcript, bench.transcript]


def test_must_hand_the_landing_read_the_checkout_and_the_adapters() -> None:
    landing, adapters = Recorder((gate_status.GREEN_CURRENT, None, [])), fake_adapters()
    repo, workspace, session, checkout = generated.repo_name(), word(), generated.session_id(), word()
    check.decision_landing_state(repo, workspace, session, checkout, adapters=adapters, landing=landing)
    assert (landing.args, landing.kwargs) == ((repo, workspace, session, checkout), dict(commits=adapters))


def test_the_gate_record_reads_are_timed_under_their_prefix() -> None:
    module = parking_lot_commits.gate_status_module()
    assert untimed(module, parking_lot_commits.GATE_STATUS_TIMED) == []
