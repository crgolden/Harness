from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from harness.hooks import parking_lot_fields, question_mentions, stop_tokens
from harness.shared import artifact_db_calls, plain_words
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from tests import picks
from tests.artifact_results import as_text, listed
from tests.words import SPACE, line, word

PAGE = word()
OPERATOR_WROTE = {protocol.TYPE: protocol.USER}
type Statuses = Iterable[tuple[str, str]]


def short_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def doc_id() -> str:
    return short_id() + parking_lot_fields.ID_JOIN + word()


def tool_use(call_id: str, call: dict[str, Any]) -> dict[str, Any]:
    part = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: call_id,
        protocol.TOOL_NAME_FIELD: protocol.ARTIFACT_DATA,
        protocol.TOOL_INPUT_FIELD: call,
    }
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [part]}}


def tool_result(call_id: str, shown: str) -> dict[str, Any]:
    part = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: call_id, protocol.IS_ERROR: False}
    part[protocol.CONTENT] = shown
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: [part]}}


def documents(statuses: Statuses) -> str:
    return as_text(listed([(doc, {parking_lot_fields.STATUS: status}) for doc, status in statuses]))


def read(action: str, doc: str | None = None, statuses: Statuses = ()) -> list[dict[str, Any]]:
    call: dict[str, Any] = {
        protocol.ACTION: action,
        protocol.ARTIFACT_URL: PAGE,
        protocol.COLLECTION: parking_lot_fields.QUESTIONS,
    }
    if doc:
        call[protocol.DOC_ID] = doc
    if action == protocol.ARTIFACT_QUERY:
        call[protocol.ARTIFACT_QUERY] = {protocol.ARTIFACT_WHERE: [list(question_mentions.ANSWERED_FILTER)]}
    call_id = word()
    return [tool_use(call_id, call), tool_result(call_id, documents(statuses))]


def wrote(collection: str, doc: str, status: str) -> list[dict[str, Any]]:
    call = {
        protocol.ACTION: protocol.ARTIFACT_SET,
        protocol.ARTIFACT_URL: PAGE,
        protocol.COLLECTION: collection,
        protocol.DOC_ID: doc,
        protocol.DOCUMENT_DATA: {parking_lot_fields.STATUS: status},
    }
    call_id = word()
    return [tool_use(call_id, call), tool_result(call_id, call_id)]


def shown(records: list[dict[str, Any]]) -> tuple[bool, dict[str, str | None]]:
    history = question_mentions.ReadHistory()
    reads = question_mentions.PageReads(PAGE, history, question_mentions.fresh_reads_state())
    for record in records:
        if record is OPERATOR_WROTE:
            reads = question_mentions.PageReads(PAGE, history, question_mentions.fresh_reads_state())
            continue
        for part in question_mentions.content_parts(record):
            reads.take(part, record.get(protocol.TIMESTAMP))
    return reads.covers_all, dict(reads.statuses)


def test_must_show_a_question_open_that_a_get_returned_open() -> None:
    doc = doc_id()
    found = shown(read(protocol.ARTIFACT_GET, doc, [(doc, parking_lot_fields.OPEN)]))
    assert found == (False, {doc: parking_lot_fields.OPEN})


def test_must_count_parking_the_question_as_reading_it_open() -> None:
    doc = doc_id()
    assert picks.second(shown(wrote(parking_lot_fields.QUESTIONS, doc, parking_lot_fields.OPEN))) == {
        doc: parking_lot_fields.OPEN
    }


def test_control_a_write_to_another_collection_shows_no_question() -> None:
    assert shown(wrote(word(), doc_id(), parking_lot_fields.OPEN)) == (False, {})


def test_must_cover_every_question_with_a_query_on_the_answered_ones() -> None:
    assert picks.first(shown(read(protocol.ARTIFACT_QUERY)))


def test_control_a_get_of_one_question_covers_no_other() -> None:
    doc = doc_id()
    assert not picks.first(shown(read(protocol.ARTIFACT_GET, doc, [(doc, parking_lot_fields.OPEN)])))


def test_must_start_the_reads_over_at_an_operator_record() -> None:
    assert shown([*read(protocol.ARTIFACT_QUERY), OPERATOR_WROTE]) == (False, {})


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def later(at: datetime) -> datetime:
    return at + timedelta(seconds=generated.number())


def covering(full: datetime) -> datetime:
    return full - timedelta(seconds=question_mentions.INCREMENTAL_SKEW_SECONDS + generated.number())


def inside_margin(full: datetime) -> datetime:
    return full - timedelta(seconds=generated.natural_below(question_mentions.INCREMENTAL_SKEW_SECONDS))


def timed_query(
    landed: datetime,
    since: datetime | None = None,
    statuses: Statuses = (),
    field: str = parking_lot_fields.ANSWERED_AT,
) -> list[dict[str, Any]]:
    records = read(protocol.ARTIFACT_QUERY, statuses=statuses)
    if since:
        call = picks.first(picks.first(records)[protocol.MESSAGE][protocol.CONTENT])[protocol.TOOL_INPUT_FIELD]
        call[protocol.ARTIFACT_QUERY][protocol.ARTIFACT_WHERE].append(
            [field, artifact_db_calls.AFTER, since.isoformat()]
        )
    picks.second(records)[protocol.TIMESTAMP] = landed.isoformat()
    return records


def covered_after(full: datetime, since: datetime, field: str = parking_lot_fields.ANSWERED_AT) -> bool:
    covered, _ = shown([*timed_query(full), OPERATOR_WROTE, *timed_query(later(full), since, field=field)])
    return covered


def test_must_count_an_incremental_read_from_before_the_last_full_read_as_covering_every_question() -> None:
    full = moment()
    assert covered_after(full, covering(full))


def test_control_a_read_filtered_on_another_field_covers_nothing() -> None:
    full = moment()
    assert not covered_after(full, covering(full), field=word())


def test_control_an_incremental_read_from_inside_the_skew_margin_covers_nothing() -> None:
    full = moment()
    assert not covered_after(full, inside_margin(full))


def test_control_an_incremental_read_with_no_full_read_before_it_covers_nothing() -> None:
    full = moment()
    assert not picks.first(shown([OPERATOR_WROTE, *timed_query(later(full), covering(full))]))


def test_must_show_a_question_answered_after_the_full_read_as_answered() -> None:
    full, doc = moment(), doc_id()
    answered = timed_query(later(full), covering(full), [(doc, parking_lot_fields.ANSWERED)])
    _, statuses = shown([*timed_query(full), OPERATOR_WROTE, *answered])
    assert statuses.get(doc) == parking_lot_fields.ANSWERED


def asks_nothing(text: str) -> bool:
    return not (question_mentions.RE_PROSE_ASK_CUE.search(text) or question_mentions.RE_OPERATOR_WAIT_CUE.search(text))


PLAIN_CLAIMS = [claim for claim in question_mentions.OPEN_CLAIM_PHRASES if asks_nothing(claim)]
SINGLE_WORD_CLAIMS = [claim for claim in PLAIN_CLAIMS if SPACE not in claim]
LEADING_CLAIMS = [claim for claim in PLAIN_CLAIMS if asks_nothing(line(claim, short_id()))]
BARE_LEADS = sorted(
    {
        picks.first(claim.split())
        for claim in question_mentions.OPEN_CLAIM_PHRASES
        if SPACE in claim and asks_nothing(picks.first(claim.split()))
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
    return stop_tokens.NEEDED + stop_tokens.TOKEN_COLON + SPACE + line(short, word())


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
    text = line(word(), short_id()) + plain_words.FULL_STOP + SPACE + reported
    assert kind(text) == question_mentions.REPORT


@pytest.mark.parametrize("mark", question_mentions.CLAUSE_BREAKS)
@pytest.mark.parametrize("plain_claim", PLAIN_CLAIMS)
def test_control_a_claim_across_a_clause_break_reports_nothing_about_the_question(mark: str, plain_claim: str) -> None:
    short = short_id()
    text = line(word(), plain_claim) + mark + SPACE + line(word(), short, word())
    assert kind(text, short) == question_mentions.REPORT


@pytest.mark.parametrize("mark", question_mentions.CLAUSE_BREAKS)
@pytest.mark.parametrize("plain_claim", PLAIN_CLAIMS)
def test_must_judge_each_id_by_its_own_clause(mark: str, plain_claim: str) -> None:
    first, second = short_id(), short_id()
    text = line(first, parking_lot_fields.ANSWERED) + mark + SPACE + line(second, plain_claim)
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
