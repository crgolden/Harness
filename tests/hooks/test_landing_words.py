import pytest

from harness.hooks import landing_words, push_check
from harness.shared import plain_words
from tests import picks
from tests.words import line, word


def found_word(text: str) -> bool:
    return landing_words.RE_LANDING_WORD.search(text) is not None


def found_verb(text: str) -> bool:
    return landing_words.RE_LANDING_VERB.search(text) is not None


@pytest.mark.parametrize("verb", landing_words.LANDING_VERBS)
def test_must_catch_the_base_verb_as_an_ask(verb: str) -> None:
    assert found_verb(line(word(), verb, word()))


@pytest.mark.parametrize("verb", landing_words.LANDING_VERBS)
def test_must_catch_the_verb_as_a_word_in_a_parked_question(verb: str) -> None:
    assert found_word(line(word(), verb, word()))


@pytest.mark.parametrize("verb", landing_words.LANDING_VERBS)
def test_consumer_the_push_checks_operator_asks_hold_every_landing_verb(verb: str) -> None:
    assert push_check.RE_OPERATOR_ASK.search(line(word(), verb, word()))


def test_must_catch_the_progressive_form() -> None:
    assert found_word(line(landing_words.LAND + landing_words.PROGRESSIVE, word()))


def test_must_catch_the_progressive_form_of_a_verb_ending_in_a_silent_e() -> None:
    progressive = landing_words.MERGE.removesuffix(landing_words.SILENT_E) + landing_words.PROGRESSIVE
    assert found_word(line(progressive, word()))


def test_must_catch_the_progressive_form_with_its_last_letter_doubled() -> None:
    progressive = landing_words.COMMIT + picks.last(landing_words.COMMIT) + landing_words.PROGRESSIVE
    assert found_word(line(progressive, word()))


def test_must_catch_the_past_form() -> None:
    assert found_word(line(word(), landing_words.PUSH + landing_words.PAST))


def test_must_catch_a_phrasal_verb_in_its_past_form() -> None:
    assert found_word(line(word(), landing_words.CHECK + landing_words.PAST, landing_words.IN))


def test_must_catch_a_phrasal_verb_joined_by_its_compound_mark() -> None:
    assert found_word(line(landing_words.CHECK + landing_words.COMPOUND_MARK + landing_words.IN, word()))


@pytest.mark.parametrize("phrasal_object", landing_words.PHRASAL_OBJECTS)
def test_must_catch_a_phrasal_verb_around_its_object(phrasal_object: str) -> None:
    phrasal = (landing_words.CHECK, phrasal_object, landing_words.IN)
    assert found_word(line(word(), *phrasal, word()))


@pytest.mark.parametrize("not_landing_noun", landing_words.NOT_LANDING_NOUNS)
def test_control_a_landing_verb_naming_a_noun_that_is_no_landing(not_landing_noun: str) -> None:
    assert not found_word(line(word(), landing_words.PUSH, not_landing_noun))


@pytest.mark.parametrize("not_landing_noun", landing_words.NOT_LANDING_NOUNS)
def test_control_a_compound_naming_a_noun_that_is_no_landing(not_landing_noun: str) -> None:
    noun = not_landing_noun
    assert not found_word(line(word(), landing_words.PUSH + landing_words.COMPOUND_MARK + noun))


@pytest.mark.parametrize("not_landing_noun", landing_words.NOT_LANDING_NOUNS)
def test_control_a_progressive_naming_a_noun_that_is_no_landing(not_landing_noun: str) -> None:
    progressive = landing_words.LAND + landing_words.PROGRESSIVE
    assert not found_word(line(progressive, not_landing_noun, word()))


def test_control_a_landing_verb_ending_a_longer_word_is_no_landing_word() -> None:
    assert not found_word(word() + landing_words.LAND + plain_words.SPACE + word())


def test_control_a_landing_verb_opening_a_longer_word_is_no_landing_word() -> None:
    assert not found_word(landing_words.PUSH + word() + word() + plain_words.SPACE + word())


def test_control_a_past_form_is_no_landing_ask() -> None:
    assert not found_verb(line(word(), landing_words.LAND + landing_words.PAST, word()))


def test_control_a_compound_is_no_landing_ask() -> None:
    assert not found_verb(line(word(), landing_words.COMMIT + landing_words.COMPOUND_MARK + word(), word()))
