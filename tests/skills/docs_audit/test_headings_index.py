import os

import pytest

from harness.shared import workspace_names
from harness.skills.docs_audit import headings_index
from harness.testing import generated
from tests.fakes import FakeFiles


def root() -> str:
    return os.path.join(generated.lowercase_token(), generated.lowercase_token())


def test_real_headings_are_indexed_with_their_level_and_a_fenced_one_is_skipped() -> None:
    top, fenced, kept = generated.text(), generated.text(), generated.text()
    lines = f"# {top}\n\n```\n## {fenced}\n```\n\n### {kept}\n".splitlines(keepends=True)
    assert list(headings_index.line_headings(lines)) == [("#", top), ("###", kept)]


def test_a_nested_doc_is_indexed_by_its_forward_slash_path() -> None:
    docs, folder, name, heading = (
        root(),
        generated.lowercase_token(),
        generated.file_name(workspace_names.MARKDOWN_SUFFIX),
        generated.text(),
    )
    files = FakeFiles({os.path.join(docs, folder, name): f"## {heading}\n"})
    assert list(headings_index.index(docs, files)) == [(f"{folder}/{name}", "##", heading)]


@pytest.mark.parametrize("pruned", sorted(headings_index.PRUNE))
def test_control_a_pruned_folder_is_not_read(pruned: str) -> None:
    docs = root()
    files = FakeFiles(
        {os.path.join(docs, pruned, generated.file_name(workspace_names.MARKDOWN_SUFFIX)): f"# {generated.text()}\n"}
    )
    assert list(headings_index.index(docs, files)) == []


def test_control_a_file_that_is_not_markdown_is_not_read() -> None:
    docs = root()
    files = FakeFiles({os.path.join(docs, generated.file_name(generated.extension())): f"# {generated.text()}\n"})
    assert list(headings_index.index(docs, files)) == []


def test_control_a_heading_with_no_text_is_not_indexed() -> None:
    kept = generated.text()
    assert list(headings_index.line_headings([f"#{generated.blank()}\n", f"## {kept}\n"])) == [("##", kept)]


def test_run_lists_only_the_headings_the_grep_matches_then_their_count() -> None:
    docs, name, wanted, other = (
        root(),
        generated.file_name(workspace_names.MARKDOWN_SUFFIX),
        generated.text(),
        generated.text(),
    )
    files = FakeFiles({os.path.join(docs, name): f"# {wanted}\n## {other}\n"})
    row = headings_index.ROW.format(rel=name, level="#", text=wanted)
    assert headings_index.run([docs, headings_index.GREP, wanted.upper()], files) == [
        row,
        headings_index.COUNT.format(count=len([row])),
    ]


def test_run_with_no_grep_lists_every_heading() -> None:
    docs, name, first, second = (
        root(),
        generated.file_name(workspace_names.MARKDOWN_SUFFIX),
        generated.text(),
        generated.text(),
    )
    files = FakeFiles({os.path.join(docs, name): f"# {first}\n## {second}\n"})
    rows = [
        headings_index.ROW.format(rel=name, level="#", text=first),
        headings_index.ROW.format(rel=name, level="##", text=second),
    ]
    assert headings_index.run([docs], files) == [*rows, headings_index.COUNT.format(count=len(rows))]
