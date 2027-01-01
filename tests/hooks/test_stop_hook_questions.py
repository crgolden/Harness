import pytest

from harness.hooks import parking_lot_fields, question_mentions
from harness.hooks import stop_check as check
from harness.testing import generated
from tests import picks
from tests.words import line, phrase, quoted, word


def question() -> tuple[str, str]:
    short = parking_lot_fields.QUESTION_LETTER + str(generated.number())
    return short, short + parking_lot_fields.ID_JOIN + word()


def two_questions() -> tuple[tuple[str, str], tuple[str, str]]:
    first, second = question(), question()
    return (first, second) if picks.first(first) != picks.first(second) else two_questions()


def open_words(open_claim_phrase: str = picks.first(question_mentions.OPEN_CLAIM_PHRASES)) -> str:
    return open_claim_phrase


def charged(text: str, settled: set[str], where: str = check.YOUR_MESSAGE) -> list[tuple[str, str, str]]:
    return check.answered_question_claimed_open([(where, text)], lambda: settled)


def test_must_read_two_asks_naming_the_same_parked_question_as_a_repeat() -> None:
    short, _ = question()
    assert check.same_parked_ask(line(word(), short), line(short, word()), {short})


def test_must_read_a_parked_id_named_in_capitals_as_the_same_question() -> None:
    short, _ = question()
    assert check.same_parked_ask(line(word(), short.upper()), line(short, word()), {short})


def test_control_asks_naming_different_parked_questions_are_no_repeat() -> None:
    (first, _), (second, _) = two_questions()
    assert not check.same_parked_ask(line(word(), first), line(word(), second), {first, second})


def test_control_a_shared_id_this_session_never_parked_is_no_repeat() -> None:
    (short, _), (other, _) = two_questions()
    assert not check.same_parked_ask(line(word(), short), line(short, word()), {other})


def test_control_no_first_ask_names_nothing() -> None:
    short, _ = question()
    assert not check.same_parked_ask(None, line(short, word()), {short})


ANSWERED_PHRASES = tuple(
    found for found in question_mentions.OPEN_CLAIM_PHRASES if parking_lot_fields.ANSWERED in found
)


@pytest.mark.parametrize("holding", ANSWERED_PHRASES)
def test_must_charge_an_open_phrase_that_holds_the_answered_word(holding: str) -> None:
    short, doc_id = question()
    text = line(word(), short, holding)
    assert [picks.first(claim) for claim in charged(text, {doc_id})] == [short]


@pytest.mark.parametrize("open_claim_phrase", question_mentions.OPEN_CLAIM_PHRASES)
def test_must_charge_a_quote_no_tool_result_or_peer_said(open_claim_phrase: str) -> None:
    short, doc_id = question()
    text = line(word(), quoted(line(short, open_words(open_claim_phrase=open_claim_phrase))))
    assert [picks.first(claim) for claim in charged(text, {doc_id})] == [short]


def test_must_charge_a_sendmessage_body_with_its_own_where() -> None:
    short, doc_id = question()
    text = line(word(), short, open_words())
    assert [picks.second(claim) for claim in charged(text, {doc_id}, check.A_SENDMESSAGE_THIS_TURN)] == [
        check.A_SENDMESSAGE_THIS_TURN
    ]


def test_must_clip_a_clause_longer_than_the_line_to_the_line_with_its_mark() -> None:
    clipped = check.quotable_line(phrase(check.NEXT_ITEM_CLIP))
    assert (len(clipped), clipped.endswith(check.CLIPPED_MARK)) == (check.NEXT_ITEM_CLIP, True)


def test_control_a_clause_exactly_the_line_long_is_kept_whole() -> None:
    clause = generated.lowercase_token(check.NEXT_ITEM_CLIP)
    assert check.quotable_line(clause) == clause


def test_must_quote_each_charged_clause_once_with_its_where() -> None:
    short, clause = picks.first(question()), phrase()
    found = [(short, check.YOUR_MESSAGE, clause), (short, check.YOUR_MESSAGE, clause)]
    assert check.quoted_open_claims(found) == check.QUOTED_CLAIM.format(where=check.YOUR_MESSAGE, sentence=clause)


def test_must_join_distinct_quoted_clauses_in_order() -> None:
    short, first, second = picks.first(question()), phrase(), phrase()
    found = [(short, check.YOUR_MESSAGE, first), (short, check.A_SENDMESSAGE_THIS_TURN, second)]
    expected = check.QUOTED_CLAIM_JOIN.join(
        (
            check.QUOTED_CLAIM.format(where=check.YOUR_MESSAGE, sentence=first),
            check.QUOTED_CLAIM.format(where=check.A_SENDMESSAGE_THIS_TURN, sentence=second),
        )
    )
    assert check.quoted_open_claims(found) == expected
