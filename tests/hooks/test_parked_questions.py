import dataclasses
from collections.abc import Mapping
from datetime import timedelta
from typing import Any

from harness.hooks import (
    landing_words,
    parked_questions,
    parking_lot_fields,
    question_mentions,
)
from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words, text_lines
from harness.testing import generated
from harness.transcripts import session
from tests.artifact_results import as_text, fetched
from tests.hooks.parked_bench import (
    NEEDED,
    Bench,
    Record,
    call,
    doc_id,
    documents,
    full_read,
    gate_feedback,
    incremental_read,
    landed_park,
    later,
    moment,
    park_input,
    peer_turn,
    question_of,
    read_records,
    result,
    rider,
    short,
    typed,
    use_id,
    words,
)
from tests.transcripts.growth_traffic import main_request


def test_must_read_a_needed_line_as_an_ask_the_stop_makes() -> None:
    payload = words(parked_questions.PARKED_NEEDED_MIN_WORDS)
    text = generated.text() + text_lines.LINE_END + NEEDED + generated.blank() + payload
    assert parked_questions.earning_asks(text, parked_questions.BLOCKER_SIGNAL) == [payload]


def test_control_a_needed_line_declaring_nothing_is_no_ask() -> None:
    text = NEEDED + generated.blank() + parked_questions.NEGATED_WORD + generated.blank() + generated.text()
    assert parked_questions.earning_asks(text, parked_questions.BLOCKER_SIGNAL) == []


def test_must_read_a_needed_payload_opening_with_a_negation_s_letters_as_an_ask() -> None:
    payload = parked_questions.NEGATED_WORD + generated.lowercase_token() + generated.blank() + generated.text()
    assert parked_questions.earning_asks(NEEDED + generated.blank() + payload, parked_questions.BLOCKER_SIGNAL) == [
        payload
    ]


def test_control_a_needed_line_inside_a_fence_is_no_ask() -> None:
    fence = plain_words.FENCE
    text = fence + text_lines.LINE_END + NEEDED + generated.blank() + generated.text() + text_lines.LINE_END + fence
    assert parked_questions.earning_asks(text, parked_questions.BLOCKER_SIGNAL) == []


def test_must_read_the_closing_question_as_the_ask_of_a_question_stop() -> None:
    question = question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)
    text = generated.text() + text_lines.LINE_END + question
    assert parked_questions.earning_asks(text, parked_questions.QUESTION_SIGNAL) == [question]


def test_control_a_question_stop_with_no_closing_question_makes_no_ask() -> None:
    assert parked_questions.earning_asks(generated.text(), parked_questions.QUESTION_SIGNAL) == []


def test_control_another_signal_makes_no_ask() -> None:
    text = NEEDED + generated.blank() + generated.text()
    assert parked_questions.earning_asks(text, generated.lowercase_token()) == []


def test_must_read_a_question_with_one_word_added_as_asked_again() -> None:
    base = words(parked_questions.PARKED_NEEDED_MIN_WORDS)
    assert parked_questions.same_question(base, base + generated.blank() + generated.lowercase_token())


def test_control_a_different_question_is_not_asked_again() -> None:
    assert not parked_questions.same_question(generated.text(), generated.text())


def test_control_a_question_write_naming_no_document_parks_nothing() -> None:
    bench, identifier = Bench(), use_id()
    nameless = park_input(bench.page, doc_id(), generated.text())
    del nameless[protocol.DOC_ID]
    bench.write([typed(), call(identifier, nameless), result(identifier, generated.text())])
    assert bench.writes() == []


def test_must_keep_only_the_newest_wording_of_a_reworded_question() -> None:
    bench, document, newest = Bench(), doc_id(), generated.text()
    parks = [*landed_park(bench.page, document, generated.text()), *landed_park(bench.page, document, newest)]
    bench.write([typed(), *parks])
    assert bench.questions() == [(newest, document)]


def test_must_keep_the_newest_landed_wording_when_a_later_rewording_failed() -> None:
    bench, document, landed, identifier = Bench(), doc_id(), generated.text(), use_id()
    refused = [
        call(identifier, park_input(bench.page, document, generated.text())),
        result(identifier, generated.text(), is_error=True),
    ]
    bench.write([typed(), *landed_park(bench.page, document, landed), *refused])
    assert bench.questions() == [(landed, document)]


def test_control_a_question_parked_on_another_page_is_not_on_this_one() -> None:
    bench = Bench()
    bench.write([typed(), *landed_park(generated.host(), doc_id(), generated.text())])
    assert bench.questions() == []


def test_must_keep_a_question_whose_status_was_updated_later() -> None:
    bench, document, question, identifier = Bench(), doc_id(), generated.text(), use_id()
    withdrawal = {
        protocol.ACTION: protocol.ARTIFACT_UPDATE,
        protocol.ARTIFACT_URL: bench.page,
        protocol.COLLECTION: parking_lot_fields.QUESTIONS,
        protocol.DOC_ID: document,
        protocol.DOCUMENT_DATA: {parking_lot_fields.STATUS: parking_lot_fields.WITHDRAWN},
    }
    later_write = [call(identifier, withdrawal), result(identifier, generated.text())]
    bench.write([typed(), *landed_park(bench.page, document, question), *later_write])
    assert bench.questions() == [(question, document)]


def test_control_a_missing_question_is_never_asked_again() -> None:
    assert not parked_questions.same_question(None, generated.text())


def test_must_judge_a_question_by_the_similarity_handed_in() -> None:
    shared = words(parked_questions.PARKED_NEEDED_MIN_WORDS)
    first = shared + generated.blank() + generated.lowercase_token()
    second = shared + generated.blank() + generated.lowercase_token()
    assert not parked_questions.same_question(first, second)
    assert parked_questions.same_question(first, second, parked_questions.PARKED_ID_SIMILARITY)


def test_must_name_a_parked_question_by_its_short_id() -> None:
    named, other = doc_id(), doc_id()
    parked = [(generated.text(), named), (generated.text(), other)]
    ask = generated.text() + generated.blank() + short(named) + generated.blank() + generated.text()
    assert parked_questions.parked_ids_named(ask, parked) == {named.lower()}


def test_must_name_a_parked_question_asked_again_in_its_words() -> None:
    question, document = generated.text(), doc_id()
    assert parked_questions.parked_ids_named(question, [(question, document)]) == {document.lower()}


def test_must_cut_the_goal_restated_out_of_a_line() -> None:
    goal, before, after = generated.text(), generated.lowercase_token(), generated.lowercase_token()
    cut = parked_questions.without_goal_text(before + generated.blank() + goal + generated.blank() + after, goal)
    assert goal not in cut
    assert cut.split() == [before, after]


def test_control_a_line_with_no_goal_pinned_is_kept_whole() -> None:
    line = generated.text()
    assert parked_questions.without_goal_text(line, None) == line


def test_must_read_every_ask_naming_the_goal_with_none_pinned_as_an_ask_for_one() -> None:
    text = NEEDED + generated.blank() + parked_questions.GOAL_WORD + generated.blank() + generated.text()
    assert parked_questions.asks_for_a_goal(text, parked_questions.BLOCKER_SIGNAL, None)


def test_control_an_ask_for_the_goal_with_one_pinned_asks_for_none() -> None:
    text = NEEDED + generated.blank() + parked_questions.GOAL_WORD + generated.blank() + generated.text()
    assert not parked_questions.asks_for_a_goal(text, parked_questions.BLOCKER_SIGNAL, generated.text())


def test_control_an_ask_not_naming_the_goal_is_no_ask_for_one() -> None:
    text = NEEDED + generated.blank() + generated.text()
    assert not parked_questions.asks_for_a_goal(text, parked_questions.BLOCKER_SIGNAL, None)


def test_control_an_ask_for_the_goal_beside_another_ask_is_no_ask_for_one() -> None:
    goal_ask = NEEDED + generated.blank() + parked_questions.GOAL_WORD
    text = goal_ask + text_lines.LINE_END + NEEDED + generated.blank() + generated.text()
    assert not parked_questions.asks_for_a_goal(text, parked_questions.BLOCKER_SIGNAL, None)


def test_must_read_two_asks_both_naming_the_goal_as_the_ask_for_one() -> None:
    goal_ask = NEEDED + generated.blank() + parked_questions.GOAL_WORD
    text = goal_ask + text_lines.LINE_END + goal_ask
    assert parked_questions.asks_for_a_goal(text, parked_questions.BLOCKER_SIGNAL, None)


def test_must_read_a_goal_question_with_none_pinned_as_the_ask_for_the_goal() -> None:
    bench = Bench()
    text = parked_questions.GOAL_WORD + generated.blank() + question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)
    assert parked_questions.asks_for_the_goal(
        text, parked_questions.QUESTION_SIGNAL, None, bench.transcript, parked=bench.parked()
    )


def test_must_read_a_goal_question_answering_the_first_message_as_the_ask_for_the_goal() -> None:
    bench = Bench()
    bench.write([typed()])
    text = parked_questions.GOAL_WORD + generated.blank() + question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)
    assert parked_questions.asks_for_the_goal(
        text, parked_questions.QUESTION_SIGNAL, generated.text(), bench.transcript, parked=bench.parked()
    )


def test_control_a_goal_question_after_the_operator_wrote_again_is_no_ask_for_the_goal() -> None:
    bench = Bench()
    bench.write([typed(), typed()])
    text = parked_questions.GOAL_WORD + generated.blank() + question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)
    assert not parked_questions.asks_for_the_goal(
        text, parked_questions.QUESTION_SIGNAL, generated.text(), bench.transcript, parked=bench.parked()
    )


def test_control_a_needed_stop_is_no_ask_for_the_goal() -> None:
    bench = Bench()
    text = parked_questions.GOAL_WORD + generated.blank() + question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)
    assert not parked_questions.asks_for_the_goal(
        text, parked_questions.BLOCKER_SIGNAL, None, bench.transcript, parked=bench.parked()
    )


def test_must_count_operator_records_within_the_limit() -> None:
    bench = Bench()
    bench.write([typed(), result(use_id(), generated.text())])
    assert parked_questions.operator_records_at_most(
        bench.transcript, parked_questions.OPENING_OPERATOR_RECORDS, parked=bench.parked()
    )


def test_must_count_a_mid_turn_message_among_the_operators_records() -> None:
    bench = Bench()
    bench.write([typed(), rider()])
    assert not parked_questions.operator_records_at_most(
        bench.transcript, parked_questions.OPENING_OPERATOR_RECORDS, parked=bench.parked()
    )


def test_control_a_missing_transcript_never_widens_the_limit() -> None:
    bench = Bench()
    assert not parked_questions.operator_records_at_most(
        bench.transcript, parked_questions.OPENING_OPERATOR_RECORDS, parked=bench.parked()
    )


def test_must_read_a_landed_park_as_a_parked_question() -> None:
    bench = Bench()
    question, document = generated.text(), doc_id()
    bench.write(landed_park(bench.page, document, question))
    assert bench.questions() == [(question, document)]


def test_control_a_refused_park_parks_nothing() -> None:
    bench = Bench()
    identifier = use_id()
    bench.write(
        [
            call(identifier, park_input(bench.page, doc_id(), generated.text())),
            result(identifier, generated.text(), is_error=True),
        ]
    )
    assert bench.questions() == []


def test_control_a_park_on_another_page_parks_nothing() -> None:
    bench = Bench()
    bench.write(landed_park(generated.host(), doc_id(), generated.text()))
    assert bench.questions() == []


def test_must_read_a_park_on_any_page_before_one_is_recorded() -> None:
    bench = Bench()
    question, document = generated.text(), doc_id()
    bench.write(landed_park(generated.host(), document, question))
    assert parked_questions.parked_questions(bench.transcript, None, parked=bench.parked()) == [(question, document)]


def test_control_a_park_with_no_landed_result_parks_nothing() -> None:
    bench = Bench()
    bench.write([call(use_id(), park_input(bench.page, doc_id(), generated.text()))])
    assert bench.questions() == []


def test_must_read_a_park_whose_result_landed_after_an_earlier_ask() -> None:
    bench = Bench()
    identifier, question, document = use_id(), generated.text(), doc_id()
    parking = call(identifier, park_input(bench.page, document, question))
    bench.write([parking])
    bench.questions()
    bench.write([parking, result(identifier, generated.text())])
    assert bench.questions() == [(question, document)]


def test_must_read_a_later_park_past_a_call_a_later_request_left_without_a_result() -> None:
    bench = Bench()
    question, document = generated.text(), doc_id()
    lost = call(use_id(), park_input(bench.page, doc_id(), generated.text()))
    bench.write([lost, main_request(), *landed_park(bench.page, document, question)])
    assert bench.questions() == [(question, document)]


def test_must_read_a_landed_park_beside_an_earlier_call_still_waiting() -> None:
    bench = Bench()
    question, document = generated.text(), doc_id()
    waiting = call(use_id(), park_input(bench.page, doc_id(), generated.text()))
    bench.write([main_request(), waiting, *landed_park(bench.page, document, question)])
    assert bench.questions() == [(question, document)]


def test_must_read_a_park_whose_result_landed_after_a_later_request_and_an_ask() -> None:
    bench = Bench()
    identifier, question, document = use_id(), generated.text(), doc_id()
    opened = [call(identifier, park_input(bench.page, document, question)), main_request()]
    bench.write(opened)
    bench.questions()
    bench.write([*opened, result(identifier, generated.text())])
    assert bench.questions() == [(question, document)]


def test_must_keep_the_newest_wording_when_an_earlier_park_is_written_again_as_a_copy() -> None:
    bench, document, newest = Bench(), doc_id(), generated.text()
    earlier = landed_park(bench.page, document, generated.text())
    records = [*earlier, *landed_park(bench.page, document, newest)]
    bench.write(records)
    bench.questions()
    bench.write([*records, *earlier])
    assert bench.questions() == [(newest, document)]


def any_read(_call: Mapping[str, Any], _content: str | None) -> bool:
    return True


def test_must_read_a_page_read_made_through_a_store_tool() -> None:
    bench, identifier, document = Bench(), use_id(), doc_id()
    asked = call(identifier, {**full_read(bench.page), protocol.DB_SLUG: bench.page})
    asked[protocol.MESSAGE][protocol.CONTENT][0][protocol.TOOL_NAME_FIELD] = protocol.DB_QUERY
    bench.write([typed(), asked, result(identifier, documents(document, parking_lot_fields.ANSWERED))])
    adapters = bench.adapters
    found = session.page_calls(bench.transcript, None, parking_lot_fields.QUESTIONS, any_read, transcripts=adapters)
    assert [read.id for read in session.known(found)] == [identifier]


def test_must_read_every_question_a_landed_batch_writes() -> None:
    bench = Bench()
    first, second = (
        park_input(bench.page, doc_id(), generated.text()),
        park_input(bench.page, doc_id(), generated.text()),
    )
    batch = {
        protocol.ACTION: protocol.ARTIFACT_BATCH,
        protocol.ARTIFACT_URL: bench.page,
        protocol.WRITES: [first, second],
    }
    identifier = use_id()
    bench.write([call(identifier, batch), result(identifier, generated.text())])
    assert [document for _, document in bench.questions()] == [first[protocol.DOC_ID], second[protocol.DOC_ID]]


def test_control_a_write_to_another_collection_parks_nothing() -> None:
    bench = Bench()
    written = park_input(bench.page, doc_id(), generated.text())
    written[protocol.COLLECTION] = generated.lowercase_token()
    identifier = use_id()
    bench.write([call(identifier, written), result(identifier, generated.text())])
    assert bench.questions() == []


def test_control_a_missing_transcript_parks_nothing() -> None:
    assert Bench().questions() == []


def test_must_read_a_closing_question_naming_a_parked_short_id_with_most_of_its_words_as_parked() -> None:
    bench = Bench()
    question, document = question_of(parked_questions.PARKED_NEEDED_MIN_WORDS), doc_id()
    bench.write(landed_park(bench.page, document, question))
    asked = short(document) + generated.blank() + question
    assert parked_questions.is_parked(asked, bench.transcript, bench.page, parked=bench.parked())


def test_control_a_short_id_named_beside_other_words_is_not_parked() -> None:
    bench = Bench()
    document = doc_id()
    bench.write(landed_park(bench.page, document, question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)))
    asked = short(document) + generated.blank() + question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)
    assert not parked_questions.is_parked(asked, bench.transcript, bench.page, parked=bench.parked())


def test_must_read_a_parked_question_asked_again_as_parked() -> None:
    bench = Bench()
    question = question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)
    bench.write(landed_park(bench.page, doc_id(), question))
    assert parked_questions.is_parked(question, bench.transcript, bench.page, parked=bench.parked())


def test_control_a_doc_id_with_no_question_number_names_nothing() -> None:
    bench = Bench()
    document = generated.lowercase_token() + parked_questions.ID_SEPARATOR + generated.lowercase_token()
    question = question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)
    bench.write(landed_park(bench.page, document, question))
    asked = short(document) + generated.blank() + question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)
    assert not parked_questions.is_parked(asked, bench.transcript, bench.page, parked=bench.parked())


def test_control_a_question_with_nothing_parked_is_not_parked() -> None:
    bench = Bench()
    bench.write([typed()])
    assert not parked_questions.is_parked(generated.text(), bench.transcript, bench.page, parked=bench.parked())


def test_must_pass_a_needed_naming_a_parked_question_by_its_short_id() -> None:
    bench = Bench()
    document = doc_id()
    bench.write(landed_park(bench.page, document, question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)))
    text = NEEDED + generated.blank() + short(document) + generated.blank() + generated.text()
    assert (
        parked_questions.unparked_needed(
            text, parked_questions.BLOCKER_SIGNAL, bench.transcript, bench.page, parked=bench.parked()
        )
        is None
    )


def test_must_return_a_needed_naming_a_parked_placeholder_by_its_short_id() -> None:
    bench = Bench()
    document = doc_id()
    bench.write(landed_park(bench.page, document, generated.lowercase_token()))
    payload = short(document) + generated.blank() + generated.text()
    assert (
        parked_questions.unparked_needed(
            NEEDED + generated.blank() + payload,
            parked_questions.BLOCKER_SIGNAL,
            bench.transcript,
            bench.page,
            parked=bench.parked(),
        )
        == payload
    )


def test_must_pass_a_needed_asking_the_parked_question_again() -> None:
    bench = Bench()
    question = words(parked_questions.PARKED_NEEDED_MIN_WORDS)
    bench.write(landed_park(bench.page, doc_id(), question))
    assert (
        parked_questions.unparked_needed(
            NEEDED + generated.blank() + question,
            parked_questions.BLOCKER_SIGNAL,
            bench.transcript,
            bench.page,
            parked=bench.parked(),
        )
        is None
    )


def test_must_pass_a_needed_asking_for_a_landing() -> None:
    bench = Bench()
    bench.write([typed()])
    payload = generated.lowercase_token() + generated.blank() + landing_words.COMMIT + generated.blank()
    assert (
        parked_questions.unparked_needed(
            NEEDED + generated.blank() + payload + generated.text(),
            parked_questions.BLOCKER_SIGNAL,
            bench.transcript,
            bench.page,
            parked=bench.parked(),
        )
        is None
    )


def test_must_return_a_needed_naming_nothing_parked() -> None:
    bench = Bench()
    bench.write([typed()])
    payload = generated.text()
    assert (
        parked_questions.unparked_needed(
            NEEDED + generated.blank() + payload,
            parked_questions.BLOCKER_SIGNAL,
            bench.transcript,
            bench.page,
            parked=bench.parked(),
        )
        == payload
    )


def test_must_return_a_needed_naming_an_id_never_parked() -> None:
    bench = Bench()
    document = doc_id()
    bench.write(landed_park(bench.page, document, question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)))
    payload = short(document) + str(generated.number()) + generated.blank() + generated.text()
    assert (
        parked_questions.unparked_needed(
            NEEDED + generated.blank() + payload,
            parked_questions.BLOCKER_SIGNAL,
            bench.transcript,
            bench.page,
            parked=bench.parked(),
        )
        == payload
    )


def test_must_return_the_unparked_needed_beside_a_parked_one() -> None:
    bench = Bench()
    document = doc_id()
    bench.write(landed_park(bench.page, document, question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)))
    unparked = generated.text()
    text = (
        NEEDED
        + generated.blank()
        + short(document)
        + generated.blank()
        + generated.text()
        + text_lines.LINE_END
        + NEEDED
        + generated.blank()
        + unparked
    )
    assert (
        parked_questions.unparked_needed(
            text, parked_questions.BLOCKER_SIGNAL, bench.transcript, bench.page, parked=bench.parked()
        )
        == unparked
    )


def test_control_a_question_stop_has_no_unparked_needed() -> None:
    bench = Bench()
    text = NEEDED + generated.blank() + generated.text()
    assert (
        parked_questions.unparked_needed(
            text, parked_questions.QUESTION_SIGNAL, bench.transcript, bench.page, parked=bench.parked()
        )
        is None
    )


def told(is_error: bool) -> Record:
    text = generated.text() + generated.blank() + parked_questions.TOLD_TO_END_ON_NEEDED + generated.blank()
    return result(use_id(), text + generated.text(), is_error=is_error)


def test_must_read_a_newest_denial_telling_the_session_to_end_on_needed() -> None:
    bench = Bench()
    bench.write([typed(), told(True)])
    assert parked_questions.told_to_end_on_needed(bench.transcript, parked=bench.parked())


def test_control_a_later_result_clears_the_denial() -> None:
    bench = Bench()
    bench.write([told(True), result(use_id(), generated.text())])
    assert not parked_questions.told_to_end_on_needed(bench.transcript, parked=bench.parked())


def test_control_a_result_that_is_no_error_tells_nothing() -> None:
    bench = Bench()
    bench.write([told(False)])
    assert not parked_questions.told_to_end_on_needed(bench.transcript, parked=bench.parked())


def test_control_an_unreadable_transcript_tells_nothing() -> None:
    bench = Bench()
    assert not parked_questions.told_to_end_on_needed(bench.transcript, parked=bench.parked())


def test_must_report_the_status_a_read_this_turn_shows() -> None:
    bench = Bench()
    document, at = doc_id(), moment()
    landed = later(at)
    answer = documents(document, parking_lot_fields.ANSWERED)
    bench.write([typed(at), *read_records(use_id(), full_read(bench.page), answer, landed, landed)])
    assert bench.reads() == (True, {document.lower(): parking_lot_fields.ANSWERED})


def test_must_read_a_list_as_covering_every_question() -> None:
    bench = Bench()
    listing = full_read(bench.page)
    listing[protocol.ACTION] = protocol.ARTIFACT_LIST
    bench.write([typed(), *read_records(use_id(), listing, generated.text(), moment(), moment())])
    assert bench.reads() == (True, {})


def test_control_a_read_before_the_operator_typed_again_is_stale() -> None:
    bench = Bench()
    answer = documents(doc_id(), parking_lot_fields.ANSWERED)
    bench.write([*read_records(use_id(), full_read(bench.page), answer, moment(), moment()), typed()])
    assert bench.reads() == (False, {})


def test_must_keep_a_read_this_turn_after_a_refused_stop() -> None:
    bench = Bench()
    document = doc_id()
    answer = documents(document, parking_lot_fields.ANSWERED)
    bench.write([typed(), *read_records(use_id(), full_read(bench.page), answer, moment(), moment()), gate_feedback()])
    assert bench.reads() == (True, {document.lower(): parking_lot_fields.ANSWERED})


def test_must_keep_a_read_this_turn_after_a_mid_turn_message_and_a_peer_wake() -> None:
    bench = Bench()
    document = doc_id()
    answer = documents(document, parking_lot_fields.ANSWERED)
    records = read_records(use_id(), full_read(bench.page), answer, moment(), moment())
    bench.write([typed(), *records, rider(), peer_turn()])
    assert bench.reads() == (True, {document.lower(): parking_lot_fields.ANSWERED})


def test_must_count_the_sessions_own_withdrawal_as_a_read_of_its_status() -> None:
    bench = Bench()
    document = doc_id()
    withdrawal = park_input(bench.page, document, generated.text())
    withdrawal[protocol.ACTION] = protocol.ARTIFACT_UPDATE
    withdrawal[protocol.DOCUMENT_DATA] = {parking_lot_fields.STATUS: parking_lot_fields.WITHDRAWN}
    identifier = use_id()
    bench.write([typed(), call(identifier, withdrawal), result(identifier, generated.text())])
    assert bench.reads() == (False, {document: parking_lot_fields.WITHDRAWN})


def test_must_read_the_sessions_own_park_as_showing_its_question_open() -> None:
    bench = Bench()
    document = doc_id()
    bench.write([typed(), *landed_park(bench.page, document, generated.text())])
    assert bench.reads() == (False, {document: parking_lot_fields.OPEN})


def test_must_cover_again_with_a_read_after_the_operator_typed_again() -> None:
    bench = Bench()
    first = read_records(use_id(), full_read(bench.page), generated.text(), moment(), moment())
    second = read_records(use_id(), full_read(bench.page), generated.text(), moment(), moment())
    bench.write([*first, typed(), *second])
    assert bench.reads() == (True, {})


def test_control_a_read_that_errored_shows_nothing() -> None:
    bench = Bench()
    identifier = use_id()
    answer = documents(doc_id(), parking_lot_fields.ANSWERED)
    bench.write([typed(), call(identifier, full_read(bench.page)), result(identifier, answer, is_error=True)])
    assert bench.reads() == (False, {})


def test_control_a_read_cut_short_by_a_next_cursor_covers_nothing() -> None:
    bench = Bench()
    document = doc_id()
    answer = documents(document, parking_lot_fields.ANSWERED, generated.lowercase_token())
    bench.write([typed(), *read_records(use_id(), full_read(bench.page), answer, moment(), moment())])
    assert bench.reads() == (False, {document.lower(): parking_lot_fields.ANSWERED})


def test_must_start_the_window_at_the_newest_complete_read_behind_one_cut_short() -> None:
    bench = Bench()
    dropped, kept, cut = doc_id(), doc_id(), doc_id()
    oldest = moment()
    complete = later(oldest)
    newest = later(complete)
    bench.write(
        [
            typed(),
            *read_records(
                use_id(), full_read(bench.page), documents(dropped, parking_lot_fields.ANSWERED), oldest, oldest
            ),
            *read_records(
                use_id(), full_read(bench.page), documents(kept, parking_lot_fields.OPEN), complete, complete
            ),
            *read_records(
                use_id(),
                full_read(bench.page),
                documents(cut, parking_lot_fields.ANSWERED, generated.lowercase_token()),
                newest,
                newest,
            ),
        ]
    )
    _, statuses = bench.reads()
    assert statuses == {kept.lower(): parking_lot_fields.OPEN, cut.lower(): parking_lot_fields.ANSWERED}


def test_control_a_get_shows_its_one_status_and_covers_nothing_else() -> None:
    bench = Bench()
    document = doc_id()
    get = full_read(bench.page)
    get[protocol.ACTION], get[protocol.DOC_ID] = protocol.ARTIFACT_GET, document
    answer = as_text(fetched({parking_lot_fields.STATUS: parking_lot_fields.OPEN}))
    bench.write([typed(), *read_records(use_id(), get, answer, moment(), moment())])
    assert bench.reads() == (False, {document.lower(): parking_lot_fields.OPEN})


def test_control_a_read_of_another_collection_is_no_page_read() -> None:
    bench = Bench()
    other = full_read(bench.page)
    other[protocol.COLLECTION] = generated.lowercase_token()
    answer = documents(doc_id(), parking_lot_fields.ANSWERED)
    bench.write([typed(), *read_records(use_id(), other, answer, moment(), moment())])
    assert bench.reads() == (False, {})


def test_control_a_read_of_another_page_shows_nothing() -> None:
    bench = Bench()
    answer = documents(doc_id(), parking_lot_fields.ANSWERED)
    bench.write([typed(), *read_records(use_id(), full_read(generated.host()), answer, moment(), moment())])
    assert bench.reads() == (False, {})


def resumed_and_whole(records: list[Record], bench: Bench) -> tuple[tuple[bool, Record], tuple[bool, Record]]:
    bench.write(records)
    whole = bench.reads()
    *before_last, _ = records
    return bench.resumed_reads(records, generated.positive_below(len(before_last))), whole


def test_must_read_a_resumed_fold_the_same_when_the_result_lands_after_the_operator_typed() -> None:
    bench = Bench()
    document, identifier = doc_id(), use_id()
    records = [
        *landed_park(bench.page, document, generated.text()),
        call(identifier, full_read(bench.page)),
        typed(),
        result(identifier, documents(document, parking_lot_fields.OPEN)),
    ]
    resumed, whole = resumed_and_whole(records, bench)
    assert resumed == whole


def test_must_read_a_resumed_fold_the_same_when_feedback_sits_between_a_read_and_its_result() -> None:
    bench = Bench()
    document, identifier = doc_id(), use_id()
    records = [
        *landed_park(bench.page, document, generated.text()),
        typed(),
        call(identifier, full_read(bench.page)),
        gate_feedback(),
        result(identifier, documents(document, parking_lot_fields.OPEN)),
    ]
    resumed, whole = resumed_and_whole(records, bench)
    assert resumed == whole


def test_must_read_a_resumed_fold_the_same_when_the_park_follows_the_operator() -> None:
    bench = Bench()
    records = [typed(), peer_turn(), *landed_park(bench.page, doc_id(), generated.text())]
    resumed, whole = resumed_and_whole(records, bench)
    assert resumed == whole


def test_must_count_a_read_since_the_newest_typed_turn() -> None:
    bench = Bench()
    document, turn = doc_id(), moment()
    called = later(turn)
    landed = later(called)
    answer = documents(document, parking_lot_fields.ANSWERED)
    bench.write([typed(turn), *read_records(use_id(), full_read(bench.page), answer, called, landed)])
    assert bench.reads() == (True, {document.lower(): parking_lot_fields.ANSWERED})


def test_must_drop_a_read_before_the_newest_typed_turn() -> None:
    bench = Bench()
    turn = moment()
    called = later(turn)
    landed = later(called)
    answer = documents(doc_id(), parking_lot_fields.ANSWERED)
    records = read_records(use_id(), full_read(bench.page), answer, called, landed)
    bench.write([typed(turn), *records, typed(later(landed))])
    assert bench.reads() == (False, {})


def test_must_keep_a_read_before_a_mid_turn_message() -> None:
    bench = Bench()
    document, turn = doc_id(), moment()
    called = later(turn)
    landed = later(called)
    answer = documents(document, parking_lot_fields.ANSWERED)
    records = read_records(use_id(), full_read(bench.page), answer, called, landed)
    bench.write([typed(turn), *records, rider(later(landed))])
    assert bench.reads() == (True, {document.lower(): parking_lot_fields.ANSWERED})


def test_control_an_incremental_read_after_a_typed_turn_covers_nothing_its_earlier_full_read_showed() -> None:
    bench = Bench()
    skew = timedelta(seconds=question_mentions.INCREMENTAL_SKEW_SECONDS)
    turn = moment()
    full_called = later(turn)
    full_landed = later(full_called)
    since = full_landed + skew
    batch_end = later(since + skew)
    next_turn = later(batch_end)
    later_called = later(next_turn)
    later_landed = later(later_called)
    full, incremental = use_id(), use_id()
    incremental_input = incremental_read(bench.page, since)
    no_answers, none_since = generated.text(), generated.text()
    bench.write(
        [
            typed(turn),
            *read_records(full, full_read(bench.page), no_answers, full_called, full_landed),
            typed(next_turn),
            *read_records(incremental, incremental_input, none_since, later_called, later_landed),
        ]
    )
    assert bench.reads() == (False, {})


def test_must_cover_an_incremental_read_from_before_the_newest_full_read() -> None:
    bench = Bench()
    skew = timedelta(seconds=question_mentions.INCREMENTAL_SKEW_SECONDS)
    since = moment()
    full_landed = later(since + skew)
    next_turn = later(full_landed)
    later_landed = later(next_turn)
    document = doc_id()
    answered = documents(document, parking_lot_fields.ANSWERED)
    bench.write(
        [
            typed(since),
            *read_records(use_id(), full_read(bench.page), answered, full_landed, full_landed),
            typed(next_turn),
            *read_records(use_id(), incremental_read(bench.page, since), generated.text(), later_landed, later_landed),
        ]
    )
    assert bench.reads() == (True, {document.lower(): parking_lot_fields.ANSWERED})


def test_must_cover_an_incremental_read_from_a_full_read_whose_result_landed_after_an_earlier_ask() -> None:
    bench = Bench()
    skew = timedelta(seconds=question_mentions.INCREMENTAL_SKEW_SECONDS)
    since = moment()
    full_landed = later(since + skew)
    next_turn = later(full_landed)
    later_landed = later(next_turn)
    document, full = doc_id(), use_id()
    answered = documents(document, parking_lot_fields.ANSWERED)
    opened = [typed(since), call(full, full_read(bench.page), full_landed)]
    bench.write(opened)
    bench.reads()
    bench.write(
        [
            *opened,
            result(full, answered, full_landed),
            typed(next_turn),
            *read_records(use_id(), incremental_read(bench.page, since), generated.text(), later_landed, later_landed),
        ]
    )
    assert bench.reads() == (True, {document.lower(): parking_lot_fields.ANSWERED})


def test_must_read_a_transcript_with_no_typed_turn_as_one_turn() -> None:
    bench = Bench()
    document, called = doc_id(), moment()
    answer = documents(document, parking_lot_fields.ANSWERED)
    bench.write([peer_turn(), *read_records(use_id(), full_read(bench.page), answer, called, later(called))])
    assert bench.reads() == (True, {document.lower(): parking_lot_fields.ANSWERED})


def ask_states(bench: Bench, asks: list[str]) -> tuple[list[str], list[str]]:
    return parked_questions.parked_ask_states(asks, bench.transcript, bench.page, parked=bench.parked())


def test_must_read_an_ask_naming_a_question_a_read_shows_answered_as_answered() -> None:
    bench = Bench()
    document = doc_id()
    answer = documents(document, parking_lot_fields.ANSWERED)
    read = read_records(use_id(), full_read(bench.page), answer, moment(), moment())
    bench.write([*landed_park(bench.page, document, generated.text()), typed(), *read])
    ask = short(document) + generated.blank() + generated.text()
    assert ask_states(bench, [ask]) == ([ask], [])


def test_must_read_an_ask_naming_a_question_no_read_covers_as_unread() -> None:
    bench = Bench()
    document = doc_id()
    bench.write([*landed_park(bench.page, document, generated.text()), typed()])
    ask = short(document) + generated.blank() + generated.text()
    assert ask_states(bench, [ask]) == ([], [ask])


def test_control_an_ask_a_full_read_shows_still_open_is_neither() -> None:
    bench = Bench()
    document = doc_id()
    read = read_records(use_id(), full_read(bench.page), generated.text(), moment(), moment())
    bench.write([*landed_park(bench.page, document, generated.text()), typed(), *read])
    assert ask_states(bench, [short(document) + generated.blank() + generated.text()]) == ([], [])


def test_control_no_asks_read_nothing() -> None:
    bench, asked = Bench(), list[tuple[object, ...]]()

    def reading(*given: object) -> Any:
        asked.append(given)
        return []

    parked = dataclasses.replace(bench.parked(), question_docs=reading, page_calls=reading, pushed=reading)
    found = parked_questions.parked_ask_states([], bench.transcript, bench.page, parked=parked)
    assert (found, asked) == (([], []), [])


def numbered() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def test_must_name_every_question_id_a_text_holds_in_either_case() -> None:
    first, second = numbered(), numbered()
    text = plain_words.SPACE.join((generated.text(), first.upper(), generated.text(), second))
    assert parked_questions.named_questions(text) == sorted({first, second})


def test_must_take_every_digit_of_an_id_up_to_the_letter_after_it() -> None:
    named = numbered()
    assert parked_questions.named_questions(named + generated.lowercase_token()) == [named]


def test_control_an_id_inside_a_word_or_without_digits_names_nothing() -> None:
    inside = generated.lowercase_token() + numbered()
    bare = parking_lot_fields.QUESTION_LETTER + generated.lowercase_token()
    assert parked_questions.named_questions(plain_words.SPACE.join((inside, bare))) == []
