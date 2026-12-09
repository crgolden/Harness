from harness.hooks import stop_check as gate
from tests.words import phrase, word

FOLDED_SPACE = " "
RAGGED_SPACE = "  \n\t "


def test_must_carve_the_operator_s_grant_out_of_the_goal_veto() -> None:
    assert gate.carves_out(gate.GRANT_SIGNAL) is True


def test_must_carve_a_stop_for_the_operators_queued_input_out_of_the_goal_veto() -> None:
    assert gate.carves_out(gate.QUEUED_INPUT_SIGNAL) is True


def test_must_carve_a_refusal_out_of_the_goal_veto() -> None:
    assert gate.carves_out(gate.REFUSAL_PREFIX + word()) is True


def test_must_carve_a_stop_with_no_text_out_of_the_goal_veto() -> None:
    assert gate.carves_out(gate.NO_TEXT_SIGNAL) is True


def test_control_an_earned_question_stays_under_the_goal_veto() -> None:
    assert gate.carves_out(gate.QUESTION_SIGNAL) is False


def test_control_no_signal_stays_under_the_goal_veto() -> None:
    assert gate.carves_out(None) is False


def test_must_carry_the_operator_s_goal_with_its_whitespace_folded() -> None:
    words = phrase().split(FOLDED_SPACE)
    assert FOLDED_SPACE.join(words) in gate.goal_reason(RAGGED_SPACE.join(words))


def test_must_earn_nothing_for_a_stop_that_echoes_the_goal_refusal() -> None:
    assert gate.stop_kind(gate.goal_reason(phrase())) is None
