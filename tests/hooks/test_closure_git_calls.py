import inspect
import os
import types
from collections.abc import Iterable, Iterator

import pytest

from harness.hooks import parking_lot_commits
from harness.hooks import stop_check as gate
from harness.shared import gate_status
from harness.testing import generated
from tests.fakes import fake_adapters
from tests.hooks.stop_bench import Recorder
from tests.words import word


@pytest.fixture(autouse=True)
def no_decision() -> Iterator[None]:
    gate.DECISION_STATE.clear()
    yield
    gate.DECISION_STATE.clear()


def untimed(module: types.ModuleType, names: Iterable[str]) -> list[str]:
    return [name for name in names if inspect.unwrap(getattr(module, name)) is getattr(module, name)]


def read_twice(landing: Recorder) -> None:
    repo, workspace, session = generated.repo_name(), word(), generated.session_id()
    checkout, adapters = os.path.join(workspace, repo), fake_adapters()
    gate.decision_landing_state(repo, workspace, session, checkout, adapters=adapters, landing=landing)
    gate.decision_landing_state(repo, workspace, session, checkout, adapters=adapters, landing=landing)


def test_a_decision_shares_one_cache_of_each_kind() -> None:
    gate.DECISION_STATE[gate.DECIDING] = True
    assert gate.decision_cache(gate.GIT_STATE) is gate.decision_cache(gate.GIT_STATE)


def test_control_outside_a_decision_every_cache_is_fresh() -> None:
    assert gate.decision_cache(gate.GIT_STATE) is not gate.decision_cache(gate.GIT_STATE)


def test_a_decision_reads_a_checkouts_landing_state_once() -> None:
    gate.DECISION_STATE[gate.DECIDING] = True
    landing = Recorder((gate_status.GREEN_CURRENT, generated.text(), []))
    read_twice(landing)
    assert landing.calls == [landing.last_call]


def test_control_outside_a_decision_every_landing_state_read_runs() -> None:
    landing = Recorder((gate_status.GREEN_CURRENT, generated.text(), []))
    read_twice(landing)
    assert landing.calls == [landing.last_call, landing.last_call]


def test_must_hand_the_landing_read_the_checkout_and_the_adapters() -> None:
    landing, adapters = Recorder((gate_status.GREEN_CURRENT, None, [])), fake_adapters()
    repo, workspace, session, checkout = generated.repo_name(), word(), generated.session_id(), word()
    gate.decision_landing_state(repo, workspace, session, checkout, adapters=adapters, landing=landing)
    assert (landing.args, landing.kwargs) == ((repo, workspace, session, checkout), dict(commits=adapters))


def test_the_gate_record_reads_are_timed_under_their_prefix() -> None:
    module = parking_lot_commits.gate_status_module()
    assert untimed(module, parking_lot_commits.GATE_STATUS_TIMED) == []
