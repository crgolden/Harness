from typing import Any

from harness.hooks import gate_cadence_check as check
from harness.hooks import operator_approval, parking_lot_fields
from harness.shared import messages, plain_words, stop_tokens, text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests.hooks import parked_bench
from tests.hooks.cadence_bench import Bench, python_script
from tests.words import folder, line, word

DOT = "."


def words(count: int) -> list[str]:
    return [word() for _ in range(count)]


def phrase() -> str:
    return line(*words(check.SHARED_RUN))


def question_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def doc_id(question: str) -> str:
    return question + check.QUESTION_SLUG_SEPARATOR + word()


def approved(question: str) -> str:
    return line(question, operator_approval.APPROVED)


def parked(approval: str, *questions: dict[str, object]) -> dict[str, str]:
    bench = Bench()
    transcript = bench.transcript()
    parked_bench.keep_record(bench.files, bench.adapters, transcript, *questions)
    return check.parked_question_texts(transcript, approval, cadence=bench.cadence)


def text_of(question: dict[str, Any]) -> str:
    asked, advice = question[parking_lot_fields.QUESTION], question[parking_lot_fields.RECOMMENDATION]
    return line(asked, advice, *question[parking_lot_fields.OPTIONS])


def test_must_refuse_a_quote_from_a_sentence_that_asks() -> None:
    quote = phrase()
    said = [line(word(), quote, word()) + stop_tokens.QUESTION_MARK]
    assert check.directive_problem(phrase(), quote, said, {}, False) == messages.text(check.SENTENCE_ASKS)


def test_must_pass_a_quote_from_a_sentence_that_directs() -> None:
    quote = phrase()
    assert check.directive_problem(phrase(), quote, [line(word(), quote) + DOT], {}, False) is None


def test_control_a_directing_sentence_beside_a_question_in_one_message_passes() -> None:
    quote = phrase()
    said = [line(word(), word()) + stop_tokens.QUESTION_MARK + plain_words.SPACE + line(quote, word()) + DOT]
    assert check.directive_problem(phrase(), quote, said, {}, False) is None


def test_control_a_line_break_ends_a_sentence() -> None:
    quote = phrase()
    said = [line(word(), quote) + text_lines.LINE_END + line(word(), word()) + stop_tokens.QUESTION_MARK]
    assert check.directive_problem(phrase(), quote, said, {}, False) is None


def test_control_a_file_path_does_not_end_its_sentence() -> None:
    path = word() + DOT + word()
    quote = line(word(), path, word(), word())
    sentence = line(word(), quote) + DOT
    assert (check.operator_sentences(sentence), check.directive_problem(phrase(), quote, [sentence], {}, False)) == (
        [sentence],
        None,
    )


def test_must_refuse_words_no_single_sentence_holds() -> None:
    first, second = phrase(), phrase()
    said = [first + DOT + plain_words.SPACE + second + DOT]
    assert check.directive_problem(phrase(), line(first, second), said, {}, False) == messages.text(check.NO_SENTENCE)


def test_must_pass_a_bare_approval_of_the_question_that_proposed_the_item() -> None:
    shared, question = phrase(), question_id()
    item = line(word(), shared, word())
    questions = {question: line(word(), shared)}
    assert check.directive_problem(item, approved(question), [approved(question)], questions, False) is None


def test_must_refuse_a_bare_approval_lifted_onto_other_work() -> None:
    question = question_id()
    questions = {question: phrase()}
    problem = check.directive_problem(phrase(), approved(question), [approved(question)], questions, False)
    assert problem == check.ASKS_ELSE.format(question=question)


def test_must_refuse_a_bare_approval_of_a_question_never_parked() -> None:
    question = question_id()
    assert check.directive_problem(phrase(), approved(question), [approved(question)], {}, False) == messages.text(
        check.NEVER_PARKED
    )


def test_control_an_approval_naming_a_question_past_the_bare_length_is_judged_as_a_quote() -> None:
    quote = line(question_id(), operator_approval.APPROVED, *words(check.BARE_APPROVAL_WORDS))
    assert check.directive_problem(phrase(), quote, [quote + DOT], {}, False) is None


def test_must_pass_an_added_item_quoted_from_a_sentence_that_asks_for_it() -> None:
    quote = phrase()
    said = [line(word(), quote, word()) + stop_tokens.QUESTION_MARK]
    assert check.directive_problem(phrase(), quote, said, {}, True) is None


def test_control_an_added_item_still_needs_one_sentence_holding_its_words() -> None:
    first, second = phrase(), phrase()
    said = [first + DOT + plain_words.SPACE + second + stop_tokens.QUESTION_MARK]
    found = check.directive_problem(phrase(), line(first, second), said, {}, True)
    assert found == messages.text(check.NO_SENTENCE)


def test_must_share_a_run_of_words_with_the_question_not_fewer() -> None:
    shared = words(check.SHARED_RUN)
    *fewer, _ = shared
    assert (
        check.shares_four_words(line(*shared), line(word(), *shared)),
        check.shares_four_words(line(*fewer), line(*shared)),
    ) == (True, False)


def test_must_read_a_parked_question_with_its_recommendation_and_options() -> None:
    question = question_id()
    held = parked_bench.recorded_question(doc_id(question))
    assert parked(approved(question), held) == {question: text_of(held)}


def test_must_read_a_question_whose_id_was_written_in_capitals() -> None:
    question = question_id()
    held = parked_bench.recorded_question(doc_id(question).upper())
    assert parked(approved(question), held) == {question: text_of(held)}


def test_must_read_only_the_approved_question_of_a_session_record() -> None:
    question = question_id()
    held = parked_bench.recorded_question(doc_id(question))
    other = parked_bench.recorded_question(doc_id(question + str(generated.number())))
    assert parked(approved(question), held, other) == {question: text_of(held)}


def test_control_another_parked_question_is_not_the_approved_one() -> None:
    question = question_id()
    longer = question + str(generated.number())
    assert parked(approved(question), parked_bench.recorded_question(doc_id(longer))) == {}


def test_control_an_approval_naming_no_question_reads_no_parked_question() -> None:
    assert parked(phrase(), parked_bench.recorded_question(doc_id(question_id()))) == {}


def test_control_a_missing_transcript_holds_no_parked_question() -> None:
    bench, transcript = Bench(), handle.named(folder(word(), python_script()))
    assert check.parked_question_texts(transcript, approved(question_id()), cadence=bench.cadence) == {}
