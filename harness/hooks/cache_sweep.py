import contextlib
import dataclasses
import hashlib
import json
import os
import re
import time
from collections.abc import Callable, Sequence
from contextlib import AbstractContextManager
from typing import Protocol

from harness.shared import atomic_write, claude_temp
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import store

SWEEP_BATCH = 4
EXAMINED_PER_ROOT = 1024
SWEEP_INTERVAL_SECONDS = 30
STAMP_FILE = "cache-sweep.stamp"
STALE_AFTER_SECONDS = 7 * 24 * 60 * 60
TOP_OF_ROOT = 0
KEY_DIGITS = hashlib.sha256().digest_size * 2
RE_CACHE_KEY = re.compile(rf"^[0-9a-f]{{{KEY_DIGITS}}}")


class SweepFiles(Protocol):
    def dated_entries(self, path: str, start: int, limit: int) -> list[tuple[str, bool, float]]: ...

    def read_text(self, path: str) -> str: ...

    def remove_tree(self, path: str) -> None: ...

    def remove(self, path: str) -> None: ...

    def modified(self, path: str) -> float: ...

    def write_text(self, path: str, text: str) -> None: ...


class SweptStores(Protocol):
    def try_locked(self, store: str) -> AbstractContextManager[bool]: ...

    def newest_change(self, store: str) -> float | None: ...

    def remove(self, store: str) -> None: ...

    def remove_lock(self, store: str) -> None: ...


@dataclasses.dataclass(frozen=True)
class StoreRoot:
    root: str
    stores: SweptStores


@dataclasses.dataclass(frozen=True)
class Sweep:
    files: SweepFiles
    roots: Sequence[str]
    stamp: str
    store_root: StoreRoot | None = None
    clock: Callable[[], float] = time.time
    batch: int = SWEEP_BATCH
    examined: int = EXAMINED_PER_ROOT
    interval: float = SWEEP_INTERVAL_SECONDS
    stale_after: float = STALE_AFTER_SECONDS


@dataclasses.dataclass(frozen=True)
class Stale:
    path: str
    folder: bool
    store: bool = False


@dataclasses.dataclass(frozen=True)
class Window:
    stale: list[Stale]
    following: int


def process_sweep(adapters: Adapters) -> Sweep:
    account = claude_temp.account_root_of(adapters)
    stores = StoreRoot(root=claude_temp.transcript_store_root_of(adapters), stores=adapters.stores)
    roots = (stores.root, os.path.join(account, claude_temp.GATE_CADENCE_CACHE))
    return Sweep(files=adapters.files, roots=roots, stamp=os.path.join(account, STAMP_FILE), store_root=stores)


def cache_entry(name: str) -> bool:
    return bool(RE_CACHE_KEY.match(name)) or name.lower().endswith(atomic_write.TEMPORARY_SUFFIX)


def starts(sweep: Sweep) -> dict[str, int]:
    try:
        held = json.loads(sweep.files.read_text(sweep.stamp))
        return {str(root): max(int(start), TOP_OF_ROOT) for root, start in held.items()}
    except OSError, ValueError, TypeError, AttributeError:
        return {}


def store_member(name: str) -> bool:
    return bool(RE_CACHE_KEY.match(name)) and name[KEY_DIGITS:].startswith(store.STORE_SUFFIX)


def judged(root: str, name: str, folder: bool, stamp: float, sweep: Sweep) -> tuple[Stale, float]:
    held = sweep.store_root
    if held is None or held.root != root or not store_member(name):
        return Stale(os.path.join(root, name), folder), stamp
    group = os.path.join(root, name[:KEY_DIGITS] + store.STORE_SUFFIX)
    newest = held.stores.newest_change(group)
    return Stale(group, folder=False, store=True), stamp if newest is None else max(stamp, newest)


def window(root: str, start: int, sweep: Sweep, moment: float) -> Window:
    try:
        listed = sweep.files.dated_entries(root, start, sweep.examined)
    except OSError:
        return Window(stale=[], following=TOP_OF_ROOT)
    stale: list[Stale] = []
    covered = 0
    examined = len(listed)
    for position, (name, folder, stamp) in enumerate(listed):
        if not cache_entry(name):
            continue
        entry, newest = judged(root, name, folder, stamp, sweep)
        if entry in stale:
            covered += 1
            continue
        if moment - newest <= sweep.stale_after:
            continue
        if len(stale) == sweep.batch:
            examined = position
            break
        stale.append(entry)
        covered += 1
    reached_end = examined == len(listed) < sweep.examined
    return Window(stale=stale, following=TOP_OF_ROOT if reached_end else start + examined - covered)


def changed_since(group: str, stores: SweptStores, moment: float, stale_after: float) -> bool:
    newest = stores.newest_change(group)
    return newest is not None and moment - newest <= stale_after


def store_removed(group: str, stores: SweptStores, moment: float, stale_after: float) -> bool:
    try:
        with stores.try_locked(group) as held:
            if not held or changed_since(group, stores, moment, stale_after):
                return False
            stores.remove(group)
    except OSError:
        return False
    with contextlib.suppress(OSError):
        stores.remove_lock(group)
    return True


def removed(entry: Stale, sweep: Sweep, moment: float) -> bool:
    if entry.store and sweep.store_root is not None:
        return store_removed(entry.path, sweep.store_root.stores, moment, sweep.stale_after)
    files = sweep.files
    remove = files.remove_tree if entry.folder else files.remove
    try:
        remove(claude_temp.long_path_form(entry.path))
    except OSError:
        return False
    return True


def due(sweep: Sweep, moment: float) -> bool:
    try:
        return moment - sweep.files.modified(sweep.stamp) >= sweep.interval
    except OSError:
        return True


def stamped(sweep: Sweep, following: dict[str, int]) -> None:
    with contextlib.suppress(OSError):
        sweep.files.write_text(sweep.stamp, json.dumps(following))


def swept(sweep: Sweep | Adapters) -> list[str]:
    sweep = built(sweep, process_sweep)
    moment = sweep.clock()
    if not due(sweep, moment):
        return []
    held = starts(sweep)
    windows = {root: window(root, held.get(root, TOP_OF_ROOT), sweep, moment) for root in sweep.roots}
    stamped(sweep, {root: found.following for root, found in windows.items()})
    return [entry.path for found in windows.values() for entry in found.stale if removed(entry, sweep, moment)]
