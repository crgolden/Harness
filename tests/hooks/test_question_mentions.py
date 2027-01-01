import pytest

from harness.hooks import parking_lot_fields, question_mentions
from harness.shared import plain_words, stop_tokens
from harness.testing import generated
from tests import picks
from tests.words import line, word


def short_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def asks_nothing(text: str) -> bool:
    return not (question_mentions.RE_PROSE_ASK_CUE.search(text) or question_mentions.RE_OPERATOR_WAIT_CUE.search(text))


PLAIN_CLAIMS = [claim for claim in question_mentions.OPEN_CLAIM_PHRASES if asks_nothing(claim)]
SINGLE_WORD_CLAIMS = [claim for claim in PLAIN_CLAIMS if plain_words.SPACE not in claim]
LEADING_CLAIMS = [claim for claim in PLAIN_CLAIMS if asks_nothing(line(claim, short_id()))]
BARE_LEADS = sorted(
    {
        picks.first(claim.split())
        for claim in question_mentions.OPEN_CLAIM_PHRASES
        if plain_words.SPACE in claim and asks_nothing(picks.first(claim.split()))
    }
    - set(question_mentions.OPEN_CLAIM_PHRASES)
)
PLAIN_PLACES = [
    place
    for place in question_mentions.ANSWER_PLACES
    if not question_mentions.RE_OPEN_CLAIM_WORDS.search(line(question_mentions.YOUR, question_mentions.ANSWER, place))
]


def kind(text: str, short: str | None = None) -> str:
    return question_mentions.mention_kind(text, short)


def needed_line(short: str) -> str:
    return stop_tokens.NEEDED + stop_tokens.TOKEN_COLON + plain_words.SPACE + line(short, word())


def test_must_read_a_needed_line_naming_the_question_as_an_ask() -> None:
    assert kind(needed_line(short_id())) == question_mentions.ASK


def test_must_read_a_closing_question_naming_the_question_as_an_ask() -> None:
    assert kind(line(word(), short_id()) + stop_tokens.QUESTION_MARK) == question_mentions.ASK


@pytest.mark.parametrize("wait_word", question_mentions.WAIT_WORDS)
@pytest.mark.parametrize("wait_link", question_mentions.WAIT_LINKS)
def test_must_read_a_wait_on_the_operator_as_an_ask(wait_word: str, wait_link: str) -> None:
    wait = line(wait_word, wait_link)
    assert kind(line(short_id(), wait, question_mentions.YOU)) == question_mentions.ASK


def test_must_read_the_operators_answer_still_wanted_as_an_ask() -> None:
    text = line(question_mentions.YOUR, question_mentions.ANSWER, word(), short_id(), word())
    assert kind(text) == question_mentions.ASK


@pytest.mark.parametrize("claim", PLAIN_CLAIMS)
def test_must_claim_a_question_a_claim_phrase_calls_open(claim: str) -> None:
    assert kind(line(word(), short_id(), word(), claim)) == question_mentions.STATUS_CLAIM


@pytest.mark.parametrize("leading_claim", LEADING_CLAIMS)
def test_must_claim_a_question_a_claim_phrase_before_it_calls_open(leading_claim: str) -> None:
    assert kind(line(word(), leading_claim, short_id())) == question_mentions.STATUS_CLAIM


@pytest.mark.parametrize("lead", question_mentions.UNSETTLING_LEADS)
@pytest.mark.parametrize("plain_claim", PLAIN_CLAIMS)
def test_must_claim_an_answer_only_wondered_about_leaves_the_question_open(lead: str, plain_claim: str) -> None:
    text = line(word(), lead + parking_lot_fields.ANSWERED, short_id(), plain_claim)
    assert kind(text) == question_mentions.STATUS_CLAIM


@pytest.mark.parametrize("plain_claim", PLAIN_CLAIMS)
def test_control_an_answer_reported_beside_a_claim_clears_it(plain_claim: str) -> None:
    text = line(parking_lot_fields.ANSWERED, short_id(), word(), plain_claim)
    assert kind(text) == question_mentions.REPORT


def test_must_report_an_answer_the_operator_gave() -> None:
    assert kind(line(question_mentions.YOU, parking_lot_fields.ANSWERED, short_id())) == question_mentions.REPORT


def test_control_a_mention_with_no_claim_word_is_a_report() -> None:
    assert kind(line(word(), word(), short_id(), word())) == question_mentions.REPORT


@pytest.mark.parametrize("lead", BARE_LEADS)
def test_control_a_claim_lead_with_no_link_claims_nothing(lead: str) -> None:
    assert kind(line(word(), lead, short_id(), word())) == question_mentions.REPORT


@pytest.mark.parametrize("plain_place", PLAIN_PLACES)
def test_must_report_an_answer_given_with_a_place_between(plain_place: str) -> None:
    place = plain_place
    reported = line(question_mentions.YOUR, question_mentions.ANSWER, place, question_mentions.WAS, word())
    text = line(word(), short_id()) + plain_words.FULL_STOP + plain_words.SPACE + reported
    assert kind(text) == question_mentions.REPORT


@pytest.mark.parametrize("mark", question_mentions.CLAUSE_BREAKS)
@pytest.mark.parametrize("plain_claim", PLAIN_CLAIMS)
def test_control_a_claim_across_a_clause_break_reports_nothing_about_the_question(mark: str, plain_claim: str) -> None:
    short = short_id()
    text = line(word(), plain_claim) + mark + plain_words.SPACE + line(word(), short, word())
    assert kind(text, short) == question_mentions.REPORT


@pytest.mark.parametrize("mark", question_mentions.CLAUSE_BREAKS)
@pytest.mark.parametrize("plain_claim", PLAIN_CLAIMS)
def test_must_judge_each_id_by_its_own_clause(mark: str, plain_claim: str) -> None:
    first, second = short_id(), short_id()
    text = line(first, parking_lot_fields.ANSWERED) + mark + plain_words.SPACE + line(second, plain_claim)
    assert (kind(text, first), kind(text, second)) == (question_mentions.REPORT, question_mentions.STATUS_CLAIM)


def windowed(gap: int, single_word_claim: str = picks.first(SINGLE_WORD_CLAIMS)) -> tuple[str, str]:
    short = short_id()
    return line(short, *(word() for _ in range(gap)), single_word_claim), short


@pytest.mark.parametrize("single_word_claim", SINGLE_WORD_CLAIMS)
def test_must_claim_with_the_claim_word_at_the_window_edge(single_word_claim: str) -> None:
    text, short = windowed(
        question_mentions.CLAIM_WINDOW_WORDS - len([single_word_claim]), single_word_claim=single_word_claim
    )
    assert kind(text, short) == question_mentions.STATUS_CLAIM


def test_control_a_claim_word_past_the_window_is_outside_it() -> None:
    text, short = windowed(question_mentions.CLAIM_WINDOW_WORDS)
    assert kind(text, short) == question_mentions.REPORT
