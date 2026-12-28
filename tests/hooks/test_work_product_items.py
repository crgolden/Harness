import os

from harness.hooks import work_product_items as items
from harness.testing import generated
from tests.words import line, word

HYPHEN = "-"
OPEN_BRACE = "{"
CLOSE_BRACE = "}"
OPEN_BRACKET = "["
CLOSE_BRACKET = "]"


def name() -> str:
    return generated.file_name(items.DOT + word())


def path() -> str:
    return word() + items.SLASH + name()


def quoted(text: str) -> str:
    return items.BACKTICK + text + items.BACKTICK


def test_control_an_item_with_no_text_names_no_path() -> None:
    assert items.item_paths(None) == []


def test_must_name_a_path_the_item_s_text_names() -> None:
    named = path()
    assert items.item_paths(line(word(), named, word())) == [named]


def test_must_read_a_backslashed_path_with_forward_slashes() -> None:
    folder, file = word(), name()
    assert items.item_paths(line(word(), folder + items.BACKSLASH + file)) == [folder + items.SLASH + file]


def test_must_drop_the_full_stop_that_ends_a_sentence() -> None:
    named = path()
    assert items.item_paths(line(word(), named + items.DOT)) == [named]


def test_must_drop_a_leading_current_folder() -> None:
    named = path()
    assert items.item_paths(line(word(), items.HERE + named)) == [named]


def test_must_name_a_dotfile() -> None:
    dotfile = items.DOT + word()
    assert items.item_paths(line(word(), dotfile)) == [dotfile]


def test_control_a_word_with_no_extension_names_no_file() -> None:
    assert items.item_paths(line(word(), word() + items.SLASH + word())) == []


def test_must_name_a_backticked_path_holding_a_space_as_one_file() -> None:
    spaced = word() + items.SLASH + line(word(), name())
    assert items.item_paths(line(word(), quoted(spaced))) == [spaced]


def test_control_the_same_path_unquoted_names_no_such_file() -> None:
    spaced = word() + items.SLASH + line(word(), name())
    assert spaced not in items.item_paths(line(word(), spaced))


def test_must_name_a_file_whose_extension_holds_a_hyphen() -> None:
    hyphenated = word() + items.SLASH + word() + items.DOT + word() + items.DOT + word() + HYPHEN + word()
    assert items.item_paths(line(word(), hyphenated)) == [hyphenated]


def test_control_a_version_with_no_letter_names_no_file() -> None:
    version = items.DOT.join([str(generated.number()), str(generated.number()), str(generated.number())])
    assert items.item_paths(line(word(), version)) == []


def test_must_name_a_backticked_file_named_for_its_type_parameter() -> None:
    generic = word() + items.SLASH + word() + OPEN_BRACE + word() + CLOSE_BRACE + items.DOT + word()
    assert items.item_paths(quoted(generic)) == [generic]


def test_must_name_a_backticked_bracketed_route() -> None:
    route = word() + items.SLASH + OPEN_BRACKET + word() + CLOSE_BRACKET + items.DOT + word()
    assert items.item_paths(quoted(route)) == [route]


def test_control_a_backticked_phrase_naming_no_file_keeps_its_words() -> None:
    assert items.item_paths(quoted(line(word(), word()))) == []


def test_must_list_backticked_paths_before_the_text_s() -> None:
    first, second = path(), path()
    assert items.item_paths(line(second, quoted(first))) == [first, second]


def test_must_match_a_named_file_by_its_full_path() -> None:
    named = path()
    assert items.path_named(named, {path(), named})


def test_must_match_a_named_file_by_its_file_name() -> None:
    file = name()
    assert items.path_named(word() + items.SLASH + file, {file})


def test_control_a_name_ending_another_file_s_name_is_no_match() -> None:
    file = name()
    assert not items.path_named(word() + items.SLASH + word() + file, {file})


def test_must_find_the_file_an_item_names_by_its_file_name() -> None:
    file = name()
    listed = word() + items.SLASH + file
    assert items.files_named(word(), [path(), listed], [None, line(word(), file)]) == {listed}


def test_must_find_the_file_an_item_names_by_its_path_with_the_checkout() -> None:
    checkout, listed = word(), path()
    assert items.files_named(checkout, [path(), listed], [quoted(os.path.join(checkout, listed))]) == {listed}


def test_control_an_item_naming_none_of_the_files() -> None:
    assert items.files_named(word(), [path()], [line(word(), name())]) == set()
