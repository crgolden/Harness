import dataclasses
import functools
import hashlib
import json
import os
import re
import types
import zlib
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, BinaryIO, Protocol, TypeGuard

from harness import ports
from harness.hooks import checkpoints, transcript_index
from harness.shared import claude_code_protocol, claude_temp, json_fields, session_home, text_lines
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
OPEN_ATTEMPTS = 3
BOUNDARY_LINE = 0
FOLD_LOG = "fold.log"
LOG_JOIN = "\t"
RESUMED = "resumed"
SEEDED = "seeded"
FRESH = "fresh"
RESTARTED = "restarted"
REASON_JOIN = ","
UNREADABLE = "unreadable"
UNDECODED = "undecoded"
OTHER_DIGEST = "other digest"
NO_OFFSET = "no offset"
NO_STATE = "no state"
TRANSCRIPT_CHANGED = "transcript changed"
DATA_TYPES = (str, bytes, int, float, tuple, frozenset)
FIRST_STAMPED_KIND = "stamped record"
SEEDING = "seeding"
SEED_CHECKPOINT_LINES = 4096
FIRST_SEEDED_LINE = 1
CHECKPOINT_DUE = 0


class FoldFiles(transcript_index.IndexFiles, Protocol):
    def append_text(self, path: str, text: str) -> None: ...

    def read_bytes(self, path: str) -> bytes: ...

    def stamp(self, path: str) -> Stamp | None: ...

    def modified(self, path: str) -> float: ...


@dataclasses.dataclass(frozen=True)
class Folds:
    files: FoldFiles
    memo: dict[tuple[str, str, str], tuple[Stamp, Any]]
    root: str
    chunk_bytes: int = transcript_index.CHUNK_BYTES
    index_root: str | None = None
    log: Callable[[str], None] | None = None
    seed_checkpoint_lines: int = SEED_CHECKPOINT_LINES


@dataclasses.dataclass(frozen=True)
class Restart:
    groups: transcript_index.Groups
    starts: Callable[[bytes], bool]
    nth: int = transcript_index.NEWEST


def log_sink(root: str, files: FoldFiles) -> Callable[[str], None]:
    log_file = os.path.join(root, FOLD_LOG)

    def append(line: str) -> None:
        try:
            files.make_dirs(root)
            files.append_text(log_file, datetime.now(UTC).isoformat() + LOG_JOIN + line + text_lines.LINE_END)
        except OSError:
            return

    return append


def logged(folds: Folds, *fields: object) -> None:
    if folds.log is not None:
        folds.log(LOG_JOIN.join(str(field) for field in fields))


FOLD_MEMOS: dict[int, tuple[FoldFiles, dict[tuple[str, str, str], tuple[Stamp, Any]]]] = {}


def files_memo(files: FoldFiles) -> dict[tuple[str, str, str], tuple[Stamp, Any]]:
    held = FOLD_MEMOS.get(id(files))
    if held is not None:
        owner, kept = held
        if owner is files:
            return kept
    memo: dict[tuple[str, str, str], tuple[Stamp, Any]] = {}
    FOLD_MEMOS[id(files)] = (files, memo)
    return memo


def process_folds(adapters: Adapters) -> Folds:
    root = os.path.join(claude_temp.account_root_of(adapters), FOLD_DIRECTORY)
    return Folds(
        files=adapters.files,
        memo=files_memo(adapters.files),
        root=root,
        index_root=claude_temp.transcript_index_root_of(adapters),
        log=log_sink(root, adapters.files),
    )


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


def state_file(root: str, path: str, kind: str, digest: str, files: ports.RealPaths) -> str:
    base = transcript_index.index_file(root, path, FOLD_KIND + transcript_index.KIND_SEPARATOR + kind, files)
    return base[: -len(session_home.JSON_SUFFIX)] + VERSION_JOIN + digest + session_home.JSON_SUFFIX


def version_stem(file_name: str) -> str:
    stem, _, _ = os.path.basename(file_name).rpartition(VERSION_JOIN)
    return stem + VERSION_JOIN


def version_of(name: str) -> str:
    version, _, _ = name.removesuffix(session_home.JSON_SUFFIX).partition(checkpoints.OFFSET_MARK)
    return version


def stale_versions(stamped: list[tuple[float, str]], stem: str) -> list[str]:
    newest: dict[str, float] = {}
    named: dict[str, list[tuple[float, str]]] = {}
    for moment, name in stamped:
        if name.startswith(stem) and name.endswith(session_home.JSON_SUFFIX):
            version = version_of(name)
            newest[version] = max(moment, newest.get(version, moment))
            named.setdefault(version, []).append((moment, name))
    ranked = sorted(((moment, version) for version, moment in newest.items()), reverse=True)
    return [name for _, version in ranked[KEPT_READER_VERSIONS:] for _, name in sorted(named[version], reverse=True)]


def prune_versions(file_name: str, files: FoldFiles) -> None:
    folder = os.path.dirname(file_name)
    try:
        stamped = [(files.modified(os.path.join(folder, name)), name) for name in files.list_dir(folder)]
        for name in stale_versions(stamped, version_stem(file_name)):
            files.remove(os.path.join(folder, name))
    except OSError:
        return


def decoded(data: bytes) -> object:
    try:
        return json.loads(zlib.decompress(data).decode(text_lines.UTF8))
    except ValueError, zlib.error:
        return None


def rejection(saved: object, digest: str, handle: BinaryIO, size: int) -> str | None:
    if not isinstance(saved, dict):
        return UNDECODED
    if saved.get(DIGEST) != digest:
        return OTHER_DIGEST
    if not isinstance(saved.get(OFFSET), int):
        return NO_OFFSET
    if STATE not in saved:
        return NO_STATE
    if not transcript_index.still_valid(saved, handle, size):
        return TRANSCRIPT_CHANGED
    return None


def load(
    file_name: str, digest: str, files: FoldFiles, handle: BinaryIO, size: int, rejected: list[str] | None = None
) -> dict[str, Any] | None:
    reasons = [] if rejected is None else rejected

    def accept(data: bytes) -> dict[str, Any] | None:
        saved = decoded(data)
        reason = rejection(saved, digest, handle, size)
        if reason is not None:
            reasons.append(reason)
            return None
        return saved if isinstance(saved, dict) else None

    def unreadable(error: BaseException) -> None:
        reasons.append(UNREADABLE + VERSION_JOIN + type(error).__name__)

    return checkpoints.newest(file_name, files, files.read_bytes, accept, unreadable)


def save(file_name: str, saved: dict[str, Any], files: FoldFiles) -> None:
    data = json.dumps(saved, separators=json_fields.COMPACT_SEPARATORS).encode(text_lines.UTF8)
    checkpoints.put(file_name, saved[OFFSET], zlib.compress(data, STORE_LEVEL), files)


def fresh(digest: str, initial: Callable[[], Any]) -> dict[str, Any]:
    return {DIGEST: digest, OFFSET: text_lines.FILE_START, STATE: initial()}


def mark_reached(saved: dict[str, Any], handle: Any, reached: int) -> None:
    saved[HEAD] = transcript_index.fingerprint(
        handle, text_lines.FILE_START, min(transcript_index.CHECK_BYTES, reached)
    )
    tail_start = max(text_lines.FILE_START, reached - transcript_index.CHECK_BYTES)
    saved[TAIL] = transcript_index.fingerprint(handle, tail_start, reached - tail_start)


def searchable(groups: transcript_index.Groups | None) -> TypeGuard[transcript_index.Groups]:
    return bool(groups) and all(transcript_index.leads(group) for group in groups or ())


def parsed_record(line: bytes) -> dict[str, Any] | None:
    try:
        record = json.loads(line.decode(text_lines.UTF8, errors=text_lines.REPLACE))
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
    restart: Restart | None = None,
) -> Any:
    groups = transcript_index.as_groups(needles)
    searched = searchable(groups)

    def raw_step(state: Any, line: bytes, _offset: int) -> Any:
        if not searched and not transcript_index.matches(line, groups):
            return state
        record = parsed_record(line)
        return state if record is None else step(state, record)

    return fold_lines(path, kind, initial, raw_step, digest, cache_root, folds=folds, groups=groups, restart=restart)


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
            start = state[START] or text_lines.FILE_START
            floor = max(text_lines.FILE_START, size - max_bytes) if max_bytes is not None else text_lines.FILE_START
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
        if record is not None and not (index == BOUNDARY_LINE and is_boundary(record)):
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
    file_name = state_file(
        cache_root or folds.root, path, HEAD_KIND + transcript_index.KIND_SEPARATOR + kind, digest, files
    )
    try:
        with files.opened(path) as (handle, size, _):
            saved = load(file_name, digest, files, handle, size) or fresh(digest, initial)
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
    restart: Restart | None = None,
) -> Any:
    if path is None:
        return initial()
    folds = built(folds, process_folds)
    files = folds.files
    stamp = files.stamp(path)
    if stamp is None:
        return initial()
    memo_key = (transcript_index.transcript_identity(path, files), kind, digest)
    held = folds.memo.get(memo_key)
    if held is not None:
        held_stamp, held_state = held
        if held_stamp == stamp:
            return held_state
    file_name = state_file(cache_root or folds.root, path, kind, digest, files)
    refused: PermissionError | None = None
    for _ in range(OPEN_ATTEMPTS):
        try:
            with files.opened(path) as (handle, size, _):
                saved = advanced_lines(
                    path, handle, size, file_name, digest, initial, step, folds=folds, groups=groups, restart=restart
                )
        except PermissionError as error:
            refused = error
            continue
        except OSError:
            return initial()
        folds.memo[memo_key] = (stamp, saved[STATE])
        return saved[STATE]
    raise OSError(path) from refused


@dataclasses.dataclass(frozen=True)
class Seed:
    path: str
    handle: BinaryIO
    size: int
    file_name: str
    step: LineStep
    groups: transcript_index.Groups


def index_seed(seed: Seed, saved: dict[str, Any], folds: Folds) -> None:
    indexes = transcript_index.Indexes(
        files=folds.files,
        source=transcript_index.code_source(),
        memo=transcript_index.files_memo(folds.files),
        root=folds.index_root,
        chunk_bytes=folds.chunk_bytes,
    )
    found = transcript_index.indexed_entries(seed.path, seed.groups, folds.index_root, indexes=indexes)
    if found is None:
        return
    entries, limit = found
    if limit > seed.size:
        return
    begun = saved[OFFSET]
    pending = [(offset, line) for offset, line in entries if offset >= begun]
    for count, (offset, line) in enumerate(pending, start=FIRST_SEEDED_LINE):
        saved[STATE] = seed.step(saved[STATE], line, offset)
        if count % folds.seed_checkpoint_lines == CHECKPOINT_DUE:
            saved[OFFSET], saved[SEEDING] = offset + len(line), True
            mark_reached(saved, seed.handle, saved[OFFSET])
            save(seed.file_name, saved, folds.files)
    saved.pop(SEEDING, None)
    saved[OFFSET] = limit


def restart_offset(handle: BinaryIO, size: int, restart: Restart | None, folds: Folds) -> int | None:
    if restart is None:
        return None
    return transcript_index.last_line(handle, size, restart.groups, restart.starts, folds.chunk_bytes, restart.nth)


def advanced_lines(
    path: str,
    handle: BinaryIO,
    size: int,
    file_name: str,
    digest: str,
    initial: Callable[[], Any],
    step: LineStep,
    *,
    folds: Folds,
    groups: transcript_index.Groups | None,
    restart: Restart | None = None,
) -> dict[str, Any]:
    files = folds.files
    rejected: list[str] = []
    saved = load(file_name, digest, files, handle, size, rejected) or fresh(digest, initial)
    loaded = saved[OFFSET]
    outcome = RESUMED
    if loaded == text_lines.FILE_START:
        outcome = FRESH
        restarted = restart_offset(handle, size, restart, folds)
        if restarted is not None:
            saved[OFFSET] = restarted
            outcome = RESTARTED
    if searchable(groups) and outcome != RESTARTED and (loaded == text_lines.FILE_START or saved.get(SEEDING)):
        index_seed(Seed(path, handle, size, file_name, step, groups), saved, folds)
        outcome = SEEDED if saved[OFFSET] != loaded else outcome

    def select(line: bytes, offset: int) -> None:
        saved[STATE] = step(saved[STATE], line, offset)
        return None

    start = saved[OFFSET]
    if searchable(groups):
        _, reached = transcript_index.scan_needles(handle, start, groups, select, folds.chunk_bytes)
    else:
        _, reached = transcript_index.scan(handle, start, select, folds.chunk_bytes)
    saved.pop(SEEDING, None)
    if reached != loaded:
        saved[OFFSET] = reached
        mark_reached(saved, handle, reached)
        save(file_name, saved, files)
        if outcome != RESUMED:
            prune_versions(file_name, files)
    logged(folds, os.path.basename(file_name), outcome, REASON_JOIN.join(rejected), loaded, start, reached - start)
    return saved
