import copy
import dataclasses
import json
import os

from harness.hooks import cache_sweep
from harness.shared import atomic_write, claude_temp, sha256_digest
from harness.testing import generated
from harness.transcripts import session
from tests.fakes import FakeFiles, FakeStores, fake_adapters
from tests.words import word

STALE_AFTER = float(generated.number())
INTERVAL = float(generated.number())
NOW = STALE_AFTER + INTERVAL + float(generated.number())
STALE_AT = NOW - STALE_AFTER - generated.SMALLEST_POSITIVE
FRESH_AT = NOW - STALE_AFTER + generated.SMALLEST_POSITIVE
STAMP = word()
PAST_WINDOW = generated.SMALLEST_COUNT + generated.SMALLEST_POSITIVE


@dataclasses.dataclass
class Roots:
    folders: dict[str, float] = dataclasses.field(default_factory=dict)
    files: dict[str, float] = dataclasses.field(default_factory=dict)
    stamps: dict[str, float] = dataclasses.field(default_factory=dict)
    written: list[str] = dataclasses.field(default_factory=list)
    removed: list[str] = dataclasses.field(default_factory=list)
    unlistable: set[str] = dataclasses.field(default_factory=set)
    unremovable: set[str] = dataclasses.field(default_factory=set)
    limits: list[int] = dataclasses.field(default_factory=list)
    texts: dict[str, str] = dataclasses.field(default_factory=dict)

    def dated_entries(self, path: str, start: int, limit: int) -> list[tuple[str, bool, float]]:
        if path in self.unlistable:
            raise OSError(path)
        self.limits.append(limit)
        held = {
            **{name: (True, at) for name, at in self.folders.items()},
            **{name: (False, at) for name, at in self.files.items()},
        }
        inside = sorted(name for name in held if os.path.dirname(name) == path)
        return [(os.path.basename(name), *held[name]) for name in inside[start : start + limit]]

    def read_text(self, path: str) -> str:
        if path not in self.texts:
            raise FileNotFoundError(path)
        return self.texts[path]

    def remove_tree(self, path: str) -> None:
        self.removed_one(path)

    def remove(self, path: str) -> None:
        self.removed_one(path)

    def removed_one(self, path: str) -> None:
        if path in self.unremovable:
            raise OSError(path)
        self.removed.append(path)
        self.folders.pop(path, None)
        self.files.pop(path, None)

    def modified(self, path: str) -> float:
        if path not in self.stamps:
            raise FileNotFoundError(path)
        return self.stamps[path]

    def write_text(self, path: str, text: str) -> None:
        self.written.append(path)
        self.texts[path] = text


def key() -> str:
    return generated.drawn(generated.SHA_DIGITS, sha256_digest.HEX_DIGITS)


def keyed(root: str) -> str:
    return os.path.join(root, key())


def ordered(root: str, count: int) -> list[str]:
    return sorted(keyed(root) for _ in range(count))


def sweep_of(
    roots: Roots, *paths: str, batch: int = cache_sweep.SWEEP_BATCH, examined: int = cache_sweep.EXAMINED_PER_ROOT
) -> cache_sweep.Sweep:
    return cache_sweep.Sweep(
        files=roots,
        roots=paths,
        stamp=STAMP,
        clock=lambda: NOW,
        batch=batch,
        examined=examined,
        interval=INTERVAL,
        stale_after=STALE_AFTER,
    )


def test_must_remove_a_key_folder_written_longer_ago_than_the_limit() -> None:
    root = word()
    stale = keyed(root)
    roots = Roots(folders={stale: STALE_AT})
    assert cache_sweep.swept(sweep_of(roots, root)) == [stale]
    assert roots.removed == [claude_temp.long_path_form(stale)]


def test_control_a_key_folder_written_within_the_limit_is_kept() -> None:
    root = word()
    roots = Roots(folders={keyed(root): FRESH_AT})
    assert cache_sweep.swept(sweep_of(roots, root)) == []
    assert roots.removed == []


def test_must_remove_a_stale_key_file_left_at_the_root() -> None:
    root = word()
    stale = os.path.join(root, key() + generated.extension())
    roots = Roots(files={stale: STALE_AT})
    assert cache_sweep.swept(sweep_of(roots, root)) == [stale]


def test_must_remove_a_stale_temporary_an_interrupted_write_left() -> None:
    root = word()
    stale = os.path.join(root, word() + atomic_write.TEMPORARY_SUFFIX.upper())
    roots = Roots(files={stale: STALE_AT})
    assert cache_sweep.swept(sweep_of(roots, root)) == [stale]


def test_control_a_stale_entry_not_named_as_cache_is_kept() -> None:
    root = word()
    roots = Roots(folders={os.path.join(root, word()): STALE_AT}, files={os.path.join(root, word()): STALE_AT})
    assert cache_sweep.swept(sweep_of(roots, root)) == []
    assert roots.removed == []


def test_control_a_fresh_key_file_is_kept() -> None:
    root = word()
    roots = Roots(files={keyed(root): FRESH_AT})
    assert cache_sweep.swept(sweep_of(roots, root)) == []


def test_must_sweep_every_root_it_is_given() -> None:
    first, second = word(), word()
    stale_first, stale_second = keyed(first), keyed(second)
    roots = Roots(folders={stale_first: STALE_AT, stale_second: STALE_AT})
    assert cache_sweep.swept(sweep_of(roots, first, second)) == [stale_first, stale_second]


def test_must_sweep_the_scan_cache_beside_the_transcript_store() -> None:
    adapters = fake_adapters()
    account = claude_temp.account_root_of(adapters)
    assert os.path.join(account, claude_temp.GATE_CADENCE_CACHE) in cache_sweep.process_sweep(adapters).roots


def test_must_remove_no_more_entries_than_its_batch_in_one_call() -> None:
    root = word()
    roots = Roots(folders={keyed(root): STALE_AT, keyed(root): STALE_AT})
    batch = generated.SMALLEST_POSITIVE
    assert len(cache_sweep.swept(sweep_of(roots, root, batch=batch))) == batch


def test_must_list_no_more_entries_of_a_root_than_it_examines() -> None:
    root = word()
    examined = generated.count()
    roots = Roots()
    cache_sweep.swept(sweep_of(roots, root, examined=examined))
    assert roots.limits == [examined]


def test_control_entries_not_named_as_cache_take_no_place_in_the_batch() -> None:
    root = word()
    stale = keyed(root)
    roots = Roots(folders={stale: STALE_AT, os.path.join(root, word()): STALE_AT})
    assert cache_sweep.swept(sweep_of(roots, root, batch=generated.SMALLEST_POSITIVE)) == [stale]


def test_must_sweep_nothing_within_the_interval_of_the_last_sweep() -> None:
    root = word()
    roots = Roots(folders={keyed(root): STALE_AT}, stamps={STAMP: NOW - INTERVAL + generated.SMALLEST_POSITIVE})
    assert cache_sweep.swept(sweep_of(roots, root)) == []
    assert roots.limits == []


def test_control_a_sweep_once_the_interval_has_passed_stamps_it() -> None:
    root = word()
    stale = keyed(root)
    roots = Roots(folders={stale: STALE_AT}, stamps={STAMP: NOW - INTERVAL})
    assert cache_sweep.swept(sweep_of(roots, root)) == [stale]
    assert roots.written == [STAMP]


def test_must_reach_a_stale_entry_behind_a_full_window_of_fresh_ones() -> None:
    root = word()
    *fresh, stale = ordered(root, PAST_WINDOW)
    roots = Roots(folders={**dict.fromkeys(fresh, FRESH_AT), stale: STALE_AT})
    sweep = sweep_of(roots, root, examined=generated.SMALLEST_COUNT)
    assert cache_sweep.swept(sweep) == []
    assert cache_sweep.swept(sweep) == [stale]


def test_must_resume_counting_the_entries_it_removed_from_its_window() -> None:
    root = word()
    first, middle, last = ordered(root, PAST_WINDOW)
    roots = Roots(folders={first: STALE_AT, middle: FRESH_AT, last: STALE_AT})
    sweep = sweep_of(roots, root, examined=generated.SMALLEST_COUNT)
    assert cache_sweep.swept(sweep) == [first]
    assert cache_sweep.swept(sweep) == [last]


def test_must_resume_at_the_first_stale_entry_a_full_batch_left_behind() -> None:
    root = word()
    first, second, fresh = ordered(root, PAST_WINDOW)
    roots = Roots(folders={first: STALE_AT, second: STALE_AT, fresh: FRESH_AT})
    sweep = sweep_of(roots, root, batch=generated.SMALLEST_POSITIVE, examined=generated.SMALLEST_COUNT)
    assert cache_sweep.swept(sweep) == [first]
    assert cache_sweep.swept(sweep) == [second]


def test_control_a_window_reaching_the_end_starts_the_next_sweep_at_the_top() -> None:
    root = word()
    first, *rest = ordered(root, PAST_WINDOW)
    roots = Roots(folders=dict.fromkeys([first, *rest], FRESH_AT))
    sweep = sweep_of(roots, root, examined=generated.SMALLEST_COUNT)
    assert cache_sweep.swept(sweep) == []
    assert cache_sweep.swept(sweep) == []
    roots.folders[first] = STALE_AT
    assert cache_sweep.swept(sweep) == [first]


def test_control_a_stamp_holding_no_json_starts_every_root_at_the_top() -> None:
    root = word()
    stale = keyed(root)
    roots = Roots(folders={stale: STALE_AT}, texts={STAMP: word()})
    assert cache_sweep.swept(sweep_of(roots, root)) == [stale]


def test_control_a_stamp_holding_no_positions_starts_every_root_at_the_top() -> None:
    root = word()
    stale = keyed(root)
    roots = Roots(folders={stale: STALE_AT}, texts={STAMP: json.dumps([root])})
    assert cache_sweep.swept(sweep_of(roots, root)) == [stale]


def test_control_a_root_it_cannot_list_removes_nothing() -> None:
    root = word()
    roots = Roots(folders={keyed(root): STALE_AT}, unlistable={root})
    assert cache_sweep.swept(sweep_of(roots, root)) == []


def test_control_an_entry_it_cannot_remove_is_not_reported_removed() -> None:
    root = word()
    stale = keyed(root)
    roots = Roots(folders={stale: STALE_AT}, unremovable={claude_temp.long_path_form(stale)})
    assert cache_sweep.swept(sweep_of(roots, root)) == []


def store_group(root: str) -> tuple[str, str]:
    held = key()
    return held, os.path.join(root, held + claude_temp.STORE_SUFFIX)


def member(root: str, held: str) -> str:
    return os.path.join(root, held + claude_temp.STORE_SUFFIX + word())


def store_sweep_of(roots: Roots, stores: FakeStores, root: str) -> cache_sweep.Sweep:
    return copy.replace(sweep_of(roots, root), store_root=session.StoreSweep(root, stores, FakeFiles()))


def test_must_remove_a_stale_store_whole_and_then_its_lock() -> None:
    root = word()
    _, group = store_group(root)
    stores = FakeStores()
    stores.changes[group] = STALE_AT
    roots = Roots(files={group: STALE_AT})
    assert cache_sweep.swept(store_sweep_of(roots, stores, root)) == [group]
    assert (stores.removed, stores.lock_removals, roots.removed) == ([group], [group], [])


def test_must_keep_a_store_one_of_whose_files_changed_within_the_limit() -> None:
    root = word()
    _, group = store_group(root)
    stores = FakeStores()
    stores.changes[group] = FRESH_AT
    roots = Roots(files={group: STALE_AT})
    assert cache_sweep.swept(store_sweep_of(roots, stores, root)) == []
    assert stores.removed == []


def test_must_keep_a_store_whose_lock_a_live_call_holds() -> None:
    root = word()
    _, group = store_group(root)
    stores = FakeStores()
    stores.changes[group] = STALE_AT
    stores.busy.add(group)
    assert cache_sweep.swept(store_sweep_of(Roots(files={group: STALE_AT}), stores, root)) == []
    assert (stores.removed, stores.lock_removals) == ([], [])


def test_must_keep_a_store_written_between_judging_it_and_taking_its_lock() -> None:
    root = word()
    _, group = store_group(root)
    stores = FakeStores()
    stores.changes[group] = STALE_AT
    stores.changes_under_lock[group] = FRESH_AT
    assert cache_sweep.swept(store_sweep_of(Roots(files={group: STALE_AT}), stores, root)) == []
    assert (stores.removed, stores.lock_removals) == ([], [])


def test_control_a_store_still_stale_under_its_lock_is_removed() -> None:
    root = word()
    _, group = store_group(root)
    stores = FakeStores()
    stores.changes[group] = STALE_AT
    stores.changes_under_lock[group] = STALE_AT
    assert cache_sweep.swept(store_sweep_of(Roots(files={group: STALE_AT}), stores, root)) == [group]


def test_must_resume_counting_every_listed_file_of_a_removed_store() -> None:
    root = word()
    first, later = ordered(root, generated.SMALLEST_COUNT)
    held = os.path.basename(first)
    group = os.path.join(root, held + claude_temp.STORE_SUFFIX)
    wal, shm = member(root, held), member(root, held)
    stores = FakeStores()
    stores.changes[group] = STALE_AT
    roots = Roots(folders={later: STALE_AT}, files={group: STALE_AT, wal: STALE_AT, shm: STALE_AT})
    sweep = copy.replace(store_sweep_of(roots, stores, root), examined=len((group, wal, shm)))
    assert cache_sweep.swept(sweep) == [group]
    roots.files.clear()
    assert cache_sweep.swept(sweep) == [later]


def test_must_remove_a_store_listed_by_several_of_its_files_once() -> None:
    root = word()
    held, group = store_group(root)
    stores = FakeStores()
    stores.changes[group] = STALE_AT
    roots = Roots(files={group: STALE_AT, member(root, held): STALE_AT, member(root, held): STALE_AT})
    assert cache_sweep.swept(store_sweep_of(roots, stores, root)) == [group]
    assert stores.removed == [group]


class AskedStores(FakeStores):
    def __init__(self) -> None:
        super().__init__()
        self.asked: list[str] = []

    def newest_change(self, store: str) -> float | None:
        self.asked.append(store)
        return super().newest_change(store)


def test_must_never_ask_a_store_its_listing_already_shows_fresh() -> None:
    root = word()
    held, group = store_group(root)
    stores = AskedStores()
    stores.changes[group] = STALE_AT
    roots = Roots(files={group: FRESH_AT, member(root, held): FRESH_AT})
    assert cache_sweep.swept(store_sweep_of(roots, stores, root)) == []
    assert stores.asked == []


def test_must_ask_a_store_once_however_many_of_its_files_are_old() -> None:
    root = word()
    held, group = store_group(root)
    stores = AskedStores()
    stores.changes[group] = FRESH_AT
    roots = Roots(files={group: STALE_AT, member(root, held): STALE_AT, member(root, held): STALE_AT})
    assert cache_sweep.swept(store_sweep_of(roots, stores, root)) == []
    assert stores.asked == [group]


def test_control_two_stores_with_old_files_are_each_asked() -> None:
    root = word()
    groups = sorted(group for _, group in (store_group(root), store_group(root)))
    stores = AskedStores()
    stores.changes.update(dict.fromkeys(groups, FRESH_AT))
    assert cache_sweep.swept(store_sweep_of(Roots(files=dict.fromkeys(groups, STALE_AT)), stores, root)) == []
    assert stores.asked == groups


def test_control_an_entry_listed_exactly_at_the_limit_is_kept() -> None:
    root = word()
    roots = Roots(files={keyed(root): NOW - STALE_AFTER})
    assert cache_sweep.swept(sweep_of(roots, root)) == []


def test_control_a_store_changed_exactly_at_the_limit_is_kept() -> None:
    root = word()
    _, group = store_group(root)
    stores = AskedStores()
    stores.changes[group] = NOW - STALE_AFTER
    assert cache_sweep.swept(store_sweep_of(Roots(files={group: STALE_AT}), stores, root)) == []
    assert stores.lock_files == set()


def test_must_never_ask_a_store_about_a_file_of_another_kind() -> None:
    root = word()
    alone = os.path.join(root, key() + generated.extension())
    stores = AskedStores()
    assert cache_sweep.swept(store_sweep_of(Roots(files={alone: STALE_AT}), stores, root)) == [alone]
    assert stores.asked == []


def test_control_a_key_named_file_of_another_kind_in_the_store_root_is_swept_alone() -> None:
    root = word()
    alone = os.path.join(root, key() + generated.extension())
    stores = FakeStores()
    roots = Roots(files={alone: STALE_AT})
    assert cache_sweep.swept(store_sweep_of(roots, stores, root)) == [alone]
    assert (stores.removed, roots.removed) == ([], [claude_temp.long_path_form(alone)])


def test_control_a_store_file_outside_the_store_root_is_swept_alone() -> None:
    root, other = word(), word()
    held = key()
    loose = os.path.join(other, held + claude_temp.STORE_SUFFIX)
    stores = FakeStores()
    sweep = copy.replace(
        sweep_of(Roots(files={loose: STALE_AT}), other),
        store_root=session.StoreSweep(root, stores, FakeFiles()),
    )
    assert cache_sweep.swept(sweep) == [loose]
    assert stores.removed == []


def test_control_a_store_it_cannot_remove_is_not_reported_removed() -> None:
    root = word()
    _, group = store_group(root)
    stores = FakeStores()
    stores.changes[group] = STALE_AT
    stores.remove_refusals.append(OSError(group))
    assert cache_sweep.swept(store_sweep_of(Roots(files={group: STALE_AT}), stores, root)) == []
    assert stores.lock_removals == []


def test_must_sweep_the_transcript_store_with_the_handed_stores() -> None:
    adapters = fake_adapters()
    sweep = cache_sweep.process_sweep(adapters)
    held = claude_temp.index_stores_root_of(adapters)
    assert sweep.store_root == session.StoreSweep(held, adapters.stores, adapters.files)
    assert held in sweep.roots
