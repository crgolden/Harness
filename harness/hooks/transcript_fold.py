import dataclasses
import functools
import hashlib
import json
import os
import re
import types
import zlib
from collections.abc import Callable
from typing import Any, BinaryIO, Protocol, TypeGuard

from harness import ports
from harness.hooks import transcript_index
from harness.shared import atomic_write, claude_code_protocol, claude_temp, json_fields, session_home, text_lines
from harness.shared.adapter_set import Adapters, built

type Step = Callable[[Any, dict[str, Any]], Any]
type LineStep = Callable[[Any, bytes, int], Any]
type Stamp = tuple[int, int]

FOLD_DIRECTORY = "transcript-fold"
STORE_LEVEL = 1
DIGEST = "digest"
OFFSET = "offset"
STATE = "state"
HEAD = "head"
TAIL = "tail"
START = "start"
FOLD_KIND = "fold"
HEAD_KIND = "head"
FIRST_KIND = "first"
VERSION_JOIN = "-"
DIGEST_WIDTH = 16
KEPT_READER_VERSIONS = 2
DATA_TYPES = (str, bytes, int, float, tuple, frozenset)
FIRST_STAMPED_KIND = "stamped record"


class FoldFiles(ports.AtomicWrites, ports.OpenedFiles, Protocol):
    def read_bytes(self, path: str) -> bytes: ...

    def stamp(self, path: str) -> Stamp | None: ...

    def list_dir(self, path: str) -> list[str]: ...

    def modified(self, path: str) -> float: ...


@dataclasses.dataclass(frozen=True)
class Folds:
    files: FoldFiles
    memo: dict[tuple[str, str, str], tuple[Stamp, Any]]
    root: str
    chunk_bytes: int = transcript_index.CHUNK_BYTES


FOLD_MEMOS: dict[int, tuple[FoldFiles, dict[tuple[str, str, str], tuple[Stamp, Any]]]] = {}


def files_memo(files: FoldFiles) -> dict[tuple[str, str, str], tuple[Stamp, Any]]:
    held = FOLD_MEMOS.get(id(files))
    if held is not None and held[0] is files:
        return held[1]
    memo: dict[tuple[str, str, str], tuple[Stamp, Any]] = {}
    FOLD_MEMOS[id(files)] = (files, memo)
    return memo


def process_folds(adapters: Adapters) -> Folds:
    root = os.path.join(claude_temp.account_root_of(adapters), FOLD_DIRECTORY)
    return Folds(files=adapters.files, memo=files_memo(adapters.files), root=root)


def fold_with(adapters: Adapters) -> Callable[..., Any]:
    return functools.partial(fold, folds=adapters)


def fold_lines_with(adapters: Adapters) -> Callable[..., Any]:
    return functools.partial(fold_lines, folds=adapters)


def code_digest(*paths: str, folds: Folds | Adapters) -> str:
    files = built(folds, process_folds).files
    combined = hashlib.sha256()
    for path in paths:
        combined.update(hashlib.sha256(files.read_bytes(path)).digest())
    return combined.hexdigest()


def unwrapped(function: Callable[..., Any]) -> Callable[..., Any]:
    while isinstance(function, functools.partial):
        function = function.func
    return function


def reader_digest(*functions: Callable[..., Any]) -> str:
    return functions_digest(*(unwrapped(function) for function in functions))


@functools.cache
def functions_digest(*functions: Callable[..., Any]) -> str:
    digest = hashlib.sha256()
    seen: set[int] = set()
    pending: list[Any] = [*functions, fold, fold_lines]
    while pending:
        function = pending.pop()
        code = getattr(function, "__code__", None)
        if not isinstance(code, types.CodeType) or id(code) in seen:
            continue
        seen.add(id(code))
        feed_code(digest, code)
        module_globals = getattr(function, "__globals__", {})
        modules = [value for value in module_globals.values() if isinstance(value, types.ModuleType)]
        for name in sorted(reached_names(code)):
            value = module_globals.get(name)
            if isinstance(value, types.FunctionType):
                pending.append(value)
            elif isinstance(value, re.Pattern):
                digest.update(f"{name}=/{value.pattern}/{value.flags}".encode())
            elif isinstance(value, DATA_TYPES):
                digest.update(f"{name}={stable_repr(value)}".encode())
            elif name not in module_globals:
                pending.extend(attribute_functions(modules, name))
    return digest.hexdigest()[:DIGEST_WIDTH]


def attribute_functions(modules: list[types.ModuleType], name: str) -> list[types.FunctionType]:
    found = (getattr(module, name, None) for module in modules)
    return [function for function in found if isinstance(function, types.FunctionType)]


def reached_names(code: types.CodeType) -> set[str]:
    names = set(code.co_names)
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            names |= reached_names(constant)
    return names


def feed_code(digest: Any, code: types.CodeType) -> None:
    digest.update(code.co_code)
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            feed_code(digest, constant)
        else:
            digest.update(stable_repr(constant).encode(text_lines.UTF8))


def stable_repr(value: object) -> str:
    if isinstance(value, (set, frozenset)):
        return "{" + ",".join(sorted(stable_repr(element) for element in value)) + "}"
    if isinstance(value, tuple):
        return "(" + ",".join(stable_repr(element) for element in value) + ")"
    return repr(value)


def state_file(root: str, path: str, kind: str, digest: str) -> str:
    base = transcript_index.index_file(root, path, FOLD_KIND + transcript_index.KIND_SEPARATOR + kind)
    return base[: -len(session_home.JSON_SUFFIX)] + VERSION_JOIN + digest + session_home.JSON_SUFFIX


def version_stem(file_name: str) -> str:
    return os.path.basename(file_name).rsplit(VERSION_JOIN, 1)[0] + VERSION_JOIN


def stale_versions(stamped: list[tuple[float, str]], stem: str) -> list[str]:
    versions = sorted(
        (
            (moment, name)
            for moment, name in stamped
            if name.startswith(stem) and name.endswith(session_home.JSON_SUFFIX)
        ),
        reverse=True,
    )
    return [name for _, name in versions[KEPT_READER_VERSIONS:]]


def prune_versions(file_name: str, files: FoldFiles) -> None:
    folder = os.path.dirname(file_name)
    try:
        stamped = [(files.modified(os.path.join(folder, name)), name) for name in files.list_dir(folder)]
        for name in stale_versions(stamped, version_stem(file_name)):
            files.remove(os.path.join(folder, name))
    except OSError:
        return


def load(file_name: str, digest: str, files: FoldFiles) -> dict[str, Any] | None:
    try:
        saved = json.loads(zlib.decompress(files.read_bytes(file_name)).decode(text_lines.UTF8))
    except OSError, ValueError, zlib.error:
        return None
    if (
        not isinstance(saved, dict)
        or saved.get(DIGEST) != digest
        or not isinstance(saved.get(OFFSET), int)
        or STATE not in saved
    ):
        return None
    return saved


def save(file_name: str, saved: dict[str, Any], files: FoldFiles) -> None:
    try:
        atomic_write.write(
            file_name,
            zlib.compress(
                json.dumps(saved, separators=json_fields.COMPACT_SEPARATORS).encode(text_lines.UTF8), STORE_LEVEL
            ),
            files,
        )
    except OSError:
        return


def fresh(digest: str, initial: Callable[[], Any]) -> dict[str, Any]:
    return {DIGEST: digest, OFFSET: 0, STATE: initial()}


def mark_reached(saved: dict[str, Any], handle: Any, reached: int) -> None:
    saved[HEAD] = transcript_index.fingerprint(handle, 0, min(transcript_index.CHECK_BYTES, reached))
    tail_start = max(0, reached - transcript_index.CHECK_BYTES)
    saved[TAIL] = transcript_index.fingerprint(handle, tail_start, reached - tail_start)


def searchable(groups: transcript_index.Groups | None) -> TypeGuard[transcript_index.Groups]:
    return bool(groups) and all(group and group[0] for group in groups or ())


def parsed_record(line: bytes) -> dict[str, Any] | None:
    try:
        record = json.loads(line.decode(text_lines.UTF8, errors="replace"))
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def fold(
    path: str | None,
    kind: str,
    needles: transcript_index.Needles,
    initial: Callable[[], Any],
    step: Step,
    digest: str,
    cache_root: str | None = None,
    *,
    folds: Folds | Adapters,
) -> Any:
    groups = transcript_index.as_groups(needles)
    searched = searchable(groups)

    def raw_step(state: Any, line: bytes, _offset: int) -> Any:
        if not searched and not transcript_index.matches(line, groups):
            return state
        record = parsed_record(line)
        return state if record is None else step(state, record)

    return fold_lines(path, kind, initial, raw_step, digest, cache_root, folds=folds, groups=groups)


def lines_from_boundary(
    path: str | None,
    kind: str,
    boundary_needles: transcript_index.Needles,
    is_boundary: Callable[[dict[str, Any]], bool],
    digest: str,
    max_bytes: int | None = None,
    cache_root: str | None = None,
    include_partial: bool = False,
    *,
    folds: Folds | Adapters,
) -> list[bytes]:
    folds = built(folds, process_folds)
    groups = transcript_index.as_groups(boundary_needles)

    def step(state: dict[str, Any], line: bytes, offset: int) -> dict[str, Any]:
        if not transcript_index.matches(line, groups):
            return state
        record = parsed_record(line)
        return {START: offset} if record is not None and is_boundary(record) else state

    state = fold_lines(path, kind, lambda: {START: None}, step, digest, cache_root, folds=folds, groups=groups)
    if path is None:
        return []
    try:
        with folds.files.opened(path) as (handle, size, _):
            start = state[START] or 0
            floor = max(0, size - max_bytes) if max_bytes is not None else 0
            handle.seek(max(start, floor))
            if floor > start:
                handle.readline()
            return [line for line in handle if include_partial or line.endswith(transcript_index.LF)]
    except OSError:
        return []


def records_after(
    path: str | None,
    kind: str,
    boundary_needles: transcript_index.Needles,
    is_boundary: Callable[[dict[str, Any]], bool],
    record_needles: transcript_index.Needles,
    digest: str,
    cache_root: str | None = None,
    *,
    folds: Folds | Adapters,
) -> list[dict[str, Any]]:
    lines = lines_from_boundary(path, kind, boundary_needles, is_boundary, digest, cache_root=cache_root, folds=folds)
    wanted = transcript_index.as_groups(record_needles)
    found: list[dict[str, Any]] = []
    for index, line in enumerate(lines):
        if not transcript_index.matches(line, wanted):
            continue
        record = parsed_record(line)
        if record is not None and not (index == 0 and is_boundary(record)):
            found.append(record)
    return found


def first_record(
    path: str | None,
    kind: str,
    needles: transcript_index.Needles,
    accept: Callable[[dict[str, Any]], bool],
    digest: str,
    cache_root: str | None = None,
    *,
    folds: Folds | Adapters,
) -> dict[str, Any] | None:
    groups = transcript_index.as_groups(needles)

    def step(found: dict[str, Any] | None, line: bytes, _offset: int) -> dict[str, Any] | None:
        if found is not None or not transcript_index.matches(line, groups):
            return found
        record = parsed_record(line)
        return record if record is not None and accept(record) else None

    result: dict[str, Any] | None = fold_head(
        path,
        FIRST_KIND + transcript_index.KIND_SEPARATOR + kind,
        lambda: None,
        step,
        lambda found: found is not None,
        digest,
        cache_root,
        folds=folds,
    )
    return result


def has_timestamp(record: dict[str, Any]) -> bool:
    return isinstance(record.get(claude_code_protocol.TIMESTAMP), str)


def first_stamped_record(path: str | None, *, folds: Folds | Adapters) -> dict[str, Any] | None:
    return first_record(
        path,
        FIRST_STAMPED_KIND,
        (json.dumps(claude_code_protocol.TIMESTAMP).encode(text_lines.UTF8),),
        has_timestamp,
        reader_digest(has_timestamp),
        folds=folds,
    )


def fold_head(
    path: str | None,
    kind: str,
    initial: Callable[[], Any],
    step: LineStep,
    finished: Callable[[Any], bool],
    digest: str,
    cache_root: str | None = None,
    *,
    folds: Folds | Adapters,
) -> Any:
    if path is None:
        return initial()
    folds = built(folds, process_folds)
    files = folds.files
    file_name = state_file(cache_root or folds.root, path, HEAD_KIND + transcript_index.KIND_SEPARATOR + kind, digest)
    try:
        with files.opened(path) as (handle, size, _):
            saved = load(file_name, digest, files)
            if saved is None or not transcript_index.still_valid(saved, handle, size):
                saved = fresh(digest, initial)
            state, start = saved[STATE], saved[OFFSET]
            offset = start
            if not finished(state):
                handle.seek(start)
                for line in handle:
                    if not line.endswith(transcript_index.LF):
                        break
                    state = step(state, line, offset)
                    offset += len(line)
                    if finished(state):
                        break
            if offset != start:
                saved[STATE], saved[OFFSET] = state, offset
                mark_reached(saved, handle, offset)
                save(file_name, saved, files)
    except OSError:
        return initial()
    return state


def fold_lines(
    path: str | None,
    kind: str,
    initial: Callable[[], Any],
    step: LineStep,
    digest: str,
    cache_root: str | None = None,
    *,
    folds: Folds | Adapters,
    groups: transcript_index.Groups | None = None,
) -> Any:
    if path is None:
        return initial()
    folds = built(folds, process_folds)
    files = folds.files
    stamp = files.stamp(path)
    if stamp is None:
        return initial()
    memo_key = (os.path.normcase(os.path.abspath(path)), kind, digest)
    held = folds.memo.get(memo_key)
    if held is not None and held[0] == stamp:
        return held[1]
    file_name = state_file(cache_root or folds.root, path, kind, digest)
    try:
        with files.opened(path) as (handle, size, _):
            saved = advanced_lines(handle, size, file_name, digest, initial, step, folds=folds, groups=groups)
    except OSError:
        return initial()
    folds.memo[memo_key] = (stamp, saved[STATE])
    return saved[STATE]


def advanced_lines(
    handle: BinaryIO,
    size: int,
    file_name: str,
    digest: str,
    initial: Callable[[], Any],
    step: LineStep,
    *,
    folds: Folds,
    groups: transcript_index.Groups | None,
) -> dict[str, Any]:
    files = folds.files
    saved = load(file_name, digest, files)
    if saved is None or not transcript_index.still_valid(saved, handle, size):
        saved = fresh(digest, initial)
    box = [saved[STATE]]

    def select(line: bytes, offset: int) -> None:
        box[0] = step(box[0], line, offset)
        return None

    start = saved[OFFSET]
    if searchable(groups):
        _, reached = transcript_index.scan_needles(handle, start, groups, select, folds.chunk_bytes)
    else:
        _, reached = transcript_index.scan(handle, start, select, folds.chunk_bytes)
    if reached != start:
        saved[STATE] = box[0]
        saved[OFFSET] = reached
        mark_reached(saved, handle, reached)
        save(file_name, saved, files)
        if start == 0:
            prune_versions(file_name, files)
    return saved
