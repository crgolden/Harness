import pytest

from harness.hooks import gate_cadence_check as check
from harness.shared import plain_words
from tests import picks
from tests.words import word

COLON = ":"


def opening(declining: tuple[str, ...] = picks.first(check.DECLINING_OPENINGS)) -> str:
    return plain_words.SPACE.join(declining)


def options() -> list[str]:
    return [word(), word()]


def test_must_read_a_bare_explicit_no_as_declining() -> None:
    assert check.refuses(opening()) is True


@pytest.mark.parametrize("declining_opening", check.DECLINING_OPENINGS)
def test_must_read_any_declining_opening_followed_by_words_as_declining(declining_opening: tuple[str, ...]) -> None:
    chosen = plain_words.SPACE.join(declining_opening)
    assert check.refuses(plain_words.SPACE.join([chosen, word(), word()])) is True


def test_must_read_a_declining_opening_in_capitals_with_punctuation_as_declining() -> None:
    assert check.refuses(opening().upper() + COLON + plain_words.SPACE + word()) is True


def test_must_read_a_listed_option_opening_with_a_decline_as_declining() -> None:
    choice = opening(picks.last(check.DECLINING_OPENINGS)) + plain_words.SPACE + word()
    assert check.refuses(choice, [word(), choice]) is True


def test_must_read_the_listed_option_naming_no_change_as_declining() -> None:
    assert check.refuses(check.NAMES_NO_CHANGE.title(), [*options(), check.NAMES_NO_CHANGE.title()]) is True


def test_control_naming_no_change_with_no_such_option_listed_approves() -> None:
    assert check.refuses(check.NAMES_NO_CHANGE, options()) is False


def test_control_another_listed_option_approves_the_change_it_names() -> None:
    choices = options()
    assert check.refuses(picks.last(choices), choices) is False


def test_control_free_text_directing_work_approves() -> None:
    assert check.refuses(plain_words.SPACE.join([word(), word(), word()])) is False


def test_control_a_declining_word_after_the_opening_approves() -> None:
    assert check.refuses(plain_words.SPACE.join([word(), opening(), word()])) is False


def test_control_a_word_beginning_with_a_declining_opening_approves() -> None:
    assert check.refuses(opening() + word()) is False
