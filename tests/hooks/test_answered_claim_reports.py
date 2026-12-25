import pytest

from harness.hooks import parking_lot_fields, question_mentions
from harness.hooks import stop_check as check
from harness.shared import plain_words, text_lines
from harness.testing import generated
from tests import picks
from tests.words import QUOTE, line, word


def question() -> tuple[str, str]:
    short = parking_lot_fields.QUESTION_LETTER + str(generated.number())
    return short, short + parking_lot_fields.ID_JOIN + word()


def two_questions() -> tuple[tuple[str, str], tuple[str, str]]:
    first, second = question(), question()
    return (first, second) if picks.first(first) != picks.first(second) else two_questions()


def open_words(open_claim_phrase: str = picks.first(question_mentions.OPEN_CLAIM_PHRASES)) -> str:
    return open_claim_phrase


def claim(short: str) -> str:
    return line(word(), short, open_words())


def charged(text: str, settled: set[str], parked: set[str] | None = None, sources: tuple[str, ...] = ()) -> list[str]:
    found = check.answered_question_claimed_open(
        [(check.YOUR_MESSAGE, text)], lambda: settled, sources, parked=(lambda: parked) if parked is not None else None
    )
    return [picks.first(claimed) for claimed in found]


def fenced(text: str) -> str:
    return plain_words.FENCE + text_lines.LINE_END + text + text_lines.LINE_END + plain_words.FENCE


def test_must_charge_a_plain_claim_that_an_answered_question_is_open() -> None:
    short, doc_id = question()
    assert charged(claim(short), {doc_id}) == [short]


def test_must_quote_the_clause_that_charged_the_question() -> None:
    short, doc_id = question()
    text = claim(short)
    found = check.answered_question_claimed_open([(check.YOUR_MESSAGE, text)], lambda: {doc_id})
    assert found == [(short, check.YOUR_MESSAGE, text)]


def test_control_a_claim_about_a_question_the_page_shows_open_charges_nothing() -> None:
    short, _ = question()
    assert charged(claim(short), set()) == []


@pytest.mark.parametrize("newest_answer_phrase", question_mentions.NEWEST_ANSWER_PHRASES)
def test_control_a_clause_naming_the_newest_answered_question_charges_nothing(newest_answer_phrase: str) -> None:
    short, doc_id = question()
    text = line(word(), newest_answer_phrase, short)
    assert charged(text, {doc_id}) == []


@pytest.mark.parametrize("calling_word", question_mentions.CALLING_WORDS)
def test_control_a_clause_reporting_something_called_it_open_charges_nothing(calling_word: str) -> None:
    short, doc_id = question()
    calling = calling_word
    assert charged(line(word(), calling, short, parking_lot_fields.OPEN), {doc_id}) == []


@pytest.mark.parametrize("cleared_phrase", question_mentions.CLEARED_PHRASES)
def test_control_a_clause_clearing_the_question_charges_nothing(cleared_phrase: str) -> None:
    short, doc_id = question()
    cleared = cleared_phrase
    assert charged(line(short, cleared, open_words()), {doc_id}) == []


@pytest.mark.parametrize("open_claim_phrase", question_mentions.OPEN_CLAIM_PHRASES)
def test_must_charge_only_the_id_beside_the_open_words_in_a_joined_clause(open_claim_phrase: str) -> None:
    (first, first_doc), (second, second_doc) = two_questions()
    text = line(
        first, parking_lot_fields.ANSWERED, check.CLAUSE_WORD, second, open_words(open_claim_phrase=open_claim_phrase)
    )
    assert charged(text, {first_doc, second_doc}) == [second]


def test_control_a_quote_repeating_another_author_charges_nothing() -> None:
    short, doc_id = question()
    said = line(word(), short, open_words())
    assert charged(line(word(), QUOTE + said + QUOTE), {doc_id}, sources=(said,)) == []


def test_control_a_claim_inside_a_fence_charges_nothing() -> None:
    short, doc_id = question()
    assert charged(fenced(claim(short)), {doc_id}) == []


def test_control_a_short_id_an_open_parked_question_also_carries_charges_nothing() -> None:
    short, withdrawn = question()
    still_open = short + parking_lot_fields.ID_JOIN + word()
    assert charged(claim(short), {withdrawn}, parked={withdrawn, still_open}) == []


def test_must_charge_a_short_id_whose_every_parked_question_is_settled() -> None:
    short, withdrawn = question()
    assert charged(claim(short), {withdrawn}, parked={withdrawn}) == [short]


def test_must_name_the_ids_and_the_quoted_words_in_the_refusal() -> None:
    short, _ = question()
    quoted = QUOTE + claim(short) + QUOTE
    reason = check.refused(check.ANSWERED_CLAIM_REASON, ids=short, quoted=quoted)
    assert (short in reason, quoted in reason) == (True, True)
