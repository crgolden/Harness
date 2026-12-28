import pytest

from harness.hooks import stop_check as check
from tests.words import word


def stated(signal: str, clause: str) -> str:
    return check.said(
        check.GOAL_HELD_STOP_REASON,
        signal=signal.removeprefix(check.ALLOW_PREFIX),
        clause=clause,
        rule=check.said(check.GOAL_FEEDBACK_RULE),
    )


def test_must_say_a_refusal_declines_the_request() -> None:
    signal = check.REFUSAL_PREFIX + word()
    assert stated(signal, check.said(check.REFUSAL_CLAUSE)) in check.goal_held_reason(signal)


@pytest.mark.parametrize("signal", sorted(check.GOAL_HELD_CLAUSES))
def test_each_signal_gives_its_own_clause_and_names_itself(signal: str) -> None:
    assert stated(signal, check.GOAL_HELD_CLAUSES[signal]) in check.goal_held_reason(signal)


@pytest.mark.parametrize("signal", sorted(check.GOAL_HELD_CLAUSES))
def test_must_tell_the_next_turn_what_goal_feedback_owes(signal: str) -> None:
    assert check.goal_held_reason(signal).endswith(check.said(check.GOAL_FEEDBACK_RULE))


def test_must_tell_the_turn_after_a_refusal_what_goal_feedback_owes() -> None:
    assert check.goal_held_reason(check.REFUSAL_PREFIX + word()).endswith(check.said(check.GOAL_FEEDBACK_RULE))
