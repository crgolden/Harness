from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from harness.hooks import stop_check as gate
from harness.shared import plain_words
from harness.testing import generated
from harness.transcripts import session
from tests.words import line, word


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def span() -> timedelta:
    return timedelta(seconds=generated.number())


class OpenTexts:
    def __init__(self, *texts: str) -> None:
        self.texts = list(texts)
        self.asked = False

    def __call__(self) -> Iterable[str]:
        self.asked = True
        return self.texts


def unquoted(*items: str) -> str:
    return gate.said(gate.ADVICE_UNQUOTED_ITEMS, items=gate.LIST_JOIN.join(items))


def test_must_refuse_an_advisor_call_newer_than_the_operator_whose_text_quotes_no_open_item() -> None:
    at, item = moment(), line(word(), word(), word())
    call = session.AdvisorCall(at, line(word(), word()))
    assert gate.advice_problem(call, at - span(), OpenTexts(item)) == unquoted(item)


def test_must_name_every_open_item_the_text_left_unquoted() -> None:
    at, kept, first, second = moment(), line(word(), word()), line(word(), word()), line(word(), word())
    call = session.AdvisorCall(at, kept)
    assert gate.advice_problem(call, at - span(), OpenTexts(first, kept, second)) == unquoted(first, second)


def test_control_an_item_quoted_with_other_spacing_counts_as_quoted() -> None:
    at, first, second = moment(), word(), word()
    call = session.AdvisorCall(
        at,
        word()
        + plain_words.SPACE
        + first
        + plain_words.SPACE
        + plain_words.SPACE
        + second
        + plain_words.SPACE
        + word(),
    )
    assert gate.advice_problem(call, at - span(), OpenTexts(first + plain_words.SPACE + second)) is None


def test_must_judge_an_advisor_call_after_a_session_with_no_operator_message() -> None:
    item = line(word(), word())
    assert gate.advice_problem(session.AdvisorCall(moment(), word()), None, OpenTexts(item)) == unquoted(item)


def test_must_judge_an_advisor_call_with_no_time_as_newer_than_the_operator() -> None:
    item = line(word(), word())
    assert gate.advice_problem(session.AdvisorCall(None, word()), moment(), OpenTexts(item)) == unquoted(item)


def test_must_judge_an_advisor_call_at_the_operators_own_moment() -> None:
    at, item = moment(), line(word(), word())
    assert gate.advice_problem(session.AdvisorCall(at, word()), at, OpenTexts(item)) == unquoted(item)


def test_control_an_operator_message_newer_than_the_call_reads_no_items() -> None:
    at, texts = moment(), OpenTexts(line(word(), word()))
    assert (gate.advice_problem(session.AdvisorCall(at, word()), at + span(), texts), texts.asked) == (None, False)


def test_control_a_session_with_no_advisor_call_reads_no_items() -> None:
    texts = OpenTexts(line(word(), word()))
    assert (gate.advice_problem(None, moment(), texts), texts.asked) == (None, False)


def test_control_a_declaration_with_no_open_item_passes_the_call() -> None:
    at = moment()
    assert gate.advice_problem(session.AdvisorCall(at, word()), at - span(), OpenTexts()) is None


def test_must_refuse_when_the_store_cannot_be_read_to_judge_the_call() -> None:
    texts = OpenTexts(line(word(), word()))
    found = gate.advice_problem(session.Unavailable.STORE, moment(), texts)
    assert (found, texts.asked) == (gate.said(gate.ADVICE_UNREAD, reason=session.Unavailable.STORE.value), False)
