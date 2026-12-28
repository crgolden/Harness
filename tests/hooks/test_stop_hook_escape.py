from collections.abc import Callable, Sequence

from harness.hooks import goal_pin, parking_lot_fields, question_mentions
from harness.hooks import stop_check as check
from harness.shared import hook_marks, plain_words, stop_tokens, text_lines
from harness.testing import generated
from tests import picks
from tests.words import QUOTE, folder, line, word

SHORT = parking_lot_fields.QUESTION_LETTER + str(generated.number())
OPEN_WORD = picks.first(question_mentions.OPEN_CLAIM_PHRASES)
OPERATOR_ASK = line(word(), word(), SHORT, word(), OPEN_WORD)


def answered() -> set[str]:
    return {SHORT + parking_lot_fields.ID_JOIN + word()}


def quoted(text: str) -> str:
    return QUOTE + text + QUOTE


SAYING = {goal_pin.normalised_words(OPERATOR_ASK): [goal_pin.normalised_words(OPERATOR_ASK)]}


def operator_said(quote: str) -> list[str]:
    return SAYING.get(goal_pin.normalised_words(quote), [])


def claims(
    text: str, operator_words: Callable[[str], list[str]] | None = None, sources: Sequence[str] = ()
) -> list[tuple[str, str, str]]:
    return check.answered_question_claimed_open([(check.YOUR_MESSAGE, text)], answered, sources, None, operator_words)


def shorts(found: list[tuple[str, str, str]]) -> list[str]:
    return [short for short, _, _ in found]


def said(token: str, *words: str) -> str:
    return token + stop_tokens.TOKEN_COLON + plain_words.SPACE + line(*words)


def state(kind: str | None, tag: str | None) -> dict[str, str | None]:
    return {check.STATE_KIND: kind, check.STATE_TAG: tag}


def test_control_a_quote_of_an_old_operator_message_is_no_claim() -> None:
    text = line(word(), quoted(OPERATOR_ASK + stop_tokens.QUESTION_MARK))
    assert claims(text, operator_said) == []


def test_must_block_a_quote_of_the_sessions_own_words_is_still_a_claim() -> None:
    text = line(word(), quoted(line(SHORT, word(), OPEN_WORD, word())))
    assert shorts(claims(text, operator_said)) == [SHORT]


def test_must_block_an_unquoted_claim_is_charged_whatever_the_operator_wrote() -> None:
    text = line(SHORT, word(), OPEN_WORD) + plain_words.FULL_STOP
    assert shorts(claims(text, operator_said)) == [SHORT]


def test_control_the_operator_corpus_is_not_read_when_the_turn_sources_cover_the_quote() -> None:
    calls: list[str] = []

    def operator_words(quote: str) -> list[str]:
        calls.append(quote)
        return []

    text = line(word(), quoted(OPERATOR_ASK))
    assert (claims(text, operator_words, sources=[OPERATOR_ASK]), calls) == ([], [])


def test_must_ask_the_operator_corpus_for_the_quote_the_turn_sources_lack() -> None:
    calls: list[str] = []

    def operator_words(quote: str) -> list[str]:
        calls.append(quote)
        return operator_said(quote)

    claims(line(word(), quoted(OPERATOR_ASK)), operator_words)
    assert calls == [OPERATOR_ASK]


def test_control_a_quote_of_marks_alone_asks_the_operator_corpus_nothing() -> None:
    calls: list[str] = []

    def operator_words(quote: str) -> list[str]:
        calls.append(quote)
        return []

    claims(line(SHORT, quoted(stop_tokens.QUESTION_MARK), OPEN_WORD), operator_words)
    assert calls == []


def test_control_a_new_token_after_an_answered_claim_refusal_is_no_switch() -> None:
    prior = state(parking_lot_fields.QUESTION, check.ANSWERED_CLAIM)
    assert check.token_switch(prior, said(stop_tokens.NEEDED, SHORT, word()), check.NO_COUNT) is None


def test_control_a_repeat_prefixed_answered_claim_refusal_is_no_switch_either() -> None:
    prior = state(parking_lot_fields.QUESTION, check.REPEAT_REFUSED_TAG + check.ANSWERED_CLAIM)
    assert check.token_switch(prior, said(stop_tokens.NEEDED, SHORT, word()), check.NO_COUNT) is None


def test_must_block_the_screen_line_stays_one_line_without_the_help_line() -> None:
    reason = hook_marks.STOP_HOOK_MARK + plain_words.SPACE + generated.text()
    shown = check.unearned_text(reason, word(), folder(word(), word()))
    assert (check.said(check.HOOK_HELPS) in shown, text_lines.LINE_END in shown) == (False, False)


def test_must_block_a_new_token_after_a_refused_token_is_still_a_switch_with_no_tag() -> None:
    switched = check.token_switch(state(stop_tokens.DONE, None), said(stop_tokens.WAITING, word()), check.NO_COUNT)
    assert switched == (check.NO_STOP_TAG, stop_tokens.WAITING)
