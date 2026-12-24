import types

from harness.hooks import master_session
from harness.hooks import stop_check as gate
from harness.shared import plain_words, stop_tokens, text_lines
from tests.words import line, phrase, word

MASTER = {master_session.MASTER_SESSION_VARIABLE: master_session.SET}


def done_line() -> str:
    return line(stop_tokens.DONE + stop_tokens.TOKEN_COLON, phrase())


def message(*lines: str) -> str:
    return text_lines.LINE_END.join(lines)


def test_must_read_the_masters_done_line_as_its_claim() -> None:
    assert gate.master_claims_done(message(phrase(), done_line()), MASTER) is True


def test_control_a_session_not_started_as_the_master_claims_nothing() -> None:
    assert gate.master_claims_done(done_line(), {}) is False


def test_control_a_master_variable_holding_another_value_claims_nothing() -> None:
    assert gate.master_claims_done(done_line(), {master_session.MASTER_SESSION_VARIABLE: word()}) is False


def test_control_a_done_line_inside_a_fence_is_no_claim() -> None:
    fenced = message(plain_words.FENCE, done_line(), plain_words.FENCE)
    assert gate.master_claims_done(fenced, MASTER) is False


def test_control_a_done_token_mid_line_is_no_claim() -> None:
    assert gate.master_claims_done(line(word(), done_line()), MASTER) is False


def test_control_no_text_is_no_claim() -> None:
    assert gate.master_claims_done(None, MASTER) is False


def test_must_refuse_the_masters_done_with_its_own_reason() -> None:
    names = {name: None for name, _ in gate.REFUSALS}
    refusals = gate.every_refusal(types.SimpleNamespace(**{**names, gate.MASTER_DONE: True}))
    assert refusals == [(gate.refused(gate.MASTER_DONE_REASON), gate.MASTER_DONE_TAG)]
