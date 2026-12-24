import types

from harness.hooks import stop_check as gate
from harness.shared import stop_tokens
from tests import picks
from tests.hooks.stop_bench import quiet
from tests.words import phrase, word


def first_tag(v: types.SimpleNamespace) -> str:
    return picks.second(picks.first(gate.every_refusal(v)))


def needed(words: str) -> str:
    return stop_tokens.NEEDED + stop_tokens.TOKEN_COLON + " " + words


def test_must_refuse_an_unaccepted_done_under_its_own_tag() -> None:
    assert first_tag(quiet(**{gate.UNACCEPTED: word()})) == gate.DONE_UNACCEPTED_TAG


def test_must_name_the_failing_acceptance_check_in_the_refusal() -> None:
    problem = word()
    reason = picks.first(picks.first(gate.every_refusal(quiet(**{gate.UNACCEPTED: problem}))))
    assert problem in reason


def test_must_refuse_a_stop_that_misstates_the_goal_under_the_goal_tag() -> None:
    assert first_tag(quiet(misstated=True, goal=phrase())) == gate.GOAL_TAG


def test_must_refuse_an_ask_to_commit_with_no_message_under_its_tag() -> None:
    assert first_tag(quiet(commit_ask=True)) == gate.COMMIT_ASK_TAG


def test_must_refuse_an_ask_to_land_a_peer_s_change_naming_the_peer() -> None:
    peer = word()
    reason, tag = picks.first(gate.every_refusal(quiet(peer_landing=peer)))
    assert (tag, peer in reason) == (gate.PEER_LANDING_TAG, True)


def test_must_judge_a_needed_line_omitting_the_goal_as_misstating_it() -> None:
    assert gate.stop_misstates_the_goal(needed(phrase()), gate.BLOCKER_SIGNAL, phrase()) is True


def test_must_judge_a_closing_question_omitting_the_goal_as_misstating_it() -> None:
    question = phrase() + stop_tokens.QUESTION_MARK
    assert gate.stop_misstates_the_goal(question, gate.QUESTION_SIGNAL, phrase()) is True


def test_control_a_needed_line_restating_the_goal_misstates_nothing() -> None:
    goal = phrase()
    assert gate.stop_misstates_the_goal(needed(phrase() + " " + goal), gate.BLOCKER_SIGNAL, goal) is False


def test_control_an_ask_judged_as_no_hand_off_owes_no_goal() -> None:
    assert gate.stop_misstates_the_goal(needed(phrase()), gate.OWN_GATE_SIGNAL, phrase()) is False


def test_control_no_goal_pinned_is_never_misstated() -> None:
    assert gate.stop_misstates_the_goal(needed(phrase()), gate.BLOCKER_SIGNAL, None) is False
