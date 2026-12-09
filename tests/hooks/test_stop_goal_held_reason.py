import pytest

from harness.hooks import stop_check as gate
from tests.words import word


def stated(signal: str, clause: str) -> str:
    return gate.said(gate.GOAL_HELD_STOP_REASON, signal=signal.removeprefix(gate.ALLOW_PREFIX), clause=clause)


def test_must_say_a_refusal_declines_the_request() -> None:
    signal = gate.REFUSAL_PREFIX + word()
    assert stated(signal, gate.said(gate.REFUSAL_CLAUSE)) in gate.goal_held_reason(signal)


@pytest.mark.parametrize("signal", sorted(gate.GOAL_HELD_CLAUSES))
def test_each_signal_gives_its_own_clause_and_names_itself(signal: str) -> None:
    assert stated(signal, gate.GOAL_HELD_CLAUSES[signal]) in gate.goal_held_reason(signal)
