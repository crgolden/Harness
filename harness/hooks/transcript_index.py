import contextlib
import dataclasses
import hashlib
import json
import os
import re
import threading
from collections.abc import Callable, Iterable, Iterator
from typing import Any, BinaryIO, Protocol

from harness import ports
from harness.hooks import checkpoints
from harness.shared import claude_code_protocol, claude_temp, json_fields, text_lines
from harness.shared.adapter_set import Adapters, built

type Needles = Iterable[bytes | tuple[bytes, ...]]
type Groups = tuple[tuple[bytes, ...], ...]
type Select = Callable[[bytes, int], Any]
type Stamp = tuple[int, int]

CHECK_BYTES = 4096
CHUNK_BYTES = 8 * 1024 * 1024
RESULTS_KIND = "tool results"
NEEDLES_KIND = "needles"
KIND_SEPARATOR = "\0"
PART_SEPARATOR = "\1"
NEEDLE_ENCODING = "latin-1"
LF = b"\n"
RESULT_PAIR = 2
NEWEST = 1
OFFSET = "offset"
LINES = "lines"
HEAD = "head"
TAIL = "tail"
GROUPS = "groups"
GROUPS_KIND = "needle groups"
INDEX_CHECKPOINT_BYTES = 256 * 1024 * 1024
LF_LENGTH = len(LF)
DATA_START = 0
NOT_FOUND = -1
NO_BYTES = 0
REPLACING_DECODE = "replace"
RE_RESULT_ID = re.compile(re.escape(json.dumps(claude_code_protocol.TOOL_USE_ID).encode()) + rb': ?"([^"\\]+)"')
HOOK_SCAN_BYTES = 8 * 1024 * 1024
TAIL_CLAIM_BYTES = 1024 * 1024
WATCHES = threading.local()


@dataclasses.dataclass
class Pool:
    budget: int
    spent: int = NO_BYTES
    lock: threading.Lock = dataclasses.field(default_factory=threading.Lock)

    def left(self) -> int:
        with self.lock:
            return max(NO_BYTES, self.budget - self.spent)

    def take(self, count: int) -> int:
        with self.lock:
            granted = max(NO_BYTES, min(count, self.budget - self.spent))
            self.spent += granted
            return granted

    def spend(self, count: int) -> None:
        with self.lock:
            self.spent += count


@dataclasses.dataclass
class Watch:
    pool: Pool
    behind: list[str] = dataclasses.field(default_factory=list)


def current_watch() -> Watch | None:
    watch: Watch | None = getattr(WATCHES, Watch.__name__, None)
    return watch


@contextlib.contextmanager
def watched(budget: int = HOOK_SCAN_BYTES, pool: Pool | None = None) -> Iterator[Watch]:
    outer = current_watch()
    shared = pool
    if shared is None:
        shared = outer.pool if outer is not None else Pool(budget)
    watch = Watch(shared)
    setattr(WATCHES, Watch.__name__, watch)
    try:
        yield watch
    finally:
        setattr(WATCHES, Watch.__name__, outer)
        if outer is not None:
            outer.behind.extend(watch.behind)


@contextlib.contextmanager
def carried(watch: Watch | None) -> Iterator[None]:
    prior = current_watch()
    setattr(WATCHES, Watch.__name__, watch)
    try:
        yield
    finally:
        setattr(WATCHES, Watch.__name__, prior)


def claim(start: int, size: int, given: int | None = None) -> int | None:
    watch = current_watch()
    if watch is None:
        return budget_stop(start, given)
    wanted = max(NO_BYTES, size - start)
    limit = wanted if given is None else min(wanted, given)
    if limit == wanted and wanted <= min(TAIL_CLAIM_BYTES, watch.pool.budget):
        watch.pool.spend(wanted)
        return None if given is None else start + wanted
    granted = watch.pool.take(limit)
    return None if given is None and granted == wanted else start + granted


def settle_claim(stop: int | None, reached: int) -> None:
    watch = current_watch()
    if watch is not None and stop is not None:
        watch.pool.spend(reached - stop)


def budget_given(given: int | None = None) -> int | None:
    watch = current_watch()
    return watch.pool.budget if given is None and watch is not None else given


def available(given: int | None = None) -> int | None:
    watch = current_watch()
    if watch is None:
        return given
    left = watch.pool.left()
    return left if given is None else min(given, left)


def read_bytes(pointer: int, stop: int | None, chunk_bytes: int) -> int:
    if stop is None:
        return chunk_bytes
    left = stop - pointer
    return min(chunk_bytes, left) if left > NO_BYTES else max(CHECK_BYTES, -left)


def kept_end(data: bytes, position: int, stop: int | None) -> int:
    end = data.rfind(LF) + LF_LENGTH
    if stop is None or position + end <= stop:
        return end
    return data.index(LF, max(DATA_START, stop - position - LF_LENGTH)) + LF_LENGTH


def mark_behind(kind: str) -> None:
    watch = current_watch()
    if watch is not None:
        watch.behind.append(kind)


class IndexFiles(ports.ReplacedFiles, ports.OpenedFiles, ports.RealPaths, checkpoints.CheckpointFiles, Protocol): ...


@dataclasses.dataclass(frozen=True)
class Indexes:
    files: IndexFiles
    memo: dict[str, tuple[Stamp, dict[str, Any]]]
    root: str | None
    chunk_bytes: int = CHUNK_BYTES
    checkpoint_bytes: int = INDEX_CHECKPOINT_BYTES
    scan_budget_bytes: int | None = None


INDEX_MEMOS: dict[int, tuple[IndexFiles, dict[str, tuple[Stamp, dict[str, Any]]]]] = {}


def files_memo(files: IndexFiles) -> dict[str, tuple[Stamp, dict[str, Any]]]:
    held_files, held_memo = INDEX_MEMOS.get(id(files), (None, None))
    if held_files is files and held_memo is not None:
        return held_memo
    memo: dict[str, tuple[Stamp, dict[str, Any]]] = {}
    INDEX_MEMOS[id(files)] = (files, memo)
    return memo


def root_of(adapters: Adapters) -> str:
    return claude_temp.transcript_index_root_of(adapters)


def process_indexes(adapters: Adapters) -> Indexes:
    return Indexes(
        files=adapters.files,
        memo=files_memo(adapters.files),
        root=root_of(adapters),
    )


def transcript_identity(path: str, files: ports.RealPaths) -> str:
    return os.path.normcase(os.path.abspath(files.real_path(path)))


def index_file(cache_root: str, path: str, kind: str, files: ports.RealPaths) -> str:
    key = transcript_identity(path, files) + KIND_SEPARATOR + kind
    return checkpoints.key_file(cache_root, hashlib.sha256(key.encode(text_lines.UTF8)).hexdigest())


def needles_kind(groups: Groups) -> str:
    named = (PART_SEPARATOR.join(part.decode(NEEDLE_ENCODING) for part in group) for group in groups)
    return NEEDLES_KIND + KIND_SEPARATOR + KIND_SEPARATOR.join(named)


def as_groups(needles: Needles) -> Groups:
    return tuple((needle,) if isinstance(needle, bytes) else tuple(needle) for needle in needles)


def leads(group: tuple[bytes, ...]) -> bool:
    return bool(group) and bool(next(iter(group)))


def matches(line: bytes, groups: Groups) -> bool:
    return any(all(part in line for part in group) for group in groups)


def result_ids(line: bytes) -> list[str]:
    return sorted({found.decode(text_lines.UTF8, errors=REPLACING_DECODE) for found in RE_RESULT_ID.findall(line)})


def size_now(handle: BinaryIO) -> int:
    resume = handle.tell()
    end = handle.seek(text_lines.FILE_START, os.SEEK_END)
    handle.seek(resume)
    return end


def fingerprint(handle: BinaryIO, start: int, length: int) -> str | None:
    if start < text_lines.FILE_START or length <= NO_BYTES:
        return None
    handle.seek(start)
    return hashlib.sha256(handle.read(length)).hexdigest()


def load_index(file_name: str, handle: BinaryIO, size: int, indexes: Indexes) -> dict[str, Any] | None:
    def accept(text: str) -> dict[str, Any] | None:
        try:
            saved = json.loads(text)
        except ValueError:
            return None
        if (
            not isinstance(saved, dict)
            or not isinstance(saved.get(OFFSET), int)
            or not isinstance(saved.get(LINES), list)
            or not still_valid(saved, handle, size)
        ):
            return None
        return saved

    return checkpoints.newest(file_name, indexes.files, indexes.files.read_text, accept)


def save_index(file_name: str, saved: dict[str, Any], files: IndexFiles) -> None:
    data = json.dumps(saved, separators=json_fields.COMPACT_SEPARATORS).encode(text_lines.UTF8)
    checkpoints.put(file_name, saved[OFFSET], data, files)


def still_valid(saved: dict[str, Any], handle: BinaryIO, size: int) -> bool:
    offset = saved[OFFSET]
    if offset > size:
        return False
    if saved.get(HEAD) != fingerprint(handle, text_lines.FILE_START, min(CHECK_BYTES, offset)):
        return False
    tail_start = max(text_lines.FILE_START, offset - CHECK_BYTES)
    return saved.get(TAIL) == fingerprint(handle, tail_start, offset - tail_start)


def no_progress(_position: int) -> None:
    return None


def scan(
    handle: BinaryIO,
    start: int,
    select: Select,
    chunk_bytes: int = CHUNK_BYTES,
    progress: Callable[[int], None] = no_progress,
    stop: int | None = None,
) -> tuple[list[Any], int]:
    handle.seek(start)
    entries: list[Any] = []
    position = start
    carry: bytes | None = None
    while stop is None or position < stop:
        pointer = position + (len(carry) if carry is not None else NO_BYTES)
        chunk = handle.read(read_bytes(pointer, stop, chunk_bytes))
        if not chunk:
            return entries, position
        data = chunk if carry is None else carry + chunk
        end = kept_end(data, position, stop)
        cursor = DATA_START
        while cursor < end:
            line_end = data.index(LF, cursor) + LF_LENGTH
            entry = select(data[cursor:line_end], position + cursor)
            if entry is not None:
                entries.append(entry)
            cursor = line_end
        position += end
        carry = data[end:]
        progress(position)
    return entries, position


def needle_lines(data: bytes, end: int, firsts: tuple[bytes, ...]) -> dict[tuple[int, int], set[bytes]]:
    found: dict[tuple[int, int], set[bytes]] = {}
    for needle in firsts:
        hit = data.find(needle, DATA_START, end)
        while hit != NOT_FOUND:
            line_start = data.rfind(LF, DATA_START, hit) + LF_LENGTH
            line_end = data.index(LF, hit) + LF_LENGTH
            found.setdefault((line_start, line_end), set()).add(needle)
            hit = data.find(needle, line_end, end)
    return found


def rest_by_first(groups: Groups) -> dict[bytes, tuple[tuple[bytes, ...], ...]]:
    found: dict[bytes, list[tuple[bytes, ...]]] = {}
    for group in groups:
        if group:
            first, *rest = group
            found.setdefault(first, []).append(tuple(rest))
    return {first: tuple(rests) for first, rests in found.items()}


def chunk_entries(
    data: bytes,
    end: int,
    base: int,
    split: tuple[tuple[bytes, ...], dict[bytes, tuple[tuple[bytes, ...], ...]]],
    select: Select,
) -> list[Any]:
    firsts, rests = split
    found: list[Any] = []
    for (line_start, line_end), hits in sorted(needle_lines(data, end, firsts).items()):
        line = data[line_start:line_end]
        if line.startswith(claude_code_protocol.BOOKKEEPING_LINE_STARTS):
            continue
        if any(all(part in line for part in rest) for first in hits for rest in rests[first]):
            entry = select(line, base + line_start)
            if entry is not None:
                found.append(entry)
    return found


def scan_needles(
    handle: BinaryIO,
    start: int,
    groups: Groups,
    select: Select,
    chunk_bytes: int = CHUNK_BYTES,
    progress: Callable[[int], None] = no_progress,
    stop: int | None = None,
) -> tuple[list[Any], int]:
    rests = rest_by_first(groups)
    firsts = tuple(sorted(rests))
    handle.seek(start)
    entries: list[Any] = []
    position = start
    carry: bytes | None = None
    while stop is None or position < stop:
        pointer = position + (len(carry) if carry is not None else NO_BYTES)
        chunk = handle.read(read_bytes(pointer, stop, chunk_bytes))
        if not chunk:
            return entries, position
        data = chunk if carry is None else carry + chunk
        end = kept_end(data, position, stop)
        entries.extend(chunk_entries(data, end, position, (firsts, rests), select))
        position += end
        carry = data[end:]
        progress(position)
    return entries, position


def last_line(
    handle: BinaryIO,
    size: int,
    groups: Groups,
    accept: Callable[[bytes], bool],
    chunk_bytes: int = CHUNK_BYTES,
    nth: int = NEWEST,
    floor: int = text_lines.FILE_START,
) -> int | None:
    rests = rest_by_first(groups)
    firsts = tuple(sorted(rests))
    position = size
    carry = b""
    remaining = nth
    edge = max(text_lines.FILE_START, floor - LF_LENGTH)
    while position > edge:
        start = max(edge, position - chunk_bytes)
        handle.seek(start)
        data = handle.read(position - start) + carry
        head = data.find(LF) + LF_LENGTH if start > text_lines.FILE_START else text_lines.FILE_START
        if start > edge and head == text_lines.FILE_START:
            carry, position = data, start
            continue
        body = data[head : data.rfind(LF) + LF_LENGTH]
        for line_start in accepted_newest_first(body, firsts, rests, accept):
            remaining -= NEWEST
            if remaining < NEWEST:
                return start + head + line_start
        carry, position = data[:head], start
    return None


def accepted_newest_first(
    body: bytes,
    firsts: tuple[bytes, ...],
    rests: dict[bytes, tuple[tuple[bytes, ...], ...]],
    accept: Callable[[bytes], bool],
) -> Iterator[int]:
    for (line_start, line_end), hits in sorted(needle_lines(body, len(body), firsts).items(), reverse=True):
        line = body[line_start:line_end]
        if any(all(part in line for part in rest) for first in hits for rest in rests[first]) and accept(line):
            yield line_start


def read_line(handle: BinaryIO, offset: object, limit: int) -> bytes | None:
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < text_lines.FILE_START or offset >= limit:
        return None
    if offset:
        handle.seek(offset - LF_LENGTH)
        if handle.read(LF_LENGTH) != LF:
            return None
    handle.seek(offset)
    line = handle.readline()
    return line if line.endswith(LF) else None


@dataclasses.dataclass(frozen=True)
class Opened:
    handle: BinaryIO
    stamp: Stamp
    path: str
    cache_root: str | None
    indexes: Indexes

    def file_name(self, kind: str) -> str | None:
        return index_file(self.cache_root, self.path, kind, self.indexes.files) if self.cache_root else None


@contextlib.contextmanager
def opened_file(path: str, files: ports.OpenedFiles) -> Iterator[tuple[BinaryIO, int, int]]:
    with files.opened(path) as opened:
        yield opened


def bytes_from(path: str, offset: int, files: ports.OpenedFiles) -> bytes:
    with opened_file(path, files) as (handle, _, _):
        handle.seek(offset)
        return handle.read()


def byte_range(path: str, begin: int, end: int, files: ports.OpenedFiles) -> bytes:
    with opened_file(path, files) as (handle, _, _):
        handle.seek(begin)
        return handle.read(end - begin)


def lines_from(path: str, offset: int, files: ports.OpenedFiles) -> Iterator[bytes]:
    with opened_file(path, files) as (handle, _, _):
        handle.seek(offset)
        yield from handle


@contextlib.contextmanager
def opened_transcript(path: str | None, cache_root: str | None, indexes: Indexes | Adapters) -> Iterator[Opened | None]:
    if path is None:
        yield None
        return
    indexes = built(indexes, process_indexes)
    with contextlib.ExitStack() as stack:
        try:
            handle, size, modified = stack.enter_context(opened_file(path, indexes.files))
        except OSError, TypeError:
            yield None
            return
        yield Opened(handle, (size, modified), path, cache_root or indexes.root, indexes)


def held_index(opened: Opened, file_name: str | None) -> dict[str, Any]:
    indexes = opened.indexes
    remembered = indexes.memo.get(file_name) if file_name else None
    if remembered is not None:
        remembered_stamp, remembered_index = remembered
        if remembered_stamp == opened.stamp:
            return remembered_index
    size, _ = opened.stamp
    saved = load_index(file_name, opened.handle, size, indexes) if file_name else None
    if saved is None:
        return {OFFSET: text_lines.FILE_START, LINES: []}
    return saved


def reached_at(saved: dict[str, Any], opened: Opened, reached: int) -> None:
    resume = opened.handle.tell()
    saved[OFFSET] = reached
    saved[HEAD] = fingerprint(opened.handle, text_lines.FILE_START, min(CHECK_BYTES, reached))
    tail_start = max(text_lines.FILE_START, reached - CHECK_BYTES)
    saved[TAIL] = fingerprint(opened.handle, tail_start, reached - tail_start)
    opened.handle.seek(resume)


def kept(opened: Opened, file_name: str | None, saved: dict[str, Any], changed: bool) -> None:
    if not file_name:
        return
    if changed:
        save_index(file_name, saved, opened.indexes.files)
    opened.indexes.memo[file_name] = (opened.stamp, saved)


def results_index(opened: Opened) -> tuple[list[Any], int]:
    file_name = opened.file_name(RESULTS_KIND)
    saved = held_index(opened, file_name)
    found: list[Any] = []

    def select(line: bytes, offset: int) -> None:
        entry = offset_and_ids(line, offset)
        if entry is not None:
            found.append(entry)

    def settle(reached: int) -> None:
        changed = saved[OFFSET] < reached
        if changed:
            saved[LINES] = saved[LINES] + found
            found.clear()
            reached_at(saved, opened, reached)
        kept(opened, file_name, saved, changed)

    def progress(position: int) -> None:
        if position - saved[OFFSET] >= opened.indexes.checkpoint_bytes:
            settle(position)

    size, _ = opened.stamp
    stop = claim(saved[OFFSET], size, opened.indexes.scan_budget_bytes)
    _, reached = scan(opened.handle, saved[OFFSET], select, opened.indexes.chunk_bytes, progress, stop)
    settle_claim(stop, reached)
    settle(reached)
    if not caught_up(opened.handle, reached, stop, size):
        mark_behind(RESULTS_KIND)
    return saved[LINES], saved[OFFSET]


def decoded_groups(listed: object) -> Groups | None:
    if not isinstance(listed, list) or not all(
        isinstance(group, list) and all(isinstance(part, str) for part in group) for group in listed
    ):
        return None
    return tuple(tuple(part.encode(NEEDLE_ENCODING) for part in group) for group in listed)


def encoded_groups(groups: Groups) -> list[list[str]]:
    return [[part.decode(NEEDLE_ENCODING) for part in group] for group in groups]


def known_groups(opened: Opened, file_name: str) -> Groups | None:
    def accept(text: str) -> Groups | None:
        try:
            saved = json.loads(text)
        except ValueError:
            return None
        return decoded_groups(saved.get(GROUPS)) if isinstance(saved, dict) else None

    files = opened.indexes.files
    return checkpoints.newest(file_name, files, files.read_text, accept)


def remembered_groups(opened: Opened, groups: Groups) -> Groups:
    file_name = opened.file_name(GROUPS_KIND)
    if not file_name:
        return groups
    known = known_groups(opened, file_name)
    asked = tuple(dict.fromkeys((*(known or ()), *groups)))
    if asked != known:
        data = json.dumps({GROUPS: encoded_groups(asked)}, separators=json_fields.COMPACT_SEPARATORS)
        checkpoints.put(file_name, len(asked), data.encode(text_lines.UTF8), opened.indexes.files)
    return asked


@dataclasses.dataclass
class Pass:
    opened: Opened
    names: dict[tuple[bytes, ...], str | None]
    held: dict[tuple[bytes, ...], dict[str, Any]]
    pending: dict[tuple[bytes, ...], list[int]] = dataclasses.field(default_factory=dict)
    checkpointed: int = text_lines.FILE_START

    def hold(self, group: tuple[bytes, ...]) -> dict[str, Any]:
        self.names[group] = self.opened.file_name(needles_kind((group,)))
        saved = self.held[group] = held_index(self.opened, self.names[group])
        return saved

    def start(self) -> int:
        offsets: list[int] = [saved[OFFSET] for saved in self.held.values()]
        return min(offsets)

    def select(self, line: bytes, offset: int) -> None:
        for group, saved in self.held.items():
            if saved[OFFSET] <= offset and matches(line, (group,)):
                self.pending.setdefault(group, []).append(offset)

    def progress(self, position: int) -> None:
        if position - self.checkpointed >= self.opened.indexes.checkpoint_bytes:
            self.settle(position)

    def settle(self, reached: int) -> None:
        self.checkpointed = reached
        for group, saved in self.held.items():
            changed = saved[OFFSET] < reached
            if changed:
                saved[LINES] = saved[LINES] + self.pending.pop(group, [])
                reached_at(saved, self.opened, reached)
            kept(self.opened, self.names[group], saved, changed)


def joined_pass(opened: Opened, requested: Groups) -> Pass:
    built_pass = Pass(opened, {}, {})
    for group in requested:
        built_pass.hold(group)
    size, _ = opened.stamp
    unread = size - built_pass.start()
    budget = available(opened.indexes.scan_budget_bytes)
    if unread <= opened.indexes.checkpoint_bytes and (budget is None or unread <= budget):
        return built_pass
    remembered = remembered_groups(opened, requested)
    if unread <= opened.indexes.checkpoint_bytes:
        return built_pass
    for group in remembered:
        if group not in built_pass.held and built_pass.hold(group)[OFFSET] >= size:
            del built_pass.held[group]
    return built_pass


def group_offsets(opened: Opened, groups: Groups) -> tuple[list[int], int]:
    requested = tuple(dict.fromkeys(groups))
    joined = joined_pass(opened, requested)
    start = joined.checkpointed = joined.start()
    tracked, chunk = tuple(joined.held), opened.indexes.chunk_bytes
    size, _ = opened.stamp
    stop = claim(start, size, opened.indexes.scan_budget_bytes)
    if all(leads(group) for group in tracked):
        _, reached = scan_needles(opened.handle, start, tracked, joined.select, chunk, joined.progress, stop)
    else:
        _, reached = scan(opened.handle, start, joined.select, chunk, joined.progress, stop)
    settle_claim(stop, reached)
    joined.settle(reached)
    if not caught_up(opened.handle, reached, stop, size):
        mark_behind(GROUPS_KIND)
    every = {offset for group in requested for offset in joined.held[group][LINES] if is_offset(offset)}
    return sorted(every), min(joined.held[group][OFFSET] for group in requested)


def advanced_groups(path: str | None, *, indexes: Indexes) -> int | None:
    with opened_transcript(path, None, indexes) as opened:
        file_name = opened.file_name(GROUPS_KIND) if opened is not None else None
        known = known_groups(opened, file_name) if opened is not None and file_name else None
        if opened is None or not known:
            return None
        _, reached = group_offsets(opened, known)
        return reached


def ended_at(handle: BinaryIO, position: int, chunk_bytes: int) -> bool:
    handle.seek(position)
    rest = handle.read(chunk_bytes)
    return LF not in rest and len(rest) < chunk_bytes


def caught_up(handle: BinaryIO, reached: int, stop: int | None, size: int) -> bool:
    return stop is None or stop >= size or ended_at(handle, reached, CHECK_BYTES)


def budget_stop(start: int, budget: int | None) -> int | None:
    return None if budget is None else start + budget


def is_offset(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def offset_and_ids(line: bytes, offset: int) -> list[object] | None:
    found = result_ids(line)
    return [offset, found] if found else None


class Indexed:
    def __init__(
        self, held: contextlib.ExitStack, handle: BinaryIO, groups: Groups, offsets: list[int], limit: int
    ) -> None:
        self.held = held
        self.handle = handle
        self.groups = groups
        self.offsets = offsets
        self.limit = limit

    def entries(self, since: int = text_lines.FILE_START) -> Iterator[tuple[int, bytes]]:
        try:
            for offset in self.offsets:
                if offset < since:
                    continue
                line = read_line(self.handle, offset, self.limit)
                if line is not None and selected(line, self.groups):
                    yield offset, line
        finally:
            self.close()

    def close(self) -> None:
        self.held.close()

    def __del__(self) -> None:
        self.close()


def indexed_entries(
    path: str | None, groups: Groups, cache_root: str | None = None, *, indexes: Indexes | Adapters
) -> Indexed | None:
    if not groups:
        return None
    with contextlib.ExitStack() as stack:
        opened = stack.enter_context(opened_transcript(path, cache_root, indexes))
        if opened is None:
            return None
        offsets, limit = group_offsets(opened, groups)
        return Indexed(stack.pop_all(), opened.handle, groups, offsets, limit)


def selected(line: bytes, groups: Groups) -> bool:
    return not line.startswith(claude_code_protocol.BOOKKEEPING_LINE_STARTS) and matches(line, groups)


def candidate_entries(
    path: str | None, needles: Needles, cache_root: str | None = None, *, indexes: Indexes | Adapters
) -> Iterator[tuple[int, bytes]]:
    found = indexed_entries(path, as_groups(needles), cache_root, indexes=indexes)
    return found.entries() if found is not None else iter(())


def result_entries(
    path: str | None, ids: Iterable[object], cache_root: str | None = None, *, indexes: Indexes | Adapters
) -> list[tuple[int, bytes]]:
    wanted = {tool_id for tool_id in ids if isinstance(tool_id, str) and tool_id.strip()}
    if not wanted:
        return []
    with opened_transcript(path, cache_root, indexes) as opened:
        if opened is None:
            return []
        entries, limit = results_index(opened)
        handle = opened.handle
        found = []
        for entry in entries:
            if not isinstance(entry, list) or len(entry) != RESULT_PAIR:
                continue
            offset, entry_ids = entry
            if not isinstance(entry_ids, list) or not wanted.intersection(str(tool_id) for tool_id in entry_ids):
                continue
            line = read_line(handle, offset, limit)
            if line is not None and wanted.intersection(result_ids(line)):
                found.append((offset, line))
        return found


def result_lines(
    path: str | None, ids: Iterable[object], cache_root: str | None = None, *, indexes: Indexes | Adapters
) -> list[bytes]:
    return [line for _, line in result_entries(path, ids, cache_root, indexes=indexes)]


def parsed(lines: Iterable[bytes]) -> Iterator[dict[str, Any]]:
    for raw in lines:
        try:
            record = json.loads(raw.decode(text_lines.UTF8, errors=REPLACING_DECODE))
        except ValueError:
            continue
        if isinstance(record, dict):
            yield record


FIRST_IN_CHAIN = 0


def chain(path: str | None) -> list[str]:
    return [path] if path is not None else []


def chained_entries(
    path: str | None, needles: Needles, cache_root: str | None = None, *, indexes: Indexes | Adapters
) -> Iterator[tuple[tuple[int, int], bytes]]:
    read = [
        (place, candidate_entries(transcript, needles, cache_root, indexes=indexes))
        for place, transcript in enumerate(chain(path), FIRST_IN_CHAIN)
    ]
    return (((place, offset), raw) for place, entries in read for offset, raw in entries)


def result_records(
    path: str | None, ids: Iterable[object], cache_root: str | None = None, *, indexes: Indexes | Adapters
) -> list[dict[str, Any]]:
    return [
        record
        for transcript in chain(path)
        for record in parsed(result_lines(transcript, ids, cache_root, indexes=indexes))
    ]
