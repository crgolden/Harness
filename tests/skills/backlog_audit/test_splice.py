import os
from collections.abc import Callable
from dataclasses import dataclass

import pytest

from harness.shared import text_lines, workspace_names
from harness.skills.backlog_audit import splice
from harness.skills.backlog_audit.splice import ANCHORS, DELETE, DRY_RUN, FIRST, LAST, NEW_FILE
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles


@dataclass
class Document:
    files: FakeFiles
    doc: str
    anchors: str
    new: str
    title: str
    heading: str
    first_body: str
    second_body: str
    next_heading: str
    kept: str
    replacement: list[str]

    def text(self) -> str:
        return self.files.texts[self.doc]


def text_of(*lines: str) -> str:
    return "".join(line + text_lines.LINE_END for line in lines)


def heading() -> str:
    return "## " + generated.text()


@pytest.fixture
def document() -> Document:
    folder = os.path.join(generated.lowercase_token(), generated.lowercase_token())
    title, first, next_heading = "# " + generated.text(), heading(), heading()
    first_body, second_body, kept = generated.text(), generated.text(), generated.text()
    replacement = [heading(), generated.text()]
    doc, anchors, new = (
        os.path.join(folder, generated.file_name(extension))
        for extension in (workspace_names.MARKDOWN_SUFFIX, generated.extension(), workspace_names.MARKDOWN_SUFFIX)
    )
    files = FakeFiles(
        {
            doc: text_of(title) + text_lines.LINE_END + text_of(first, first_body, second_body, next_heading, kept),
            anchors: text_of(first, second_body),
            new: text_of(*replacement),
        }
    )
    return Document(files, doc, anchors, new, title, first, first_body, second_body, next_heading, kept, replacement)


def run(files: FakeFiles, *args: str) -> splice.Outcome:
    ap = splice.parser()
    return splice.run(ap, ap.parse_args(list(args)), files)


def test_an_anchored_block_is_replaced_without_a_stray_blank_line(document: Document) -> None:
    original = document.text()
    run(document.files, document.doc, ANCHORS, document.anchors, NEW_FILE, document.new)
    assert document.text() == original.replace(
        text_of(document.heading, document.first_body, document.second_body), text_of(*document.replacement)
    )


def test_an_anchored_block_is_deleted(document: Document) -> None:
    run(document.files, document.doc, ANCHORS, document.anchors, DELETE)
    assert document.text() == text_of(document.title) + text_lines.LINE_END + text_of(
        document.next_heading, document.kept
    )


def test_first_and_last_on_the_command_line_match_trailing_whitespace_stripped(document: Document) -> None:
    padded = document.next_heading + generated.blank()
    run(document.files, document.doc, FIRST, padded, LAST, document.kept, NEW_FILE, document.new)
    assert document.text().endswith(text_of(document.second_body, *document.replacement))


def test_control_a_dry_run_writes_nothing(document: Document) -> None:
    original = document.text()
    run(document.files, document.doc, ANCHORS, document.anchors, NEW_FILE, document.new, DRY_RUN)
    assert document.text() == original


def test_a_dry_run_reports_the_span_its_anchors_and_that_nothing_was_written(document: Document) -> None:
    outcome = run(document.files, document.doc, ANCHORS, document.anchors, NEW_FILE, document.new, DRY_RUN)
    numbered = document.text().split(text_lines.LINE_END)
    start = numbered.index(document.heading) + text_lines.FIRST_LINE
    end = numbered.index(document.second_body) + text_lines.FIRST_LINE
    span = len([document.heading, document.first_body, document.second_body])
    new = len(document.replacement)
    assert outcome == splice.Outcome(
        splice.SPLICED_EXIT,
        [
            splice.SPAN_LINE.format(start=start, end=end, span=span, new=new, delta=new - span),
            splice.FIRST_LINE.format(text=document.heading),
            splice.LAST_LINE.format(text=document.second_body),
            splice.DRY_RUN_LINE,
        ],
    )


def test_a_written_splice_ends_its_report_naming_the_document(document: Document) -> None:
    outcome = run(document.files, document.doc, ANCHORS, document.anchors, DELETE)
    assert picks.last(outcome.lines) == splice.WROTE_LINE.format(doc=document.doc)


def test_a_last_anchor_matching_twice_notes_the_first_match_it_uses(document: Document) -> None:
    first, last = generated.text(), generated.text()
    lines = [first, last, last]
    document.files.texts[document.doc] = text_of(*lines)
    outcome = run(document.files, document.doc, FIRST, first, LAST, last, DELETE)
    assert picks.first(outcome.lines) == splice.LAST_AMBIGUOUS.format(
        count=lines.count(last), line=lines.index(last) + text_lines.FIRST_LINE
    )


def test_must_refuse_a_missing_first_anchor_and_touch_nothing(document: Document) -> None:
    original, missing = document.text(), heading()
    outcome = run(document.files, document.doc, FIRST, missing, LAST, document.kept, NEW_FILE, document.new)
    assert outcome == splice.Outcome(splice.REFUSED_EXIT, [splice.FIRST_NOT_FOUND.format(first=missing)])
    assert document.text() == original


def test_must_refuse_a_last_anchor_only_before_the_first_and_touch_nothing(document: Document) -> None:
    original = document.text()
    outcome = run(
        document.files,
        document.doc,
        FIRST,
        document.next_heading,
        LAST,
        document.first_body,
        NEW_FILE,
        document.new,
    )
    line = original.split(text_lines.LINE_END).index(document.next_heading) + text_lines.FIRST_LINE
    refusal = splice.LAST_NOT_FOUND.format(line=line, last=document.first_body)
    assert outcome == splice.Outcome(splice.REFUSED_EXIT, [refusal])
    assert document.text() == original


def test_must_refuse_an_ambiguous_first_anchor(document: Document) -> None:
    repeated, last = generated.text(), generated.text()
    lines = [repeated, last, repeated, last]
    document.files.texts[document.doc] = text_of(*lines)
    outcome = run(document.files, document.doc, FIRST, repeated, LAST, last, NEW_FILE, document.new)
    starts = [number for number, line in enumerate(lines, start=text_lines.FIRST_LINE) if line == repeated]
    refusal = splice.FIRST_AMBIGUOUS.format(count=len(starts), lines=starts)
    assert outcome == splice.Outcome(splice.REFUSED_EXIT, [refusal])


BAD_COMBINATIONS: list[Callable[[Document], list[str]]] = [
    lambda d: [ANCHORS, d.anchors],
    lambda d: [ANCHORS, d.anchors, DELETE, NEW_FILE, d.new],
    lambda d: [ANCHORS, d.anchors, FIRST, d.heading, DELETE],
    lambda d: [FIRST, d.heading, DELETE],
]


@pytest.mark.parametrize(
    "arguments",
    BAD_COMBINATIONS,
    ids=[
        "neither --new-file nor --delete",
        "both --delete and --new-file",
        "--anchors beside --first",
        "--first without --last",
    ],
)
def test_must_refuse_a_bad_argument_combination(document: Document, arguments: Callable[[Document], list[str]]) -> None:
    original = document.text()
    given = arguments(document)
    with pytest.raises(SystemExit):
        run(document.files, document.doc, *given)
    assert document.text() == original


def test_must_refuse_an_anchors_file_with_one_line(document: Document) -> None:
    document.files.texts[document.anchors] = generated.text()
    with pytest.raises(SystemExit):
        run(document.files, document.doc, ANCHORS, document.anchors, DELETE)
