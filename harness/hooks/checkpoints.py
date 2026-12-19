import os
from collections.abc import Callable
from typing import Protocol

from harness import ports
from harness.shared import atomic_write, claude_temp, session_home

OFFSET_MARK = "@"
OFFSET_WIDTH = 20
KEPT_CHECKPOINTS = 3


class CheckpointFiles(ports.AtomicWrites, Protocol):
    def list_dir(self, path: str) -> list[str]: ...


def key_file(cache_root: str, key: str) -> str:
    return os.path.join(cache_root, key, key + session_home.JSON_SUFFIX)


def stem_of(base: str) -> str:
    return os.path.basename(base).removesuffix(session_home.JSON_SUFFIX) + OFFSET_MARK


def checkpoint_name(base: str, offset: int) -> str:
    name = f"{stem_of(base)}{offset:0{OFFSET_WIDTH}d}{session_home.JSON_SUFFIX}"
    return os.path.join(os.path.dirname(base), name)


def offset_in(name: str, stem: str) -> int | None:
    if not name.startswith(stem) or not name.endswith(session_home.JSON_SUFFIX):
        return None
    digits = name[len(stem) : -len(session_home.JSON_SUFFIX)]
    return int(digits) if digits.isascii() and digits.isdigit() else None


def placed_newest_first(base: str, files: CheckpointFiles) -> list[tuple[int, str]]:
    folder, stem = os.path.dirname(base), stem_of(base)
    try:
        names = files.list_dir(claude_temp.long_path_form(folder))
    except OSError:
        return []
    placed = ((offset_in(name, stem), name) for name in names)
    found = sorted(((offset, name) for offset, name in placed if offset is not None), reverse=True)
    return [(offset, os.path.join(folder, name)) for offset, name in found]


def newest_first(base: str, files: CheckpointFiles) -> list[str]:
    return [path for _, path in placed_newest_first(base, files)]


def superseded(placed: list[tuple[int, str]], written: int) -> list[str]:
    beyond = [path for offset, path in placed if offset > written]
    kept = [path for offset, path in placed if offset <= written]
    return [*beyond, *kept[KEPT_CHECKPOINTS:]]


def beside_newer(placed: list[tuple[int, str]], _written: int) -> list[str]:
    return [path for _, path in placed[KEPT_CHECKPOINTS:]]


def ignored(_error: BaseException) -> None:
    return None


def newest[Raw, Taken](
    base: str,
    files: CheckpointFiles,
    read: Callable[[str], Raw],
    accept: Callable[[Raw], Taken | None],
    record: ports.ErrorRecorder = ignored,
) -> Taken | None:
    for path in newest_first(base, files):
        try:
            raw = read(claude_temp.long_path_form(path))
        except FileNotFoundError:
            continue
        except OSError as error:
            record(error)
            continue
        taken = accept(raw)
        if taken is not None:
            return taken
    return None


type Pruning = Callable[[list[tuple[int, str]], int], list[str]]


def put(
    base: str,
    offset: int,
    data: bytes,
    files: CheckpointFiles,
    record: ports.ErrorRecorder = ignored,
    pruned: Pruning = superseded,
) -> None:
    folder = claude_temp.long_path_form(os.path.dirname(base))
    try:
        files.make_dirs(folder)
        temporary = files.write_temp_bytes(folder, atomic_write.TEMPORARY_SUFFIX, data)
    except OSError as error:
        record(error)
        return
    try:
        files.replace(temporary, claude_temp.long_path_form(checkpoint_name(base, offset)))
    except OSError as error:
        record(error)
        discard(temporary, files)
        return
    for stale in pruned(placed_newest_first(base, files), offset):
        discard(stale, files)


def discard(path: str, files: CheckpointFiles) -> None:
    try:
        files.remove(claude_temp.long_path_form(path))
    except OSError:
        return
