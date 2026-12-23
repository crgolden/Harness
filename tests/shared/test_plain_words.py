import re

from harness.shared import plain_words, text_lines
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


def test_must_fold_every_whitespace_run_to_one_space_and_trim_the_ends() -> None:
    first, second, _ = three_words()
    spread = plain_words.SPACE + first + text_lines.LINE_END + plain_words.SPACE + second + plain_words.SPACE
    assert plain_words.spaced(spread) == joined(first, second)


def test_must_match_a_phrase_across_any_whitespace_run() -> None:
    first, second, _ = three_words()
    pattern = plain_words.phrase_pattern((first, second))
    assert re.fullmatch(pattern, first + text_lines.LINE_END + plain_words.SPACE + second)


def test_control_a_phrase_needs_whitespace_between_its_words() -> None:
    first, second, _ = three_words()
    assert re.fullmatch(plain_words.phrase_pattern((first, second)), first + second) is None


def test_must_match_a_phrase_word_literally() -> None:
    first, second, _ = three_words()
    pattern = plain_words.phrase_pattern((first + plain_words.FULL_STOP,))
    assert re.fullmatch(pattern, first + min(second)) is None


def test_must_match_a_spaced_phrase_across_any_whitespace_run() -> None:
    first, second, _ = three_words()
    pattern = plain_words.spaced_phrase(joined(first, second))
    assert re.fullmatch(pattern, first + text_lines.LINE_END + second)
