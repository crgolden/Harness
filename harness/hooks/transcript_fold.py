import dataclasses
import functools
import json
import os
import time
import zlib
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, BinaryIO, NamedTuple, Protocol, TypeGuard

from harness import ports
from harness.hooks import checkpoints, transcript_index
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    json_fields,
    process_liveness,
    text_lines,
)
from harness.shared.adapter_set import Adapters, built

type Step = Callable[[Any, dict[str, Any]], Any]
type LineStep = Callable[[Any, bytes, int], Any]
type Stamp = tuple[int, int]

FOLD_DIRECTORY = "transcript-fold"
STORE_LEVEL = 1
OFFSET = "offset"
STATE = "state"
HEAD = "head"
TAIL = "tail"
START = "start"
FOLD_KIND = "fold"
HEAD_KIND = "head"
FIRST_KIND = "first"
REASON_PART_JOIN = "-"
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
OTHER_SHAPE = "other shape"
NO_OFFSET = "no offset"
NO_STATE = "no state"
TRANSCRIPT_CHANGED = "transcript changed"
FIRST_STAMPED_KIND = "stamped record"
SEEDING = "seeding"
SEED_CHECKPOINT_LINES = 4096
FIRST_SEEDED_LINE = 1
CHECKPOINT_DUE = 0
NO_SEED_SECONDS = 0.0
SEED_SECONDS_FIELD = "seed={seconds:.3f}s"
SCAN_CHECKPOINT_BYTES = 67108864
LOCK_SUFFIX = ".lock"
LOCK_STALE_SECONDS = 60.0
LOCK_ATTEMPTS = 2
LOCKED = "locked"
SHARED = "shared"
UNLOCKED = "unlocked"
OWNER_JOIN = " "
BACKFILL_KIND = "backfill"
FAR_BEHIND = "far behind"


class FoldFiles(transcript_index.IndexFiles, Protocol):
    def append_text(self, path: str, text: str) -> None: ...

    def read_bytes(self, path: str) -> bytes: ...

    def stamp(self, path: str) -> Stamp | None: ...

    def modified(self, path: str) -> float: ...

    def create_new(self, path: str) -> None: ...

    def write_text(self, path: str, text: str) -> None: ...


@dataclasses.dataclass(frozen=True)
class Folds:
    files: FoldFiles
    memo: dict[tuple[str, str], tuple[Stamp, Any]]
    root: str
    chunk_bytes: int = transcript_index.CHUNK_BYTES
    index_root: str | None = None
    log: Callable[[str], None] | None = None
    seed_checkpoint_lines: int = SEED_CHECKPOINT_LINES
    clock: Callable[[], float] = time.perf_counter
    scan_checkpoint_bytes: int = SCAN_CHECKPOINT_BYTES
    now: Callable[[], float] = time.time
    lock_stale_seconds: float = LOCK_STALE_SECONDS
    owner: Callable[[], str] = str
    holder_runs: Callable[[str], bool] = bool
    scan_budget_bytes: int | None = None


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


class FoldLogLine(NamedTuple):
    file: str
    outcome: str
    rejected: str
    loaded: str
    start: str
    scanned: str
    seeded: str
    held: str


def fold_log_line(text: str) -> FoldLogLine:
    return FoldLogLine(*text.split(LOG_JOIN))


def logged(folds: Folds, line: FoldLogLine) -> None:
    if folds.log is not None:
        folds.log(LOG_JOIN.join(line))


FOLD_MEMOS: dict[int, tuple[FoldFiles, dict[tuple[str, str], tuple[Stamp, Any]]]] = {}


def files_memo(files: FoldFiles) -> dict[tuple[str, str], tuple[Stamp, Any]]:
    held = FOLD_MEMOS.get(id(files))
    if held is not None:
        owner, kept = held
        if owner is files:
            return kept
    memo: dict[tuple[str, str], tuple[Stamp, Any]] = {}
    FOLD_MEMOS[id(files)] = (files, memo)
    return memo


def owner_token(pid: int, process_status: Callable[[int], ports.ProcessState]) -> str:
    created = process_status(pid).created
    return str(pid) if created is None else str(pid) + OWNER_JOIN + str(created)


def token_runs(token: str, process_status: Callable[[int], ports.ProcessState]) -> bool:
    pid, _, created = token.partition(OWNER_JOIN)
    if not pid.isdigit():
        return False
    return process_liveness.runs(process_status(int(pid)), created or None)


def process_folds(adapters: Adapters) -> Folds:
    root = os.path.join(claude_temp.account_root_of(adapters), FOLD_DIRECTORY)
    return Folds(
        files=adapters.files,
        memo=files_memo(adapters.files),
        root=root,
        index_root=claude_temp.transcript_index_root_of(adapters),
        log=log_sink(root, adapters.files),
        owner=functools.partial(owner_token, adapters.pid, adapters.process_status),
        holder_runs=functools.partial(token_runs, process_status=adapters.process_status),
    )


def fold_with(adapters: Adapters) -> Callable[..., Any]:
    return functools.partial(fold, folds=adapters)


def fold_lines_with(adapters: Adapters) -> Callable[..., Any]:
    return functools.partial(fold_lines, folds=adapters)


def grouped_kind(kind: str, groups: transcript_index.Groups | None) -> str:
    return kind + transcript_index.KIND_SEPARATOR + transcript_index.needles_kind(groups) if groups else kind


def state_file(root: str, path: str, kind: str, files: ports.RealPaths) -> str:
    return transcript_index.index_file(root, path, FOLD_KIND + transcript_index.KIND_SEPARATOR + kind, files)


def same_shape(state: object, blank: object) -> bool:
    if isinstance(blank, dict):
        return isinstance(state, dict) and all(key in state for key in blank)
    if isinstance(blank, list | tuple):
        return isinstance(state, list | tuple)
    return True


def decoded(data: bytes) -> object:
    try:
        return json.loads(zlib.decompress(data).decode(text_lines.UTF8))
    except ValueError, zlib.error:
        return None


def rejection(saved: object, initial: Callable[[], Any], handle: BinaryIO, size: int) -> str | None:
    if not isinstance(saved, dict):
        return UNDECODED
    if not isinstance(saved.get(OFFSET), int):
        return NO_OFFSET
    if STATE not in saved:
        return NO_STATE
    if not same_shape(saved[STATE], initial()):
        return OTHER_SHAPE
    if not transcript_index.still_valid(saved, handle, size):
        return TRANSCRIPT_CHANGED
    return None


def load(
    file_name: str,
    initial: Callable[[], Any],
    files: FoldFiles,
    handle: BinaryIO,
    size: int,
    rejected: list[str] | None = None,
) -> dict[str, Any] | None:
    reasons = [] if rejected is None else rejected

    def accept(data: bytes) -> dict[str, Any] | None:
        saved = decoded(data)
        reason = rejection(saved, initial, handle, size)
        if reason is not None:
            reasons.append(reason)
            return None
        return saved if isinstance(saved, dict) else None

    def unreadable(error: BaseException) -> None:
        reasons.append(UNREADABLE + REASON_PART_JOIN + type(error).__name__)

    return checkpoints.newest(file_name, files, files.read_bytes, accept, unreadable)


def save(
    file_name: str, saved: dict[str, Any], files: FoldFiles, pruned: checkpoints.Pruning = checkpoints.superseded
) -> None:
    data = json.dumps(saved, separators=json_fields.COMPACT_SEPARATORS).encode(text_lines.UTF8)
    checkpoints.put(file_name, saved[OFFSET], zlib.compress(data, STORE_LEVEL), files, pruned=pruned)


def fresh(initial: Callable[[], Any]) -> dict[str, Any]:
    return {OFFSET: text_lines.FILE_START, STATE: initial()}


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
    cache_root: str | None = None,
    *,
    folds: Folds | Adapters,
    restart: Restart | None = None,
    behind: Callable[[Any], Any] | None = None,
) -> Any:
    groups = transcript_index.as_groups(needles)
    searched = searchable(groups)

    def raw_step(state: Any, line: bytes, _offset: int) -> Any:
        if not searched and not transcript_index.matches(line, groups):
            return state
        record = parsed_record(line)
        return state if record is None else step(state, record)

    return fold_lines(
        path, kind, initial, raw_step, cache_root, folds=folds, groups=groups, restart=restart, behind=behind
    )


def lines_from_boundary(
    path: str | None,
    kind: str,
    boundary_needles: transcript_index.Needles,
    is_boundary: Callable[[dict[str, Any]], bool],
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
        return {START: offset} if bounds(line) else state

    def bounds(line: bytes) -> bool:
        record = parsed_record(line)
        return record is not None and is_boundary(record)

    state = fold_lines(
        path,
        kind,
        lambda: {START: None},
        step,
        cache_root,
        folds=folds,
        groups=groups,
        restart=Restart(groups, bounds),
    )
    if path is None:
        return []
    try:
        with transcript_index.opened_file(path, folds.files) as (handle, size, _):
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
    cache_root: str | None = None,
    *,
    folds: Folds | Adapters,
) -> list[dict[str, Any]]:
    lines = lines_from_boundary(path, kind, boundary_needles, is_boundary, cache_root=cache_root, folds=folds)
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
        folds=folds,
    )


def head_lines(
    handle: BinaryIO, start: int, state: Any, step: LineStep, finished: Callable[[Any], bool]
) -> tuple[Any, int]:
    offset = start
    handle.seek(start)
    for line in handle:
        if not line.endswith(transcript_index.LF):
            break
        if not line.startswith(claude_code_protocol.BOOKKEEPING_LINE_STARTS):
            state = step(state, line, offset)
        offset += len(line)
        if finished(state):
            break
    return state, offset


def fold_head(
    path: str | None,
    kind: str,
    initial: Callable[[], Any],
    step: LineStep,
    finished: Callable[[Any], bool],
    cache_root: str | None = None,
    *,
    folds: Folds | Adapters,
) -> Any:
    if path is None:
        return initial()
    folds = built(folds, process_folds)
    files = folds.files
    file_name = state_file(cache_root or folds.root, path, HEAD_KIND + transcript_index.KIND_SEPARATOR + kind, files)
    try:
        with transcript_index.opened_file(path, files) as (handle, size, _):
            saved = load(file_name, initial, files, handle, size) or fresh(initial)
            state, start = saved[STATE], saved[OFFSET]
            offset = start
            if not finished(state):
                state, offset = head_lines(handle, start, state, step, finished)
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
    cache_root: str | None = None,
    *,
    folds: Folds | Adapters,
    groups: transcript_index.Groups | None = None,
    restart: Restart | None = None,
    behind: Callable[[Any], Any] | None = None,
) -> Any:
    if path is None:
        return initial()
    folds = built(folds, process_folds)
    budget = transcript_index.budget_given(folds.scan_budget_bytes if behind is not None else None)
    folds = dataclasses.replace(folds, scan_budget_bytes=budget)
    restart_past = budget if restart is not None else None
    files = folds.files
    stamp = files.stamp(path)
    if stamp is None:
        return initial()
    grouped = grouped_kind(kind, groups)
    memo_key = (transcript_index.transcript_identity(path, files), grouped)
    held = folds.memo.get(memo_key)
    if held is not None:
        held_stamp, (held_state, held_caught_up) = held
        if held_stamp == stamp and (held_caught_up or budget is not None):
            return answered(held_state, held_caught_up, behind, kind)
    file_name = state_file(cache_root or folds.root, path, grouped, files)
    refused: PermissionError | None = None
    for _ in range(OPEN_ATTEMPTS):
        try:
            with transcript_index.opened_file(path, files) as (handle, size, _):
                saved, caught_up = advanced_lines(
                    path,
                    handle,
                    size,
                    file_name,
                    initial,
                    step,
                    folds=folds,
                    groups=groups,
                    restart=restart,
                    restart_past=restart_past,
                )
        except PermissionError as error:
            refused = error
            continue
        except OSError:
            return initial()
        folds.memo[memo_key] = (stamp, (saved[STATE], caught_up))
        return answered(saved[STATE], caught_up, behind, kind)
    raise OSError(path) from refused


def answered(state: Any, caught_up: bool, behind: Callable[[Any], Any] | None, kind: str) -> Any:
    if caught_up:
        return state
    if behind is not None:
        return behind(state)
    transcript_index.mark_behind(kind)
    return state


@dataclasses.dataclass(frozen=True)
class Seed:
    path: str
    handle: BinaryIO
    size: int
    file_name: str
    step: LineStep
    groups: transcript_index.Groups
    owned: bool = True


def lock_file(file_name: str) -> str:
    return claude_temp.long_path_form(file_name + LOCK_SUFFIX)


def lock_holder(lock: str, folds: Folds) -> str | None:
    try:
        return folds.files.read_text(lock)
    except OSError:
        return None


def lock_is_stale(lock: str, holder: str, folds: Folds) -> bool:
    if holder:
        return not folds.holder_runs(holder)
    try:
        return folds.now() - folds.files.modified(lock) > folds.lock_stale_seconds
    except OSError:
        return True


def discard_unchanged(lock: str, holder: str, folds: Folds) -> None:
    if lock_holder(lock, folds) == holder:
        checkpoints.discard(lock, folds.files)


def took_lock(file_name: str, folds: Folds) -> str | None:
    lock = lock_file(file_name)
    for _ in range(LOCK_ATTEMPTS):
        try:
            folds.files.make_dirs(os.path.dirname(lock))
            folds.files.create_new(lock)
        except FileExistsError:
            holder = lock_holder(lock, folds)
            if holder is None:
                continue
            if not lock_is_stale(lock, holder, folds):
                return None
            discard_unchanged(lock, holder, folds)
            continue
        except OSError:
            return None
        token = folds.owner()
        try:
            folds.files.write_text(lock, token)
        except OSError:
            return None
        return token
    return None


def released(file_name: str, token: str, folds: Folds) -> None:
    lock = lock_file(file_name)
    try:
        held = folds.files.read_text(lock)
    except OSError:
        return
    if held == token:
        checkpoints.discard(lock, folds.files)


def index_seed(seed: Seed, saved: dict[str, Any], folds: Folds) -> None:
    indexes = transcript_index.Indexes(
        files=folds.files,
        memo=transcript_index.files_memo(folds.files),
        root=folds.index_root,
        chunk_bytes=folds.chunk_bytes,
        scan_budget_bytes=folds.scan_budget_bytes,
    )
    found = transcript_index.indexed_entries(seed.path, seed.groups, folds.index_root, indexes=indexes)
    if found is None:
        return
    limit = found.limit
    if limit > transcript_index.size_now(seed.handle) or limit <= saved[OFFSET]:
        found.close()
        return
    start = saved[OFFSET]
    grant = transcript_index.claim(start, limit, folds.scan_budget_bytes)
    stepped = transcript_index.NO_BYTES
    for count, (offset, line) in enumerate(found.entries(start), start=FIRST_SEEDED_LINE):
        if grant is not None and start + stepped >= grant:
            transcript_index.settle_claim(grant, start + stepped)
            found.close()
            saved[SEEDING] = True
            return
        saved[STATE] = seed.step(saved[STATE], line, offset)
        saved[OFFSET] = offset + len(line)
        stepped += len(line)
        if seed.owned and count % folds.seed_checkpoint_lines == CHECKPOINT_DUE:
            saved[SEEDING] = True
            mark_reached(saved, seed.handle, saved[OFFSET])
            save(seed.file_name, saved, folds.files)
    transcript_index.settle_claim(grant, start + stepped)
    saved.pop(SEEDING, None)
    saved[OFFSET] = limit


def restart_floor(size: int, budget: int | None) -> int:
    return text_lines.FILE_START if budget is None else max(text_lines.FILE_START, size - budget)


def restart_offset(handle: BinaryIO, size: int, restart: Restart | None, folds: Folds, floor: int) -> int | None:
    if restart is None:
        return None
    return transcript_index.last_line(
        handle, size, restart.groups, restart.starts, folds.chunk_bytes, restart.nth, floor
    )


def claimed_restart(handle: BinaryIO, size: int, restart: Restart | None, folds: Folds, floor: int) -> int | None:
    if restart is None:
        return None
    window = transcript_index.claim(floor, size)
    if window is not None:
        floor = size - window + floor
    restarted = restart_offset(handle, size, restart, folds, floor)
    if restarted is not None:
        transcript_index.settle_claim(restarted, floor)
    return restarted


def held_state(token: str | None, long_scan: bool) -> str:
    if token is not None:
        return LOCKED
    return SHARED if long_scan else UNLOCKED


def advanced_lines(
    path: str,
    handle: BinaryIO,
    size: int,
    file_name: str,
    initial: Callable[[], Any],
    step: LineStep,
    *,
    folds: Folds,
    groups: transcript_index.Groups | None,
    restart: Restart | None = None,
    restart_past: int | None = None,
) -> tuple[dict[str, Any], bool]:
    rejected: list[str] = []
    saved = load(file_name, initial, folds.files, handle, size, rejected) or fresh(initial)
    if restart_past is not None and size - saved[OFFSET] > restart_past:
        restarted = claimed_restart(handle, size, restart, folds, restart_floor(size, restart_past))
        if restarted is not None:
            rejected.append(FAR_BEHIND)
            saved = fresh(initial)
            saved[OFFSET] = restarted
    long_scan = size - saved[OFFSET] >= folds.scan_checkpoint_bytes
    token = took_lock(file_name, folds) if long_scan else None
    held = held_state(token, long_scan)
    try:
        return scanned_lines(
            Seed(path, handle, size, file_name, step, groups or (), held != SHARED),
            saved,
            rejected,
            folds=folds,
            groups=groups,
            restart=restart,
            held=held,
        )
    finally:
        if token is not None:
            released(file_name, token, folds)


@dataclasses.dataclass
class Checkpoint:
    last: int
    saved_at: int | None = None


def checkpointed(seed: Seed, saved: dict[str, Any], position: int, files: FoldFiles) -> None:
    resume = seed.handle.tell()
    saved[OFFSET] = position
    saved.pop(SEEDING, None)
    mark_reached(saved, seed.handle, position)
    save(seed.file_name, saved, files)
    seed.handle.seek(resume)


def far_behind(size: int, loaded: int, folds: Folds) -> bool:
    return folds.scan_budget_bytes is not None and size - loaded > folds.scan_budget_bytes


def backfill(transcript_path: str | None, *, folds: Folds | Adapters) -> int | None:
    folds = built(folds, process_folds)
    if transcript_path is None or folds.index_root is None:
        return None
    claim = state_file(folds.root, transcript_path, BACKFILL_KIND, folds.files)
    token = took_lock(claim, folds)
    if token is None:
        return None
    indexes = transcript_index.Indexes(
        files=folds.files,
        memo=transcript_index.files_memo(folds.files),
        root=folds.index_root,
        chunk_bytes=folds.chunk_bytes,
    )
    try:
        return transcript_index.advanced_groups(transcript_path, indexes=indexes)
    finally:
        released(claim, token, folds)


def opening_outcome(
    seed: Seed,
    saved: dict[str, Any],
    *,
    folds: Folds,
    groups: transcript_index.Groups | None,
    restart: Restart | None,
) -> tuple[str, float]:
    loaded = saved[OFFSET]
    outcome = RESUMED
    if loaded == text_lines.FILE_START:
        outcome = FRESH
        restarted = claimed_restart(
            seed.handle, seed.size, restart, folds, restart_floor(seed.size, folds.scan_budget_bytes)
        )
        if restarted is not None:
            saved[OFFSET] = restarted
            outcome = RESTARTED
    seeds = loaded == text_lines.FILE_START or saved.get(SEEDING) or far_behind(seed.size, loaded, folds)
    if not searchable(groups) or outcome == RESTARTED or not seeds:
        return outcome, NO_SEED_SECONDS
    seeding_started = folds.clock()
    index_seed(seed, saved, folds)
    seed_seconds = folds.clock() - seeding_started
    return (SEEDED if saved[OFFSET] != loaded else outcome), seed_seconds


def scanned_lines(
    seed: Seed,
    saved: dict[str, Any],
    rejected: list[str],
    *,
    folds: Folds,
    groups: transcript_index.Groups | None,
    restart: Restart | None,
    held: str,
) -> tuple[dict[str, Any], bool]:
    loaded = saved[OFFSET]
    outcome, seed_seconds = opening_outcome(seed, saved, folds=folds, groups=groups, restart=restart)

    def select(line: bytes, offset: int) -> None:
        if not line.startswith(claude_code_protocol.BOOKKEEPING_LINE_STARTS):
            saved[STATE] = seed.step(saved[STATE], line, offset)
        return None

    start = saved[OFFSET]
    mark = Checkpoint(last=start)

    def progress(position: int) -> None:
        if seed.owned and position - mark.last >= folds.scan_checkpoint_bytes:
            checkpointed(seed, saved, position, folds.files)
            mark.last = mark.saved_at = position

    stop = start if saved.get(SEEDING) else transcript_index.claim(start, seed.size, folds.scan_budget_bytes)
    if searchable(groups):
        _, reached = transcript_index.scan_needles(
            seed.handle, start, groups, select, folds.chunk_bytes, progress, stop
        )
    else:
        _, reached = transcript_index.scan(seed.handle, start, select, folds.chunk_bytes, progress, stop)
    transcript_index.settle_claim(stop, reached)
    caught_up = transcript_index.caught_up(seed.handle, reached, stop, seed.size)
    saved.pop(SEEDING, None)
    if seed.owned and reached != loaded and reached != mark.saved_at:
        checkpointed(seed, saved, reached, folds.files)
    if not seed.owned and not caught_up and reached != loaded:
        saved[OFFSET] = reached
        mark_reached(saved, seed.handle, reached)
        save(seed.file_name, saved, folds.files, checkpoints.beside_newer)
    saved[OFFSET] = reached
    logged(
        folds,
        FoldLogLine(
            file=os.path.basename(seed.file_name),
            outcome=outcome,
            rejected=REASON_JOIN.join(rejected),
            loaded=str(loaded),
            start=str(start),
            scanned=str(reached - start),
            seeded=SEED_SECONDS_FIELD.format(seconds=seed_seconds),
            held=held,
        ),
    )
    return saved, caught_up
