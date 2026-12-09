import types

from harness.hooks import merged_branches, stop_tokens
from harness.hooks import stop_check as gate
from harness.shared import text_lines
from tests.words import line, phrase, word


def test_must_owe_the_landing_work_for_a_handed_off_stop() -> None:
    assert gate.landing_owed(gate.BLOCKER_SIGNAL, False) is True


def test_control_an_ask_for_the_goal_owes_no_landing_work() -> None:
    assert gate.landing_owed(gate.BLOCKER_SIGNAL, True) is False


def test_control_the_operators_grant_owes_no_landing_work() -> None:
    assert gate.landing_owed(gate.GRANT_SIGNAL, False) is False


def test_control_a_stop_for_the_operators_queued_input_owes_no_landing_work() -> None:
    assert gate.landing_owed(gate.QUEUED_INPUT_SIGNAL, False) is False


def test_control_a_stop_with_no_text_owes_no_landing_work() -> None:
    assert gate.landing_owed(gate.NO_TEXT_SIGNAL, False) is False


def test_control_a_refusal_owes_no_landing_work() -> None:
    assert gate.landing_owed(gate.REFUSAL_PREFIX + word(), False) is False


def test_control_no_signal_owes_no_landing_work() -> None:
    assert gate.landing_owed(None, False) is False


def test_must_read_a_done_line_as_finishing() -> None:
    text = text_lines.LINE_END.join((phrase(), line(stop_tokens.DONE + stop_tokens.TOKEN_COLON, phrase())))
    assert gate.finishing_stop(text) is True


def test_control_a_stop_with_no_done_line_is_not_finishing() -> None:
    assert gate.finishing_stop(line(stop_tokens.NEEDED + stop_tokens.TOKEN_COLON, phrase())) is False


def test_must_refuse_a_merged_branch_left_in_place_naming_every_command_owed() -> None:
    names = {name: None for name, _ in gate.REFUSALS}
    owed = [phrase(), phrase()]
    refusals = gate.every_refusal(types.SimpleNamespace(**{**names, gate.MERGED_LEFT: owed}))
    reason = gate.refused(merged_branches.MERGED_BRANCH_REASON, problems=text_lines.LINE_END.join(owed))
    assert refusals == [(reason, gate.MERGED_BRANCH_TAG)]
