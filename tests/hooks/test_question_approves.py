import pytest

from harness.hooks import gate_cadence_check as gate
from tests.words import word

SPACE = " "
COLON = ":"


def opening(index: int) -> str:
    return SPACE.join(gate.DECLINING_OPENINGS[index])


def options() -> list[str]:
    return [word(), word()]


def test_must_read_a_bare_explicit_no_as_declining() -> None:
    assert gate.refuses(opening(0)) is True


@pytest.mark.parametrize("declining_opening", gate.DECLINING_OPENINGS)
def test_must_read_any_declining_opening_followed_by_words_as_declining(declining_opening: tuple[str, ...]) -> None:
    chosen = SPACE.join(declining_opening)
    assert gate.refuses(SPACE.join([chosen, word(), word()])) is True


def test_must_read_a_declining_opening_in_capitals_with_punctuation_as_declining() -> None:
    assert gate.refuses(opening(0).upper() + COLON + SPACE + word()) is True


def test_must_read_a_listed_option_opening_with_a_decline_as_declining() -> None:
    choice = opening(-1) + SPACE + word()
    assert gate.refuses(choice, [word(), choice]) is True


def test_must_read_the_listed_option_naming_no_change_as_declining() -> None:
    assert gate.refuses(gate.NAMES_NO_CHANGE.title(), [*options(), gate.NAMES_NO_CHANGE.title()]) is True


def test_control_naming_no_change_with_no_such_option_listed_approves() -> None:
    assert gate.refuses(gate.NAMES_NO_CHANGE, options()) is False


def test_control_another_listed_option_approves_the_change_it_names() -> None:
    choices = options()
    assert gate.refuses(choices[-1], choices) is False


def test_control_free_text_directing_work_approves() -> None:
    assert gate.refuses(SPACE.join([word(), word(), word()])) is False


def test_control_a_declining_word_after_the_opening_approves() -> None:
    assert gate.refuses(SPACE.join([word(), opening(0), word()])) is False


def test_control_a_word_beginning_with_a_declining_opening_approves() -> None:
    assert gate.refuses(opening(0) + word()) is False
