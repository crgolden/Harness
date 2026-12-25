import os
from collections.abc import Callable

import pytest

from harness.hooks import commit_blocks
from harness.hooks import stop_check as check
from harness.shared import plain_words, session_home, text_lines
from harness.testing import generated
from tests import picks
from tests.words import folder, line, quoted, word


class Names:
    def __init__(self) -> None:
        self.workspace = folder(word())
        self.pattern = session_home.session_name_pattern(self.workspace)

    def name(self) -> str:
        prefix = session_home.session_name_prefix(self.workspace)
        return prefix + session_home.NAME_JOIN + generated.hex_token(session_home.NAME_SUFFIX_LENGTH)

    def named(self, text: str | None) -> list[str]:
        return check.named_sessions(text, lambda: self.pattern)

    @staticmethod
    def reported(*names: str) -> list[str]:
        return sorted({name.lower() for name in names})


def curly(text: str) -> str:
    return plain_words.CURLY_OPEN + text + plain_words.CURLY_CLOSE


def code(text: str) -> str:
    return commit_blocks.CODE_MARK + text + commit_blocks.CODE_MARK


def lines(*texts: str) -> str:
    return text_lines.LINE_END.join(texts)


def co_author() -> str:
    return line(check.CO_AUTHOR_TRAILER, check.ATTRIBUTION_NAME, word())


def session_link(session_url_scheme: str = picks.first(check.SESSION_URL_SCHEMES)) -> str:
    return line(check.SESSION_TRAILER, session_url_scheme + word())


TRAILERS = (co_author, session_link)


def test_must_report_a_name_by_the_pattern_handed_in() -> None:
    names = Names()
    name = names.name()
    assert names.named(line(word(), name, word())) == [name]


def test_must_report_a_name_in_code_marks() -> None:
    names = Names()
    name = names.name()
    assert names.named(line(word(), code(name))) == [name]


def test_must_report_a_name_a_join_follows() -> None:
    names = Names()
    name = names.name()
    assert names.named(line(word(), name + session_home.NAME_JOIN + word())) == [name]


def test_must_fold_case_and_repeats_into_one_sorted_list() -> None:
    names = Names()
    first, second = names.name(), names.name()
    text = line(first.upper(), first, second, second)
    assert names.named(text) == names.reported(first, second)


def test_must_report_a_name_outside_a_quote_beside_one_inside() -> None:
    names = Names()
    inside, outside = names.name(), names.name()
    assert names.named(line(quoted(line(inside, word())), outside)) == [outside]


def test_must_report_a_name_inside_a_quote_longer_than_its_span() -> None:
    names = Names()
    name = names.name()
    assert names.named(quoted(line(name, generated.lowercase_token(check.DOUBLE_QUOTED_SPAN)))) == [name]


def test_control_a_name_inside_a_quote_at_its_span_is_quoted() -> None:
    names = Names()
    name = names.name()
    filler = generated.lowercase_token(check.DOUBLE_QUOTED_SPAN - len(name + plain_words.SPACE))
    assert names.named(quoted(line(name, filler))) == []


def test_control_a_name_in_curly_quotes_is_quoted() -> None:
    names = Names()
    assert names.named(line(word(), curly(line(names.name(), word())))) == []


def test_control_a_session_id_is_no_name() -> None:
    assert Names().named(line(word(), generated.session_id())) == []


def test_control_a_longer_suffix_is_no_name() -> None:
    names = Names()
    assert names.named(line(word(), names.name() + generated.hex_letter())) == []


def test_control_a_word_after_the_join_is_no_name() -> None:
    names = Names()
    prefix = session_home.session_name_prefix(names.workspace)
    assert names.named(line(prefix + session_home.NAME_JOIN + word())) == []


def test_control_a_dotted_name_is_no_name() -> None:
    names = Names()
    prefix = session_home.session_name_prefix(names.workspace)
    assert names.named(line(prefix + os.extsep + word())) == []


def test_control_the_workspace_path_is_no_name() -> None:
    names = Names()
    assert names.named(os.path.join(names.workspace, word())) == []


def test_control_no_text_names_nothing() -> None:
    assert Names().named(None) == []


def test_must_name_a_session_by_the_pattern_of_the_workspace_the_environment_names() -> None:
    names = Names()
    name = names.name()
    environ = {session_home.WORKSPACE_VARIABLE: names.workspace}
    assert session_home.session_name_pattern_in(environ).findall(line(word(), name)) == [name]


def test_must_catch_a_co_author_line_in_a_fence() -> None:
    text = lines(plain_words.FENCE, word(), generated.blank(), co_author(), plain_words.FENCE)
    assert check.carries_attribution_trailer(text) is True


@pytest.mark.parametrize("scheme", check.SESSION_URL_SCHEMES)
def test_must_catch_a_session_link_line(scheme: str) -> None:
    assert check.carries_attribution_trailer(lines(word(), session_link(scheme))) is True


@pytest.mark.parametrize("trailer", TRAILERS)
def test_must_catch_an_indented_trailer(trailer: Callable[[], str]) -> None:
    assert check.carries_attribution_trailer(lines(word(), generated.blank() + trailer())) is True


@pytest.mark.parametrize("trailer", TRAILERS)
def test_must_catch_a_trailer_in_lower_case(trailer: Callable[[], str]) -> None:
    assert check.carries_attribution_trailer(trailer().lower()) is True


@pytest.mark.parametrize("trailer", TRAILERS)
def test_control_a_trailer_inside_a_sentence_is_none(trailer: Callable[[], str]) -> None:
    assert check.carries_attribution_trailer(line(word(), code(trailer()))) is False


@pytest.mark.parametrize("bullet", commit_blocks.BULLETS)
@pytest.mark.parametrize("trailer", TRAILERS)
def test_control_a_trailer_behind_a_list_marker_is_none(bullet: str, trailer: Callable[[], str]) -> None:
    assert check.carries_attribution_trailer(line(bullet, trailer())) is False


def test_control_another_co_author_is_none() -> None:
    assert check.carries_attribution_trailer(line(check.CO_AUTHOR_TRAILER, word())) is False


def test_control_a_session_trailer_with_no_link_is_none() -> None:
    assert check.carries_attribution_trailer(line(check.SESSION_TRAILER, word())) is False


def test_control_no_text_carries_no_trailer() -> None:
    assert check.carries_attribution_trailer(None) is False
