import copy

from harness.hooks import landing_words, parked_questions, parking_lot_fields
from harness.shared import plain_words, text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests.hooks.parked_bench import (
    NEEDED,
    Bench,
    Record,
    doc_id,
    question_of,
    recorded_answer,
    recorded_as,
    recorded_question,
    result,
    rider,
    short,
    typed,
    use_id,
    words,
)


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


def test_must_read_a_recorded_question_as_a_parked_question() -> None:
    bench = Bench()
    question, document = generated.text(), doc_id()
    bench.keep_record(recorded_as(document, question))
    assert bench.questions() == [(question, document)]


def test_control_a_session_with_no_record_parks_nothing() -> None:
    assert Bench().questions() == []


def test_must_read_a_closing_question_naming_a_parked_short_id_with_most_of_its_words_as_parked() -> None:
    bench = Bench()
    question, document = question_of(parked_questions.PARKED_NEEDED_MIN_WORDS), doc_id()
    bench.keep_record(recorded_as(document, question))
    asked = short(document) + generated.blank() + question
    assert parked_questions.is_parked(asked, bench.transcript, parked=bench.parked())


def test_control_a_short_id_named_beside_other_words_is_not_parked() -> None:
    bench = Bench()
    document = doc_id()
    bench.keep_record(recorded_as(document, question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)))
    asked = short(document) + generated.blank() + question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)
    assert not parked_questions.is_parked(asked, bench.transcript, parked=bench.parked())


def test_must_read_a_parked_question_asked_again_as_parked() -> None:
    bench = Bench()
    question = question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)
    bench.keep_record(recorded_as(doc_id(), question))
    assert parked_questions.is_parked(question, bench.transcript, parked=bench.parked())


def test_control_a_doc_id_with_no_question_number_names_nothing() -> None:
    bench = Bench()
    document = generated.lowercase_token() + parked_questions.ID_SEPARATOR + generated.lowercase_token()
    question = question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)
    bench.keep_record(recorded_as(document, question))
    asked = short(document) + generated.blank() + question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)
    assert not parked_questions.is_parked(asked, bench.transcript, parked=bench.parked())


def test_control_a_question_with_nothing_parked_is_not_parked() -> None:
    bench = Bench()
    bench.write([typed()])
    assert not parked_questions.is_parked(generated.text(), bench.transcript, parked=bench.parked())


def test_must_pass_a_needed_naming_a_parked_question_by_its_short_id() -> None:
    bench = Bench()
    document = doc_id()
    bench.keep_record(recorded_as(document, question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)))
    text = NEEDED + generated.blank() + short(document) + generated.blank() + generated.text()
    assert (
        parked_questions.unparked_needed(text, parked_questions.BLOCKER_SIGNAL, bench.transcript, parked=bench.parked())
        is None
    )


def test_must_return_a_needed_naming_a_parked_placeholder_by_its_short_id() -> None:
    bench = Bench()
    document = doc_id()
    bench.keep_record(recorded_as(document, generated.lowercase_token()))
    payload = short(document) + generated.blank() + generated.text()
    assert (
        parked_questions.unparked_needed(
            NEEDED + generated.blank() + payload,
            parked_questions.BLOCKER_SIGNAL,
            bench.transcript,
            parked=bench.parked(),
        )
        == payload
    )


def test_must_pass_a_needed_asking_the_parked_question_again() -> None:
    bench = Bench()
    question = words(parked_questions.PARKED_NEEDED_MIN_WORDS)
    bench.keep_record(recorded_as(doc_id(), question))
    assert (
        parked_questions.unparked_needed(
            NEEDED + generated.blank() + question,
            parked_questions.BLOCKER_SIGNAL,
            bench.transcript,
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
            parked=bench.parked(),
        )
        == payload
    )


def test_must_return_a_needed_naming_an_id_never_parked() -> None:
    bench = Bench()
    document = doc_id()
    bench.keep_record(recorded_as(document, question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)))
    payload = short(document) + str(generated.number()) + generated.blank() + generated.text()
    assert (
        parked_questions.unparked_needed(
            NEEDED + generated.blank() + payload,
            parked_questions.BLOCKER_SIGNAL,
            bench.transcript,
            parked=bench.parked(),
        )
        == payload
    )


def test_must_return_the_unparked_needed_beside_a_parked_one() -> None:
    bench = Bench()
    document = doc_id()
    bench.keep_record(recorded_as(document, question_of(parked_questions.PARKED_NEEDED_MIN_WORDS)))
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
        parked_questions.unparked_needed(text, parked_questions.BLOCKER_SIGNAL, bench.transcript, parked=bench.parked())
        == unparked
    )


def test_control_a_question_stop_has_no_unparked_needed() -> None:
    bench = Bench()
    text = NEEDED + generated.blank() + generated.text()
    assert (
        parked_questions.unparked_needed(
            text, parked_questions.QUESTION_SIGNAL, bench.transcript, parked=bench.parked()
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


def test_must_report_an_ask_naming_an_answered_question() -> None:
    bench, document = Bench(), doc_id()
    bench.keep_record(recorded_question(document), answers=(recorded_answer(document),))
    ask = short(document) + generated.blank() + generated.text()
    assert parked_questions.answered_asks([ask], bench.transcript, parked=bench.parked()) == [ask]


def test_control_an_ask_naming_an_open_question_is_not_answered() -> None:
    bench, document = Bench(), doc_id()
    bench.keep_record(recorded_question(document))
    ask = short(document) + generated.blank() + generated.text()
    assert parked_questions.answered_asks([ask], bench.transcript, parked=bench.parked()) == []


def test_control_no_asks_read_nothing() -> None:
    bench, asked = Bench(), list[object]()

    def reading(transcript: handle.Session) -> list[Record] | None:
        asked.append(transcript)
        return None

    parked = copy.replace(bench.parked(), recorded=reading)
    assert (parked_questions.answered_asks([], bench.transcript, parked=parked), asked) == ([], [])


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
