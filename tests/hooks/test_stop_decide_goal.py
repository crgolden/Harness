from harness.hooks import stop_check as check
from harness.shared import plain_words
from tests.words import phrase, word

RAGGED_SPACE = "  \n\t "


def test_must_carve_the_operator_s_grant_out_of_the_goal_veto() -> None:
    assert check.carves_out(check.GRANT_SIGNAL) is True


def test_must_carve_a_refusal_out_of_the_goal_veto() -> None:
    assert check.carves_out(check.REFUSAL_PREFIX + word()) is True


def test_must_carve_a_stop_with_no_text_out_of_the_goal_veto() -> None:
    assert check.carves_out(check.NO_TEXT_SIGNAL) is True


def test_control_an_earned_question_stays_under_the_goal_veto() -> None:
    assert check.carves_out(check.QUESTION_SIGNAL) is False


def test_control_no_signal_stays_under_the_goal_veto() -> None:
    assert check.carves_out(None) is False


def test_must_carry_the_operator_s_goal_with_its_whitespace_folded() -> None:
    words = phrase().split(plain_words.SPACE)
    assert plain_words.SPACE.join(words) in check.goal_reason(RAGGED_SPACE.join(words))


def test_must_earn_nothing_for_a_stop_that_echoes_the_goal_refusal() -> None:
    assert check.stop_kind(check.goal_reason(phrase())) is None
