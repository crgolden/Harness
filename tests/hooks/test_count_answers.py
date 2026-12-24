import pytest

from harness.hooks import count_answers
from harness.shared import plain_words, stop_tokens, text_lines
from harness.testing import generated
from tests import picks
from tests.words import line, phrase, quoted, word


def question(*counted: str) -> str:
    return line(*count_answers.COUNT_QUESTION, *counted) + stop_tokens.QUESTION_MARK


def sentence(*words: str) -> str:
    return line(*words) + plain_words.FULL_STOP


def number() -> str:
    return str(generated.number())


def reply(*sentences: str) -> str:
    return plain_words.SPACE.join(sentences)


@pytest.mark.parametrize("joiner", count_answers.RANGE_JOINERS)
def test_must_read_a_digit_range_answering_a_count(joiner: str) -> None:
    ranged = line(number(), joiner, number())
    assert count_answers.ranged_count(question(word()), reply(sentence(ranged, phrase()))) == ranged


@pytest.mark.parametrize("joiner", count_answers.WORD_JOINERS)
def test_must_read_a_range_of_number_words(joiner: str) -> None:
    ranged = line(picks.first(count_answers.NUMBER_WORDS), joiner, picks.last(count_answers.NUMBER_WORDS))
    assert count_answers.ranged_count(question(word()), reply(sentence(ranged, phrase()))) == ranged


def test_must_read_a_count_between_two_numbers() -> None:
    ranged = line(count_answers.BETWEEN, number(), count_answers.AND, number())
    assert count_answers.ranged_count(question(word()), reply(sentence(ranged, phrase()))) == ranged


@pytest.mark.parametrize("estimate", count_answers.ESTIMATE_WORDS)
def test_must_read_an_estimated_count(estimate: str) -> None:
    ranged = line(estimate, number())
    assert count_answers.ranged_count(question(word()), reply(sentence(ranged, phrase()))) == ranged


def test_must_read_a_digit_range_ending_its_sentence() -> None:
    ranged = line(number(), picks.first(count_answers.RANGE_JOINERS), number())
    assert count_answers.ranged_count(question(word()), reply(sentence(phrase(), ranged))) == ranged


def test_must_read_a_digit_range_before_a_colon() -> None:
    ranged = line(number(), picks.second(count_answers.RANGE_JOINERS), number())
    text = sentence(ranged + count_answers.LINE_MARK, phrase())
    assert count_answers.ranged_count(question(word()), text) == ranged


def test_control_a_decimal_after_a_dash_is_no_range() -> None:
    joiner = picks.second(count_answers.RANGE_JOINERS)
    decimal = number() + joiner + number() + plain_words.FULL_STOP + number()
    assert count_answers.ranged_count(question(word()), reply(sentence(number(), decimal))) is None


def test_must_read_a_count_marked_approximate() -> None:
    ranged = count_answers.TILDE + number()
    assert count_answers.ranged_count(question(word()), reply(sentence(ranged, phrase()))) == ranged


def test_must_read_a_middle_sentence_naming_the_counted_thing() -> None:
    counted = word()
    ranged = line(number(), picks.first(count_answers.RANGE_JOINERS), number())
    text = reply(sentence(phrase()), sentence(ranged, counted), sentence(phrase()))
    assert count_answers.ranged_count(question(counted), text) == ranged


def test_must_read_a_question_asked_in_capitals() -> None:
    ranged = line(number(), picks.first(count_answers.RANGE_JOINERS), number())
    asked = question(word()).upper()
    assert count_answers.ranged_count(asked, reply(sentence(ranged))) == ranged


def test_control_a_single_number_answers_a_count() -> None:
    assert count_answers.ranged_count(question(word()), reply(sentence(number(), phrase()))) is None


def test_control_a_range_answering_no_count_question_is_none() -> None:
    ranged = line(number(), picks.first(count_answers.RANGE_JOINERS), number())
    assert count_answers.ranged_count(phrase() + stop_tokens.QUESTION_MARK, reply(sentence(ranged))) is None


def test_control_a_middle_sentence_naming_nothing_counted_is_not_judged() -> None:
    ranged = line(number(), picks.first(count_answers.RANGE_JOINERS), number())
    text = reply(sentence(phrase()), sentence(ranged, word()), sentence(phrase()))
    assert count_answers.ranged_count(question(word()), text) is None


def test_control_a_file_line_range_is_a_citation() -> None:
    cited = word() + count_answers.LINE_MARK + number() + picks.second(count_answers.RANGE_JOINERS) + number()
    assert count_answers.ranged_count(question(word()), reply(sentence(number(), cited))) is None


@pytest.mark.parametrize("line_word", count_answers.LINE_WORDS)
def test_control_a_named_line_range_is_a_citation(line_word: str) -> None:
    cited = line(line_word, number() + picks.second(count_answers.RANGE_JOINERS) + number())
    assert count_answers.ranged_count(question(word()), line(number(), cited)) is None


def test_control_a_quoted_range_is_not_the_answer() -> None:
    ranged = quoted(line(number(), picks.first(count_answers.RANGE_JOINERS), number()))
    assert count_answers.ranged_count(question(word()), reply(sentence(number(), ranged))) is None


def test_control_a_range_in_a_code_span_is_not_the_answer() -> None:
    span = count_answers.CODE_MARK + line(number(), picks.first(count_answers.RANGE_JOINERS), number())
    assert (
        count_answers.ranged_count(question(word()), reply(sentence(number(), span + count_answers.CODE_MARK))) is None
    )


@pytest.mark.parametrize("fence", plain_words.FENCE_MARKS)
def test_control_a_fenced_range_is_not_the_answer(fence: str) -> None:
    fenced = text_lines.LINE_END.join(
        (fence, line(number(), picks.first(count_answers.RANGE_JOINERS), number()), fence)
    )
    text = text_lines.LINE_END.join((sentence(number(), phrase()), fenced))
    assert count_answers.ranged_count(question(word()), text) is None


def test_control_a_time_span_is_no_range() -> None:
    joiner = picks.second(count_answers.RANGE_JOINERS)
    span = number() + count_answers.LINE_MARK + number() + joiner + number() + count_answers.LINE_MARK + number()
    assert count_answers.ranged_count(question(word()), reply(sentence(number(), span))) is None


def test_control_a_date_is_no_range() -> None:
    joiner = picks.second(count_answers.RANGE_JOINERS)
    day = number() + joiner + number() + joiner + number()
    assert count_answers.ranged_count(question(word()), reply(sentence(number(), day))) is None


def test_must_count_only_the_first_words_after_the_question() -> None:
    first = [word() for _ in range(count_answers.COUNTED_WORDS)]
    assert count_answers.counted_words(question(*first, word())) == set(first)


def test_control_a_counted_word_shorter_than_the_floor_names_nothing() -> None:
    short = generated.lowercase_token(generated.positive_below(count_answers.SHORTEST_COUNTED))
    assert count_answers.counted_words(question(short)) == set()


def test_control_no_count_question_names_nothing_counted() -> None:
    assert count_answers.counted_words(phrase()) is None
