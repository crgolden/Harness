import types

import pytest

from harness.hooks import stop_check as check
from tests.fakes import fake_adapters
from tests.words import word


class Loader:
    def __init__(self) -> None:
        self.calls: list[None] = []

    def __call__(self) -> types.ModuleType | None:
        self.calls.append(None)
        return None

    @property
    def asked(self) -> bool:
        return self.calls != []


def test_must_load_the_cadence_hook_through_the_decisions_loader() -> None:
    loader = Loader()
    with check.decision_loader(loader):
        check.cadence_module(adapters=fake_adapters())
    assert loader.asked


def test_must_hold_no_loader_once_the_decision_ends() -> None:
    with check.decision_loader(Loader()):
        pass
    assert check.CADENCE_LOADER not in check.DECISION_STATE


def test_must_hold_no_loader_once_a_decision_raises() -> None:
    with pytest.raises(LookupError), check.decision_loader(Loader()):
        raise LookupError(word())
    assert check.CADENCE_LOADER not in check.DECISION_STATE


def test_must_start_each_decision_from_empty_state() -> None:
    key = word()
    check.DECISION_STATE[key] = word()
    with check.decision_loader(Loader()):
        held = key in check.DECISION_STATE
    assert held is False


def test_control_a_decision_given_no_loader_never_reaches_an_earlier_one() -> None:
    earlier = Loader()
    with check.decision_loader(earlier):
        pass
    with check.decision_loader(None):
        check.cadence_module(adapters=fake_adapters())
    assert earlier.calls == []
