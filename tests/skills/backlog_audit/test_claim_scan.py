import os

from harness.shared import plain_words, text_lines, workspace_names
from harness.skills.backlog_audit import claim_scan
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive

TSV_FILE = generated.extension()
HEADING_MARK = "#"
PERCENT = "%"
OF = plain_words.SPACE + claim_scan.PART_OF + plain_words.SPACE


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def words(claim: str) -> str:
    return generated.text() + plain_words.SPACE + claim + plain_words.SPACE + generated.text()


def heading(title: str) -> str:
    return HEADING_MARK * generated.at_most(claim_scan.DEEPEST_HEADING) + plain_words.SPACE + title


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
    assert claim_scan.classify(words(picks.first(claim_scan.COMPLETION_TOKENS))) == [claim_scan.COMPLETION_CLASS]


def test_control_a_completion_token_in_lowercase_is_no_strong_claim() -> None:
    assert claim_scan.classify(words(picks.first(claim_scan.COMPLETION_TOKENS).lower())) == []


def test_must_classify_a_soft_completion_phrase() -> None:
    phrase = picks.first(claim_scan.SOFT_LEADS) + plain_words.SPACE + picks.first(claim_scan.SOFT_STATES)
    assert claim_scan.classify(words(phrase)) == [claim_scan.SOFT_CLASS]


def test_must_classify_a_soft_completion_phrase_in_any_case() -> None:
    phrase = picks.last(claim_scan.SOFT_LEADS) + plain_words.SPACE + picks.last(claim_scan.SOFT_STATES)
    assert claim_scan.classify(words(phrase.upper())) == [claim_scan.SOFT_CLASS]


def test_must_keep_only_the_strong_form_when_a_line_carries_both() -> None:
    soft = picks.first(claim_scan.SOFT_LEADS) + plain_words.SPACE + picks.first(claim_scan.SOFT_STATES)
    line = words(picks.last(claim_scan.COMPLETION_TOKENS) + plain_words.SPACE + soft)
    assert claim_scan.classify(line) == [claim_scan.COMPLETION_CLASS]


def test_must_classify_a_hedged_state() -> None:
    assert claim_scan.classify(words(picks.first(claim_scan.HEDGED_WORDS))) == [claim_scan.HEDGED_CLASS]


def test_must_classify_a_hedged_phrase_holding_a_space_in_any_case() -> None:
    assert claim_scan.classify(words(picks.last(claim_scan.HEDGED_WORDS).upper())) == [claim_scan.HEDGED_CLASS]


def test_must_classify_proof_of_work_narrative() -> None:
    assert claim_scan.classify(words(picks.first(claim_scan.NARRATIVE_WORDS))) == [claim_scan.NARRATIVE_CLASS]


def test_must_classify_a_date_as_a_measurement() -> None:
    assert claim_scan.classify(words(date())) == [claim_scan.MEASUREMENT_CLASS]


def test_must_classify_a_count_with_thousands_separators_as_a_measurement() -> None:
    leading = generated.digits(generated.at_most(claim_scan.THOUSANDS_GROUP))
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
        heading(second),
        generated.text(),
    ]
    owners = [owner for _, _, owner in claim_scan.sections(lines)]
    assert owners == [claim_scan.PREAMBLE, first, first, second, second]


def test_must_own_a_line_under_a_heading_with_no_title_by_the_untitled_section() -> None:
    lines = [HEADING_MARK + plain_words.SPACE, generated.text()]
    assert [owner for _, _, owner in claim_scan.sections(lines)] == [claim_scan.UNTITLED, claim_scan.UNTITLED]


def test_must_list_a_line_once_per_class_it_carries_and_skip_a_blank_line() -> None:
    line = words(
        picks.first(claim_scan.HEDGED_WORDS) + plain_words.SPACE + claim_scan.SECTION_SIGN + str(generated.number())
    )
    lines = [generated.blank(), line]
    found = claim_scan.claims(lines)
    expected = [
        (claim_scan.HEDGED_CLASS, len(lines), claim_scan.PREAMBLE, line),
        (claim_scan.CITATION_CLASS, len(lines), claim_scan.PREAMBLE, line),
    ]
    assert found == expected


def test_must_summarize_the_size_every_class_and_the_sections_holding_claims() -> None:
    title = generated.lowercase_token()
    headings, hedged = (heading(title),), (words(picks.first(claim_scan.HEDGED_WORDS)),)
    doc_lines = (*headings, *hedged)
    doc = Doc(*doc_lines)
    found = doc.run(claim_scan.QUIET)
    claimed = {claim_scan.HEDGED_CLASS: hedged}
    counts = [claim_scan.CLASS_COUNT.format(cls=cls, count=len(claimed.get(cls, ()))) for cls in claim_scan.CLASSES]
    summary = claim_scan.SUMMARY.format(doc=doc.path, lines=len(doc_lines), headings=len(headings))
    section = claim_scan.SECTION_COUNT.format(count=len(hedged), section=title)
    assert found == [
        summary,
        text_lines.LINE_END.join([claim_scan.BY_CLASS, *counts]),
        text_lines.LINE_END.join([claim_scan.BY_SECTION, section]),
    ]


def test_must_print_each_actionable_claim_under_its_class() -> None:
    line, number = words(picks.first(claim_scan.NARRATIVE_WORDS)), generated.number()
    claims = [(claim_scan.NARRATIVE_CLASS, number, claim_scan.PREAMBLE, line)]
    found = claim_scan.actionable_paragraphs(claims)
    title = claim_scan.CLASS_HEADING.format(cls=claim_scan.NARRATIVE_CLASS.upper(), count=len(claims))
    assert found == [text_lines.LINE_END.join([title, claim_scan.CLAIM_LINE.format(no=number, text=line)])]


def test_control_a_class_that_is_not_actionable_prints_no_block() -> None:
    line = words(claim_scan.SECTION_SIGN + str(generated.number()))
    assert (
        claim_scan.actionable_paragraphs([(claim_scan.CITATION_CLASS, generated.number(), claim_scan.PREAMBLE, line)])
        == []
    )


def test_must_print_the_actionable_claims_unless_quiet() -> None:
    line = words(picks.first(claim_scan.COMPLETION_TOKENS))
    doc_lines = (line,)
    doc = Doc(*doc_lines)
    title = claim_scan.CLASS_HEADING.format(cls=claim_scan.COMPLETION_CLASS.upper(), count=len(doc_lines))
    claim = text_lines.LINE_END.join([title, claim_scan.CLAIM_LINE.format(no=text_lines.FIRST_LINE, text=line)])
    assert (picks.last(doc.run()), claim in doc.run(claim_scan.QUIET)) == (claim, False)


def test_must_write_every_claim_as_tsv_and_say_so() -> None:
    title, line = generated.lowercase_token(), words(picks.first(claim_scan.HEDGED_WORDS))
    claimed = (line,)
    doc_lines = (heading(title), *claimed)
    doc = Doc(*doc_lines)
    found = doc.run(claim_scan.QUIET, claim_scan.OUT, doc.out)
    row = claim_scan.TSV_ROW.format(cls=claim_scan.HEDGED_CLASS, no=len(doc_lines), section=title, text=line)
    written = doc.files.stored(doc.out)
    assert (written, picks.last(found)) == (
        text_lines.LINE_END.join([claim_scan.TSV_HEADER, row]) + text_lines.LINE_END,
        claim_scan.WROTE.format(count=len(claimed), out=doc.out),
    )


def test_control_no_out_option_writes_nothing() -> None:
    doc = Doc(words(picks.first(claim_scan.HEDGED_WORDS)))
    doc.run()
    assert doc.files.file_paths() == {os.path.normpath(doc.path)}


def test_must_write_a_tab_inside_a_claim_as_a_space() -> None:
    first, second, section = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    number = generated.number()
    found = claim_scan.tsv([(claim_scan.HEDGED_CLASS, number, section, first + claim_scan.TAB + second)])
    row = claim_scan.TSV_ROW.format(
        cls=claim_scan.HEDGED_CLASS, no=number, section=section, text=first + plain_words.SPACE + second
    )
    assert found == text_lines.LINE_END.join([claim_scan.TSV_HEADER, row]) + text_lines.LINE_END
