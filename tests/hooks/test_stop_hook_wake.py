import pytest

from harness.hooks import parking_lot_fields, question_mentions
from harness.hooks import stop_check as check
from harness.shared import plain_words, stop_tokens, text_lines
from harness.testing import generated
from tests import picks
from tests.words import line, word


def test_must_read_a_turn_no_operator_wrote_with_an_ask_pending_as_a_wake() -> None:
    assert check.quiet_wake_possible(None, True, False, [word()]) is True


def test_must_read_a_turn_after_a_refused_ask_as_a_wake() -> None:
    assert check.quiet_wake_possible(None, False, True, [word()]) is True


def test_control_a_turn_the_operator_wrote_is_no_wake() -> None:
    assert check.quiet_wake_possible(None, False, False, [word()]) is False


def test_control_no_pending_ask_is_no_wake() -> None:
    assert check.quiet_wake_possible(None, True, False, []) is False


def test_control_a_stop_already_earned_is_no_wake() -> None:
    assert check.quiet_wake_possible(word(), True, False, [word()]) is False


def test_must_earn_the_quiet_wake_stop_for_a_quiet_line() -> None:
    assert check.asked_signal(word(), True, True) == check.QUIET_WAKE_SIGNAL


def test_must_earn_nothing_for_a_repeated_ask() -> None:
    assert check.asked_signal(word(), False, True) is None


def test_control_a_new_ask_keeps_its_signal() -> None:
    signal = word()
    assert check.asked_signal(signal, False, False) == signal


def short_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def other_id(taken: str) -> str:
    found = short_id()
    return found if found != taken else other_id(taken)


def asked(*shorts: str) -> list[str]:
    return [line(short, generated.text()) for short in shorts]


def asked_again(*shorts: str) -> str:
    return check.said(check.ASKS_AGAIN_PROBLEM, ids=check.ASKED_IDS_JOIN.join(sorted(shorts)))


def open_claim(open_claim_phrase: str = picks.first(question_mentions.OPEN_CLAIM_PHRASES)) -> str:
    return open_claim_phrase


def promise(announce_phrase: str = picks.first(check.ANNOUNCE_PHRASES)) -> str:
    return announce_phrase


@pytest.mark.parametrize("open_claim_phrase", question_mentions.OPEN_CLAIM_PHRASES)
def test_must_refuse_a_status_claim_on_the_asked_question(open_claim_phrase: str) -> None:
    short = short_id()
    assert check.loud_wake_problem(
        line(word(), short, open_claim(open_claim_phrase=open_claim_phrase)), asked(short)
    ) == asked_again(short)


def test_must_refuse_a_re_ask_of_the_asked_question() -> None:
    short = short_id()
    text = line(word(), short) + stop_tokens.QUESTION_MARK
    assert check.loud_wake_problem(text, asked(short)) == asked_again(short)


def test_must_refuse_a_stop_line_naming_the_asked_question() -> None:
    short = short_id()
    text = stop_tokens.NEEDED + stop_tokens.TOKEN_COLON + plain_words.SPACE + line(short, word())
    assert check.loud_wake_problem(text, asked(short)) == asked_again(short)


def test_must_refuse_the_asked_question_named_in_capitals() -> None:
    short = short_id()
    assert check.loud_wake_problem(line(short.upper(), open_claim()), asked(short)) == asked_again(short)


def test_must_name_every_asked_question_the_line_asks_about() -> None:
    first = short_id()
    second = other_id(first)
    text = line(first, second, open_claim())
    assert check.loud_wake_problem(text, asked(first, second)) == asked_again(first, second)


def test_control_an_id_no_pending_ask_names_is_quiet() -> None:
    short = short_id()
    text = line(other_id(short), open_claim())
    assert check.loud_wake_problem(text, asked(short)) is None


def test_control_a_report_naming_the_asked_question_is_quiet() -> None:
    short = short_id()
    assert check.loud_wake_problem(line(word(), short, word()), asked(short)) is None


def test_control_a_report_of_many_lines_is_quiet() -> None:
    text = text_lines.LINE_END.join((generated.text(), generated.text()))
    assert check.loud_wake_problem(text, asked(short_id())) is None


def test_control_no_text_is_quiet() -> None:
    assert check.loud_wake_problem(None, asked(short_id())) is None


@pytest.mark.parametrize("announce_phrase", check.ANNOUNCE_PHRASES)
def test_must_refuse_a_promise_of_more_work(announce_phrase: str) -> None:
    phrase = promise(announce_phrase=announce_phrase)
    expected = check.said(check.PROMISES_WORK_PROBLEM, promise=phrase)
    assert check.loud_wake_problem(line(word(), phrase, word()), asked(short_id())) == expected


def test_must_refuse_a_promise_in_capitals() -> None:
    phrase = promise().upper()
    expected = check.said(check.PROMISES_WORK_PROBLEM, promise=phrase)
    assert check.loud_wake_problem(line(word(), phrase), asked(short_id())) == expected


def test_control_a_promise_run_into_a_word_is_quiet() -> None:
    assert check.loud_wake_problem(word() + promise(), asked(short_id())) is None


def test_must_name_the_asked_question_ahead_of_a_promise() -> None:
    short = short_id()
    text = text_lines.LINE_END.join((line(word(), promise()), line(short, open_claim())))
    assert check.loud_wake_problem(text, asked(short)) == asked_again(short)
