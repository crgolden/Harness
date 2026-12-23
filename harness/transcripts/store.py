import collections
import contextlib
import copy
import dataclasses
import enum
import hashlib
import os
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime
from typing import Any, BinaryIO, Protocol

from harness import ports
from harness.ports import ErrorRecorder, Statement, StoreError, Stores
from harness.shared import claude_code_protocol, claude_temp, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import columns, transcript_file

NO_ROW = 0
APPEND_BATCH_ROWS = 65536
PAGE_ROWS = 4096
CURSOR_ID = 1
NO_VALUES: tuple[Any, ...] = ()
UNBOUNDED_QUERY = "a transcript query names no column, which would read every line of the transcript"
UNSIZED_RECORDS = "records() answers only a query bounded by newest, since or tool_use_ids"
UNNARROWED_SINCE = (
    "since() with no boundary answers only a query the index narrows past the line type, which would read most of "
    "the transcript"
)
ROWID = "rowid"
LINES = "lines"
CALLS = "calls"
TIMESTAMP = "timestamp"
LINE_START = "line_start"
CURSOR_TABLE = "cursor"
COLUMN_JOIN = ", "
MARK = "?"
LINE_PREFIX = LINES + "."
CALL_PREFIX = CALLS + "."

ROW_FIELDS = tuple(field for field in dataclasses.fields(columns.Row) if field.name != CALLS)
KEPT_INPUT = "kept_input"
KEPT_PREFIX = "input_"
CALL_FIELDS = tuple(field for field in dataclasses.fields(columns.Call) if field.name != KEPT_INPUT)
KEPT_COLUMNS = tuple(KEPT_PREFIX + key for key in columns.KEPT_INPUT_KEYS)
LINE_COLUMNS = (ROWID, *(field.name for field in ROW_FIELDS))
STORED_LINE_COLUMNS = LINE_COLUMNS[1:]
CALL_COLUMNS = (*(field.name for field in CALL_FIELDS), *KEPT_COLUMNS)
STORED_CALL_COLUMNS = (LINE_START, *CALL_COLUMNS)
LINE_FLAGS = tuple(field.name for field in ROW_FIELDS if field.type is bool)
CALL_FLAGS = tuple(field.name for field in CALL_FIELDS if field.type is bool)
FIRST_CALL_COLUMN = len(LINE_COLUMNS)
TOOL_USE_ID, ROLE, *_ = CALL_COLUMNS

VERDICTS = "verdicts"
FOLDS = "folds"
START = "start"
LENGTH = "length"
NAME = "name"
NOTIFIED = "notified"
CURSOR_COLUMNS = ("id", "reached", "head", "tail", "request_at", "resending")
CURSOR_KEY, REACHED, *_ = CURSOR_COLUMNS
ROW_KEY_KIND = "INTEGER PRIMARY KEY"
WHOLE_NUMBER = "INTEGER NOT NULL"
OPTIONAL_TEXT = "TEXT"
REQUIRED_TEXT = "TEXT NOT NULL"
CURSOR_TYPES = (ROW_KEY_KIND, WHOLE_NUMBER, OPTIONAL_TEXT, OPTIONAL_TEXT, OPTIONAL_TEXT, WHOLE_NUMBER)
VERDICT_COLUMNS = ("judge", TOOL_USE_ID, "verdict")
JUDGE, *_ = VERDICT_COLUMNS
VERDICT_TYPES = (REQUIRED_TEXT, REQUIRED_TEXT, WHOLE_NUMBER)
VERDICT_KEY = VERDICT_COLUMNS[: len(VERDICT_COLUMNS) - 1]
CREATE_TABLE = "CREATE TABLE IF NOT EXISTS {table}({columns})"
CREATE_INDEX = "CREATE INDEX IF NOT EXISTS {table}_{column} ON {table}({column})"
TYPED_COLUMN = "{column} {kind}"
UNIQUE = "UNIQUE({columns})"
PRIMARY_KEY = "PRIMARY KEY({columns})"
ROWID_KEY = TYPED_COLUMN.format(column=ROWID, kind=ROW_KEY_KIND)


def typed(names: tuple[str, ...], kinds: tuple[str, ...]) -> list[str]:
    return [TYPED_COLUMN.format(column=column, kind=kind) for column, kind in zip(names, kinds, strict=True)]


def index(table: str, column: str) -> str:
    return CREATE_INDEX.format(table=table, column=column)


TYPE_COLUMN = "type"
SUBTYPE_COLUMN = "subtype"
ATTACHMENT_COLUMN = "attachment_type"
ORIGIN_COLUMN = "origin_kind"
OPERATION_COLUMN = "operation"
REASON_COLUMN = "operation_reason"
HOOK_EVENT_COLUMN = "hook_event"
LINE_INDEXED = (TYPE_COLUMN, ATTACHMENT_COLUMN, ORIGIN_COLUMN, HOOK_EVENT_COLUMN, *LINE_FLAGS, NOTIFIED)
CALL_INDEXED = (LINE_START, TOOL_USE_ID, NAME, *CALL_FLAGS)
SCHEMA: tuple[Statement, ...] = tuple(
    (text, NO_VALUES)
    for text in (
        CREATE_TABLE.format(
            table=LINES,
            columns=COLUMN_JOIN.join((ROWID_KEY, *STORED_LINE_COLUMNS, UNIQUE.format(columns=START))),
        ),
        *(index(LINES, column) for column in LINE_INDEXED),
        CREATE_TABLE.format(table=CALLS, columns=COLUMN_JOIN.join(STORED_CALL_COLUMNS)),
        *(index(CALLS, column) for column in CALL_INDEXED),
        CREATE_TABLE.format(table=CURSOR_TABLE, columns=COLUMN_JOIN.join(typed(CURSOR_COLUMNS, CURSOR_TYPES))),
        CREATE_TABLE.format(
            table=VERDICTS,
            columns=COLUMN_JOIN.join(
                (*typed(VERDICT_COLUMNS, VERDICT_TYPES), PRIMARY_KEY.format(columns=COLUMN_JOIN.join(VERDICT_KEY)))
            ),
        ),
    )
)
DELETE_ALL = "DELETE FROM {table}"
DROPPED: tuple[Statement, ...] = tuple(
    (DELETE_ALL.format(table=table), NO_VALUES) for table in (VERDICTS, CALLS, LINES, CURSOR_TABLE)
)
STORED_LAYOUT = (
    "SELECT tables.name, columns.name FROM sqlite_master AS tables, pragma_table_info(tables.name) AS columns"
    " WHERE tables.type = 'table' ORDER BY tables.name, columns.cid"
)
LAYOUT = (
    (LINES, LINE_COLUMNS),
    (CALLS, STORED_CALL_COLUMNS),
    (CURSOR_TABLE, CURSOR_COLUMNS),
    (VERDICTS, VERDICT_COLUMNS),
)
REMOVED_TABLES: tuple[Statement, ...] = tuple(
    ("DROP TABLE IF EXISTS " + table, NO_VALUES) for table in (FOLDS, VERDICTS, CALLS, LINES, CURSOR_TABLE)
)
INSERT = "{verb} INTO {table}({columns}) VALUES ({marks})"
PLAIN_INSERT = "INSERT"
KEEP_FIRST = "INSERT OR IGNORE"
KEEP_LAST = "INSERT OR REPLACE"
SELECT_WHERE = "SELECT {columns} FROM {table} WHERE {column} = ?"


def marks(count: int) -> str:
    return COLUMN_JOIN.join([MARK] * count)


def insert(table: str, stored: tuple[str, ...], verb: str = PLAIN_INSERT) -> str:
    return INSERT.format(verb=verb, table=table, columns=COLUMN_JOIN.join(stored), marks=marks(len(stored)))


def select_where(table: str, columns: tuple[str, ...], column: str) -> str:
    return SELECT_WHERE.format(columns=COLUMN_JOIN.join(columns), table=table, column=column)


SAVE_VERDICT = insert(VERDICTS, VERDICT_COLUMNS, KEEP_FIRST)
READ_VERDICTS = select_where(VERDICTS, VERDICT_COLUMNS[1:], JUDGE)
SAVE_CURSOR = insert(CURSOR_TABLE, CURSOR_COLUMNS, KEEP_LAST)
READ_CURSOR = select_where(CURSOR_TABLE, CURSOR_COLUMNS[1:], CURSOR_KEY)
READ_REACHED = select_where(CURSOR_TABLE, (REACHED,), CURSOR_KEY)
NEWEST = 1
PREVIOUS = NEWEST + 1
SELECTED = (
    f"SELECT {{line_columns}}, {{call_columns}} FROM ({{inner}}) AS chosen JOIN {LINES} ON {LINE_PREFIX}{ROWID} = "
    f"chosen.{ROWID} LEFT JOIN {CALLS} ON {CALL_PREFIX}{LINE_START} = {LINE_PREFIX}{START} ORDER BY "
    f"{LINE_PREFIX}{ROWID}"
)
INNER = f"SELECT {ROWID} FROM {LINES} WHERE {{conditions}} ORDER BY {ROWID} {{order}} LIMIT ?"
NEWEST_ORDER = "DESC"
OLDEST_ORDER = "ASC"
NO_LIMIT = -1
AND = " AND "
IN_CONDITION = "{column} IN ({marks})"
FLAG_CONDITION = f"{{column}} = {MARK}"
AFTER_CONDITION = f"{ROWID} > {MARK}"
BEFORE_CONDITION = f"{ROWID} < {MARK}"
SINCE_CONDITION = f"{TIMESTAMP} >= {MARK}"
FROM_OFFSET_CONDITION = f"{START} >= {MARK}"
UNTIL_OFFSET_CONDITION = f"{START} + {LENGTH} <= {MARK}"
NOTIFIED_CONDITIONS = {True: f"{NOTIFIED} IS NOT NULL", False: f"{NOTIFIED} IS NULL"}
CALL_EXISTS = f"EXISTS (SELECT 1 FROM {CALLS} WHERE {{conditions}})"
CALL_OF_LINE = f"{CALL_PREFIX}{LINE_START} = {LINE_PREFIX}{START}"
CALL_IN = CALL_PREFIX + IN_CONDITION
NAMED_PREFIX = "named."
CALL_NAMED = (
    f"{CALL_PREFIX}{TOOL_USE_ID} IN (SELECT {NAMED_PREFIX}{TOOL_USE_ID} FROM {CALLS} AS named WHERE {{matches}})"
)
NAME_IN = f"{NAMED_PREFIX}{NAME} IN ({{marks}})"
NAME_PREFIX = f"substr({NAMED_PREFIX}{NAME}, 1, ?) = ?"
CALL_FLAG = CALL_PREFIX + FLAG_CONDITION
EITHER = "({alternatives})"
ALTERNATIVE = "({conditions})"
ALWAYS = "1"
OR = " OR "
TYPES_FIELD = "types"
BROAD_TYPES = frozenset(
    {
        claude_code_protocol.USER,
        claude_code_protocol.ASSISTANT,
        claude_code_protocol.ATTACHMENT,
        claude_code_protocol.SYSTEM,
    }
)
LINE_SETS = (
    (TYPE_COLUMN, TYPES_FIELD),
    (SUBTYPE_COLUMN, "subtypes"),
    (ATTACHMENT_COLUMN, "attachment_types"),
    (ORIGIN_COLUMN, "origin_kinds"),
    (OPERATION_COLUMN, "operations"),
    (REASON_COLUMN, "operation_reasons"),
    (HOOK_EVENT_COLUMN, "hook_events"),
)
CALL_SETS = ((TOOL_USE_ID, "tool_use_ids"),)
SET_FIELDS = tuple(field for _, field in (*LINE_SETS, *CALL_SETS))


INSERT_LINE = insert(LINES, STORED_LINE_COLUMNS)
INSERT_CALL = insert(CALLS, STORED_CALL_COLUMNS)


@dataclasses.dataclass(frozen=True)
class Cursor:
    offset: int
    head: str | None
    tail: str | None
    request: columns.Request = columns.NO_REQUEST


@dataclasses.dataclass(frozen=True)
class Stored:
    rowid: int
    row: columns.Row


@dataclasses.dataclass(frozen=True)
class Query:
    types: frozenset[str] | None = None
    subtypes: frozenset[str] | None = None
    attachment_types: frozenset[str] | None = None
    origin_kinds: frozenset[str] | None = None
    operations: frozenset[str] | None = None
    operation_reasons: frozenset[str] | None = None
    hook_events: frozenset[str] | None = None
    tool_names: frozenset[str] | None = None
    tool_prefixes: frozenset[str] | None = None
    tool_use_ids: frozenset[str] | None = None
    is_meta: bool | None = None
    is_compact_summary: bool | None = None
    carries_result: bool | None = None
    has_text: bool | None = None
    surfaces_mid_turn: bool | None = None
    answers_question: bool | None = None
    says_on_rejection: bool | None = None
    opens_turn: bool | None = None
    requests_matrix: bool | None = None
    calls_advisor: bool | None = None
    unparsed: bool | None = None
    is_work: bool | None = None
    works_request: bool | None = None
    is_error: bool | None = None
    rejected: bool | None = None
    hook_refused: bool | None = None
    starts_task: bool | None = None
    starts_agent: bool | None = None
    has_notified: bool | None = None
    either: tuple[Query, ...] = ()
    since: datetime | None = None
    from_offset: int | None = None
    until_offset: int | None = None
    after: int = NO_ROW
    before: int | None = None
    newest: int | None = None
    oldest: int | None = None

    def picked_by_index(self, sets: Iterable[str]) -> bool:
        return (
            self.tool_names is not None
            or self.tool_prefixes is not None
            or any(getattr(self, field) is not None for field in sets)
            or any(getattr(self, flag) is True for flag in (*LINE_FLAGS, *CALL_FLAGS))
            or self.has_notified is True
        )

    def bounded(self) -> bool:
        return (
            self.sized()
            or self.picked_by_index(SET_FIELDS)
            or (bool(self.either) and all(alternative.bounded() for alternative in self.either))
        )

    def sized(self) -> bool:
        return (
            self.newest is not None
            or self.oldest is not None
            or self.tool_use_ids is not None
            or self.since is not None
            or self.from_offset is not None
        )

    def narrow(self) -> bool:
        return (
            self.sized()
            or (self.types is not None and self.types.isdisjoint(BROAD_TYPES))
            or self.picked_by_index(field for field in SET_FIELDS if field != TYPES_FIELD)
            or (bool(self.either) and all(alternative.narrow() for alternative in self.either))
        )


class StoreFiles(ports.OpenedFiles, ports.RealPaths, Protocol): ...


@dataclasses.dataclass(frozen=True)
class Transcripts:
    files: StoreFiles
    stores: Stores
    root: str
    record: ErrorRecorder
    chunk_bytes: int = transcript_file.CHUNK_BYTES
    batch_rows: int = APPEND_BATCH_ROWS
    page_rows: int = PAGE_ROWS


type Source = Transcripts | Adapters


def process_transcripts(adapters: Adapters) -> Transcripts:
    return Transcripts(
        files=adapters.files,
        stores=adapters.stores,
        root=claude_temp.index_stores_root_of(adapters),
        record=adapters.record,
    )


type Conditions = tuple[list[str], list[Any]]


def set_conditions(query: Query, sets: tuple[tuple[str, str], ...], template: str) -> Conditions:
    conditions: list[str] = []
    values: list[Any] = []
    for column, field in sets:
        allowed: frozenset[str] | None = getattr(query, field)
        if allowed is not None:
            conditions.append(template.format(column=column, marks=marks(len(allowed))))
            values.extend(sorted(allowed))
    return conditions, values


def flag_conditions(query: Query, flags: tuple[str, ...], template: str) -> Conditions:
    conditions: list[str] = []
    values: list[Any] = []
    for flag in flags:
        wanted: bool | None = getattr(query, flag)
        if wanted is not None:
            conditions.append(template.format(column=flag))
            values.append(wanted)
    return conditions, values


def named_condition(query: Query) -> Conditions:
    tests: list[str] = []
    values: list[Any] = []
    if query.tool_names is not None:
        tests.append(NAME_IN.format(marks=marks(len(query.tool_names))))
        values.extend(sorted(query.tool_names))
    for prefix in sorted(query.tool_prefixes or ()):
        tests.append(NAME_PREFIX)
        values.extend((len(prefix), prefix))
    if not tests:
        return [], []
    return [CALL_NAMED.format(matches=OR.join(tests))], values


def all_of(first: str, conditions: list[str]) -> str:
    return AND.join((first, *conditions))


def conditions_of(query: Query) -> Conditions:
    line_sets, line_set_values = set_conditions(query, LINE_SETS, IN_CONDITION)
    line_flags, line_flag_values = flag_conditions(query, LINE_FLAGS, FLAG_CONDITION)
    call_sets, call_set_values = set_conditions(query, CALL_SETS, CALL_IN)
    named, named_values = named_condition(query)
    call_flags, call_flag_values = flag_conditions(query, CALL_FLAGS, CALL_FLAG)
    conditions = line_sets + line_flags
    if query.has_notified is not None:
        conditions.append(NOTIFIED_CONDITIONS[query.has_notified])
    values = [*line_set_values, *line_flag_values]
    if call_sets or named or call_flags:
        conditions.append(CALL_EXISTS.format(conditions=all_of(CALL_OF_LINE, call_sets + named + call_flags)))
        values += [*call_set_values, *named_values, *call_flag_values]
    if query.either:
        alternatives = [conditions_of(alternative) for alternative in query.either]
        joined = OR.join(ALTERNATIVE.format(conditions=all_of(ALWAYS, held)) for held, _ in alternatives)
        conditions.append(EITHER.format(alternatives=joined))
        values += [value for _, held in alternatives for value in held]
    if query.before is not None:
        conditions.append(BEFORE_CONDITION)
        values.append(query.before)
    if query.since is not None:
        conditions.append(SINCE_CONDITION)
        values.append(query.since.astimezone(UTC).isoformat())
    if query.from_offset is not None:
        conditions.append(FROM_OFFSET_CONDITION)
        values.append(query.from_offset)
    if query.until_offset is not None:
        conditions.append(UNTIL_OFFSET_CONDITION)
        values.append(query.until_offset)
    return conditions, values


def row_limit(query: Query, page: int) -> int:
    if query.newest is not None:
        return query.newest
    if query.oldest is not None:
        return query.oldest
    return page


def selection(query: Query, page: int = NO_LIMIT) -> Statement:
    conditions, condition_values = conditions_of(query)
    values = [query.after, *condition_values, row_limit(query, page)]
    order = OLDEST_ORDER if query.newest is None else NEWEST_ORDER
    statement = SELECTED.format(
        line_columns=COLUMN_JOIN.join(LINE_PREFIX + column for column in LINE_COLUMNS),
        call_columns=COLUMN_JOIN.join(CALL_PREFIX + column for column in CALL_COLUMNS),
        inner=INNER.format(conditions=all_of(AFTER_CONDITION, conditions), order=order),
    )
    return statement, values


def paged(query: Query, reached: int, page_rows: int) -> Statement:
    return selection(copy.replace(query, after=reached), page_rows)


def newer_page(query: Query, before: int | None, page_rows: int) -> Statement:
    return selection(copy.replace(query, before=before, newest=page_rows))


def stored_value(value: Any) -> Any:
    return value.isoformat() if isinstance(value, datetime) else value


def line_values(row: columns.Row) -> tuple[Any, ...]:
    return tuple(stored_value(getattr(row, field.name)) for field in ROW_FIELDS)


def call_values(start: int, call: columns.Call) -> tuple[Any, ...]:
    kept = dict(call.kept_input)
    return (
        start,
        *(stored_value(getattr(call, field.name)) for field in CALL_FIELDS),
        *(kept.get(key) for key in columns.KEPT_INPUT_KEYS),
    )


def appended_statements(rows: Sequence[columns.Row], cursor: Cursor) -> list[Statement]:
    statements: list[Statement] = []
    for row in rows:
        statements.append((INSERT_LINE, line_values(row)))
        statements.extend((INSERT_CALL, call_values(row.start, call)) for call in row.calls)
    saved = (
        CURSOR_ID,
        cursor.offset,
        cursor.head,
        cursor.tail,
        stored_value(cursor.request.at),
        cursor.request.resending,
    )
    statements.append((SAVE_CURSOR, saved))
    return statements


def row_fields(named: dict[str, Any]) -> dict[str, Any]:
    fields = {field.name: named[field.name] for field in ROW_FIELDS}
    fields.update({flag: bool(fields[flag]) for flag in LINE_FLAGS})
    stamp = fields[TIMESTAMP]
    fields[TIMESTAMP] = None if stamp is None else datetime.fromisoformat(stamp)
    return fields


def call_of(named: dict[str, Any]) -> columns.Call:
    fields = {key: value for key, value in named.items() if key not in KEPT_COLUMNS}
    fields[KEPT_INPUT] = tuple(
        (key, named[KEPT_PREFIX + key]) for key in columns.KEPT_INPUT_KEYS if named[KEPT_PREFIX + key] is not None
    )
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
    return os.path.join(root, key + claude_temp.STORE_SUFFIX)


def cursor_at(handle: BinaryIO, reached: int, request: columns.Request = columns.NO_REQUEST) -> Cursor:
    resume = handle.tell()
    head, tail = transcript_file.head_print(handle, reached), transcript_file.tail_print(handle, reached)
    handle.seek(resume)
    return Cursor(reached, head, tail, request)


def saved_cursor_of(found: tuple[Any, ...]) -> Cursor:
    reached, head, tail, request_at, resending = found
    at = None if request_at is None else datetime.fromisoformat(request_at)
    return Cursor(reached, head, tail, columns.Request(at, bool(resending)))


def stored_layout(store: str, stores: Stores) -> dict[str, tuple[str, ...]]:
    layout: dict[str, list[str]] = collections.defaultdict(list)
    for table, column in stores.read(store, STORED_LAYOUT, NO_VALUES):
        layout[str(table)].append(str(column))
    return {table: tuple(names) for table, names in layout.items()}


def saved_cursor(store: str, stores: Stores) -> Cursor | None:
    layout = stored_layout(store, stores)
    if layout and layout != dict(LAYOUT):
        stores.write(store, REMOVED_TABLES)
        layout = {}
    if not layout:
        stores.write(store, SCHEMA)
        return None
    found = stores.read(store, READ_CURSOR, (CURSOR_ID,))
    return saved_cursor_of(found[0]) if found else None


def appended(handle: BinaryIO, held: Cursor, store: str, transcripts: Transcripts) -> None:
    pending: list[columns.Row] = []
    saved = [held.offset]
    request = [held.request]

    def select(line: bytes, offset: int) -> None:
        if not line.startswith(claude_code_protocol.BOOKKEEPING_LINE_STARTS):
            row, request[0] = columns.request_stamped(line, offset, request[0])
            pending.append(row)

    def flush(position: int) -> None:
        if pending or position != saved[0]:
            cursor = cursor_at(handle, position, request[0])
            transcripts.stores.write(store, appended_statements(pending, cursor))
            saved[0] = position
        pending.clear()

    def progress(position: int) -> None:
        if len(pending) >= transcripts.batch_rows:
            flush(position)

    _, reached = transcript_file.scan(handle, held.offset, select, transcripts.chunk_bytes, progress)
    flush(reached)


def indexed(handle: BinaryIO, size: int, store: str, transcripts: Transcripts) -> None:
    stores = transcripts.stores
    held = saved_cursor(store, stores)
    if held is not None and not transcript_file.still_holds(held.offset, held.head, held.tail, handle, size):
        stores.write(store, DROPPED)
        held = None
    if held is None:
        held = Cursor(text_lines.FILE_START, None, None)
        stores.write(store, appended_statements((), held))
    appended(handle, held, store, transcripts)


@dataclasses.dataclass(frozen=True)
class Held:
    handle: BinaryIO
    size: int
    store: str
    transcripts: Transcripts

    def read(self, statement: str, values: Sequence[Any]) -> list[tuple[Any, ...]]:
        return self.transcripts.stores.read(self.store, statement, values)


type Work[R] = Callable[[Held], R]


def rebuilt_once[R](held: Held, work: Work[R]) -> R:
    try:
        indexed(held.handle, held.size, held.store, held.transcripts)
        return work(held)
    except StoreError as error:
        if not error.corrupt:
            raise
    held.transcripts.stores.remove(held.store)
    indexed(held.handle, held.size, held.store, held.transcripts)
    return work(held)


class Missing(enum.Enum):
    TRANSCRIPT = enum.auto()


def under_lock[R](path: str | None, source: Source, work: Work[R], nothing: R) -> R | Missing | None:
    if path is None:
        return nothing
    transcripts = built(source, process_transcripts)
    store = store_file(transcripts.root, path, transcripts.files)
    try:
        with contextlib.ExitStack() as held:
            held.enter_context(transcripts.stores.locked(store))
            try:
                handle, size, _ = held.enter_context(transcript_file.opened_file(path, transcripts.files))
            except FileNotFoundError:
                return Missing.TRANSCRIPT
            return rebuilt_once(Held(handle, size, store, transcripts), work)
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


def boundary_row(handle: BinaryIO, store: str, boundary: Boundary, transcripts: Transcripts) -> Stored | None:
    remaining, before = boundary.nth, None
    searched = boundary.query
    while page := rebuilt(transcripts.stores.read(store, *newer_page(searched, before, transcripts.page_rows))):
        for stored in reversed(page):
            if boundary.accept(line_at(handle, stored.row)):
                remaining -= NEWEST
                if remaining < NEWEST:
                    return stored
        before = page[0].rowid
    return None


type Placed = tuple[Stored | None, bytes]


def stored_after(store: str, query: Query, after: int, transcripts: Transcripts) -> list[Stored]:
    if query.newest is not None or query.oldest is not None:
        return rebuilt(transcripts.stores.read(store, *selection(copy.replace(query, after=after))))
    found: list[Stored] = []
    while page := rebuilt(transcripts.stores.read(store, *paged(query, after, transcripts.page_rows))):
        found.extend(page)
        after = page[-1].rowid
    return found


def since_stored(
    path: str | None,
    boundary: Boundary | None,
    query: Query,
    *,
    transcripts: Source,
    include_partial: bool = False,
) -> list[Placed] | Missing | None:
    if not query.bounded():
        raise ValueError(UNBOUNDED_QUERY)
    if boundary is None and not query.narrow():
        raise ValueError(UNNARROWED_SINCE)

    def read(held: Held) -> list[Placed]:
        handle = held.handle
        found = None if boundary is None else boundary_row(handle, held.store, boundary, held.transcripts)
        lines: list[Placed] = [] if found is None else [(found, line_at(handle, found.row))]
        after = query.after if found is None else max(query.after, found.rowid)
        stored_lines = stored_after(held.store, query, after, held.transcripts)
        lines.extend((stored, line_at(handle, stored.row)) for stored in stored_lines)
        [(reached,)] = held.read(READ_REACHED, (CURSOR_ID,))
        if include_partial and reached < held.size:
            handle.seek(reached)
            lines.append((None, handle.read(held.size - reached)))
        return lines

    return under_lock(path, transcripts, read, [])


def since(
    path: str | None,
    boundary: Boundary | None,
    query: Query,
    *,
    transcripts: Source,
    include_partial: bool = False,
) -> list[bytes] | Missing | None:
    found = since_stored(path, boundary, query, transcripts=transcripts, include_partial=include_partial)
    return found if found is None or isinstance(found, Missing) else [line for _, line in found]


def indexed_rows(path: str | None, query: Query, *, transcripts: Source) -> list[Stored] | Missing | None:
    if not query.narrow():
        raise ValueError(UNNARROWED_SINCE)

    def read(held: Held) -> list[Stored]:
        return stored_after(held.store, query, NO_ROW, held.transcripts)

    return under_lock(path, transcripts, read, [])


COUNTED_CALLS = f"SELECT count(*) FROM {CALLS} JOIN {LINES} ON {CALL_OF_LINE} WHERE {{conditions}}"
COUNTED_AFTER = LINE_PREFIX + AFTER_CONDITION
UNFLAGGED_COUNT = "a call count names no call flag, which would count every call of the transcript"


def counted(path: str | None, lines: Query, calls: Conditions, *, transcripts: Source) -> int | Missing | None:
    line_conditions, line_values = conditions_of(lines)
    call_conditions, call_values = calls
    statement = COUNTED_CALLS.format(conditions=all_of(COUNTED_AFTER, line_conditions + call_conditions))
    values = [lines.after, *line_values, *call_values]

    def read(held: Held) -> int:
        [(found,)] = held.read(statement, values)
        return int(found)

    return under_lock(path, transcripts, read, 0)


def counted_calls(path: str | None, lines: Query, calls: Query, *, transcripts: Source) -> int | Missing | None:
    flagged = flag_conditions(calls, CALL_FLAGS, CALL_FLAG)
    if not flagged[1]:
        raise ValueError(UNFLAGGED_COUNT)
    return counted(path, lines, flagged, transcripts=transcripts)


USE_CONDITION = CALL_FLAG.format(column=ROLE)


def counted_uses(path: str | None, lines: Query, *, transcripts: Source) -> int | Missing | None:
    return counted(path, lines, ([USE_CONDITION], [columns.CallRole.USE.value]), transcripts=transcripts)


def judged(found: Sequence[tuple[Any, ...]]) -> dict[str, bool]:
    return {tool_use_id: bool(verdict) for tool_use_id, verdict in found}


def stored_verdicts(path: str | None, judge: str, *, transcripts: Source) -> dict[str, bool] | Missing | None:
    def read(held: Held) -> dict[str, bool]:
        return judged(held.read(READ_VERDICTS, (judge,)))

    return under_lock(path, transcripts, read, {})


def kept_verdicts(
    path: str | None, judge: str, verdicts: Mapping[str, bool], *, transcripts: Source
) -> dict[str, bool] | Missing | None:
    saved = [(SAVE_VERDICT, (judge, tool_use_id, verdict)) for tool_use_id, verdict in verdicts.items()]

    def write(held: Held) -> dict[str, bool]:
        held.transcripts.stores.write(held.store, saved)
        return judged(held.read(READ_VERDICTS, (judge,)))

    return under_lock(path, transcripts, write, dict(verdicts))


def records(path: str | None, query: Query, *, transcripts: Source) -> list[tuple[Stored, bytes]] | Missing | None:
    if not (query.bounded() and query.sized()):
        raise ValueError(UNSIZED_RECORDS)

    def read(held: Held) -> list[tuple[Stored, bytes]]:
        found = rebuilt(held.read(*selection(query)))
        return [(stored, line_at(held.handle, stored.row)) for stored in found]

    return under_lock(path, transcripts, read, [])
