import os

from harness.shared import exit_codes, plain_words, text_lines, workspace_names
from harness.skills.backlog_audit import validate_doc
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive

ASSERT_FILE = generated.extension()
H1 = "# "
H2 = "## "
DOT = ". "
SEPARATOR_ROW = "|---|---|"
LABEL_OPEN, LABEL_TARGET, TARGET_CLOSE = "[", "](", ")"
FRAGMENT = "#"
SLUG_JOIN = "-"


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def link(label: str, target: str) -> str:
    return LABEL_OPEN + label + LABEL_TARGET + target + TARGET_CLOSE


def row(*cells: str) -> str:
    return (
        validate_doc.PIPE
        + validate_doc.PIPE.join(plain_words.SPACE + cell + plain_words.SPACE for cell in cells)
        + validate_doc.PIPE
    )


def numbered(number: int, title: str) -> str:
    return H2 + str(number) + DOT + title


def cite(number: int) -> str:
    return validate_doc.SECTION_SIGN + str(number)


def long_continuation() -> str:
    return (
        picks.first(validate_doc.CONTINUATION_WORDS)
        + plain_words.SPACE
        + generated.text()
        + plain_words.SPACE
        + generated.text()
    )


class Doc:
    def __init__(self, *lines: str, assertions: list[str] | None = None) -> None:
        self.files = FakeFiles()
        self.folder = drive_folder()
        self.path = os.path.join(self.folder, generated.file_name(workspace_names.MARKDOWN_SUFFIX))
        self.files.write_text(self.path, text_lines.LINE_END.join(lines))
        self.assertions = os.path.join(drive_folder(), generated.file_name(ASSERT_FILE))
        if assertions is not None:
            self.files.write_text(self.assertions, text_lines.LINE_END.join(assertions) + text_lines.LINE_END)

    def run(self, *options: str) -> tuple[int, list[str]]:
        return validate_doc.run(validate_doc.parser().parse_args([self.path, *options]), self.files)

    def summary(self, lines: int, headings: int, numbered: int) -> str:
        name = os.path.basename(self.path)
        return validate_doc.SUMMARY.format(name=name, lines=lines, headings=headings, numbered=numbered)


def test_must_flag_a_table_whose_rows_hold_different_pipe_counts() -> None:
    lines = [generated.text(), row(generated.lowercase_token()), row(generated.lowercase_token(), generated.text())]
    assert validate_doc.ragged_tables(lines) == [validate_doc.RAGGED.format(line=len(lines))]


def test_control_a_table_whose_rows_agree_is_not_ragged() -> None:
    lines = [
        row(generated.lowercase_token(), generated.lowercase_token()),
        SEPARATOR_ROW,
        row(generated.text(), generated.text()),
    ]
    assert validate_doc.ragged_tables(lines) == []


def test_must_judge_each_table_block_apart() -> None:
    one, two = row(generated.lowercase_token()), row(generated.lowercase_token(), generated.lowercase_token())
    assert validate_doc.ragged_tables([one, one, generated.blank(), two, two]) == []


def test_must_flag_a_ragged_table_a_line_of_prose_closes() -> None:
    ragged = row(generated.lowercase_token(), generated.text())
    lines = [row(generated.lowercase_token()), ragged, generated.text()]
    assert validate_doc.ragged_tables(lines) == [
        validate_doc.RAGGED.format(line=lines.index(ragged) + text_lines.FIRST_LINE)
    ]


def test_must_flag_a_link_to_a_file_that_does_not_exist() -> None:
    target, folder = generated.file_name(workspace_names.MARKDOWN_SUFFIX), drive_folder()
    text = link(generated.lowercase_token(), target)
    found = validate_doc.broken_links(
        text, os.path.join(folder, generated.file_name(workspace_names.MARKDOWN_SUFFIX)), [], FakeFiles()
    )
    assert found == [validate_doc.BROKEN_LINK.format(target=target)]


def test_control_a_link_to_a_file_beside_the_document_with_a_fragment_resolves() -> None:
    target, folder = generated.file_name(workspace_names.MARKDOWN_SUFFIX), drive_folder()
    files = FakeFiles({os.path.join(folder, target): generated.text()})
    text = link(generated.lowercase_token(), target + FRAGMENT + generated.lowercase_token())
    assert (
        validate_doc.broken_links(
            text, os.path.join(folder, generated.file_name(workspace_names.MARKDOWN_SUFFIX)), [], files
        )
        == []
    )


def test_control_a_web_link_is_never_checked() -> None:
    text = link(generated.lowercase_token(), generated.URL_SCHEME + generated.host())
    assert (
        validate_doc.broken_links(
            text, os.path.join(drive_folder(), generated.file_name(workspace_names.MARKDOWN_SUFFIX)), [], FakeFiles()
        )
        == []
    )


def test_must_flag_an_anchor_no_heading_makes() -> None:
    anchor = generated.lowercase_token()
    text = link(generated.lowercase_token(), FRAGMENT + anchor)
    found = validate_doc.broken_links(
        text, drive_folder(), [(generated.number(), H2 + generated.lowercase_token())], FakeFiles()
    )
    assert found == [validate_doc.BROKEN_ANCHOR.format(anchor=anchor)]


def test_control_an_anchor_a_numbered_heading_makes_resolves() -> None:
    number, title = generated.number(), generated.lowercase_token()
    text = link(generated.lowercase_token(), FRAGMENT + str(number) + SLUG_JOIN + title)
    found = validate_doc.broken_links(
        text, drive_folder(), [(generated.number(), numbered(number, title))], FakeFiles()
    )
    assert found == []


def test_must_flag_a_citation_no_heading_defines() -> None:
    number = generated.number()
    found = validate_doc.dangling_citations(generated.text() + plain_words.SPACE + cite(number), set())
    assert found == [validate_doc.DANGLING.format(section=number)]


def test_control_a_citation_a_heading_defines_is_not_dangling() -> None:
    number = generated.number()
    assert validate_doc.dangling_citations(generated.text() + plain_words.SPACE + cite(number), {str(number)}) == []


def test_must_flag_a_table_row_citing_a_section_with_no_heading() -> None:
    number = generated.number()
    lines = [generated.text(), row(cite(number), generated.lowercase_token())]
    assert validate_doc.dead_index_rows(lines, set()) == [validate_doc.DEAD_ROW.format(line=len(lines), section=number)]


def test_control_a_citation_outside_a_table_is_no_index_row() -> None:
    assert validate_doc.dead_index_rows([generated.text() + plain_words.SPACE + cite(generated.number())], set()) == []


def test_must_note_a_section_whose_body_opens_with_a_long_continuation_phrase() -> None:
    title = generated.lowercase_token()
    heading, blank = H2 + title, generated.blank()
    lines = [heading, blank, long_continuation()]
    found = validate_doc.continuation_orphans(lines, [(lines.index(heading) + text_lines.FIRST_LINE, heading)])
    line = lines.index(blank) + text_lines.FIRST_LINE
    assert found == [validate_doc.CONTINUATION_NOTE.format(line=line, title=title)]


def test_control_a_short_continuation_phrase_is_no_orphan() -> None:
    lines = [
        H2 + generated.lowercase_token(),
        picks.last(validate_doc.CONTINUATION_WORDS) + plain_words.SPACE + generated.lowercase_token(),
    ]
    assert validate_doc.continuation_orphans(lines, [(text_lines.FIRST_LINE, picks.first(lines))]) == []


def test_control_a_body_opening_with_any_other_word_is_no_orphan() -> None:
    lines = [H2 + generated.lowercase_token(), generated.text() + plain_words.SPACE + generated.text()]
    assert validate_doc.continuation_orphans(lines, [(text_lines.FIRST_LINE, picks.first(lines))]) == []


def test_must_judge_each_section_by_its_own_body() -> None:
    title = generated.lowercase_token()
    first, second = H2 + generated.lowercase_token(), H2 + title
    body = long_continuation()
    lines = [first, generated.text(), second, body]
    first_at, second_at = (lines.index(heading) + text_lines.FIRST_LINE for heading in (first, second))
    found = validate_doc.continuation_orphans(lines, [(first_at, first), (second_at, second)])
    line = lines.index(body) + text_lines.FIRST_LINE
    assert found == [validate_doc.CONTINUATION_NOTE.format(line=line, title=title)]


def test_must_note_a_bolded_paragraph_right_before_a_heading() -> None:
    lines = [validate_doc.BOLD + generated.text(), H2 + generated.lowercase_token()]
    assert validate_doc.bold_lead_in_orphans(lines) == [validate_doc.BOLD_NOTE.format(line=text_lines.FIRST_LINE)]


def test_control_a_bolded_paragraph_before_plain_text_is_no_orphan() -> None:
    lines = [validate_doc.BOLD + generated.text(), generated.text()]
    assert validate_doc.bold_lead_in_orphans(lines) == []


def test_must_flag_a_line_still_carrying_a_completion_marker() -> None:
    line = generated.text() + plain_words.SPACE + picks.first(validate_doc.COMPLETION_TOKENS)
    lines = [generated.text(), line]
    assert validate_doc.completion_markers(lines) == [validate_doc.MARKER.format(line=len(lines), text=line)]


def test_control_a_completion_word_in_lowercase_is_no_marker() -> None:
    assert (
        validate_doc.completion_markers(
            [generated.text() + plain_words.SPACE + picks.first(validate_doc.COMPLETION_TOKENS).lower()]
        )
        == []
    )


def test_must_fail_a_gone_phrase_still_present() -> None:
    phrase = generated.text()
    found = validate_doc.assertion_problem(validate_doc.GONE + validate_doc.TAB + phrase, generated.text() + phrase)
    assert found == validate_doc.GONE_FAILED.format(phrase=phrase)


def test_control_a_gone_phrase_that_is_gone_holds() -> None:
    assert (
        validate_doc.assertion_problem(validate_doc.GONE + validate_doc.TAB + generated.text(), generated.text())
        is None
    )


def test_must_fail_a_present_phrase_missing() -> None:
    phrase = generated.text()
    found = validate_doc.assertion_problem(validate_doc.PRESENT + validate_doc.TAB + phrase, generated.text())
    assert found == validate_doc.PRESENT_FAILED.format(phrase=phrase)


def test_control_a_present_phrase_in_any_case_of_its_kind_holds() -> None:
    phrase = generated.text()
    raw = validate_doc.PRESENT.lower() + validate_doc.TAB + phrase
    assert validate_doc.assertion_problem(raw, generated.text() + phrase) is None


def test_must_refuse_a_section_number_as_the_phrase() -> None:
    number = cite(generated.number())
    found = validate_doc.assertion_problem(validate_doc.GONE + validate_doc.TAB + number, generated.text())
    assert found == validate_doc.NUMBER_PHRASE.format(phrase=number)


def test_must_refuse_an_assertion_line_with_no_tab() -> None:
    raw = generated.text()
    assert validate_doc.assertion_problem(raw, generated.text()) == validate_doc.BAD_LINE.format(raw=raw)


def test_must_refuse_an_unknown_kind() -> None:
    kind = generated.uppercase_token()
    found = validate_doc.assertion_problem(kind + validate_doc.TAB + generated.text(), generated.text())
    assert found == validate_doc.BAD_KIND.format(kind=kind)


def test_control_a_blank_line_or_a_comment_asserts_nothing() -> None:
    comment = validate_doc.COMMENT + plain_words.SPACE + generated.text()
    found = validate_doc.assertion_problems([text_lines.LINE_END, comment + text_lines.LINE_END], generated.text())
    assert found == []


def test_must_pass_a_clean_document() -> None:
    number, title = generated.number(), generated.lowercase_token()
    numbered_headings = (numbered(number, title),)
    headings = (H1 + generated.lowercase_token(), *numbered_headings)
    doc_lines = (*headings, generated.text() + plain_words.SPACE + cite(number))
    doc = Doc(*doc_lines)
    summary = doc.summary(lines=len(doc_lines), headings=len(headings), numbered=len(numbered_headings))
    assert doc.run() == (exit_codes.SUCCEEDED, [summary, validate_doc.CLEAN])


def test_must_fail_a_document_with_a_problem_and_list_it() -> None:
    number = generated.number()
    headings, numbered_headings = (H1 + generated.lowercase_token(),), ()
    doc_lines = (*headings, generated.text() + plain_words.SPACE + cite(number))
    doc = Doc(*doc_lines)
    problems = [validate_doc.DANGLING.format(section=number)]
    (problem,) = problems
    found = doc.run()
    heading = validate_doc.PROBLEMS_HEADING.format(count=len(problems))
    assert found == (
        exit_codes.FAILED,
        [
            doc.summary(lines=len(doc_lines), headings=len(headings), numbered=len(numbered_headings)),
            text_lines.LINE_END.join([heading, validate_doc.ITEM.format(text=problem)]),
        ],
    )


def test_must_print_a_note_and_still_pass() -> None:
    title = generated.lowercase_token()
    headings, numbered_headings = (H2 + title,), ()
    doc_lines = (*headings, long_continuation())
    doc = Doc(*doc_lines)
    note = validate_doc.CONTINUATION_NOTE.format(line=len(doc_lines), title=title)
    found = doc.run()
    expected = [
        doc.summary(lines=len(doc_lines), headings=len(headings), numbered=len(numbered_headings)),
        text_lines.LINE_END.join([validate_doc.NOTES_HEADING, validate_doc.ITEM.format(text=note)]),
        validate_doc.CLEAN,
    ]
    assert found == (exit_codes.SUCCEEDED, expected)


def test_must_judge_the_assertions_file_the_assert_option_names() -> None:
    phrase = generated.text()
    doc = Doc(generated.text(), assertions=[validate_doc.PRESENT + validate_doc.TAB + phrase])
    code, lines = doc.run(validate_doc.ASSERT, doc.assertions)
    failures = [validate_doc.ITEM.format(text=validate_doc.PRESENT_FAILED.format(phrase=phrase))]
    (failed,) = failures
    heading = validate_doc.PROBLEMS_HEADING.format(count=len(failures))
    assert (code, picks.last(lines)) == (exit_codes.FAILED, text_lines.LINE_END.join([heading, failed]))
