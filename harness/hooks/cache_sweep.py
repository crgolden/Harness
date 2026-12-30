import contextlib
import json
import os
import time
from collections.abc import Callable, Sequence
from typing import NamedTuple, Protocol

from harness.shared import atomic_write, claude_temp
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import session

SWEEP_BATCH = 4
EXAMINED_PER_ROOT = 1024
SWEEP_INTERVAL_SECONDS = 30
STAMP_FILE = "cache-sweep.stamp"
STALE_AFTER_SECONDS = 7 * 24 * 60 * 60
TOP_OF_ROOT = 0


class SweepFiles(Protocol):
    def dated_entries(self, path: str, start: int, limit: int) -> list[tuple[str, bool, float]]: ...

    def read_text(self, path: str) -> str: ...

    def remove_tree(self, path: str) -> None: ...

    def remove(self, path: str) -> None: ...

    def modified(self, path: str) -> float: ...

    def write_text(self, path: str, text: str) -> None: ...


class Sweep(NamedTuple):
    files: SweepFiles
    roots: Sequence[str]
    stamp: str
    store_root: session.StoreSweep | None = None
    clock: Callable[[], float] = time.time
    batch: int = SWEEP_BATCH
    examined: int = EXAMINED_PER_ROOT
    interval: float = SWEEP_INTERVAL_SECONDS
    stale_after: float = STALE_AFTER_SECONDS


class Stale(NamedTuple):
    path: str
    folder: bool
    store: bool = False


class Window(NamedTuple):
    stale: list[Stale]
    following: int


def process_sweep(adapters: Adapters) -> Sweep:
    account = claude_temp.account_root_of(adapters)
    stores = session.store_sweep(transcripts=adapters)
    roots = (stores.root, os.path.join(account, claude_temp.GATE_CADENCE_CACHE))
    return Sweep(files=adapters.files, roots=roots, stamp=os.path.join(account, STAMP_FILE), store_root=stores)


def cache_entry(name: str) -> bool:
    return bool(claude_temp.RE_CACHE_KEY.match(name)) or name.lower().endswith(atomic_write.TEMPORARY_SUFFIX)


def starts(sweep: Sweep) -> dict[str, int]:
    try:
        held = json.loads(sweep.files.read_text(sweep.stamp))
        return {str(root): max(int(start), TOP_OF_ROOT) for root, start in held.items()}
    except OSError, ValueError, TypeError, AttributeError:
        return {}


def entry_of(root: str, name: str, folder: bool, sweep: Sweep) -> Stale:
    held = sweep.store_root
    group = None if held is None else held.group(root, name)
    return Stale(os.path.join(root, name), folder) if group is None else Stale(group, folder=False, store=True)


def store_changed(entry: Stale, sweep: Sweep, moment: float, asked: dict[str, bool]) -> bool:
    if not entry.store or sweep.store_root is None:
        return False
    if entry.path not in asked:
        newest = sweep.store_root.newest(entry.path)
        asked[entry.path] = newest is not None and moment - newest <= sweep.stale_after
    return asked[entry.path]


def window(root: str, start: int, sweep: Sweep, moment: float) -> Window:
    try:
        listed = sweep.files.dated_entries(root, start, sweep.examined)
    except OSError:
        return Window(stale=[], following=TOP_OF_ROOT)
    stale: list[Stale] = []
    asked: dict[str, bool] = {}
    covered = 0
    examined = len(listed)
    for position, (name, folder, stamp) in enumerate(listed):
        if not cache_entry(name):
            continue
        entry = entry_of(root, name, folder, sweep)
        if entry in stale:
            covered += 1
            continue
        if moment - stamp <= sweep.stale_after or store_changed(entry, sweep, moment, asked):
            continue
        if len(stale) == sweep.batch:
            examined = position
            break
        stale.append(entry)
        covered += 1
    reached_end = examined == len(listed) < sweep.examined
    return Window(stale=stale, following=TOP_OF_ROOT if reached_end else start + examined - covered)


def removed(entry: Stale, sweep: Sweep, moment: float) -> bool:
    if entry.store and sweep.store_root is not None:
        return sweep.store_root.removed(entry.path, moment, sweep.stale_after)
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
