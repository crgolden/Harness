import os
from pathlib import Path

import pytest

from harness.adapters import store_io
from harness.ports import StoreError
from harness.shared import sqlite_words, text_lines
from harness.testing import generated
from tests.transcripts import store_contract


@pytest.fixture
def store(tmp_path: Path) -> str:
    return os.path.join(str(tmp_path), generated.lowercase_token())


def planted_garbage(store: str) -> None:
    Path(store).write_bytes(generated.text().encode(text_lines.UTF8) * sqlite_words.PAGE_BYTES)


def test_must_raise_a_corrupt_store_error_for_a_file_that_is_no_database(store: str) -> None:
    planted_garbage(store)
    with pytest.raises(StoreError) as raised:
        store_io.read(store, sqlite_words.PAGE_SIZE, ())
    assert raised.value.corrupt is True


def test_must_leave_a_store_that_failed_to_open_removable(store: str) -> None:
    planted_garbage(store)
    with pytest.raises(StoreError):
        store_io.read(store, sqlite_words.PAGE_SIZE, ())
    store_io.remove(store)
    assert not os.path.exists(store)


def test_control_a_new_store_opens_with_its_page_size_and_journal_mode(store: str) -> None:
    store_contract.created_table(store_io, store)
    [(page_size,)] = store_io.read(store, sqlite_words.PAGE_SIZE, ())
    [(journal,)] = store_io.read(store, sqlite_words.JOURNAL_MODE, ())
    assert (page_size, journal) == (sqlite_words.PAGE_BYTES, sqlite_words.WAL)


def test_must_count_a_refreshed_store_changed_now(store: str) -> None:
    store_contract.created_table(store_io, store)
    os.utime(store, (text_lines.FILE_START, text_lines.FILE_START))
    before = store_io.newest_change(store)
    store_io.refresh(store)
    after = store_io.newest_change(store)
    assert before is not None
    assert after is not None
    assert before < after


def test_must_read_back_a_written_row(store: str) -> None:
    store_contract.a_written_row_reads_back(store_io, store)


def test_must_keep_a_snapshot_on_its_pinned_state_while_the_lock_holder_reads_a_later_write(store: str) -> None:
    store_contract.a_snapshot_keeps_its_pinned_state_while_the_lock_holder_reads_a_later_write(store_io, store)


def test_must_keep_a_snapshot_its_lock_holder_took_open_after_the_lock_and_blind_to_a_later_write(store: str) -> None:
    store_contract.a_snapshot_the_lock_holder_took_outlives_the_lock_and_misses_a_later_write(store_io, store)


def test_must_leave_a_short_log_in_place_when_the_last_snapshot_closes(store: str) -> None:
    store_contract.created_table(store_io, store)
    with store_io.snapshot(store):
        rows = store_contract.written(store_io, store)
    assert os.path.getsize(store + store_io.WAL_SUFFIX) > text_lines.FILE_START
    assert store_contract.selected(store_io, store) == rows


def test_must_fold_a_long_log_into_the_store_when_the_last_snapshot_closes(store: str) -> None:
    store_contract.created_table(store_io, store)
    with store_io.snapshot(store):
        rows = store_contract.written(store_io, store, generated.lowercase_token(store_io.CHECKPOINT_LOG_BYTES))
    assert not os.path.exists(store + store_io.WAL_SUFFIX)
    assert store_contract.selected(store_io, store) == rows


def test_must_raise_a_stale_store_error_from_a_snapshot_read_after_it_closed(store: str) -> None:
    store_contract.a_snapshot_read_after_it_closed_raises_a_stale_store_error(store_io, store)


def test_must_raise_a_stale_store_error_from_a_snapshot_another_one_replaced(store: str) -> None:
    store_contract.a_snapshot_another_one_replaced_raises_a_stale_store_error(store_io, store)
