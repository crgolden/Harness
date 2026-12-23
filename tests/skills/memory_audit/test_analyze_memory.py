import os
import string

from harness.shared import git_args, plain_words, text_lines, workspace_names
from harness.skills.memory_audit import analyze_memory
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles

COLON = ":"
DIGITS = len(string.digits)


def folder() -> str:
    return os.path.join(generated.upper_letter() + COLON + os.sep, generated.lowercase_token())


def doc_name() -> str:
    return generated.file_name(workspace_names.MARKDOWN_SUFFIX)


def two_digits() -> str:
    return str(generated.number(DIGITS, DIGITS * DIGITS))


def date() -> str:
    return analyze_memory.CENTURY + two_digits() + analyze_memory.DATE_SEPARATOR + two_digits()


def frontmatter(body: str) -> str:
    return (
        analyze_memory.FRONTMATTER_MARK
        + text_lines.LINE_END
        + body
        + text_lines.LINE_END
        + analyze_memory.FRONTMATTER_MARK
        + text_lines.LINE_END
    )


def quoted(length: int) -> str:
    return plain_words.DOUBLE_QUOTE + generated.lowercase_token(length) + plain_words.DOUBLE_QUOTE


def theme_word(theme: str) -> str:
    return picks.first(dict(analyze_memory.THEMES)[theme])


def corpus(texts: dict[str, str]) -> tuple[str, FakeFiles]:
    place = folder()
    return place, FakeFiles({os.path.join(place, name): text for name, text in texts.items()})


def test_must_drop_the_frontmatter_from_the_tokens() -> None:
    hidden, kept = generated.lowercase_token(), generated.lowercase_token()
    assert analyze_memory.tokens(frontmatter(hidden) + kept) == [kept]


def test_must_drop_a_fenced_block_from_the_tokens() -> None:
    kept, fenced = generated.lowercase_token(), generated.lowercase_token()
    fence = plain_words.FENCE
    assert analyze_memory.tokens(
        kept + text_lines.LINE_END + fence + text_lines.LINE_END + fenced + text_lines.LINE_END + fence
    ) == [kept]


def test_must_drop_a_web_address_from_the_tokens() -> None:
    kept = generated.lowercase_token()
    address = picks.last(analyze_memory.URL_SCHEMES) + analyze_memory.SCHEME_END + generated.host()
    assert analyze_memory.tokens(address + plain_words.SPACE + kept) == [kept]


def test_must_drop_a_stopword_from_the_tokens() -> None:
    stop = next(word for word in sorted(analyze_memory.STOP) if len(word) >= analyze_memory.SHORTEST_TOKEN)
    kept = generated.lowercase_token()
    assert analyze_memory.tokens(stop + plain_words.SPACE + kept) == [kept]


def test_must_drop_a_word_shorter_than_the_shortest_token() -> None:
    kept = generated.lowercase_token()
    short = generated.lowercase_token(generated.positive_below(analyze_memory.SHORTEST_TOKEN))
    assert analyze_memory.tokens(short + plain_words.SPACE + kept) == [kept]


def test_control_a_word_of_the_shortest_length_is_a_token() -> None:
    word = generated.lowercase_token(analyze_memory.SHORTEST_TOKEN)
    assert analyze_memory.tokens(word) == [word]


def test_must_lowercase_a_token_and_strip_its_edges() -> None:
    word = generated.lowercase_token()
    assert analyze_memory.tokens(word.upper() + picks.first(analyze_memory.WORD_EDGES)) == [word]


def test_must_count_a_date_in_the_body() -> None:
    dates, quotes, markers = [date()], list[str](), list[str]()
    load = analyze_memory.anecdote_load(generated.text() + plain_words.SPACE + picks.first(dates))
    assert load == (len(dates), len(quotes), len(markers))


def test_control_a_date_in_the_frontmatter_counts_for_nothing() -> None:
    dates, quotes, markers = list[str](), list[str](), list[str]()
    load = analyze_memory.anecdote_load(frontmatter(date()) + generated.text())
    assert load == (len(dates), len(quotes), len(markers))


def test_must_count_a_quote_of_the_shortest_counted_length() -> None:
    dates, quotes, markers = list[str](), [quoted(analyze_memory.QUOTE_MIN)], list[str]()
    load = analyze_memory.anecdote_load(picks.first(quotes))
    assert load == (len(dates), len(quotes), len(markers))


def test_control_a_shorter_quote_counts_for_nothing() -> None:
    dates, quotes, markers = list[str](), list[str](), list[str]()
    load = analyze_memory.anecdote_load(quoted(generated.positive_below(analyze_memory.QUOTE_MIN)))
    assert load == (len(dates), len(quotes), len(markers))


def test_must_count_a_narrative_marker_in_any_case() -> None:
    dates, quotes, markers = list[str](), list[str](), [picks.first(analyze_memory.NARRATIVE_WORDS).upper()]
    load = analyze_memory.anecdote_load(generated.text() + plain_words.SPACE + picks.first(markers))
    assert load == (len(dates), len(quotes), len(markers))


def test_must_read_only_the_markdown_files_in_name_order() -> None:
    first, second = sorted([doc_name(), doc_name()])
    other = generated.file_name(os.extsep + generated.lowercase_token(len(workspace_names.MARKDOWN_SUFFIX)))
    place, files = corpus({second: generated.text(), other: generated.text(), first: generated.text()})
    assert list(analyze_memory.markdown_docs([place], files)) == [
        os.path.join(place, first),
        os.path.join(place, second),
    ]


def test_must_open_with_the_header_and_count_the_files_and_their_bytes() -> None:
    first, second = generated.text(), generated.text()
    notes = {doc_name(): first, doc_name(): second}
    place, files = corpus(notes)
    lines = analyze_memory.report([place], files)
    size = len((first + second).encode(text_lines.UTF8))
    totals = analyze_memory.TOTALS.format(files=len(notes), size=size)
    assert (picks.first(lines), totals in lines) == (analyze_memory.HEADER, True)


def test_must_list_the_file_with_the_heavier_anecdote_load_first() -> None:
    plain, dated = doc_name(), doc_name()
    place, files = corpus({plain: generated.text(), dated: generated.text() + plain_words.SPACE + date()})
    lines = analyze_memory.report([place], files)
    expected = [dated, plain]
    _, *ranked = lines
    assert [picks.last(line.split()) for line in ranked[: len(expected)]] == expected


def test_must_print_two_themes_one_file_shares() -> None:
    text = theme_word(analyze_memory.EPISTEMICS) + plain_words.SPACE + theme_word(git_args.GIT)
    notes = {doc_name(): text}
    place, files = corpus(notes)
    lines = analyze_memory.report([place], files)
    pair = analyze_memory.PAIR.format(shared=len(notes), first=analyze_memory.EPISTEMICS, second=git_args.GIT)
    _, *pairs = lines[lines.index(analyze_memory.CO_OCCURRENCE) :]
    assert pairs == [pair]


def test_control_two_themes_in_separate_files_share_nothing() -> None:
    place, files = corpus({doc_name(): theme_word(analyze_memory.EPISTEMICS), doc_name(): theme_word(git_args.GIT)})
    lines = analyze_memory.report([place], files)
    _, *pairs = lines[lines.index(analyze_memory.CO_OCCURRENCE) :]
    assert pairs == []
