from harness.hooks import parked_questions
from harness.hooks import stop_check as check


def test_must_owe_no_peer_reply_on_the_operator_s_grant() -> None:
    assert check.owes_no_peer_reply(True, False, check.GRANT_SIGNAL) is True


def test_must_owe_no_peer_reply_on_the_ask_for_a_goal() -> None:
    assert check.owes_no_peer_reply(False, True, parked_questions.BLOCKER_SIGNAL) is True


def test_must_owe_no_peer_reply_on_a_messenger_s_stop() -> None:
    assert check.owes_no_peer_reply(False, False, check.POKE_SIGNAL) is True


def test_control_an_earned_question_still_owes_the_peer_its_reply() -> None:
    assert check.owes_no_peer_reply(False, False, check.QUESTION_SIGNAL) is False
