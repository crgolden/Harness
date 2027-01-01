import contextlib
import os
from collections.abc import Iterator

import pytest

from harness.testing import generated
from tests.contracts import file_reads
from tests.fakes import FakeFiles, FakeStores, WholeDriveListedError
from tests.transcripts import store_contract
from tests.words import drive, folder, word


def tree() -> tuple[FakeFiles, str, file_reads.Layout]:
    root, layout = os.path.join(generated.lowercase_token(), generated.lowercase_token()), file_reads.generated_layout()
    return file_reads.fake_tree(root, layout), root, layout


def test_fake_stores_reads_back_a_written_row() -> None:
    store_contract.a_written_row_reads_back(FakeStores(), generated.lowercase_token())


def test_fake_stores_keeps_a_snapshot_on_its_pinned_state_while_the_lock_holder_reads_a_later_write() -> None:
    store_contract.a_snapshot_keeps_its_pinned_state_while_the_lock_holder_reads_a_later_write(
        FakeStores(), generated.lowercase_token()
    )


def test_fake_stores_keeps_a_snapshot_its_lock_holder_took_open_after_the_lock_and_blind_to_a_later_write() -> None:
    store_contract.a_snapshot_the_lock_holder_took_outlives_the_lock_and_misses_a_later_write(
        FakeStores(), generated.lowercase_token()
    )


def test_fake_stores_raises_a_stale_store_error_from_a_snapshot_read_after_it_closed() -> None:
    store_contract.a_snapshot_read_after_it_closed_raises_a_stale_store_error(FakeStores(), generated.lowercase_token())


def test_fake_stores_raises_a_stale_store_error_from_a_snapshot_another_one_replaced() -> None:
    store_contract.a_snapshot_another_one_replaced_raises_a_stale_store_error(FakeStores(), generated.lowercase_token())


def test_fake_files_raises_file_not_found_replacing_with_a_missing_source_and_keeps_the_target() -> None:
    file_reads.replacing_with_a_missing_source_raises_file_not_found_and_keeps_the_target(*tree())


def written_folder(files: FakeFiles) -> tuple[str, str]:
    parent = os.path.join(generated.lowercase_token(), generated.lowercase_token())
    path = os.path.join(parent, generated.lowercase_token())
    files.write_text(path, generated.text())
    return parent, path


def test_fake_files_keeps_a_folders_time_when_a_file_in_it_is_rewritten() -> None:
    files = FakeFiles()
    parent, path = written_folder(files)
    before = files.modified(parent)
    files.write_text(path, generated.text())
    assert files.modified(parent) == before


def test_fake_files_moves_a_folders_time_when_a_file_is_created_in_it() -> None:
    files = FakeFiles()
    parent, _ = written_folder(files)
    before = files.modified(parent)
    files.write_text(os.path.join(parent, generated.lowercase_token()), generated.text())
    assert files.modified(parent) > before


def test_fake_files_raises_file_not_found_for_a_missing_file() -> None:
    file_reads.a_missing_file_raises_file_not_found(*tree())


def test_fake_files_tells_a_file_from_a_folder() -> None:
    file_reads.a_file_is_a_file_and_its_folder_a_folder(*tree())


def test_fake_files_reads_no_link_target_from_a_file_a_folder_or_a_missing_path() -> None:
    file_reads.a_file_a_folder_and_a_missing_path_have_no_link_target(*tree())


def test_fake_files_lists_each_file_and_folder_once() -> None:
    file_reads.a_listing_names_each_file_and_folder_once(*tree())


def test_fake_files_raises_file_not_found_listing_a_missing_folder() -> None:
    file_reads.a_listing_of_a_missing_folder_raises_file_not_found(*tree())


def test_fake_files_refuses_to_list_a_whole_drive_where_any_other_generated_path_can_land() -> None:
    files, root = FakeFiles(), drive()
    with pytest.raises(WholeDriveListedError):
        files.subfolders_and_files(root)


def test_control_fake_files_lists_a_folder_on_a_drive() -> None:
    files, parent = FakeFiles(), folder(word())
    path = os.path.join(parent, word())
    files.write_text(path, word())
    assert files.subfolders_and_files(parent) == [(path, False)]


def test_fake_files_walks_every_folder_with_its_files() -> None:
    file_reads.a_walk_yields_every_folder_with_its_files(*tree())


def test_fake_files_skips_a_folder_removed_from_the_walk() -> None:
    file_reads.a_folder_removed_from_the_yielded_list_is_not_walked(*tree())


def test_fake_files_reads_a_grown_file_from_a_byte_offset() -> None:
    file_reads.a_grown_file_reads_from_a_byte_offset_to_its_end(*tree())


def test_fake_files_streams_lines_with_their_newlines() -> None:
    file_reads.streamed_lines_keep_their_newlines(*tree())


def test_fake_files_reads_a_byte_order_mark_as_the_first_character() -> None:
    file_reads.a_byte_order_mark_reads_as_the_first_character(*tree())


def test_fake_files_reads_crlf_lines_as_lf() -> None:
    file_reads.crlf_lines_read_as_lf(*tree())


def test_fake_files_reads_a_forward_slash_path_as_the_same_file() -> None:
    file_reads.a_forward_slash_path_names_the_same_file(*tree())


def test_fake_files_keeps_a_form_feed_and_a_line_separator_inside_their_line() -> None:
    file_reads.a_form_feed_and_a_line_separator_stay_inside_their_line(*tree())


def test_fake_files_reads_byte_lines_keeping_crlf_and_ending_only_at_lf() -> None:
    file_reads.byte_lines_keep_crlf_and_end_only_at_lf(*tree())


def test_fake_files_reads_an_opened_files_bytes_untranslated_from_an_offset() -> None:
    file_reads.an_opened_file_reads_its_bytes_untranslated_from_an_offset(*tree())


def test_fake_files_refuses_a_length_below_the_one_that_reads_an_opened_file_to_its_end() -> None:
    file_reads.an_opened_file_refuses_a_length_below_the_one_that_reads_to_its_end(*tree())


def test_fake_files_reads_an_unheld_files_first_byte() -> None:
    file_reads.an_unheld_file_reads_its_first_byte(*tree())


def test_fake_files_refuses_the_read_of_a_held_first_byte() -> None:
    files, root, layout = tree()

    @contextlib.contextmanager
    def hold(path: str) -> Iterator[None]:
        files.held.add(os.path.normpath(path))
        yield

    file_reads.a_held_first_byte_refuses_its_read(files, root, layout, hold)
