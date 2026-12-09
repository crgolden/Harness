import os

from harness.shared import text_lines, workspace_names
from harness.skills.backlog_audit import claim_scan
from harness.testing import generated
from tests.fakes import FakeFiles
from tests.words import drive

TSV_FILE = generated.extension()
SPACE = " "
HEADING_MARK = "#"
PERCENT = "%"
OF = SPACE + claim_scan.PART_OF + SPACE


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def words(claim: str) -> str:
    return generated.text() + SPACE + claim + SPACE + generated.text()


def heading(title: str, level: int = 1) -> str:
    return HEADING_MARK * level + SPACE + title


def date() -> str:
    return generated.calendar_day().isoformat()


class Doc:
    def __init__(self, *lines: str) -> None:
        self.files = FakeFiles()
        self.path = os.path.join(drive_folder(), generated.file_name(workspace_names.MARKDOWN_SUFFIX))
        self.out = os.path.join(drive_folder(), generated.file_name(TSV_FILE))
        self.lines = list(lines)
        self.files.write_text(self.path, text_lines.LINE_END.join(lines))

    def run(self, *options: str) -> list[str]:
        return claim_scan.run(claim_scan.parser().parse_args([self.path, *options]), self.files)


def test_must_classify_a_strong_completion_token() -> None:
    assert claim_scan.classify(words(claim_scan.COMPLETION_TOKENS[0])) == [claim_scan.COMPLETION_CLASS]


def test_control_a_completion_token_in_lowercase_is_no_strong_claim() -> None:
    assert claim_scan.classify(words(claim_scan.COMPLETION_TOKENS[0].lower())) == []


def test_must_classify_a_soft_completion_phrase() -> None:
    phrase = claim_scan.SOFT_LEADS[0] + SPACE + claim_scan.SOFT_STATES[0]
    assert claim_scan.classify(words(phrase)) == [claim_scan.SOFT_CLASS]


def test_must_classify_a_soft_completion_phrase_in_any_case() -> None:
    phrase = claim_scan.SOFT_LEADS[-1] + SPACE + claim_scan.SOFT_STATES[-1]
    assert claim_scan.classify(words(phrase.upper())) == [claim_scan.SOFT_CLASS]


def test_must_keep_only_the_strong_form_when_a_line_carries_both() -> None:
    soft = claim_scan.SOFT_LEADS[0] + SPACE + claim_scan.SOFT_STATES[0]
    line = words(claim_scan.COMPLETION_TOKENS[-1] + SPACE + soft)
    assert claim_scan.classify(line) == [claim_scan.COMPLETION_CLASS]


def test_must_classify_a_hedged_state() -> None:
    assert claim_scan.classify(words(claim_scan.HEDGED_WORDS[0])) == [claim_scan.HEDGED_CLASS]


def test_must_classify_a_hedged_phrase_holding_a_space_in_any_case() -> None:
    assert claim_scan.classify(words(claim_scan.HEDGED_WORDS[-1].upper())) == [claim_scan.HEDGED_CLASS]


def test_must_classify_proof_of_work_narrative() -> None:
    assert claim_scan.classify(words(claim_scan.NARRATIVE_WORDS[0])) == [claim_scan.NARRATIVE_CLASS]


def test_must_classify_a_date_as_a_measurement() -> None:
    assert claim_scan.classify(words(date())) == [claim_scan.MEASUREMENT_CLASS]


def test_must_classify_a_count_with_thousands_separators_as_a_measurement() -> None:
    leading = generated.digits(generated.number(1, claim_scan.THOUSANDS_GROUP + 1))
    count = leading + claim_scan.THOUSANDS_SEPARATOR + generated.digits(claim_scan.THOUSANDS_GROUP)
    assert claim_scan.classify(words(count)) == [claim_scan.MEASUREMENT_CLASS]


def test_must_classify_a_part_of_a_whole_as_a_measurement() -> None:
    part = str(generated.number()) + OF + str(generated.number())
    assert claim_scan.classify(words(part)) == [claim_scan.MEASUREMENT_CLASS]


def test_must_classify_a_percentage_as_a_measurement() -> None:
    assert claim_scan.classify(words(str(generated.number()) + PERCENT)) == [claim_scan.MEASUREMENT_CLASS]


def test_must_classify_a_section_citation() -> None:
    citation = claim_scan.SECTION_SIGN + str(generated.number())
    assert claim_scan.classify(words(citation)) == [claim_scan.CITATION_CLASS]


def test_control_an_ordinary_line_carries_no_claim() -> None:
    assert claim_scan.classify(generated.text()) == []


def test_must_own_every_line_by_its_nearest_heading() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    lines = [
        generated.text(),
        heading(first),
        generated.text(),
        heading(second, generated.number(1, claim_scan.DEEPEST_HEADING + 1)),
        generated.text(),
    ]
    owners = [owner for _, _, owner in claim_scan.sections(lines)]
    assert owners == [claim_scan.PREAMBLE, first, first, second, second]


def test_must_own_a_line_under_a_heading_with_no_title_by_the_untitled_section() -> None:
    lines = [HEADING_MARK + SPACE, generated.text()]
    assert [owner for _, _, owner in claim_scan.sections(lines)] == [claim_scan.UNTITLED, claim_scan.UNTITLED]


def test_must_list_a_line_once_per_class_it_carries_and_skip_a_blank_line() -> None:
    line = words(claim_scan.HEDGED_WORDS[0] + SPACE + claim_scan.SECTION_SIGN + str(generated.number()))
    lines = [generated.blank(), line]
    found = claim_scan.claims(lines)
    expected = [
        (claim_scan.HEDGED_CLASS, len(lines), claim_scan.PREAMBLE, line),
        (claim_scan.CITATION_CLASS, len(lines), claim_scan.PREAMBLE, line),
    ]
    assert found == expected


def test_must_summarize_the_size_every_class_and_the_sections_holding_claims() -> None:
    title = generated.lowercase_token()
    doc_lines = (heading(title), words(claim_scan.HEDGED_WORDS[0]))
    doc = Doc(*doc_lines)
    found = doc.run(claim_scan.QUIET)
    counts = [
        claim_scan.CLASS_COUNT.format(cls=claim_scan.COMPLETION_CLASS, count=0),
        claim_scan.CLASS_COUNT.format(cls=claim_scan.SOFT_CLASS, count=0),
        claim_scan.CLASS_COUNT.format(cls=claim_scan.HEDGED_CLASS, count=1),
        claim_scan.CLASS_COUNT.format(cls=claim_scan.NARRATIVE_CLASS, count=0),
        claim_scan.CLASS_COUNT.format(cls=claim_scan.MEASUREMENT_CLASS, count=0),
        claim_scan.CLASS_COUNT.format(cls=claim_scan.CITATION_CLASS, count=0),
    ]
    summary = claim_scan.SUMMARY.format(doc=doc.path, lines=len(doc_lines), headings=1)
    section = claim_scan.SECTION_COUNT.format(count=1, section=title)
    assert found == [
        summary,
        text_lines.LINE_END.join([claim_scan.BY_CLASS, *counts]),
        text_lines.LINE_END.join([claim_scan.BY_SECTION, section]),
    ]


def test_must_print_each_actionable_claim_under_its_class() -> None:
    line, number = words(claim_scan.NARRATIVE_WORDS[0]), generated.number()
    found = claim_scan.actionable_paragraphs([(claim_scan.NARRATIVE_CLASS, number, claim_scan.PREAMBLE, line)])
    title = claim_scan.CLASS_HEADING.format(cls=claim_scan.NARRATIVE_CLASS.upper(), count=1)
    assert found == [text_lines.LINE_END.join([title, claim_scan.CLAIM_LINE.format(no=number, text=line)])]


def test_control_a_class_that_is_not_actionable_prints_no_block() -> None:
    line = words(claim_scan.SECTION_SIGN + str(generated.number()))
    assert claim_scan.actionable_paragraphs([(claim_scan.CITATION_CLASS, 1, claim_scan.PREAMBLE, line)]) == []


def test_must_print_the_actionable_claims_unless_quiet() -> None:
    line = words(claim_scan.COMPLETION_TOKENS[0])
    doc = Doc(line)
    title = claim_scan.CLASS_HEADING.format(cls=claim_scan.COMPLETION_CLASS.upper(), count=1)
    claim = text_lines.LINE_END.join([title, claim_scan.CLAIM_LINE.format(no=1, text=line)])
    assert (doc.run()[-1], claim in doc.run(claim_scan.QUIET)) == (claim, False)


def test_must_write_every_claim_as_tsv_and_say_so() -> None:
    title, line = generated.lowercase_token(), words(claim_scan.HEDGED_WORDS[0])
    doc_lines = (heading(title), line)
    doc = Doc(*doc_lines)
    found = doc.run(claim_scan.QUIET, claim_scan.OUT, doc.out)
    row = claim_scan.TSV_ROW.format(cls=claim_scan.HEDGED_CLASS, no=len(doc_lines), section=title, text=line)
    written = doc.files.stored(doc.out)
    assert (written, found[-1]) == (
        text_lines.LINE_END.join([claim_scan.TSV_HEADER, row]) + text_lines.LINE_END,
        claim_scan.WROTE.format(count=1, out=doc.out),
    )


def test_control_no_out_option_writes_nothing() -> None:
    doc = Doc(words(claim_scan.HEDGED_WORDS[0]))
    doc.run()
    assert doc.files.file_paths() == {os.path.normpath(doc.path)}


def test_must_write_a_tab_inside_a_claim_as_a_space() -> None:
    first, second, section = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    found = claim_scan.tsv([(claim_scan.HEDGED_CLASS, 1, section, first + claim_scan.TAB + second)])
    row = claim_scan.TSV_ROW.format(cls=claim_scan.HEDGED_CLASS, no=1, section=section, text=first + SPACE + second)
    assert found == text_lines.LINE_END.join([claim_scan.TSV_HEADER, row]) + text_lines.LINE_END
