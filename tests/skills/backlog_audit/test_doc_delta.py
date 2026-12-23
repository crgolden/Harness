import os

import pytest

from harness.shared import exit_codes, plain_words, text_lines, workspace_names
from harness.skills.backlog_audit import doc_delta
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive

REPORT_FILE = generated.extension()
HEADING_MARK = "##"


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def heading(title: str) -> str:
    return HEADING_MARK + plain_words.SPACE + title


def marked() -> str:
    return generated.text() + plain_words.SPACE + picks.first(doc_delta.COMPLETION_TOKENS)


class Versions:
    def __init__(self, old: list[str], new: list[str]) -> None:
        self.files = FakeFiles()
        self.doc = os.path.join(drive_folder(), generated.file_name(workspace_names.MARKDOWN_SUFFIX))
        self.previous = os.path.join(drive_folder(), generated.file_name(workspace_names.MARKDOWN_SUFFIX))
        self.snapshots = drive_folder()
        self.out = os.path.join(drive_folder(), generated.file_name(REPORT_FILE))
        self.files.write_text(self.doc, text_lines.LINE_END.join(new))
        self.files.write_text(self.previous, text_lines.LINE_END.join(old))

    def run(self, *arguments: str) -> tuple[int, list[str]]:
        command = doc_delta.parser()
        return doc_delta.run(command, command.parse_args(list(arguments)), self.files)

    def snapshot(self, *options: str) -> tuple[int, list[str]]:
        return self.run(self.doc, doc_delta.SNAPSHOT, self.snapshots, *options)


def test_must_open_on_both_versions_and_the_net_change() -> None:
    previous, doc, title = generated.text(), generated.text(), generated.lowercase_token()
    old, new = [heading(title), generated.text()], [heading(title), generated.text(), generated.text()]
    found = doc_delta.delta_paragraphs(previous, doc, old, new, doc_delta.NO_CONTEXT)
    assert picks.first(found) == text_lines.LINE_END.join(
        [
            doc_delta.PREVIOUS_LINE.format(path=previous, count=len(old)),
            doc_delta.CURRENT_LINE.format(path=doc, count=len(new)),
            doc_delta.NET_LINE.format(net=len(new) - len(old)),
        ]
    )


def test_must_count_the_removed_and_added_lines() -> None:
    title, kept = generated.lowercase_token(), generated.text()
    added, removed = [generated.text(), generated.text()], [generated.text()]
    old, new = [heading(title), kept, *removed], [heading(title), kept, *added]
    found = doc_delta.delta_paragraphs(generated.text(), generated.text(), old, new, doc_delta.NO_CONTEXT)
    totals = [doc_delta.TOTAL_REMOVED.format(count=len(removed)), doc_delta.TOTAL_ADDED.format(count=len(added))]
    assert text_lines.LINE_END.join(totals) in found


def test_must_flag_growth_full_of_completion_markers_as_a_completion_report_candidate() -> None:
    title = generated.lowercase_token()
    added = [marked() for _ in range(doc_delta.CANDIDATE_GROWTH)]
    found = doc_delta.delta_paragraphs(
        generated.text(), generated.text(), [heading(title)], [heading(title), *added], doc_delta.NO_CONTEXT
    )
    count = doc_delta.CANDIDATE_GROWTH
    line = doc_delta.GROWTH_LINE.format(added=count, marked=count, section=title) + doc_delta.CANDIDATE
    assert picks.last(found) == text_lines.LINE_END.join([doc_delta.GROWTH_HEADING, line])


def test_control_growth_without_completion_markers_is_not_flagged() -> None:
    title = generated.lowercase_token()
    marked_lines: list[str] = []
    added = [*marked_lines, *[generated.text() for _ in range(doc_delta.CANDIDATE_GROWTH)]]
    found = doc_delta.delta_paragraphs(
        generated.text(), generated.text(), [heading(title)], [heading(title), *added], doc_delta.NO_CONTEXT
    )
    line = doc_delta.GROWTH_LINE.format(added=len(added), marked=len(marked_lines), section=title)
    assert picks.last(found) == text_lines.LINE_END.join([doc_delta.GROWTH_HEADING, line])


def test_control_marked_growth_short_of_the_candidate_size_is_not_flagged() -> None:
    title, count = generated.lowercase_token(), generated.positive_below(doc_delta.CANDIDATE_GROWTH)
    added = [marked() for _ in range(count)]
    found = doc_delta.delta_paragraphs(
        generated.text(), generated.text(), [heading(title)], [heading(title), *added], doc_delta.NO_CONTEXT
    )
    line = doc_delta.GROWTH_LINE.format(added=count, marked=count, section=title)
    assert picks.last(found) == text_lines.LINE_END.join([doc_delta.GROWTH_HEADING, line])


def test_must_show_a_hunk_with_its_context_lines_before_it() -> None:
    before, gone, came = generated.text(), generated.text(), generated.text()
    tag, old, new = picks.first(doc_delta.REMOVING), [before, gone], [before, came]
    found = doc_delta.hunk_lines((tag, old.index(gone), len(old), new.index(came), len(new)), old, new, old.index(gone))
    header = doc_delta.HUNK.format(tag=tag, first=len(old), last=len(old), new_first=len(new), new_last=len(new))
    assert found == [
        header,
        doc_delta.REMOVED_LINE.format(line=before),
        doc_delta.REMOVED_LINE.format(line=gone),
        doc_delta.ADDED_LINE.format(line=before),
        doc_delta.ADDED_LINE.format(line=came),
    ]


def test_must_own_a_line_by_the_nearest_heading_above_and_the_preamble_before_any() -> None:
    title = generated.lowercase_token()
    preamble, after = generated.text(), generated.text()
    lines = [preamble, heading(title), generated.text(), after]
    assert (
        doc_delta.owning_section(lines, lines.index(preamble)),
        doc_delta.owning_section(lines, lines.index(after)),
    ) == (
        doc_delta.PREAMBLE,
        title,
    )


def test_must_own_a_line_under_a_heading_with_no_title_by_the_untitled_section() -> None:
    line = generated.text()
    lines = [HEADING_MARK + plain_words.SPACE, line]
    assert doc_delta.owning_section(lines, lines.index(line)) == doc_delta.UNTITLED


def test_must_number_each_snapshot_after_the_last() -> None:
    versions = Versions([generated.text()], [generated.text()])
    versions.snapshot()
    existing = versions.files.list_dir(versions.snapshots)
    found = versions.snapshot()
    base = os.path.basename(versions.doc)
    second = os.path.join(versions.snapshots, doc_delta.SNAPSHOT_NAME.format(base=base, number=len(existing)))
    assert (found, versions.files.stored(second)) == (
        (exit_codes.SUCCEEDED, [doc_delta.SNAPSHOT_WRITTEN.format(path=second)]),
        versions.files.stored(versions.doc),
    )


def test_must_number_a_documents_snapshots_apart_from_another_documents() -> None:
    versions = Versions([generated.text()], [generated.text()])
    other = doc_delta.SNAPSHOT_NAME.format(
        base=generated.file_name(workspace_names.MARKDOWN_SUFFIX), number=generated.number()
    )
    versions.files.write_text(os.path.join(versions.snapshots, other), generated.text())
    own_before: list[str] = []
    _, lines = versions.snapshot()
    first = doc_delta.SNAPSHOT_NAME.format(base=os.path.basename(versions.doc), number=len(own_before))
    assert lines == [doc_delta.SNAPSHOT_WRITTEN.format(path=os.path.join(versions.snapshots, first))]


def test_must_check_an_unchanged_document_against_its_newest_snapshot() -> None:
    versions = Versions([generated.text()], [generated.text()])
    versions.snapshot()
    (newest,) = versions.files.list_dir(versions.snapshots)
    assert versions.snapshot(doc_delta.CHECK) == (exit_codes.SUCCEEDED, [doc_delta.UNCHANGED.format(name=newest)])


def test_must_fail_the_check_of_a_document_changed_since_its_newest_snapshot() -> None:
    versions = Versions([generated.text()], [generated.text()])
    versions.snapshot()
    versions.files.write_text(versions.doc, generated.text())
    (newest,) = versions.files.list_dir(versions.snapshots)
    assert versions.snapshot(doc_delta.CHECK) == (exit_codes.FAILED, [doc_delta.CHANGED.format(name=newest)])


def test_control_a_check_with_no_snapshot_says_so() -> None:
    versions = Versions([generated.text()], [generated.text()])
    assert versions.snapshot(doc_delta.CHECK) == (exit_codes.SUCCEEDED, [doc_delta.NO_SNAPSHOT])


def test_must_refuse_a_run_naming_neither_a_previous_version_nor_a_snapshot_folder() -> None:
    versions = Versions([generated.text()], [generated.text()])
    with pytest.raises(SystemExit):
        versions.run(versions.doc)


def test_must_write_the_report_to_the_out_file_and_say_so() -> None:
    versions = Versions([generated.text()], [generated.text()])
    code, lines = versions.run(versions.doc, versions.previous, doc_delta.OUT, versions.out)
    *report, wrote = lines
    assert (code, wrote, versions.files.stored(versions.out)) == (
        exit_codes.SUCCEEDED,
        doc_delta.WROTE.format(path=versions.out),
        text_lines.PARAGRAPH_BREAK.join(report) + text_lines.LINE_END,
    )


def test_control_no_out_option_writes_nothing() -> None:
    versions = Versions([generated.text()], [generated.text()])
    versions.run(versions.doc, versions.previous)
    expected = {os.path.normpath(versions.doc), os.path.normpath(versions.previous)}
    assert versions.files.file_paths() == expected


def test_must_pass_the_context_option_to_every_hunk() -> None:
    before, gone, came = generated.text(), generated.text(), generated.text()
    old, new = [before, gone], [before, came]
    versions = Versions(old, new)
    _, lines = versions.run(versions.doc, versions.previous, doc_delta.CONTEXT, str(old.index(gone)))
    hunk = [
        doc_delta.HUNK.format(
            tag=picks.first(doc_delta.REMOVING), first=len(old), last=len(old), new_first=len(new), new_last=len(new)
        ),
        doc_delta.REMOVED_LINE.format(line=before),
        doc_delta.REMOVED_LINE.format(line=gone),
        doc_delta.ADDED_LINE.format(line=before),
        doc_delta.ADDED_LINE.format(line=came),
    ]
    assert picks.second(lines) == text_lines.LINE_END.join(hunk)
