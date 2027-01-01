import contextlib
import functools
import os
import stat
import subprocess
import sys
import threading
from collections.abc import Iterator
from concurrent import futures
from ctypes import wintypes
from pathlib import Path
from typing import Protocol

import pytest

from harness.adapters import file_io
from harness.shared import atomic_write, claude_temp, os_names, python_args, text_lines
from harness.testing import generated
from integration.checked_in import LAYOUT, ROOT
from tests.contracts import file_reads

NUL = "\0"
FEWEST_APPENDS = generated.BYTE_SPAN * generated.TOKEN_LENGTH
HOLDER_READY = b"."
WHOLE_FILE_LOCK = """{locks}.flock(handle, {locks}.LOCK_EX)
"""
RANGE_LOCK = """{locks}.lockf(handle, {locks}.LOCK_EX, {length})
"""
HOLDER_PROGRAM = """import os, sys, {locks}
handle = os.open(sys.argv[{argument}], os.O_RDWR)
{lock}sys.stdout.buffer.write({ready!r})
sys.stdout.buffer.flush()
sys.stdin.buffer.read()
"""
HOLDER_SOURCE = HOLDER_PROGRAM.format(
    locks=os_names.POSIX_LOCKS,
    argument=python_args.ARGUMENTS_START,
    lock=(WHOLE_FILE_LOCK if sys.platform == os_names.MACOS else RANGE_LOCK).format(
        locks=os_names.POSIX_LOCKS, length=file_io.FIRST_BYTE_LENGTH
    ),
    ready=HOLDER_READY,
)


@pytest.fixture
def directory(tmp_path: Path) -> str:
    return str(tmp_path)


def test_must_copy_a_file_keeping_its_modified_time(directory: str) -> None:
    source, target = (
        os.path.join(directory, generated.lowercase_token()),
        os.path.join(directory, generated.lowercase_token()),
    )
    data, moment = generated.text().encode(text_lines.UTF8), generated.number()
    file_io.write_bytes(source, data)
    os.utime(source, (moment, moment))
    file_io.copy_file(source, target)
    assert (file_io.read_bytes(target), file_io.modified(target)) == (data, moment)


def test_must_read_the_bytes_written_after_a_file_was_opened_and_read_to_its_end(directory: str) -> None:
    path, grown = os.path.join(directory, generated.lowercase_token()), generated.lowercase_token()
    file_io.write_text(path, generated.lowercase_token())
    with file_io.opened(path) as handle:
        handle.read()
        file_io.append_text(path, grown)
        assert handle.read() == grown.encode(text_lines.UTF8)


def test_must_keep_every_line_that_writers_append_at_once(directory: str) -> None:
    path = os.path.join(directory, generated.lowercase_token())
    appends = generated.above(FEWEST_APPENDS, FEWEST_APPENDS * generated.SMALLEST_COUNT)
    lines = [generated.session_id() + text_lines.LINE_END for _ in range(appends)]
    with futures.ThreadPoolExecutor() as writers:
        list(writers.map(functools.partial(file_io.append_text, path), lines))
    assert sorted(file_io.read_lines(path)) == sorted(lines)


def longest_plain_path(directory: str) -> str:
    name = generated.lowercase_token()
    others = os.path.join(directory, name) + os.sep + os.sep
    return os.path.join(directory, generated.lowercase_token(claude_temp.LONG_PATH_THRESHOLD - len(others)), name)


def test_must_write_whole_the_longest_path_given_no_extended_form(directory: str) -> None:
    path, data = longest_plain_path(directory), generated.text().encode(text_lines.UTF8)
    atomic_write.write(path, data, file_io)
    assert (claude_temp.long_path_form(path), file_io.read_bytes(path)) == (path, data)


def lock_taken(path: str) -> bool:
    with file_io.try_exclusive(path) as held:
        return held


def test_must_refuse_a_second_lock_while_a_path_is_held_exclusive(directory: str) -> None:
    path = os.path.join(directory, generated.lowercase_token())
    with file_io.exclusive(path):
        assert lock_taken(path) is False


def test_must_hold_the_lock_a_waiting_caller_was_given(directory: str) -> None:
    path = os.path.join(directory, generated.lowercase_token())
    with open(path + file_io.LOCK_SUFFIX, file_io.APPEND_BYTES) as handle:
        file_io.wait_for_windows_lock(handle)
        assert lock_taken(path) is False


def test_must_wait_for_a_held_path_to_be_released(directory: str) -> None:
    path = os.path.join(directory, generated.lowercase_token())
    holder, waiter = generated.distinct_letters(len((str, str)))
    asking, order = threading.Event(), list[str]()

    def wait_for_it() -> None:
        asking.set()
        with file_io.exclusive(path):
            order.append(waiter)

    thread = threading.Thread(target=wait_for_it)
    with file_io.exclusive(path):
        thread.start()
        asking.wait()
        order.append(holder)
    thread.join()
    assert order == [holder, waiter]


def test_control_a_released_path_takes_a_second_lock(directory: str) -> None:
    path = os.path.join(directory, generated.lowercase_token())
    with file_io.exclusive(path):
        pass
    assert lock_taken(path) is True


def test_must_take_a_lock_whose_file_was_removed_after_its_release(directory: str) -> None:
    path = os.path.join(directory, generated.lowercase_token())
    with file_io.exclusive(path):
        pass
    os.remove(path + file_io.LOCK_SUFFIX)
    assert lock_taken(path) is True


def test_must_stamp_a_missing_path_as_none(directory: str) -> None:
    assert file_io.stamp(os.path.join(directory, generated.lowercase_token())) is None


def test_must_stamp_a_path_holding_a_nul_as_none(directory: str) -> None:
    assert file_io.stamp(os.path.join(directory, generated.lowercase_token() + NUL)) is None


def test_must_list_each_entry_with_its_stamp(directory: str) -> None:
    name = generated.lowercase_token()
    path = os.path.join(directory, name)
    file_io.write_text(path, generated.text())
    assert file_io.list_stamps(directory) == [(name, *(file_io.stamp(path) or ()))]


def test_must_list_each_entry_with_what_a_lookup_of_it_answers(directory: str) -> None:
    folder, name = generated.lowercase_token(), generated.lowercase_token()
    path = os.path.join(directory, name)
    file_io.make_dirs(os.path.join(directory, folder))
    file_io.write_text(path, generated.text())
    found = {entry.name: entry for entry in file_io.listed_entries(directory)}
    assert found[name] == (name, False, file_io.modified(path), file_io.stamp(path))
    assert found[folder].is_folder


def test_must_date_each_entry_telling_a_folder_from_a_file(directory: str) -> None:
    folder, name = generated.lowercase_token(), generated.lowercase_token()
    file_io.make_dirs(os.path.join(directory, folder))
    file_io.write_text(os.path.join(directory, name), generated.text())
    assert sorted(file_io.dated_entries(directory, generated.SMALLEST_NATURAL, generated.count())) == sorted(
        [
            (folder, True, file_io.modified(os.path.join(directory, folder))),
            (name, False, file_io.modified(os.path.join(directory, name))),
        ]
    )


def filled(directory: str) -> None:
    for name in generated.distinct_letters(generated.SMALLEST_COUNT):
        file_io.write_text(os.path.join(directory, name), generated.text())


def test_must_date_no_more_entries_than_its_limit(directory: str) -> None:
    filled(directory)
    listed = file_io.dated_entries(directory, generated.SMALLEST_NATURAL, generated.SMALLEST_POSITIVE)
    assert len(listed) == generated.SMALLEST_POSITIVE


def test_must_date_only_the_entries_after_its_start(directory: str) -> None:
    filled(directory)
    limit = generated.count()
    whole = file_io.dated_entries(directory, generated.SMALLEST_NATURAL, limit)
    after = file_io.dated_entries(directory, generated.SMALLEST_POSITIVE, limit)
    assert after == whole[generated.SMALLEST_POSITIVE :]


def test_must_remove_a_tree_holding_a_read_only_file(directory: str) -> None:
    tree = os.path.join(directory, generated.lowercase_token())
    path = os.path.join(tree, generated.lowercase_token())
    file_io.make_dirs(tree)
    file_io.write_text(path, generated.text())
    os.chmod(path, stat.S_IREAD)
    file_io.remove_tree(tree)
    assert not file_io.entry_exists(tree)


def staged_and_target(directory: str) -> tuple[str, str, str]:
    staged, target, text = (
        os.path.join(directory, generated.lowercase_token()),
        os.path.join(directory, generated.uppercase_token()),
        generated.text(),
    )
    file_io.write_text(staged, text)
    return staged, target, text


def test_must_replace_a_file_a_delete_sharing_reader_holds_open(directory: str) -> None:
    staged, target, text = staged_and_target(directory)
    file_io.write_text(target, generated.text())
    with open(target, file_io.READ_BYTES, opener=file_io.READER):
        file_io.replace(staged, target)
    assert (file_io.read_text(target), file_io.exists(staged)) == (text, False)


def written_in_turn(path: str, texts: list[str]) -> None:
    for text in texts:
        atomic_write.write(path, text.encode(text_lines.UTF8), file_io)


def test_must_read_a_whole_file_at_every_moment_another_thread_replaces_it(directory: str) -> None:
    path = os.path.join(directory, generated.lowercase_token())
    first, *later = [generated.session_id() for _ in range(FEWEST_APPENDS)]
    file_io.write_text(path, first)
    with futures.ThreadPoolExecutor() as writers:
        writing = writers.submit(written_in_turn, path, later)
        seen = {file_io.read_text(path) for _ in iter(writing.done, True)}
    writing.result()
    assert (seen <= {first, *later}, file_io.read_text(path)) == (True, later[-generated.SMALLEST_POSITIVE])


@pytest.fixture
def dangling_link(directory: str) -> Iterator[str]:
    target, link = (
        os.path.join(directory, generated.lowercase_token()),
        os.path.join(directory, generated.uppercase_token()),
    )
    file_io.make_dirs(target)
    link_folder(target, link)
    os.rmdir(target)
    yield link
    remove_link(link)


def test_must_find_an_entry_for_a_folder_link_whose_target_is_gone(dangling_link: str) -> None:
    assert (file_io.entry_exists(dangling_link), file_io.exists(dangling_link)) == (True, False)


class UnlinkFiles(Protocol):
    def unlink_posix(self, path: str) -> None: ...
    def entry_exists(self, path: str) -> bool: ...
    def make_dirs(self, path: str) -> None: ...
    def write_text(self, path: str, text: str) -> None: ...
    def remove_tree(self, path: str) -> None: ...


def held_file(directory: str) -> str:
    folder = os.path.join(directory, generated.lowercase_token())
    path = os.path.join(folder, generated.lowercase_token())
    file_io.make_dirs(folder)
    file_io.write_text(path, generated.text())
    return path


@contextlib.contextmanager
def held_open(path: str) -> Iterator[None]:
    descriptor = file_io.delete_sharing_reader(path, os.O_RDONLY)
    try:
        yield
    finally:
        os.close(descriptor)


def folder_left_after_unlinking_past_a_handle(files: UnlinkFiles, path: str) -> bool:
    folder = os.path.dirname(path)
    with held_open(path):
        files.unlink_posix(path)
        os.rmdir(folder)
    return files.entry_exists(folder)


def past_max_path(top: str) -> str:
    folder = top
    while len(folder) <= wintypes.MAX_PATH:
        folder = os.path.join(folder, generated.lowercase_token())
    return folder


def unlinked_past_max_path(files: UnlinkFiles, directory: str) -> tuple[int, bool]:
    top = os.path.join(long_root(directory), generated.lowercase_token())
    folder = past_max_path(top)
    path = os.path.join(folder, generated.lowercase_token())
    files.make_dirs(folder)
    files.write_text(path, generated.text())
    try:
        files.unlink_posix(path)
        return len(path), files.entry_exists(path)
    finally:
        files.remove_tree(top)


def test_must_unlink_a_file_another_handle_holds_so_its_folder_can_go(directory: str) -> None:
    assert folder_left_after_unlinking_past_a_handle(file_io, held_file(directory)) is False


def test_must_unlink_a_file_whose_path_is_past_max_path(directory: str) -> None:
    length, left = unlinked_past_max_path(file_io, directory)
    assert (length > wintypes.MAX_PATH, left) == (True, False)


def test_file_io_raises_file_not_found_replacing_with_a_missing_source_and_keeps_the_target() -> None:
    file_reads.replacing_with_a_missing_source_raises_file_not_found_and_keeps_the_target(file_io, ROOT, LAYOUT)


def test_file_io_raises_file_not_found_for_a_missing_file() -> None:
    file_reads.a_missing_file_raises_file_not_found(file_io, ROOT, LAYOUT)


def test_file_io_tells_a_file_from_a_folder() -> None:
    file_reads.a_file_is_a_file_and_its_folder_a_folder(file_io, ROOT, LAYOUT)


def test_file_io_reads_no_link_target_from_a_file_a_folder_or_a_missing_path() -> None:
    file_reads.a_file_a_folder_and_a_missing_path_have_no_link_target(file_io, ROOT, LAYOUT)


def test_file_io_lists_each_file_and_folder_once() -> None:
    file_reads.a_listing_names_each_file_and_folder_once(file_io, ROOT, LAYOUT)


def test_file_io_raises_file_not_found_listing_a_missing_folder() -> None:
    file_reads.a_listing_of_a_missing_folder_raises_file_not_found(file_io, ROOT, LAYOUT)


def test_file_io_walks_every_folder_with_its_files() -> None:
    file_reads.a_walk_yields_every_folder_with_its_files(file_io, ROOT, LAYOUT)


def test_file_io_skips_a_folder_removed_from_the_walk() -> None:
    file_reads.a_folder_removed_from_the_yielded_list_is_not_walked(file_io, ROOT, LAYOUT)


def test_file_io_reads_a_grown_file_from_a_byte_offset() -> None:
    file_reads.a_grown_file_reads_from_a_byte_offset_to_its_end(file_io, ROOT, LAYOUT)


def test_file_io_streams_lines_with_their_newlines() -> None:
    file_reads.streamed_lines_keep_their_newlines(file_io, ROOT, LAYOUT)


def test_file_io_reads_a_byte_order_mark_as_the_first_character() -> None:
    file_reads.a_byte_order_mark_reads_as_the_first_character(file_io, ROOT, LAYOUT)


def test_file_io_reads_crlf_lines_as_lf() -> None:
    file_reads.crlf_lines_read_as_lf(file_io, ROOT, LAYOUT)


def test_file_io_reads_a_forward_slash_path_as_the_same_file() -> None:
    file_reads.a_forward_slash_path_names_the_same_file(file_io, ROOT, LAYOUT)


def test_file_io_keeps_a_form_feed_and_a_line_separator_inside_their_line() -> None:
    file_reads.a_form_feed_and_a_line_separator_stay_inside_their_line(file_io, ROOT, LAYOUT)


def test_file_io_reads_byte_lines_keeping_crlf_and_ending_only_at_lf() -> None:
    file_reads.byte_lines_keep_crlf_and_end_only_at_lf(file_io, ROOT, LAYOUT)


def test_file_io_refuses_a_length_below_the_one_that_reads_an_opened_file_to_its_end() -> None:
    file_reads.an_opened_file_refuses_a_length_below_the_one_that_reads_to_its_end(file_io, ROOT, LAYOUT)


def test_file_io_reads_an_opened_files_bytes_untranslated_from_an_offset() -> None:
    file_reads.an_opened_file_reads_its_bytes_untranslated_from_an_offset(file_io, ROOT, LAYOUT)


def test_file_io_reads_an_unheld_files_first_byte() -> None:
    file_reads.an_unheld_file_reads_its_first_byte(file_io, ROOT, LAYOUT)


if os_names.ON_WINDOWS:

    def link_folder(target: str, link: str) -> None:
        import _winapi

        _winapi.CreateJunction(target, link)

    def remove_link(link: str) -> None:
        os.rmdir(link)

    def long_root(directory: str) -> str:
        return claude_temp.extended_length_path(directory)

    @contextlib.contextmanager
    def byte_range_held(path: str) -> Iterator[None]:
        import msvcrt

        with open(path, file_io.READ_BYTES) as handle:
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, file_io.FIRST_BYTE_LENGTH)
            try:
                yield
            finally:
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, file_io.FIRST_BYTE_LENGTH)

else:

    def link_folder(target: str, link: str) -> None:
        os.symlink(target, link, target_is_directory=True)

    def remove_link(link: str) -> None:
        os.unlink(link)

    def long_root(directory: str) -> str:
        return os.path.abspath(directory)

    @contextlib.contextmanager
    def byte_range_held(path: str) -> Iterator[None]:
        with subprocess.Popen(
            [sys.executable, python_args.INLINE_OPTION, HOLDER_SOURCE, path],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        ) as holder:
            assert holder.stdin is not None
            assert holder.stdout is not None
            holder.stdout.read(len(HOLDER_READY))
            try:
                yield
            finally:
                holder.stdin.close()


def test_file_io_refuses_the_read_of_a_byte_another_handle_holds() -> None:
    file_reads.a_held_first_byte_refuses_its_read(file_io, ROOT, LAYOUT, byte_range_held)
