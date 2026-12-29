import contextlib
from typing import Any

import pytest

from harness.ports import StoreError, Stores
from harness.testing import generated
from harness.transcripts import store

KEY = (store.CURSOR_ID,)


def created_table(stores: Stores, path: str) -> None:
    stores.write(path, [(store.TABLES[store.CURSOR_TABLE], store.NO_VALUES)])


def written(stores: Stores, path: str, long_text: str | None = None) -> list[tuple[Any, ...]]:
    held = (generated.number(), generated.text(), long_text or generated.text())
    stores.write(path, [(store.SAVE_CURSOR, (*KEY, *held))])
    return [held]


def selected(stores: Stores, path: str) -> list[tuple[Any, ...]]:
    return stores.read(path, store.READ_CURSOR, KEY)


def a_written_row_reads_back(stores: Stores, path: str) -> None:
    created_table(stores, path)
    rows = written(stores, path)
    assert selected(stores, path) == rows


def a_snapshot_keeps_its_pinned_state_while_the_lock_holder_reads_a_later_write(stores: Stores, path: str) -> None:
    created_table(stores, path)
    with stores.snapshot(path) as snapshot:
        rows = written(stores, path)
        pinned = stores.pinned_read(path, snapshot, store.READ_CURSOR, KEY)
        with stores.locked(path):
            latest = selected(stores, path)
    assert (pinned, latest, selected(stores, path)) == ([], rows, rows)


def a_snapshot_the_lock_holder_took_outlives_the_lock_and_misses_a_later_write(stores: Stores, path: str) -> None:
    created_table(stores, path)
    with contextlib.ExitStack() as closing:
        with stores.locked(path):
            rows = written(stores, path)
            snapshot = closing.enter_context(stores.snapshot(path))
        later = written(stores, path)
        pinned = stores.pinned_read(path, snapshot, store.READ_CURSOR, KEY)
    assert (pinned, selected(stores, path)) == (rows, later)


def a_snapshot_read_after_it_closed_raises_a_stale_store_error(stores: Stores, path: str) -> None:
    created_table(stores, path)
    with stores.snapshot(path) as snapshot:
        open_answer = stores.pinned_read(path, snapshot, store.READ_CURSOR, KEY)
    with pytest.raises(StoreError) as raised:
        stores.pinned_read(path, snapshot, store.READ_CURSOR, KEY)
    assert (open_answer, raised.value.stale, raised.value.corrupt) == ([], True, False)


def a_snapshot_another_one_replaced_raises_a_stale_store_error(stores: Stores, path: str) -> None:
    created_table(stores, path)
    with stores.snapshot(path) as first, stores.snapshot(path) as second:
        newer = stores.pinned_read(path, second, store.READ_CURSOR, KEY)
        with pytest.raises(StoreError) as raised:
            stores.pinned_read(path, first, store.READ_CURSOR, KEY)
    assert (newer, raised.value.stale) == ([], True)
