from harness.shared import plain_words
from harness.testing import generated


def three_words() -> tuple[str, str, str]:
    return generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()


def joined(*words: str) -> str:
    return plain_words.SPACE.join(words)


def test_must_take_the_text_before_the_first_separator() -> None:
    first, second, third = three_words()
    assert plain_words.before(joined(first, second, third), plain_words.SPACE) == first


def test_control_text_with_no_separator_is_all_before_it() -> None:
    word = generated.lowercase_token()
    assert plain_words.before(word, plain_words.SPACE) == word


def test_must_take_the_text_after_the_first_separator() -> None:
    first, second, third = three_words()
    assert plain_words.after(joined(first, second, third), plain_words.SPACE) == joined(second, third)


def test_control_text_with_no_separator_has_nothing_after_it() -> None:
    assert not plain_words.after(generated.lowercase_token(), plain_words.SPACE)


def test_must_take_the_text_before_the_last_separator() -> None:
    first, second, third = three_words()
    assert plain_words.before_last(joined(first, second, third), plain_words.SPACE) == joined(first, second)


def test_control_text_with_no_separator_is_all_before_the_last() -> None:
    word = generated.lowercase_token()
    assert plain_words.before_last(word, plain_words.SPACE) == word


def test_must_take_the_text_after_the_last_separator() -> None:
    first, second, third = three_words()
    assert plain_words.after_last(joined(first, second, third), plain_words.SPACE) == third


def test_control_text_with_no_separator_is_all_after_the_last() -> None:
    word = generated.lowercase_token()
    assert plain_words.after_last(word, plain_words.SPACE) == word
