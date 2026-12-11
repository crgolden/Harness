import contextlib
import dataclasses
import functools
import hashlib
import json
import os
import re
import types
from collections.abc import Callable, Iterable, Iterator
from typing import Any, BinaryIO, Protocol

from harness import ports
from harness.shared import atomic_write, claude_code_protocol, claude_temp, session_home, text_lines
from harness.shared.adapter_set import Adapters, built

type Needles = Iterable[bytes | tuple[bytes, ...]]
type Groups = tuple[tuple[bytes, ...], ...]
type Select = Callable[[bytes, int], Any]
type Stamp = tuple[int, int]

CHECK_BYTES = 4096
CHUNK_BYTES = 8 * 1024 * 1024
PRODUCER_WIDTH = 16
RESULTS_KIND = "tool results"
NEEDLES_KIND = "needles"
KIND_SEPARATOR = "\0"
PART_SEPARATOR = "\1"
NEEDLE_ENCODING = "latin-1"
LF = b"\n"
RESULT_PAIR = 2
PRODUCER = "producer"
OFFSET = "offset"
LINES = "lines"
HEAD = "head"
TAIL = "tail"
RE_RESULT_ID = re.compile(re.escape(json.dumps(claude_code_protocol.TOOL_USE_ID).encode()) + rb': ?"([^"\\]+)"')


class IndexFiles(ports.ReplacedFiles, ports.OpenedFiles, Protocol): ...


@dataclasses.dataclass(frozen=True)
class Indexes:
    files: IndexFiles
    source: str
    memo: dict[str, tuple[Stamp, dict[str, Any]]]
    root: str | None
    chunk_bytes: int = CHUNK_BYTES


INDEX_MEMOS: dict[int, tuple[IndexFiles, dict[str, tuple[Stamp, dict[str, Any]]]]] = {}


def files_memo(files: IndexFiles) -> dict[str, tuple[Stamp, dict[str, Any]]]:
    held = INDEX_MEMOS.get(id(files))
    if held is not None and held[0] is files:
        return held[1]
    memo: dict[str, tuple[Stamp, dict[str, Any]]] = {}
    INDEX_MEMOS[id(files)] = (files, memo)
    return memo


def code_parts(code: types.CodeType) -> Iterator[bytes]:
    yield code.co_code
    yield KIND_SEPARATOR.join(code.co_names).encode(NEEDLE_ENCODING)
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            yield from code_parts(constant)
        else:
            yield repr(constant).encode(NEEDLE_ENCODING)


@functools.cache
def code_source() -> str:
    digest = hashlib.sha256(RE_RESULT_ID.pattern)
    for function in (scan, scan_needles, offset_of_match, offset_and_ids, result_ids, matches, fingerprint):
        for part in code_parts(function.__code__):
            digest.update(part)
    return digest.hexdigest()


def root_of(adapters: Adapters) -> str:
    return claude_temp.transcript_index_root_of(adapters)


def process_indexes(adapters: Adapters) -> Indexes:
    return Indexes(files=adapters.files, source=code_source(), memo=files_memo(adapters.files), root=root_of(adapters))


def index_file(cache_root: str, path: str, kind: str) -> str:
    key = os.path.normcase(os.path.abspath(path)) + KIND_SEPARATOR + kind
    return os.path.join(cache_root, hashlib.sha256(key.encode("utf-8")).hexdigest() + session_home.JSON_SUFFIX)


def needles_kind(groups: Groups) -> str:
    named = (PART_SEPARATOR.join(part.decode(NEEDLE_ENCODING) for part in group) for group in groups)
    return NEEDLES_KIND + KIND_SEPARATOR + KIND_SEPARATOR.join(named)


def as_groups(needles: Needles) -> Groups:
    return tuple((needle,) if isinstance(needle, bytes) else tuple(needle) for needle in needles)


def matches(line: bytes, groups: Groups) -> bool:
    return any(all(part in line for part in group) for group in groups)


def result_ids(line: bytes) -> list[str]:
    return sorted({found.decode("utf-8", errors="replace") for found in RE_RESULT_ID.findall(line)})


def fingerprint(handle: BinaryIO, start: int, length: int) -> str | None:
    if start < 0 or length <= 0:
        return None
    handle.seek(start)
    return hashlib.sha256(handle.read(length)).hexdigest()


def producer_digest(select: Select, source: str) -> str:
    digest = hashlib.sha256(source.encode("ascii"))
    code = getattr(select, "__code__", None)
    if code is not None:
        digest.update(code.co_code)
        digest.update(KIND_SEPARATOR.join(code.co_names).encode("utf-8"))
    return digest.hexdigest()[:PRODUCER_WIDTH]


def load_index(file_name: str, producer: str, files: IndexFiles) -> dict[str, Any] | None:
    try:
        saved = json.loads(files.read_text(file_name))
    except OSError, ValueError:
        return None
    if (
        not isinstance(saved, dict)
        or saved.get(PRODUCER) != producer
        or not isinstance(saved.get(OFFSET), int)
        or not isinstance(saved.get(LINES), list)
    ):
        return None
    return saved


def save_index(file_name: str, saved: dict[str, Any], files: IndexFiles) -> None:
    try:
        atomic_write.write(file_name, json.dumps(saved, separators=(",", ":")).encode("utf-8"), files)
    except OSError:
        return


def still_valid(saved: dict[str, Any], handle: BinaryIO, size: int) -> bool:
    offset = saved[OFFSET]
    if offset > size:
        return False
    if saved.get(HEAD) != fingerprint(handle, text_lines.FILE_START, min(CHECK_BYTES, offset)):
        return False
    tail_start = max(text_lines.FILE_START, offset - CHECK_BYTES)
    return saved.get(TAIL) == fingerprint(handle, tail_start, offset - tail_start)


def scan(handle: BinaryIO, start: int, select: Select, chunk_bytes: int = CHUNK_BYTES) -> tuple[list[Any], int]:
    handle.seek(start)
    entries: list[Any] = []
    position = start
    carry: bytes | None = None
    while True:
        chunk = handle.read(chunk_bytes)
        if not chunk:
            return entries, position
        data = chunk if carry is None else carry + chunk
        end = data.rfind(LF) + 1
        cursor = 0
        while cursor < end:
            line_end = data.index(LF, cursor) + 1
            entry = select(data[cursor:line_end], position + cursor)
            if entry is not None:
                entries.append(entry)
            cursor = line_end
        position += end
        carry = data[end:]


def needle_lines(data: bytes, end: int, firsts: tuple[bytes, ...]) -> dict[tuple[int, int], set[bytes]]:
    found: dict[tuple[int, int], set[bytes]] = {}
    for needle in firsts:
        hit = data.find(needle, 0, end)
        while hit != -1:
            line_start = data.rfind(LF, 0, hit) + 1
            line_end = data.index(LF, hit) + 1
            found.setdefault((line_start, line_end), set()).add(needle)
            hit = data.find(needle, line_end, end)
    return found


def rest_by_first(groups: Groups) -> dict[bytes, tuple[tuple[bytes, ...], ...]]:
    found: dict[bytes, list[tuple[bytes, ...]]] = {}
    for group in groups:
        if group:
            found.setdefault(group[0], []).append(group[1:])
    return {first: tuple(rests) for first, rests in found.items()}


def scan_needles(
    handle: BinaryIO, start: int, groups: Groups, select: Select, chunk_bytes: int = CHUNK_BYTES
) -> tuple[list[Any], int]:
    rests = rest_by_first(groups)
    firsts = tuple(sorted(rests))
    handle.seek(start)
    entries: list[Any] = []
    position = start
    carry: bytes | None = None
    while True:
        chunk = handle.read(chunk_bytes)
        if not chunk:
            return entries, position
        data = chunk if carry is None else carry + chunk
        end = data.rfind(LF) + 1
        for (line_start, line_end), hits in sorted(needle_lines(data, end, firsts).items()):
            line = data[line_start:line_end]
            if any(all(part in line for part in rest) for first in hits for rest in rests[first]):
                entry = select(line, position + line_start)
                if entry is not None:
                    entries.append(entry)
        position += end
        carry = data[end:]


def read_line(handle: BinaryIO, offset: object, limit: int) -> bytes | None:
    if not isinstance(offset, int) or isinstance(offset, bool) or offset < 0 or offset >= limit:
        return None
    if offset:
        handle.seek(offset - 1)
        if handle.read(1) != LF:
            return None
    handle.seek(offset)
    line = handle.readline()
    return line if line.endswith(LF) else None


@contextlib.contextmanager
def indexed(
    path: str | None,
    cache_root: str | None,
    kind: str,
    select: Select,
    groups: Groups | None = None,
    *,
    indexes: Indexes | Adapters,
) -> Iterator[tuple[BinaryIO, list[Any], int] | None]:
    if path is None:
        yield None
        return
    indexes = built(indexes, process_indexes)
    cache_root = cache_root or indexes.root
    with contextlib.ExitStack() as stack:
        try:
            handle, size, modified = stack.enter_context(indexes.files.opened(path))
        except OSError, TypeError:
            yield None
            return
        yield handle, *index_of(handle, (size, modified), path, cache_root, kind, select, groups, indexes)


def index_of(
    handle: BinaryIO,
    stamp: Stamp,
    path: str,
    cache_root: str | None,
    kind: str,
    select: Select,
    groups: Groups | None,
    indexes: Indexes,
) -> tuple[list[Any], int]:
    file_name = index_file(cache_root, path, kind) if cache_root else None
    saved = held_index(handle, file_name, stamp, select, indexes)
    extend_index(handle, saved, groups, select, file_name, indexes)
    if file_name:
        indexes.memo[file_name] = (stamp, saved)
    return saved[LINES], saved[OFFSET]


def held_index(
    handle: BinaryIO, file_name: str | None, stamp: Stamp, select: Select, indexes: Indexes
) -> dict[str, Any]:
    remembered = indexes.memo.get(file_name) if file_name else None
    if remembered is not None and remembered[0] == stamp:
        return remembered[1]
    producer = producer_digest(select, indexes.source)
    saved = load_index(file_name, producer, indexes.files) if file_name else None
    if saved is None or not still_valid(saved, handle, stamp[0]):
        return {PRODUCER: producer, OFFSET: text_lines.FILE_START, LINES: []}
    return saved


def extend_index(
    handle: BinaryIO,
    saved: dict[str, Any],
    groups: Groups | None,
    select: Select,
    file_name: str | None,
    indexes: Indexes,
) -> None:
    start = saved[OFFSET]
    if groups and all(group and group[0] for group in groups):
        found, reached = scan_needles(handle, start, groups, select, indexes.chunk_bytes)
    else:
        found, reached = scan(handle, start, select, indexes.chunk_bytes)
    if reached == start:
        return
    saved[LINES] = saved[LINES] + found
    saved[OFFSET] = reached
    saved[HEAD] = fingerprint(handle, text_lines.FILE_START, min(CHECK_BYTES, reached))
    tail_start = max(text_lines.FILE_START, reached - CHECK_BYTES)
    saved[TAIL] = fingerprint(handle, tail_start, reached - tail_start)
    if file_name:
        save_index(file_name, saved, indexes.files)


def offset_of_match(groups: Groups) -> Select:
    def select(line: bytes, offset: int) -> int | None:
        return offset if matches(line, groups) else None

    return select


def offset_and_ids(line: bytes, offset: int) -> list[object] | None:
    found = result_ids(line)
    return [offset, found] if found else None


def candidate_entries(
    path: str | None, needles: Needles, cache_root: str | None = None, *, indexes: Indexes | Adapters
) -> list[tuple[int, bytes]]:
    groups = as_groups(needles)
    with indexed(path, cache_root, needles_kind(groups), offset_of_match(groups), groups, indexes=indexes) as opened:
        if opened is None:
            return []
        handle, entries, limit = opened
        found = []
        for offset in entries:
            line = read_line(handle, offset, limit)
            if line is not None and matches(line, groups):
                found.append((offset, line))
        return found


def candidate_lines(
    path: str | None, needles: Needles, cache_root: str | None = None, *, indexes: Indexes | Adapters
) -> list[bytes]:
    return [line for _, line in candidate_entries(path, needles, cache_root, indexes=indexes)]


def result_entries(
    path: str | None, ids: Iterable[object], cache_root: str | None = None, *, indexes: Indexes | Adapters
) -> list[tuple[int, bytes]]:
    wanted = {tool_id for tool_id in ids if isinstance(tool_id, str) and tool_id.strip()}
    if not wanted:
        return []
    with indexed(path, cache_root, RESULTS_KIND, offset_and_ids, None, indexes=indexes) as opened:
        if opened is None:
            return []
        handle, entries, limit = opened
        found = []
        for entry in entries:
            if (
                not isinstance(entry, list)
                or len(entry) != RESULT_PAIR
                or not isinstance(entry[1], list)
                or not wanted.intersection(str(tool_id) for tool_id in entry[1])
            ):
                continue
            line = read_line(handle, entry[0], limit)
            if line is not None and wanted.intersection(result_ids(line)):
                found.append((entry[0], line))
        return found


def result_lines(
    path: str | None, ids: Iterable[object], cache_root: str | None = None, *, indexes: Indexes | Adapters
) -> list[bytes]:
    return [line for _, line in result_entries(path, ids, cache_root, indexes=indexes)]


def parsed(lines: Iterable[bytes]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for raw in lines:
        try:
            record = json.loads(raw.decode("utf-8", errors="replace"))
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


FIRST_IN_CHAIN = 0


def chain(path: str | None) -> list[str]:
    return [path] if path is not None else []


def chained_entries(
    path: str | None, needles: Needles, cache_root: str | None = None, *, indexes: Indexes | Adapters
) -> list[tuple[tuple[int, int], bytes]]:
    return [
        ((place, offset), raw)
        for place, transcript in enumerate(chain(path), FIRST_IN_CHAIN)
        for offset, raw in candidate_entries(transcript, needles, cache_root, indexes=indexes)
    ]


def candidate_records(
    path: str | None, needles: Needles, cache_root: str | None = None, *, indexes: Indexes | Adapters
) -> list[dict[str, Any]]:
    return [
        record
        for transcript in chain(path)
        for record in parsed(candidate_lines(transcript, needles, cache_root, indexes=indexes))
    ]


def result_records(
    path: str | None, ids: Iterable[object], cache_root: str | None = None, *, indexes: Indexes | Adapters
) -> list[dict[str, Any]]:
    return [
        record
        for transcript in chain(path)
        for record in parsed(result_lines(transcript, ids, cache_root, indexes=indexes))
    ]
