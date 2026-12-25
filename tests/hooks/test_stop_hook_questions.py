import json

import pytest

from harness.hooks import parking_lot_fields, question_mentions
from harness.hooks import stop_check as check
from harness.shared import artifact_db_calls, plain_words, stop_tokens, text_lines
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.artifact_results import fetched, listed, tagged, text_block
from tests.fakes import fake_adapters
from tests.words import folder, line, phrase, quoted, word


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


def needed(*words: str) -> str:
    return line(stop_tokens.NEEDED + stop_tokens.TOKEN_COLON, *words)


def asked(*words: str) -> str:
    return line(*words) + stop_tokens.QUESTION_MARK


def fenced(text: str) -> str:
    return text_lines.LINE_END.join((plain_words.FENCE, text, plain_words.FENCE))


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


def answered_query(**extra: object) -> dict[str, object]:
    return {protocol.ARTIFACT_WHERE: [question_mentions.ANSWERED_FILTER], **extra}


def test_must_read_a_list_as_reading_every_question() -> None:
    assert question_mentions.reads_every_question(protocol.ARTIFACT_LIST, {})


def test_must_read_an_answered_query_with_no_limit_as_reading_every_question() -> None:
    assert question_mentions.reads_every_question(protocol.ARTIFACT_QUERY, answered_query())


def test_must_read_an_answered_query_of_a_full_page_as_reading_every_question() -> None:
    query = answered_query(**{protocol.ARTIFACT_LIMIT: question_mentions.FULL_PAGE_LIMIT})
    assert question_mentions.reads_every_question(protocol.ARTIFACT_QUERY, query)


def test_control_an_answered_query_one_short_of_a_full_page_reads_some() -> None:
    query = answered_query(**{protocol.ARTIFACT_LIMIT: generated.positive_below(question_mentions.FULL_PAGE_LIMIT)})
    assert not question_mentions.reads_every_question(protocol.ARTIFACT_QUERY, query)


def test_control_an_ordered_answered_query_reads_some() -> None:
    query = answered_query(**{protocol.ARTIFACT_ORDER_BY: {word(): word()}})
    assert not question_mentions.reads_every_question(protocol.ARTIFACT_QUERY, query)


def test_control_a_query_for_another_status_reads_some() -> None:
    where = [[parking_lot_fields.STATUS, artifact_db_calls.EQUALS, parking_lot_fields.OPEN]]
    assert not question_mentions.reads_every_question(protocol.ARTIFACT_QUERY, {protocol.ARTIFACT_WHERE: where})


def test_control_a_get_reads_some() -> None:
    assert not question_mentions.reads_every_question(protocol.ARTIFACT_GET, answered_query())


def test_must_read_each_listed_documents_status_under_its_lowercase_id() -> None:
    (_, first), (_, second) = two_questions()
    content = listed([(first.upper(), {parking_lot_fields.STATUS: parking_lot_fields.ANSWERED}), (second, {})])
    expected = {first: parking_lot_fields.ANSWERED, second: None}
    assert question_mentions.page_documents(content) == expected


def test_must_read_a_fetched_document_under_the_id_it_was_asked_by() -> None:
    _, doc_id = question()
    content = fetched({parking_lot_fields.STATUS: parking_lot_fields.OPEN})
    assert question_mentions.page_documents(content, doc_id.upper()) == {doc_id: parking_lot_fields.OPEN}


def test_control_a_document_whose_data_is_no_mapping_is_skipped() -> None:
    _, doc_id = question()
    assert question_mentions.page_documents(listed([(doc_id, word())])) == {}


def test_control_a_cut_document_is_skipped() -> None:
    _, doc_id = question()
    whole = json.dumps({protocol.BLOCK_ID: doc_id, protocol.DOCUMENT_DATA: {}})
    cut = whole.removesuffix(picks.last(whole))
    assert question_mentions.page_documents([text_block(word()), text_block(tagged([cut]))]) == {}


def relayed(text: str, peer: str, own: frozenset[str] = frozenset()) -> list[str]:
    return check.relayed_of(text, [peer], set(own))


def test_must_relay_a_needed_naming_a_question_read_from_a_peers_page() -> None:
    short, doc_id = question()
    assert relayed(needed(word(), short), doc_id) == [doc_id]


def test_must_relay_a_queued_line_naming_a_peers_question() -> None:
    short, doc_id = question()
    assert relayed(line(check.QUEUED_TOKEN, word(), short), doc_id) == [doc_id]


def test_must_relay_a_closing_question_naming_a_peers_question() -> None:
    short, doc_id = question()
    assert relayed(text_lines.LINE_END.join((phrase(), asked(word(), short))), doc_id) == [doc_id]


def test_must_relay_an_earlier_asking_line_naming_a_peers_question() -> None:
    short, doc_id = question()
    text = text_lines.LINE_END.join((asked(word(), short), asked(phrase())))
    assert relayed(text, doc_id) == [doc_id]


def test_must_relay_a_whole_peer_doc_id_even_when_its_short_id_is_this_sessions() -> None:
    short, doc_id = question()
    assert relayed(needed(word(), doc_id), doc_id, frozenset({short})) == [doc_id]


def test_control_a_short_id_this_session_parked_itself_is_its_own_question() -> None:
    short, doc_id = question()
    assert relayed(needed(word(), short), doc_id, frozenset({short})) == []


def test_control_a_line_that_asks_nothing_relays_nothing() -> None:
    short, doc_id = question()
    assert relayed(line(word(), short, word()), doc_id) == []


def test_control_a_fenced_ask_relays_nothing() -> None:
    short, doc_id = question()
    assert relayed(fenced(needed(word(), short)), doc_id) == []


def test_control_with_no_page_recorded_nothing_is_relayed() -> None:
    short, _ = question()
    transcript = handle.named(folder(word()))
    assert check.relayed_peer_questions(needed(short), transcript, None, adapters=fake_adapters()) == []


def test_control_an_id_run_into_a_word_relays_nothing() -> None:
    short, doc_id = question()
    assert relayed(needed(word() + short), doc_id) == []


def test_must_seek_the_short_ids_the_asking_lines_name() -> None:
    (first, _), (second, _) = two_questions()
    text = text_lines.LINE_END.join((needed(word(), first), line(word(), second, word())))
    assert check.asked_shorts(text) == {first}


def test_must_seek_a_short_id_a_whole_doc_id_names() -> None:
    short, doc_id = question()
    assert check.asked_shorts(needed(word(), doc_id)) == {short}


def test_control_a_fenced_ask_seeks_no_short_id() -> None:
    short, _ = question()
    assert check.asked_shorts(fenced(needed(word(), short))) == set()


def test_must_relay_each_peer_question_named_once_in_order() -> None:
    (first, first_doc), (second, second_doc) = two_questions()
    text = text_lines.LINE_END.join((needed(second), needed(first), needed(second)))
    assert check.relayed_of(text, [first_doc, second_doc], set()) == sorted({first_doc, second_doc})
