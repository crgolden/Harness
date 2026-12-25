import os
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Protocol

import pytest

from harness.ports import ByteLines, GrowingFiles, ListedTextFiles, OpenedFiles, StreamedLines, TreeLines
from harness.shared import text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import READ_TO_END, FakeFiles

BYTE_ORDER_MARK = "﻿"
CRLF = "\r\n"
FORWARD_SLASH = "/"
FORM_FEED = "\f"
LINE_SEPARATOR = "\u2028"


@dataclass(frozen=True)
class Layout:
    kinds: str
    kind_file: str
    kind_folder: str
    kind_nested: str
    listed: str
    listed_file: str
    listed_folder: str
    listed_nested: str
    walked: str
    walked_top: str
    walked_child: str
    walked_nested: str
    pruned: str
    pruned_child: str
    pruned_nested: str
    grown: str
    grown_file: str
    grown_head: str
    grown_tail: str
    lines: str
    lines_file: str
    lines_text: Sequence[str]
    marked: str
    marked_file: str
    marked_line: str
    crlf: str
    crlf_file: str
    crlf_lines: Sequence[str]
    separated: str
    separated_file: str
    separated_line: str
    missing: str


def generated_layout() -> Layout:
    token = generated.lowercase_token

    def md() -> str:
        return generated.file_name(generated.extension())

    return Layout(
        kinds=token(),
        kind_file=md(),
        kind_folder=token(),
        kind_nested=md(),
        listed=token(),
        listed_file=md(),
        listed_folder=token(),
        listed_nested=md(),
        walked=token(),
        walked_top=md(),
        walked_child=token(),
        walked_nested=md(),
        pruned=token(),
        pruned_child=token(),
        pruned_nested=md(),
        grown=token(),
        grown_file=md(),
        grown_head=generated.text() + "\n",
        grown_tail=generated.text() + "\n",
        lines=token(),
        lines_file=md(),
        lines_text=(generated.text() + "\n", generated.text() + "\n"),
        marked=token(),
        marked_file=md(),
        marked_line=generated.text() + "\n",
        crlf=token(),
        crlf_file=md(),
        crlf_lines=(generated.text() + "\n", generated.text() + "\n"),
        separated=token(),
        separated_file=md(),
        separated_line=token() + FORM_FEED + token() + LINE_SEPARATOR + token() + "\n",
        missing=token(),
    )


def fake_tree(root: str, layout: Layout) -> FakeFiles:
    held = {
        (layout.kinds, layout.kind_file): generated.text(),
        (layout.kinds, layout.kind_folder, layout.kind_nested): generated.text(),
        (layout.listed, layout.listed_file): generated.text(),
        (layout.listed, layout.listed_folder, layout.listed_nested): generated.text(),
        (layout.walked, layout.walked_top): generated.text(),
        (layout.walked, layout.walked_child, layout.walked_nested): generated.text(),
        (layout.pruned, layout.pruned_child, layout.pruned_nested): generated.text(),
        (layout.grown, layout.grown_file): layout.grown_head + layout.grown_tail,
        (layout.lines, layout.lines_file): "".join(layout.lines_text),
        (layout.marked, layout.marked_file): BYTE_ORDER_MARK + layout.marked_line,
        (layout.crlf, layout.crlf_file): "".join(line.replace("\n", CRLF) for line in layout.crlf_lines),
        (layout.separated, layout.separated_file): layout.separated_line,
    }
    return FakeFiles({os.path.join(root, *parts): text for parts, text in held.items()})


class KindFiles(ListedTextFiles, Protocol):
    def is_file(self, path: str) -> bool: ...

    def is_dir(self, path: str) -> bool: ...


class ReplacingFiles(Protocol):
    def is_file(self, path: str) -> bool: ...

    def replace_existing(self, source: str, target: str) -> None: ...


def replacing_a_missing_target_raises_file_not_found_and_keeps_the_source(
    files: ReplacingFiles, root: str, layout: Layout
) -> None:
    source = os.path.join(root, layout.kinds, layout.kind_file)
    with pytest.raises(FileNotFoundError):
        files.replace_existing(source, os.path.join(root, layout.missing))
    assert files.is_file(source)


def a_missing_file_raises_file_not_found(files: ListedTextFiles, root: str, layout: Layout) -> None:
    with pytest.raises(FileNotFoundError):
        files.read_text(os.path.join(root, layout.missing))


def a_file_is_a_file_and_its_folder_a_folder(files: KindFiles, root: str, layout: Layout) -> None:
    folder = os.path.join(root, layout.kinds, layout.kind_folder)
    path = os.path.join(root, layout.kinds, layout.kind_file)
    missing = os.path.join(root, layout.missing)
    found = [(files.is_file(entry), files.is_dir(entry)) for entry in (path, folder, missing)]
    assert found == [(True, False), (False, True), (False, False)]


class LinkTargets(Protocol):
    def symlink_target(self, path: str) -> str | None: ...


def a_file_a_folder_and_a_missing_path_have_no_link_target(files: LinkTargets, root: str, layout: Layout) -> None:
    kinds = os.path.join(root, layout.kinds)
    paths = (os.path.join(kinds, layout.kind_file), kinds, os.path.join(root, layout.missing))
    assert [path for path in paths if files.symlink_target(path) is not None] == []


def a_listing_names_each_file_and_folder_once(files: ListedTextFiles, root: str, layout: Layout) -> None:
    listed = files.list_dir(os.path.join(root, layout.listed))
    assert sorted(listed) == sorted([layout.listed_file, layout.listed_folder])


def a_listing_of_a_missing_folder_raises_file_not_found(files: ListedTextFiles, root: str, layout: Layout) -> None:
    with pytest.raises(FileNotFoundError):
        files.list_dir(os.path.join(root, layout.missing))


def walked(files: TreeLines, top: str, pruned: str | None = None) -> dict[str, list[str]]:
    found = {}
    for folder, dirs, names in files.walk(top):
        dirs[:] = [name for name in dirs if name != pruned]
        found[os.path.relpath(folder, top)] = sorted(names)
    return found


def a_walk_yields_every_folder_with_its_files(files: TreeLines, root: str, layout: Layout) -> None:
    assert walked(files, os.path.join(root, layout.walked)) == {
        os.curdir: [layout.walked_top],
        layout.walked_child: [layout.walked_nested],
    }


def a_folder_removed_from_the_yielded_list_is_not_walked(files: TreeLines, root: str, layout: Layout) -> None:
    assert walked(files, os.path.join(root, layout.pruned), layout.pruned_child) == {os.curdir: []}


def a_grown_file_reads_from_a_byte_offset_to_its_end(files: GrowingFiles, root: str, layout: Layout) -> None:
    path = os.path.join(root, layout.grown, layout.grown_file)
    head, tail = layout.grown_head.encode(), layout.grown_tail.encode()
    assert (files.size(path), files.read_bytes_from(path, len(head))) == (len(head) + len(tail), tail)


def streamed_lines_keep_their_newlines(files: StreamedLines, root: str, layout: Layout) -> None:
    path = os.path.join(root, layout.lines, layout.lines_file)
    assert list(files.stream_lines(path)) == list(layout.lines_text)


def a_byte_order_mark_reads_as_the_first_character(files: StreamedLines, root: str, layout: Layout) -> None:
    path = os.path.join(root, layout.marked, layout.marked_file)
    assert list(files.stream_lines(path)) == [BYTE_ORDER_MARK + layout.marked_line]


class ReadLines(StreamedLines, Protocol):
    def read_text(self, path: str) -> str: ...


def crlf_lines_read_as_lf(files: ReadLines, root: str, layout: Layout) -> None:
    path = os.path.join(root, layout.crlf, layout.crlf_file)
    assert (list(files.stream_lines(path)), files.read_text(path)) == (
        list(layout.crlf_lines),
        "".join(layout.crlf_lines),
    )


class SizedReads(ReadLines, Protocol):
    def size(self, path: str) -> int: ...


def a_forward_slash_path_names_the_same_file(files: SizedReads, root: str, layout: Layout) -> None:
    path = os.path.join(root, layout.lines, layout.lines_file)
    slashed = path.replace(os.sep, FORWARD_SLASH)
    assert (files.read_text(slashed), files.size(slashed)) == (files.read_text(path), files.size(path))


def a_form_feed_and_a_line_separator_stay_inside_their_line(files: StreamedLines, root: str, layout: Layout) -> None:
    path = os.path.join(root, layout.separated, layout.separated_file)
    assert list(files.stream_lines(path)) == [layout.separated_line]


def an_opened_file_reads_its_bytes_untranslated_from_an_offset(files: OpenedFiles, root: str, layout: Layout) -> None:
    path = os.path.join(root, layout.crlf, layout.crlf_file)
    first, *rest = (line.replace("\n", CRLF).encode() for line in layout.crlf_lines)
    tail = b"".join(rest)
    with files.opened(path) as handle:
        handle.seek(len(first))
        assert handle.read() == tail


def an_opened_file_refuses_a_length_below_the_one_that_reads_to_its_end(
    files: OpenedFiles, root: str, layout: Layout
) -> None:
    path = os.path.join(root, layout.lines, layout.lines_file)
    below = READ_TO_END - generated.count()
    with files.opened(path) as handle, pytest.raises(ValueError, match=str(READ_TO_END)):
        handle.read(below)


class FirstByte(Protocol):
    def read_first_byte(self, path: str) -> bytes: ...


type Hold = Callable[[str], AbstractContextManager[object]]


def an_unheld_file_reads_its_first_byte(files: FirstByte, root: str, layout: Layout) -> None:
    path = os.path.join(root, layout.lines, layout.lines_file)
    first_character = picks.first(picks.first(layout.lines_text))
    assert files.read_first_byte(path) == first_character.encode()


def a_held_first_byte_refuses_its_read(files: FirstByte, root: str, layout: Layout, hold: Hold) -> None:
    path = os.path.join(root, layout.lines, layout.lines_file)
    with hold(path), pytest.raises(PermissionError):
        files.read_first_byte(path)


def byte_lines_keep_crlf_and_end_only_at_lf(files: ByteLines, root: str, layout: Layout) -> None:
    crlf = os.path.join(root, layout.crlf, layout.crlf_file)
    separated = os.path.join(root, layout.separated, layout.separated_file)
    first, *rest = (line.replace("\n", CRLF).encode() for line in layout.crlf_lines)
    assert (
        list(files.byte_lines_from(crlf, len(first))),
        list(files.byte_lines_from(separated, text_lines.FILE_START)),
    ) == (
        rest,
        [layout.separated_line.encode()],
    )
