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
from harness.hooks import checkpoints
from harness.shared import claude_code_protocol, claude_temp, json_fields, text_lines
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
NEWEST = 1
PRODUCER = "producer"
OFFSET = "offset"
LINES = "lines"
HEAD = "head"
TAIL = "tail"
LF_LENGTH = len(LF)
DATA_START = 0
NOT_FOUND = -1
NO_BYTES = 0
REPLACING_DECODE = "replace"
SOURCE_ENCODING = "ascii"
CODE_ATTRIBUTE = "__code__"
RE_RESULT_ID = re.compile(re.escape(json.dumps(claude_code_protocol.TOOL_USE_ID).encode()) + rb': ?"([^"\\]+)"')


class IndexFiles(ports.ReplacedFiles, ports.OpenedFiles, ports.RealPaths, checkpoints.CheckpointFiles, Protocol): ...


@dataclasses.dataclass(frozen=True)
class Indexes:
    files: IndexFiles
    source: str
    memo: dict[str, tuple[Stamp, dict[str, Any]]]
    root: str | None
    chunk_bytes: int = CHUNK_BYTES


INDEX_MEMOS: dict[int, tuple[IndexFiles, dict[str, tuple[Stamp, dict[str, Any]]]]] = {}


def files_memo(files: IndexFiles) -> dict[str, tuple[Stamp, dict[str, Any]]]:
    held_files, held_memo = INDEX_MEMOS.get(id(files), (None, None))
    if held_files is files and held_memo is not None:
        return held_memo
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


def fingerprint(handle: BinaryIO, start: int, length: int) -> str | None:
    if start < text_lines.FILE_START or length <= NO_BYTES:
        return None
    handle.seek(start)
    return hashlib.sha256(handle.read(length)).hexdigest()


def producer_digest(select: Select, source: str) -> str:
    digest = hashlib.sha256(source.encode(SOURCE_ENCODING))
    code = getattr(select, CODE_ATTRIBUTE, None)
    if code is not None:
        digest.update(code.co_code)
        digest.update(KIND_SEPARATOR.join(code.co_names).encode(text_lines.UTF8))
    return digest.hexdigest()[:PRODUCER_WIDTH]


def load_index(file_name: str, producer: str, files: IndexFiles, handle: BinaryIO, size: int) -> dict[str, Any] | None:
    def accept(text: str) -> dict[str, Any] | None:
        try:
            saved = json.loads(text)
        except ValueError:
            return None
        if (
            not isinstance(saved, dict)
            or saved.get(PRODUCER) != producer
            or not isinstance(saved.get(OFFSET), int)
            or not isinstance(saved.get(LINES), list)
            or not still_valid(saved, handle, size)
        ):
            return None
        return saved

    return checkpoints.newest(file_name, files, files.read_text, accept)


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
        end = data.rfind(LF) + LF_LENGTH
        cursor = DATA_START
        while cursor < end:
            line_end = data.index(LF, cursor) + LF_LENGTH
            entry = select(data[cursor:line_end], position + cursor)
            if entry is not None:
                entries.append(entry)
            cursor = line_end
        position += end
        carry = data[end:]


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
        end = data.rfind(LF) + LF_LENGTH
        for (line_start, line_end), hits in sorted(needle_lines(data, end, firsts).items()):
            line = data[line_start:line_end]
            if any(all(part in line for part in rest) for first in hits for rest in rests[first]):
                entry = select(line, position + line_start)
                if entry is not None:
                    entries.append(entry)
        position += end
        carry = data[end:]


def last_line(
    handle: BinaryIO,
    size: int,
    groups: Groups,
    accept: Callable[[bytes], bool],
    chunk_bytes: int = CHUNK_BYTES,
    nth: int = NEWEST,
) -> int | None:
    rests = rest_by_first(groups)
    firsts = tuple(sorted(rests))
    position = size
    carry = b""
    remaining = nth
    while position > text_lines.FILE_START:
        start = max(text_lines.FILE_START, position - chunk_bytes)
        handle.seek(start)
        data = handle.read(position - start) + carry
        head = data.find(LF) + LF_LENGTH if start > text_lines.FILE_START else text_lines.FILE_START
        if start > text_lines.FILE_START and head == text_lines.FILE_START:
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
    file_name = index_file(cache_root, path, kind, indexes.files) if cache_root else None
    saved = held_index(handle, file_name, stamp, select, indexes)
    extend_index(handle, saved, groups, select, file_name, indexes)
    if file_name:
        indexes.memo[file_name] = (stamp, saved)
    return saved[LINES], saved[OFFSET]


def held_index(
    handle: BinaryIO, file_name: str | None, stamp: Stamp, select: Select, indexes: Indexes
) -> dict[str, Any]:
    remembered = indexes.memo.get(file_name) if file_name else None
    if remembered is not None:
        remembered_stamp, remembered_index = remembered
        if remembered_stamp == stamp:
            return remembered_index
    producer = producer_digest(select, indexes.source)
    size, _ = stamp
    saved = load_index(file_name, producer, indexes.files, handle, size) if file_name else None
    if saved is None:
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
    if groups and all(leads(group) for group in groups):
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


def indexed_entries(
    path: str | None, groups: Groups, cache_root: str | None = None, *, indexes: Indexes | Adapters
) -> tuple[list[tuple[int, bytes]], int] | None:
    with indexed(path, cache_root, needles_kind(groups), offset_of_match(groups), groups, indexes=indexes) as opened:
        if opened is None:
            return None
        handle, entries, limit = opened
        found = []
        for offset in entries:
            line = read_line(handle, offset, limit)
            if line is not None and matches(line, groups):
                found.append((offset, line))
        return found, limit


def candidate_entries(
    path: str | None, needles: Needles, cache_root: str | None = None, *, indexes: Indexes | Adapters
) -> list[tuple[int, bytes]]:
    found = indexed_entries(path, as_groups(needles), cache_root, indexes=indexes)
    if found is None:
        return []
    entries, _ = found
    return entries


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


def parsed(lines: Iterable[bytes]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for raw in lines:
        try:
            record = json.loads(raw.decode(text_lines.UTF8, errors=REPLACING_DECODE))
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
