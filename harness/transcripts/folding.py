import json
from collections.abc import Callable, Iterable
from typing import Any

from harness.shared import claude_code_protocol, text_lines
from harness.shared.adapter_set import Adapters
from harness.transcripts import store

type Record = dict[str, Any]
type Needles = Iterable[bytes | tuple[bytes, ...]]
type Groups = tuple[tuple[bytes, ...], ...]
type LineStep[S] = Callable[[S, bytes, int], S]
type RecordStep[S] = Callable[[S, Record], S]

BOUNDARY_LINE = 0
FIRST_KIND = "first"
FIRST_STAMPED_KIND = "stamped record"
KIND_SEPARATOR = "\0"
STAMPED = store.Query(
    types=frozenset(
        {
            claude_code_protocol.USER,
            claude_code_protocol.ASSISTANT,
            claude_code_protocol.SYSTEM,
            claude_code_protocol.ATTACHMENT,
        }
    )
)


def as_groups(needles: Needles) -> Groups:
    return tuple((needle,) if isinstance(needle, bytes) else tuple(needle) for needle in needles)


def matches(line: bytes, groups: Groups) -> bool:
    return any(all(part in line for part in group) for group in groups)


def parsed_record(line: bytes) -> Record | None:
    try:
        record = json.loads(line.decode(text_lines.UTF8, errors=text_lines.REPLACE))
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def boundary_of(
    query: store.Query, needles: Needles, starts: Callable[[bytes], bool], nth: int = store.NEWEST
) -> store.Boundary:
    groups = as_groups(needles)
    return store.Boundary(query, lambda line: matches(line, groups) and starts(line), nth)


def record_boundary(query: store.Query, accept: Callable[[Record], bool], nth: int = store.NEWEST) -> store.Boundary:
    def accepted(line: bytes) -> bool:
        record = parsed_record(line)
        return record is not None and accept(record)

    return store.Boundary(query, accepted, nth)


def fold_lines[S](
    path: str | None,
    kind: str,
    query: store.Query,
    initial: Callable[[], S],
    step: LineStep[S],
    *,
    transcripts: store.Transcripts | Adapters,
    groups: Groups | None = None,
    boundary: store.Boundary | None = None,
) -> S | None:
    def stored_step(state: S, stored: store.Stored, line: bytes) -> S:
        if groups is not None and not matches(line, groups):
            return state
        return step(state, line, stored.row.start)

    return store.fold(path, kind, query, initial, stored_step, transcripts=transcripts, boundary=boundary)


def fold[S](
    path: str | None,
    kind: str,
    query: store.Query,
    needles: Needles,
    initial: Callable[[], S],
    step: RecordStep[S],
    *,
    transcripts: store.Transcripts | Adapters,
    boundary: store.Boundary | None = None,
) -> S | None:
    def line_step(state: S, line: bytes, _offset: int) -> S:
        record = parsed_record(line)
        return state if record is None else step(state, record)

    return fold_lines(
        path, kind, query, initial, line_step, transcripts=transcripts, groups=as_groups(needles) or None, boundary=boundary
    )


def fold_with(query: store.Query) -> Callable[[Adapters], Callable[..., Any]]:
    def made(adapters: Adapters) -> Callable[..., Any]:
        def folded(
            path: str,
            kind: str,
            needles: Needles,
            initial: Callable[[], Any],
            step: RecordStep[Any],
            boundary: store.Boundary | None = None,
        ) -> Any:
            found = fold(path, kind, query, needles, initial, step, transcripts=adapters, boundary=boundary)
            return initial() if found is None else found

        return folded

    return made


def fold_lines_with(query: store.Query) -> Callable[[Adapters], Callable[..., Any]]:
    def made(adapters: Adapters) -> Callable[..., Any]:
        def folded(
            path: str, kind: str, initial: Callable[[], Any], step: LineStep[Any], groups: Groups | None = None
        ) -> Any:
            found = fold_lines(path, kind, query, initial, step, transcripts=adapters, groups=groups)
            return initial() if found is None else found

        return folded

    return made


def records_since(
    path: str | None,
    boundary: store.Boundary,
    query: store.Query,
    is_boundary: Callable[[Record], bool],
    record_needles: Needles,
    *,
    transcripts: store.Transcripts | Adapters,
) -> list[Record] | None:
    lines = store.since(path, boundary, query, transcripts=transcripts)
    if lines is None:
        return None
    wanted = as_groups(record_needles)
    found: list[Record] = []
    for index, line in enumerate(lines):
        record = parsed_record(line) if matches(line, wanted) else None
        if record is not None and not (index == BOUNDARY_LINE and is_boundary(record)):
            found.append(record)
    return found


def first_record(
    path: str | None,
    kind: str,
    query: store.Query,
    accept: Callable[[Record], bool],
    *,
    transcripts: store.Transcripts | Adapters,
) -> Record | None:
    def step(found: Record | None, _stored: store.Stored, line: bytes) -> Record | None:
        if found is not None:
            return found
        record = parsed_record(line)
        return record if record is not None and accept(record) else None

    def nothing() -> Record | None:
        return None

    return store.fold(path, FIRST_KIND + KIND_SEPARATOR + kind, query, nothing, step, transcripts=transcripts)


def result_records(
    path: str | None, ids: Iterable[object], *, transcripts: store.Transcripts | Adapters
) -> list[Record]:
    wanted = frozenset(found for found in ids if isinstance(found, str))
    if path is None or not wanted:
        return []
    query = store.Query(types=frozenset({claude_code_protocol.USER}), tool_use_ids=wanted)
    return parsed_records(store.records(path, query, transcripts=transcripts))


def parsed_records(found: Iterable[tuple[Any, bytes]] | None) -> list[Record]:
    return [record for _, line in found or () if (record := parsed_record(line)) is not None]


def has_timestamp(record: Record) -> bool:
    return isinstance(record.get(claude_code_protocol.TIMESTAMP), str)


def first_stamped_record(path: str | None, *, transcripts: store.Transcripts | Adapters) -> Record | None:
    return first_record(path, FIRST_STAMPED_KIND, STAMPED, has_timestamp, transcripts=transcripts)
