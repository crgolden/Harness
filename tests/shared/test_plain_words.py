from harness.shared import plain_words
from harness.testing import generated

SEPARATOR = plain_words.SPACE


def three_words() -> tuple[str, str, str]:
    return generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()


def joined(*words: str) -> str:
    return SEPARATOR.join(words)


def test_must_take_the_text_before_the_first_separator() -> None:
    first, second, third = three_words()
    assert plain_words.before(joined(first, second, third), SEPARATOR) == first


def test_control_text_with_no_separator_is_all_before_it() -> None:
    word = generated.lowercase_token()
    assert plain_words.before(word, SEPARATOR) == word


def test_must_take_the_text_after_the_first_separator() -> None:
    first, second, third = three_words()
    assert plain_words.after(joined(first, second, third), SEPARATOR) == joined(second, third)


def test_control_text_with_no_separator_has_nothing_after_it() -> None:
    assert not plain_words.after(generated.lowercase_token(), SEPARATOR)


def test_must_take_the_text_before_the_last_separator() -> None:
    first, second, third = three_words()
    assert plain_words.before_last(joined(first, second, third), SEPARATOR) == joined(first, second)


def test_control_text_with_no_separator_is_all_before_the_last() -> None:
    word = generated.lowercase_token()
    assert plain_words.before_last(word, SEPARATOR) == word


def test_must_take_the_text_after_the_last_separator() -> None:
    first, second, third = three_words()
    assert plain_words.after_last(joined(first, second, third), SEPARATOR) == third


def test_control_text_with_no_separator_is_all_after_the_last() -> None:
    word = generated.lowercase_token()
    assert plain_words.after_last(word, SEPARATOR) == word
