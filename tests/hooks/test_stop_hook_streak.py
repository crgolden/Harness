from harness.hooks import parking_lot_fields
from harness.hooks import stop_check as check
from harness.shared import plain_words, stop_tokens
from harness.testing import generated
from tests.words import line, word

PRIOR = {check.STATE_KIND: stop_tokens.WAITING, check.STATE_TAG: check.WAIT_CLAIM}
REFUSED = check.WAIT_CLAIM.rstrip(stop_tokens.TOKEN_COLON)


def said(token: str, *words: str) -> str:
    return token + stop_tokens.TOKEN_COLON + plain_words.SPACE + line(*words)


def short_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def test_a_different_token_after_a_refusal_is_a_switch() -> None:
    assert check.token_switch(PRIOR, said(stop_tokens.NEEDED, word()), check.NO_COUNT) == (REFUSED, stop_tokens.NEEDED)


def test_a_question_after_a_refused_token_is_a_switch() -> None:
    asked = line(word(), word()) + stop_tokens.QUESTION_MARK
    assert check.token_switch(PRIOR, asked, check.NO_COUNT) == (REFUSED, parking_lot_fields.QUESTION)


def test_the_same_ask_put_again_while_it_is_pending_is_a_switch() -> None:
    short = short_id()
    switched = check.token_switch(
        PRIOR, said(stop_tokens.WAITING, short), check.NO_COUNT, asks=[short], refused_pending=True
    )
    assert switched == (REFUSED, check.ASK_PUT_AGAIN_AFTER_THE_REFUSED_STOP_S)


def test_control_a_tool_call_since_the_refusal_ends_the_switch() -> None:
    assert check.token_switch(PRIOR, said(stop_tokens.NEEDED, word()), generated.count()) is None


def test_control_the_same_token_again_is_no_switch() -> None:
    assert check.token_switch(PRIOR, said(stop_tokens.WAITING, word()), check.NO_COUNT) is None


def test_control_a_line_that_claims_no_stop_is_never_a_switch() -> None:
    assert check.token_switch(PRIOR, line(word(), word()) + plain_words.FULL_STOP, check.NO_COUNT) is None


def test_control_no_refused_stop_before_means_no_switch() -> None:
    assert check.token_switch({}, said(stop_tokens.NEEDED, word()), check.NO_COUNT) is None
