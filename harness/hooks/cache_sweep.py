import contextlib
import dataclasses
import hashlib
import json
import os
import re
import time
from collections.abc import Callable, Sequence
from typing import Protocol

from harness.hooks import transcript_fold
from harness.shared import atomic_write, claude_temp
from harness.shared.adapter_set import Adapters, built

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


@dataclasses.dataclass(frozen=True)
class Sweep:
    files: SweepFiles
    roots: Sequence[str]
    stamp: str
    clock: Callable[[], float] = time.time
    batch: int = SWEEP_BATCH
    examined: int = EXAMINED_PER_ROOT
    interval: float = SWEEP_INTERVAL_SECONDS
    stale_after: float = STALE_AFTER_SECONDS


@dataclasses.dataclass(frozen=True)
class Stale:
    path: str
    folder: bool


@dataclasses.dataclass(frozen=True)
class Window:
    stale: list[Stale]
    following: int


def process_sweep(adapters: Adapters) -> Sweep:
    account = claude_temp.account_root_of(adapters)
    roots = (
        claude_temp.transcript_index_root_of(adapters),
        os.path.join(account, transcript_fold.FOLD_DIRECTORY),
        os.path.join(account, claude_temp.GATE_CADENCE_CACHE),
    )
    return Sweep(files=adapters.files, roots=roots, stamp=os.path.join(account, STAMP_FILE))


def cache_entry(name: str) -> bool:
    return bool(RE_CACHE_KEY.match(name)) or name.lower().endswith(atomic_write.TEMPORARY_SUFFIX)


def starts(sweep: Sweep) -> dict[str, int]:
    try:
        held = json.loads(sweep.files.read_text(sweep.stamp))
        return {str(root): max(int(start), TOP_OF_ROOT) for root, start in held.items()}
    except OSError, ValueError, TypeError, AttributeError:
        return {}


def window(root: str, start: int, sweep: Sweep, moment: float) -> Window:
    try:
        listed = sweep.files.dated_entries(root, start, sweep.examined)
    except OSError:
        return Window(stale=[], following=TOP_OF_ROOT)
    stale: list[Stale] = []
    examined = len(listed)
    for position, (name, folder, stamp) in enumerate(listed):
        if not cache_entry(name) or moment - stamp <= sweep.stale_after:
            continue
        if len(stale) == sweep.batch:
            examined = position
            break
        stale.append(Stale(os.path.join(root, name), folder))
    reached_end = examined == len(listed) < sweep.examined
    return Window(stale=stale, following=TOP_OF_ROOT if reached_end else start + examined - len(stale))


def removed(entry: Stale, files: SweepFiles) -> bool:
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
    return [entry.path for found in windows.values() for entry in found.stale if removed(entry, sweep.files)]
