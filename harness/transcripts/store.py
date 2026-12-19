import dataclasses
import hashlib
import json
import os
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any, BinaryIO, Protocol

from harness import ports
from harness.ports import ErrorRecorder, Statement, StoreError, Stores
from harness.shared import claude_code_protocol, claude_temp, json_fields, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import columns, transcript_file

STORE_SUFFIX = ".sqlite"
NO_ROW = 0
APPEND_BATCH_ROWS = 65536
FOLD_PAGE_ROWS = 4096
CURSOR_ID = 1
NO_VALUES: tuple[Any, ...] = ()
UNBOUNDED_QUERY = "a transcript query names no column, which would read every line of the transcript"
UNSIZED_RECORDS = "records() answers only a query bounded by newest or tool_use_ids; fold() reads the rest"
ROWID = "rowid"
LINES = "lines"
CALLS = "calls"
TIMESTAMP = "timestamp"
LINE_START = "line_start"
CURSOR_TABLE = "cursor"
COLUMN_JOIN = ", "
MARK = "?"
LINE_PREFIX = "lines."
CALL_PREFIX = "calls."

ROW_FIELDS = tuple(field for field in dataclasses.fields(columns.Row) if field.name != CALLS)
CALL_FIELDS = dataclasses.fields(columns.Call)
LINE_COLUMNS = (ROWID, *(field.name for field in ROW_FIELDS))
STORED_LINE_COLUMNS = LINE_COLUMNS[1:]
CALL_COLUMNS = tuple(field.name for field in CALL_FIELDS)
STORED_CALL_COLUMNS = (LINE_START, *CALL_COLUMNS)
LINE_FLAGS = tuple(field.name for field in ROW_FIELDS if field.type is bool)
CALL_FLAGS = tuple(field.name for field in CALL_FIELDS if field.type is bool)
FIRST_CALL_COLUMN = len(LINE_COLUMNS)
TOOL_USE_ID, ROLE = CALL_COLUMNS[:2]

SCHEMA: tuple[Statement, ...] = tuple(
    (text, NO_VALUES)
    for text in (
        "CREATE TABLE IF NOT EXISTS lines(rowid INTEGER PRIMARY KEY, "
        + COLUMN_JOIN.join(STORED_LINE_COLUMNS)
        + ", UNIQUE(start))",
        "CREATE INDEX IF NOT EXISTS lines_type ON lines(type)",
        "CREATE INDEX IF NOT EXISTS lines_attachment ON lines(attachment_type)",
        "CREATE INDEX IF NOT EXISTS lines_origin ON lines(origin_kind)",
        "CREATE TABLE IF NOT EXISTS calls(" + COLUMN_JOIN.join(STORED_CALL_COLUMNS) + ")",
        "CREATE INDEX IF NOT EXISTS calls_line ON calls(line_start)",
        "CREATE INDEX IF NOT EXISTS calls_id ON calls(tool_use_id)",
        "CREATE INDEX IF NOT EXISTS calls_name ON calls(name)",
        "CREATE TABLE IF NOT EXISTS cursor(id INTEGER PRIMARY KEY, reached INTEGER NOT NULL, head TEXT, tail TEXT,"
        " generation TEXT NOT NULL)",
        "CREATE TABLE IF NOT EXISTS folds(kind TEXT PRIMARY KEY, reached INTEGER NOT NULL, state TEXT NOT NULL)",
    )
)
DROPPED: tuple[Statement, ...] = tuple(
    (text, NO_VALUES) for text in ("DELETE FROM calls", "DELETE FROM lines", "DELETE FROM cursor", "DELETE FROM folds")
)
TABLES_PRESENT = "SELECT count(*) FROM sqlite_master WHERE type = 'table' AND name = ?"
INSERT = "INSERT INTO {table}({columns}) VALUES ({marks})"
SAVE_CURSOR = "INSERT OR REPLACE INTO cursor(id, reached, head, tail, generation) VALUES (?, ?, ?, ?, ?)"
READ_CURSOR = "SELECT reached, head, tail, generation FROM cursor WHERE id = ?"
READ_FOLD = "SELECT reached, state FROM folds WHERE kind = ?"
READ_REACHED = "SELECT reached FROM cursor WHERE id = ?"
NEWEST = 1
OLDER_FOLD_BOUNDARY = (
    "a fold restarts only at its newest boundary: a warm fold sees one newer boundary but cannot tell where an older "
    "nth one moved to"
)
UNKEPT_STATE = "the fold {kind} keeps a state JSON does not carry unchanged; fold only JSON-native values"
SAVE_FOLD = (
    "INSERT OR REPLACE INTO folds(kind, reached, state) SELECT ?, ?, ?"
    " WHERE EXISTS (SELECT 1 FROM cursor WHERE id = ? AND generation = ?)"
)
SELECTED = (
    "SELECT {line_columns}, {call_columns} FROM ({inner}) AS chosen JOIN lines ON lines.rowid = chosen.rowid"
    " LEFT JOIN calls ON calls.line_start = lines.start ORDER BY lines.rowid"
)
INNER = "SELECT rowid FROM lines WHERE rowid > ?{conditions} ORDER BY rowid {order} LIMIT ?"
NEWEST_ORDER = "DESC"
OLDEST_ORDER = "ASC"
NO_LIMIT = -1
IN_CONDITION = " AND {column} IN ({marks})"
FLAG_CONDITION = " AND {column} = ?"
BEFORE_CONDITION = " AND rowid < ?"
SINCE_CONDITION = " AND timestamp >= ?"
CALL_EXISTS = " AND EXISTS (SELECT 1 FROM calls WHERE calls.line_start = lines.start{conditions})"
CALL_IN = " AND calls.{column} IN ({marks})"
CALL_NAMED = " AND calls.tool_use_id IN (SELECT named.tool_use_id FROM calls AS named WHERE {matches})"
NAME_IN = "named.name IN ({marks})"
NAME_PREFIX = "substr(named.name, 1, ?) = ?"
CALL_FLAG = " AND calls.{column} = ?"
EITHER = " AND ({alternatives})"
ALTERNATIVE = "(1{conditions})"
OR = " OR "
LINE_SETS = (
    ("type", "types"),
    ("subtype", "subtypes"),
    ("attachment_type", "attachment_types"),
    ("origin_kind", "origin_kinds"),
    ("operation", "operations"),
    ("operation_reason", "operation_reasons"),
)
CALL_SETS = ((TOOL_USE_ID, "tool_use_ids"),)
NAMED_SET = "tool_names"


def marks(count: int) -> str:
    return COLUMN_JOIN.join([MARK] * count)


def insert(table: str, stored: tuple[str, ...]) -> str:
    return INSERT.format(table=table, columns=COLUMN_JOIN.join(stored), marks=marks(len(stored)))


INSERT_LINE = insert(LINES, STORED_LINE_COLUMNS)
INSERT_CALL = insert(CALLS, STORED_CALL_COLUMNS)


@dataclasses.dataclass(frozen=True)
class Cursor:
    offset: int
    head: str | None
    tail: str | None
    generation: str


@dataclasses.dataclass(frozen=True)
class Stored:
    rowid: int
    row: columns.Row


type Step[S] = Callable[[S, Stored, bytes], S]


@dataclasses.dataclass(frozen=True)
class Query:
    types: frozenset[str] | None = None
    subtypes: frozenset[str] | None = None
    attachment_types: frozenset[str] | None = None
    origin_kinds: frozenset[str] | None = None
    operations: frozenset[str] | None = None
    operation_reasons: frozenset[str] | None = None
    tool_names: frozenset[str] | None = None
    tool_prefixes: frozenset[str] | None = None
    tool_use_ids: frozenset[str] | None = None
    is_meta: bool | None = None
    is_compact_summary: bool | None = None
    has_tool_use_result: bool | None = None
    has_text: bool | None = None
    is_error: bool | None = None
    either: tuple["Query", ...] = ()
    since: datetime | None = None
    after: int = NO_ROW
    before: int | None = None
    newest: int | None = None

    def bounded(self) -> bool:
        named = (field for _, field in (*LINE_SETS, *CALL_SETS))
        return (
            self.newest is not None
            or self.since is not None
            or self.tool_names is not None
            or self.tool_prefixes is not None
            or any(getattr(self, field) is not None for field in named)
            or any(getattr(self, flag) is True for flag in (*LINE_FLAGS, *CALL_FLAGS))
            or (bool(self.either) and all(alternative.bounded() for alternative in self.either))
        )

    def sized(self) -> bool:
        return self.newest is not None or self.tool_use_ids is not None or self.since is not None


class StoreFiles(ports.OpenedFiles, ports.RealPaths, Protocol): ...


def new_generation() -> str:
    return uuid.uuid4().hex


@dataclasses.dataclass(frozen=True)
class Transcripts:
    files: StoreFiles
    stores: Stores
    root: str
    record: ErrorRecorder
    chunk_bytes: int = transcript_file.CHUNK_BYTES
    batch_rows: int = APPEND_BATCH_ROWS
    page_rows: int = FOLD_PAGE_ROWS
    generation: Callable[[], str] = new_generation


def process_transcripts(adapters: Adapters) -> Transcripts:
    return Transcripts(
        files=adapters.files,
        stores=adapters.stores,
        root=claude_temp.transcript_store_root_of(adapters),
        record=adapters.record,
    )


def set_conditions(query: Query, sets: tuple[tuple[str, str], ...], template: str) -> tuple[str, list[Any]]:
    conditions, values = "", []
    for column, field in sets:
        allowed: frozenset[str] | None = getattr(query, field)
        if allowed is not None:
            conditions += template.format(column=column, marks=marks(len(allowed)))
            values.extend(sorted(allowed))
    return conditions, values


def flag_conditions(query: Query, flags: tuple[str, ...], template: str) -> tuple[str, list[Any]]:
    conditions, values = "", []
    for flag in flags:
        wanted: bool | None = getattr(query, flag)
        if wanted is not None:
            conditions += template.format(column=flag)
            values.append(wanted)
    return conditions, values


def named_condition(query: Query) -> tuple[str, list[Any]]:
    tests: list[str] = []
    values: list[Any] = []
    if query.tool_names is not None:
        tests.append(NAME_IN.format(marks=marks(len(query.tool_names))))
        values.extend(sorted(query.tool_names))
    for prefix in sorted(query.tool_prefixes or ()):
        tests.append(NAME_PREFIX)
        values.extend((len(prefix), prefix))
    if not tests:
        return "", []
    return CALL_NAMED.format(matches=OR.join(tests)), values


def conditions_of(query: Query) -> tuple[str, list[Any]]:
    line_sets, line_set_values = set_conditions(query, LINE_SETS, IN_CONDITION)
    line_flags, line_flag_values = flag_conditions(query, LINE_FLAGS, FLAG_CONDITION)
    call_sets, call_set_values = set_conditions(query, CALL_SETS, CALL_IN)
    named, named_values = named_condition(query)
    call_flags, call_flag_values = flag_conditions(query, CALL_FLAGS, CALL_FLAG)
    conditions = line_sets + line_flags
    values = [*line_set_values, *line_flag_values]
    if call_sets or named or call_flags:
        conditions += CALL_EXISTS.format(conditions=call_sets + named + call_flags)
        values += [*call_set_values, *named_values, *call_flag_values]
    if query.either:
        alternatives = [conditions_of(alternative) for alternative in query.either]
        joined = OR.join(ALTERNATIVE.format(conditions=text) for text, _ in alternatives)
        conditions += EITHER.format(alternatives=joined)
        values += [value for _, held in alternatives for value in held]
    if query.before is not None:
        conditions += BEFORE_CONDITION
        values.append(query.before)
    if query.since is not None:
        conditions += SINCE_CONDITION
        values.append(query.since.astimezone(UTC).isoformat())
    return conditions, values


def selection(query: Query, page: int = NO_LIMIT) -> Statement:
    conditions, condition_values = conditions_of(query)
    limit = page if query.newest is None else query.newest
    values = [query.after, *condition_values, limit]
    order = OLDEST_ORDER if query.newest is None else NEWEST_ORDER
    statement = SELECTED.format(
        line_columns=COLUMN_JOIN.join(LINE_PREFIX + column for column in LINE_COLUMNS),
        call_columns=COLUMN_JOIN.join(CALL_PREFIX + column for column in CALL_COLUMNS),
        inner=INNER.format(conditions=conditions, order=order),
    )
    return statement, values


def paged(query: Query, reached: int, page_rows: int) -> Statement:
    return selection(dataclasses.replace(query, after=reached), page_rows)


def newer_page(query: Query, before: int | None, page_rows: int) -> Statement:
    return selection(dataclasses.replace(query, before=before, newest=page_rows))


def stored_value(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def line_values(row: columns.Row) -> tuple[Any, ...]:
    return tuple(stored_value(getattr(row, field.name)) for field in ROW_FIELDS)


def call_values(start: int, call: columns.Call) -> tuple[Any, ...]:
    return (start, *(stored_value(getattr(call, field.name)) for field in CALL_FIELDS))


def appended_statements(rows: Sequence[columns.Row], cursor: Cursor) -> list[Statement]:
    statements: list[Statement] = []
    for row in rows:
        statements.append((INSERT_LINE, line_values(row)))
        statements.extend((INSERT_CALL, call_values(row.start, call)) for call in row.calls)
    statements.append((SAVE_CURSOR, (CURSOR_ID, cursor.offset, cursor.head, cursor.tail, cursor.generation)))
    return statements


def row_fields(named: dict[str, Any]) -> dict[str, Any]:
    fields = {field.name: named[field.name] for field in ROW_FIELDS}
    fields.update({flag: bool(fields[flag]) for flag in LINE_FLAGS})
    stamp = fields[TIMESTAMP]
    fields[TIMESTAMP] = None if stamp is None else datetime.fromisoformat(stamp)
    return fields


def call_of(named: dict[str, Any]) -> columns.Call:
    fields = dict(named)
    fields[ROLE] = columns.CallRole(fields[ROLE])
    fields.update({flag: bool(fields[flag]) for flag in CALL_FLAGS})
    return columns.Call(**fields)


def rebuilt(raw: Sequence[tuple[Any, ...]]) -> list[Stored]:
    held: dict[int, tuple[dict[str, Any], list[columns.Call]]] = {}
    for line in raw:
        named = dict(zip(LINE_COLUMNS, line[:FIRST_CALL_COLUMN], strict=True))
        call = dict(zip(CALL_COLUMNS, line[FIRST_CALL_COLUMN:], strict=True))
        _, calls = held.setdefault(named[ROWID], (named, []))
        if call[TOOL_USE_ID] is not None:
            calls.append(call_of(call))
    return [
        Stored(named[ROWID], columns.Row(**row_fields(named), calls=tuple(calls))) for named, calls in held.values()
    ]


def store_file(root: str, path: str, files: ports.RealPaths) -> str:
    identity = transcript_file.transcript_identity(path, files)
    key = hashlib.sha256(identity.encode(text_lines.UTF8)).hexdigest()
    return os.path.join(root, key + STORE_SUFFIX)


def cursor_at(handle: BinaryIO, reached: int, generation: str) -> Cursor:
    resume = handle.tell()
    head, tail = transcript_file.head_print(handle, reached), transcript_file.tail_print(handle, reached)
    handle.seek(resume)
    return Cursor(reached, head, tail, generation)


def saved_cursor(store: str, stores: Stores) -> Cursor | None:
    [(present,)] = stores.read(store, TABLES_PRESENT, (CURSOR_TABLE,))
    if not present:
        stores.write(store, SCHEMA)
        return None
    found = stores.read(store, READ_CURSOR, (CURSOR_ID,))
    return Cursor(*found[0]) if found else None


def appended(handle: BinaryIO, held: Cursor, store: str, transcripts: Transcripts) -> None:
    pending: list[columns.Row] = []
    saved = [held.offset]

    def select(line: bytes, offset: int) -> None:
        if not line.startswith(claude_code_protocol.BOOKKEEPING_LINE_STARTS):
            pending.append(columns.row_of(line, offset))

    def flush(position: int) -> None:
        if pending or position != saved[0]:
            transcripts.stores.write(
                store, appended_statements(pending, cursor_at(handle, position, held.generation))
            )
            saved[0] = position
        pending.clear()

    def progress(position: int) -> None:
        if len(pending) >= transcripts.batch_rows:
            flush(position)

    _, reached = transcript_file.scan(handle, held.offset, select, transcripts.chunk_bytes, progress)
    flush(reached)


def indexed(handle: BinaryIO, size: int, store: str, transcripts: Transcripts) -> str:
    stores = transcripts.stores
    held = saved_cursor(store, stores)
    if held is not None and not transcript_file.still_holds(held.offset, held.head, held.tail, handle, size):
        stores.write(store, DROPPED)
        held = None
    if held is None:
        held = Cursor(text_lines.FILE_START, None, None, transcripts.generation())
        stores.write(store, appended_statements((), held))
    appended(handle, held, store, transcripts)
    return held.generation


type Work[R] = Callable[[BinaryIO, int, str, str], R]


def rebuilt_once[R](handle: BinaryIO, size: int, store: str, transcripts: Transcripts, work: Work[R]) -> R:
    try:
        return work(handle, size, store, indexed(handle, size, store, transcripts))
    except StoreError as error:
        if not error.corrupt:
            raise
    transcripts.stores.remove(store)
    return work(handle, size, store, indexed(handle, size, store, transcripts))


def under_lock[R](path: str, transcripts: Transcripts, work: Work[R]) -> R | None:
    store = store_file(transcripts.root, path, transcripts.files)
    try:
        with (
            transcripts.stores.locked(store),
            transcript_file.opened_file(path, transcripts.files) as (handle, size, _),
        ):
            return rebuilt_once(handle, size, store, transcripts, work)
    except OSError as error:
        transcripts.record(error)
        return None


def line_at(handle: BinaryIO, row: columns.Row) -> bytes:
    handle.seek(row.start)
    return handle.read(row.length)


@dataclasses.dataclass(frozen=True)
class Boundary:
    query: Query
    accept: Callable[[bytes], bool]
    nth: int = NEWEST


class FoldStateError(ValueError):
    pass


def kept_state(kind: str, state: Any) -> str:
    try:
        text = json.dumps(state, separators=json_fields.COMPACT_SEPARATORS)
    except TypeError as error:
        raise FoldStateError(UNKEPT_STATE.format(kind=kind)) from error
    if json.loads(text) != state:
        raise FoldStateError(UNKEPT_STATE.format(kind=kind))
    return text


def boundary_row(
    handle: BinaryIO, store: str, boundary: Boundary, transcripts: Transcripts, after: int = NO_ROW
) -> Stored | None:
    remaining, before = boundary.nth, None
    searched = dataclasses.replace(boundary.query, after=after)
    while page := rebuilt(transcripts.stores.read(store, *newer_page(searched, before, transcripts.page_rows))):
        for stored in reversed(page):
            if boundary.accept(line_at(handle, stored.row)):
                remaining -= NEWEST
                if remaining < NEWEST:
                    return stored
        before = page[0].rowid
    return None


def since(
    path: str | None,
    boundary: Boundary,
    query: Query,
    *,
    transcripts: Transcripts | Adapters,
    include_partial: bool = False,
) -> list[bytes] | None:
    if not query.bounded():
        raise ValueError(UNBOUNDED_QUERY)
    if path is None:
        return []
    transcripts = built(transcripts, process_transcripts)

    def read(handle: BinaryIO, size: int, store: str, _generation: str) -> list[bytes]:
        found = boundary_row(handle, store, boundary, transcripts)
        lines = [] if found is None else [line_at(handle, found.row)]
        after = NO_ROW if found is None else found.rowid
        while page := rebuilt(transcripts.stores.read(store, *paged(query, after, transcripts.page_rows))):
            lines.extend(line_at(handle, stored.row) for stored in page)
            after = page[-1].rowid
        [(reached,)] = transcripts.stores.read(store, READ_REACHED, (CURSOR_ID,))
        if include_partial and reached < size:
            handle.seek(reached)
            lines.append(handle.read(size - reached))
        return lines

    return under_lock(path, transcripts, read)


def records(
    path: str | None, query: Query, *, transcripts: Transcripts | Adapters
) -> list[tuple[Stored, bytes]] | None:
    if not (query.bounded() and query.sized()):
        raise ValueError(UNSIZED_RECORDS)
    if path is None:
        return []
    transcripts = built(transcripts, process_transcripts)

    def read(handle: BinaryIO, _size: int, store: str, _generation: str) -> list[tuple[Stored, bytes]]:
        found = rebuilt(transcripts.stores.read(store, *selection(query)))
        return [(stored, line_at(handle, stored.row)) for stored in found]

    return under_lock(path, transcripts, read)


def fold[S](
    path: str | None,
    kind: str,
    query: Query,
    initial: Callable[[], S],
    step: Step[S],
    *,
    transcripts: Transcripts | Adapters,
    boundary: Boundary | None = None,
) -> S | None:
    if not query.bounded():
        raise ValueError(UNBOUNDED_QUERY)
    if boundary is not None and boundary.nth != NEWEST:
        raise ValueError(OLDER_FOLD_BOUNDARY)
    if path is None:
        return initial()
    transcripts = built(transcripts, process_transcripts)
    stores = transcripts.stores

    def started(handle: BinaryIO, store: str, after: int = NO_ROW) -> int | None:
        found = None if boundary is None else boundary_row(handle, store, boundary, transcripts, after)
        return None if found is None else found.rowid - NEWEST

    def resumed(handle: BinaryIO, store: str) -> tuple[int, Any, bool]:
        saved = stores.read(store, READ_FOLD, (kind,))
        if saved:
            [(reached, text)] = saved
            restart = started(handle, store, reached)
            if restart is not None:
                return restart, initial(), False
            try:
                return reached, json.loads(text), True
            except ValueError:
                pass
        restart = started(handle, store)
        return NO_ROW if restart is None else restart, initial(), False

    def folded(handle: BinaryIO, _size: int, store: str, generation: str) -> S:
        reached, state, warm = resumed(handle, store)
        saved = warm
        start = reached
        while page := rebuilt(stores.read(store, *paged(query, reached, transcripts.page_rows))):
            for stored in page:
                state = step(state, stored, line_at(handle, stored.row))
            reached = page[-1].rowid
        if reached != start or not saved:
            text = kept_state(kind, state)
            stores.write(store, ((SAVE_FOLD, (kind, reached, text, CURSOR_ID, generation)),))
        return state

    return under_lock(path, transcripts, folded)
