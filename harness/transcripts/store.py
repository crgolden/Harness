import contextlib
import copy
import dataclasses
import enum
import functools
import heapq
import itertools
import json
import os
import threading
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from datetime import datetime
from typing import Any, BinaryIO, NamedTuple, Protocol

from harness import ports
from harness.ports import ErrorRecorder, Statement, StoreError, Stores
from harness.shared import (
    artifact_db_calls,
    claude_code_protocol,
    claude_temp,
    hook_marks,
    judge_names,
    sha256_digest,
    sqlite_words,
    stop_tokens,
    text_lines,
    tool_work,
)
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import columns, transcript_file

NO_ROW = -1
FURTHEST = 1 << 62
PAGE_ROWS = 256
PAGE_GROWTH = 2
CURSOR_ID = 1
FIRST_GENERATION = 1
NO_VALUES: tuple[Any, ...] = ()
NEWEST = 1
PREVIOUS = NEWEST + 1
LINE_BREAK = text_lines.LINE_END.encode(text_lines.UTF8)
UNBOUNDED_QUERY = "a transcript query names no column, which would read every line of the transcript"
UNSIZED_RECORDS = "records() answers only a query bounded by newest, oldest, since, from_offset or tool_use_ids"
UNNARROWED_SINCE = (
    "since() with no boundary answers only a query the index narrows past the line type, which would read most of "
    "the transcript"
)
GONE_SUBAGENT = "the subagent's transcript was removed while this read held it"
LONG_PREFIX = "a literal prefix longer than columns.LEAD_CHARS can never match a stored lead"

RECORDS = "records"
BLOCKS = "blocks"
QUEUE = "queue"
GOAL_RUNS = "goal_runs"
RUN = "run"
DELIVERIES = "deliveries"
ADDRESSES = "addresses"
ASKS = "asks"
JUDGED = "judged"
TALLIES = "tallies"
TALLY = "tally"
THROUGH = "through"
CURSOR_TABLE = "cursor"
TRANSCRIPT_TABLE = "transcript"
TRANSCRIPT_PATH = "path"
SUBAGENTS = "subagents"
SUBAGENT = "subagent"
SIZE = "size"
CHANGED = "changed"
GENERATION = "generation"
ANSWERS = "answers"
ANSWER_COLUMNS = (SUBAGENT, "statement", "asked", "found")
ANSWER_KEY = ANSWER_COLUMNS[: len(ANSWER_COLUMNS) - 1]
FOUND_ROWS = ANSWER_COLUMNS[len(ANSWER_KEY)]
VERDICTS = "verdicts"
START = "start"
LENGTH = "length"
BODY = "body"
RECORD = "record"
ORDINAL = "ordinal"
KIND = "kind"
NAME = "name"
TARGET = "target"
LEAD = "lead"
TOOL_USE_ID = "tool_use_id"
IS_ERROR = "is_error"
ADDRESS = "address"
DELIVERED = "delivered"
ANSWERED = "answered"
TYPE = "type"
SUBTYPE = "subtype"
ATTACHMENT_TYPE = "attachment_type"
ORIGIN_KIND = "origin_kind"
OPERATION = "operation"
OPERATION_REASON = "operation_reason"
HOOK_EVENT = "hook_event"
QUERY_SOURCE = "query_source"
IS_META = "is_meta"
IS_COMPACT_SUMMARY = "is_compact_summary"
GOAL_SENTINEL = "goal_sentinel"
GOAL_CONDITION = "goal_condition"
GOAL_MET = "goal_met"
COMMAND_UUID = "command_uuid"
SOURCE_UUID = "source_uuid"
TIMESTAMP = "timestamp"
LAUNCH_ID = "launch_id"
KINDS = "kinds"
CONTENT_LEAD = "content_lead"
PROMPT_LEAD = "prompt_lead"
RESULT_LEAD = "result_lead"
ENTRY = "entry"
CONTENT = "content"
OPERATOR_ENTRY = "operator_entry"
TAKEN_BY = "taken_by"
CLOSED_BY = "closed_by"
DOCS = "docs"
ENTRY_FIELDS = "entry_fields"
FIELD = "field"
ROWID = "rowid"
PAGE = "page"
COLLECTION = "collection"
DOC = "doc"
VERSION = "version"
DATA = "data"
ACTION = "action"
OP = "op"
TASKS = "tasks"
USES = "uses"
ENDS = "ends"
LAUNCHES = "launches"
SHELL_EDITS = "shell_edits"
HISTORY_GATES = "history_gates"
PHRASES = "phrases"
HISTORY = "history"
CHECKOUT = "checkout"
PROBE = "probe"
SETTLED = "settled"
TARGET_NAME = "target_name"
CALLED = "called"
ENDED = "ended"
STOPPED = "stopped"
NATIVE_COLUMNS = tuple(field.name for field in dataclasses.fields(columns.Native) if columns.record_column(field))
RECORD_COLUMNS = (START, LENGTH, *NATIVE_COLUMNS, BODY)
BLOCK_COLUMNS = (RECORD, *columns.NativeBlock._fields)
DOC_FIELD_NAMES = "fields"
DOC_FIELDS = tuple(name for name in columns.NativeDoc._fields if name != DOC_FIELD_NAMES)
DOC_COLUMNS = (RECORD, *DOC_FIELDS)
ENTRY_FIELD_COLUMNS = (FIELD, OP, RECORD, ORDINAL, ENTRY)
TASK, _, _, AGENT = columns.NativeTask._fields
TASK_COLUMNS = (*columns.NativeTask._fields, RECORD, CALLED, ENDED, STOPPED)
USE_COLUMNS = (TOOL_USE_ID, RECORD, NAME, ANSWERED, SETTLED)
CURSOR_COLUMNS = ("id", "reached", "head", "tail")
CURSOR_KEY, REACHED, HEAD, TAIL = CURSOR_COLUMNS
VERDICT_COLUMNS = ("judge", TOOL_USE_ID, "verdict")
JUDGE = VERDICT_COLUMNS[0]
VERDICT_KEY = VERDICT_COLUMNS[: len(VERDICT_COLUMNS) - 1]
SHELL_EDIT_COLUMNS = (JUDGE, TOOL_USE_ID, ORDINAL, RECORD, TARGET, TARGET_NAME)
HISTORY_GATE_KEY = (JUDGE, HISTORY, RECORD, TOOL_USE_ID)
HISTORY_GATE_COLUMNS = (*HISTORY_GATE_KEY, CHECKOUT, PROBE)
COLUMN_JOIN = ", "
MARK = "?"
QUOTE = "'"
AND = " AND "
OR = " OR "
IS_NOT_NULL = " IS NOT NULL"
DESCENDING = "DESC"
ASCENDING = "ASC"


def marks(count: int) -> str:
    return COLUMN_JOIN.join([MARK] * count)


def literal(text: str) -> str:
    return QUOTE + text.replace(QUOTE, QUOTE + QUOTE) + QUOTE


def listed(values: Iterable[str]) -> str:
    return COLUMN_JOIN.join(literal(value) for value in values)


def equals(column: str, value: str) -> str:
    return f"{column} = {literal(value)}"


OPENS_TERM = "substr({column}, 1, {length}) = {prefix}"
KIND_HELD = f"instr({KINDS}, {{kind}}) > 0"
KIND_LACKED = f"instr({KINDS}, {{kind}}) = 0"
TEXT_HELD = f"instr({BODY}, {{text}}) > 0"


def opens(column: str, prefix: str) -> str:
    if len(prefix) > columns.LEAD_CHARS:
        raise ValueError(LONG_PREFIX)
    return OPENS_TERM.format(column=column, length=len(prefix), prefix=literal(prefix))


def holds_kind(kind: str) -> str:
    return KIND_HELD.format(kind=literal(columns.kind_term(kind)))


def lacks_kind(kind: str) -> str:
    return KIND_LACKED.format(kind=literal(columns.kind_term(kind)))


def holds_text(text: str) -> str:
    return TEXT_HELD.format(text=literal(text))


def all_of(*terms: str) -> str:
    return AND.join(f"({term})" for term in terms)


def any_of(*terms: str) -> str:
    return OR.join(f"({term})" for term in terms)


WITHOUT_ROWID = " WITHOUT ROWID"
CREATE_TABLE = "CREATE TABLE {name}({body})"


def created_table(name: str, body: str, suffix: str | None = None) -> tuple[str, str]:
    created = CREATE_TABLE.format(name=name, body=body)
    return name, created if suffix is None else created + suffix


def tables(*created: tuple[str, str]) -> dict[str, str]:
    return dict(created)


DERIVED_TABLES = tables(
    created_table(
        RECORDS,
        f"{START} INTEGER PRIMARY KEY, {LENGTH} INTEGER NOT NULL, {COLUMN_JOIN.join(NATIVE_COLUMNS)}, "
        f"{BODY} TEXT NOT NULL",
    ),
    created_table(BLOCKS, f"{COLUMN_JOIN.join(BLOCK_COLUMNS)}, PRIMARY KEY({RECORD}, {ORDINAL})", WITHOUT_ROWID),
    created_table(QUEUE, f"{ENTRY} INTEGER PRIMARY KEY, {CONTENT}, {OPERATOR_ENTRY}, {TAKEN_BY}, {CLOSED_BY}"),
    created_table(GOAL_RUNS, f"{RECORD} INTEGER PRIMARY KEY, {GOAL_CONDITION}, {RUN} INTEGER NOT NULL"),
    created_table(DELIVERIES, f"{RECORD}, {ORDINAL}, {ADDRESS}, PRIMARY KEY({RECORD}, {ORDINAL})", WITHOUT_ROWID),
    created_table(
        ADDRESSES,
        f"{ADDRESS} PRIMARY KEY, {DELIVERED} INTEGER NOT NULL DEFAULT {NO_ROW}, "
        f"{ANSWERED} INTEGER NOT NULL DEFAULT {NO_ROW}",
        WITHOUT_ROWID,
    ),
    created_table(DOCS, COLUMN_JOIN.join(DOC_COLUMNS)),
    created_table(
        ENTRY_FIELDS,
        f"{COLUMN_JOIN.join(ENTRY_FIELD_COLUMNS)}, PRIMARY KEY({COLUMN_JOIN.join(ENTRY_FIELD_COLUMNS)})",
        WITHOUT_ROWID,
    ),
    created_table(TASKS, f"{COLUMN_JOIN.join(TASK_COLUMNS)}, PRIMARY KEY({TASK})", WITHOUT_ROWID),
    created_table(USES, f"{COLUMN_JOIN.join(USE_COLUMNS)}, PRIMARY KEY({TOOL_USE_ID})", WITHOUT_ROWID),
    created_table(ENDS, f"{TASK}, {RECORD} INTEGER NOT NULL, PRIMARY KEY({TASK})", WITHOUT_ROWID),
    created_table(LAUNCHES, f"{TOOL_USE_ID}, {RECORD} INTEGER NOT NULL, PRIMARY KEY({TOOL_USE_ID})", WITHOUT_ROWID),
)
JUDGED_TABLES = tables(
    created_table(VERDICTS, f"{COLUMN_JOIN.join(VERDICT_COLUMNS)}, PRIMARY KEY({COLUMN_JOIN.join(VERDICT_KEY)})"),
    created_table(
        ASKS,
        f"{JUDGE}, {ADDRESS}, {RECORD} INTEGER NOT NULL, PRIMARY KEY({JUDGE}, {ADDRESS}, {RECORD})",
        WITHOUT_ROWID,
    ),
    created_table(
        JUDGED, f"{JUDGE}, {ADDRESS}, {THROUGH} INTEGER NOT NULL, PRIMARY KEY({JUDGE}, {ADDRESS})", WITHOUT_ROWID
    ),
    created_table(
        TALLIES,
        f"{JUDGE}, {ADDRESS}, {THROUGH} INTEGER NOT NULL, {TALLY} INTEGER NOT NULL, PRIMARY KEY({JUDGE}, {ADDRESS})",
        WITHOUT_ROWID,
    ),
    created_table(
        SHELL_EDITS,
        f"{COLUMN_JOIN.join(SHELL_EDIT_COLUMNS)}, PRIMARY KEY({JUDGE}, {TOOL_USE_ID}, {ORDINAL})",
        WITHOUT_ROWID,
    ),
    created_table(
        HISTORY_GATES,
        f"{COLUMN_JOIN.join(HISTORY_GATE_COLUMNS)}, PRIMARY KEY({COLUMN_JOIN.join(HISTORY_GATE_KEY)})",
        WITHOUT_ROWID,
    ),
    created_table(
        PHRASES,
        f"{JUDGE}, {LEAD}, {RECORD} INTEGER NOT NULL, PRIMARY KEY({JUDGE}, {LEAD}, {RECORD})",
        WITHOUT_ROWID,
    ),
)
CURSOR_TABLES = tables(
    created_table(CURSOR_TABLE, f"{CURSOR_KEY} INTEGER PRIMARY KEY, {REACHED} INTEGER NOT NULL, {HEAD}, {TAIL}")
)
NAMING_TABLES = tables(created_table(TRANSCRIPT_TABLE, f"{TRANSCRIPT_PATH} TEXT NOT NULL"))
SUBAGENT_TABLES = tables(
    created_table(
        SUBAGENTS,
        f"{SUBAGENT} PRIMARY KEY, {SIZE} INTEGER NOT NULL, {CHANGED} INTEGER NOT NULL, {GENERATION} INTEGER NOT NULL",
        WITHOUT_ROWID,
    ),
    created_table(
        ANSWERS,
        f"{COLUMN_JOIN.join(ANSWER_COLUMNS)}, PRIMARY KEY({COLUMN_JOIN.join(ANSWER_KEY)})",
        WITHOUT_ROWID,
    ),
)
TABLES: dict[str, str] = {**DERIVED_TABLES, **JUDGED_TABLES, **CURSOR_TABLES, **NAMING_TABLES, **SUBAGENT_TABLES}


class Branch(NamedTuple):
    name: str
    records: str | None = None
    blocks: str | None = None
    types: frozenset[str] | None = None
    excluded: frozenset[str] = frozenset()


VALUES_IN = "{column} IN ({values})"


def type_term(types: Sequence[str]) -> str:
    return equals(TYPE, types[0]) if len(types) == 1 else VALUES_IN.format(column=TYPE, values=listed(types))


def typed_branch(name: str, types: Sequence[str], *terms: str) -> Branch:
    return Branch(name, all_of(type_term(types), *terms), types=frozenset(types))


USERS = (claude_code_protocol.USER,)
ASSISTANTS = (claude_code_protocol.ASSISTANT,)
ATTACHMENTS = (claude_code_protocol.ATTACHMENT,)
QUEUE_OPERATIONS = (claude_code_protocol.QUEUE_OPERATION,)
HUMAN_ORIGIN = equals(ORIGIN_KIND, claude_code_protocol.HUMAN)
RESULT_BLOCK = equals(KIND, claude_code_protocol.TOOL_RESULT)
TEXT_BLOCK = equals(KIND, claude_code_protocol.TEXT)
USE_BLOCK = equals(KIND, claude_code_protocol.TOOL_USE)
ERROR_RESULT = all_of(RESULT_BLOCK, f"{IS_ERROR} = 1")
HOLDS_TEXT = holds_kind(claude_code_protocol.TEXT)
ABSORBED = (
    equals(OPERATION, claude_code_protocol.REMOVE),
    equals(OPERATION_REASON, claude_code_protocol.ABSORBED_MID_TURN),
)
RIDER = (holds_kind(claude_code_protocol.TOOL_RESULT), HOLDS_TEXT)
OPENING = (f"NOT ({IS_META} = 1 AND {ORIGIN_KIND} IS NULL)", lacks_kind(claude_code_protocol.TOOL_RESULT))
GOAL_STATUS = equals(ATTACHMENT_TYPE, claude_code_protocol.GOAL_STATUS)
GOAL_WORD = holds_text(stop_tokens.GOAL_TOKEN)
NOTIFIED_FLAG = "has_notified"


def string_text_opening(opening: str) -> str:
    return all_of(f"{ORDINAL} = {columns.STRING_CONTENT_ORDINAL}", TEXT_BLOCK, opens(LEAD, opening))


RIDER_BRANCH = typed_branch("rider", USERS, *RIDER)
REJECTION_BRANCH = typed_branch("rejection_says", USERS, opens(RESULT_LEAD, claude_code_protocol.REJECTION_RESULT))
ABSORBED_BRANCH = typed_branch("absorbed_remove", QUEUE_OPERATIONS, *ABSORBED)
HUMAN_BRANCH = Branch("human_origin", HUMAN_ORIGIN)
GOAL_STATUS_BRANCH = typed_branch("goal_status", ATTACHMENTS, GOAL_STATUS)
MAIN_REQUEST_BRANCH = typed_branch(
    "main_request", (claude_code_protocol.API_REQUEST,), equals(QUERY_SOURCE, claude_code_protocol.MAIN_THREAD_QUERY)
)
MAIN_REQUEST = str(MAIN_REQUEST_BRANCH.records)
NOTIFICATION_TEXT_BRANCH = Branch(
    "notification_text", blocks=string_text_opening(claude_code_protocol.NOTIFICATION_OPEN)
)
USER_TEXT_BRANCH = typed_branch("user_text", USERS, HOLDS_TEXT)
ASSISTANT_TEXT_BRANCH = typed_branch("assistant_text", ASSISTANTS, HOLDS_TEXT)
ASSISTANT_USE_BRANCH = typed_branch("assistant_use", ASSISTANTS, holds_kind(claude_code_protocol.TOOL_USE))
TEXT_ELSEWHERE_BRANCH = Branch(
    "text_elsewhere",
    all_of(f"{TYPE} NOT IN ({listed((*USERS, *ASSISTANTS))})", HOLDS_TEXT),
    excluded=frozenset((*USERS, *ASSISTANTS)),
)
OPERATOR_TURN_END_BRANCH = typed_branch(
    "operator_turn_end",
    USERS,
    f"{IS_COMPACT_SUMMARY} = 0",
    lacks_kind(claude_code_protocol.TOOL_RESULT),
    any_of(HOLDS_TEXT, holds_kind(columns.STRING_CONTENT_KIND)),
)
LINE_FLAG_BRANCHES: dict[str, tuple[Branch, ...]] = {
    "carries_result": (Branch("holds_result", holds_kind(claude_code_protocol.TOOL_RESULT)),),
    "has_text": (USER_TEXT_BRANCH, ASSISTANT_TEXT_BRANCH, TEXT_ELSEWHERE_BRANCH),
    "user_text": (USER_TEXT_BRANCH,),
    "carries_rider": (RIDER_BRANCH,),
    "gives_stop_feedback": (
        Branch("stop_feedback_text", blocks=all_of(TEXT_BLOCK, opens(LEAD, claude_code_protocol.STOP_FEEDBACK_PREFIX))),
        typed_branch(
            "stop_context",
            ATTACHMENTS,
            equals(ATTACHMENT_TYPE, claude_code_protocol.HOOK_ADDITIONAL_CONTEXT),
            equals(HOOK_EVENT, claude_code_protocol.STOP_EVENT),
        ),
    ),
    "clears_goal": (
        Branch(
            "goal_clear_command",
            all_of(
                equals(SUBTYPE, claude_code_protocol.LOCAL_COMMAND),
                holds_text(claude_code_protocol.COMMAND_ARGS_OPEN + claude_code_protocol.GOAL_CLEAR_ARGUMENT),
            ),
        ),
    ),
    "surfaces_mid_turn": (
        Branch(
            "mid_turn_text",
            blocks=all_of(TEXT_BLOCK, opens(LEAD, claude_code_protocol.MID_TURN_PREFIX)),
            types=frozenset({claude_code_protocol.API_REQUEST_BLOB}),
        ),
    ),
    "answers_question": (
        Branch("question_answer", blocks=all_of(RESULT_BLOCK, equals(NAME, claude_code_protocol.ASK_USER_QUESTION))),
    ),
    "says_on_rejection": (REJECTION_BRANCH,),
    "opens_turn": (typed_branch("opening", USERS, *OPENING),),
    "requests_matrix": (
        typed_branch(
            "matrix_request",
            sorted(columns.MATRIX_REQUEST_TYPES),
            holds_text(hook_marks.MATRIX_REQUEST_WORDS),
        ),
    ),
    "pins_goal": (
        Branch("human_goal_word", all_of(HUMAN_ORIGIN, GOAL_WORD)),
        typed_branch("absorbed_goal_word", QUEUE_OPERATIONS, *ABSORBED, GOAL_WORD),
        typed_branch("rider_goal_word", USERS, *RIDER, GOAL_WORD),
    ),
    "decides_goal": (GOAL_STATUS_BRANCH,),
    "starts_turn": (
        typed_branch("user_human", USERS, HUMAN_ORIGIN),
        REJECTION_BRANCH,
        ABSORBED_BRANCH,
        RIDER_BRANCH,
    ),
    "makes_a_call": (ASSISTANT_USE_BRANCH,),
    "shows_words": (
        ASSISTANT_TEXT_BRANCH,
        typed_branch("assistant_thinking", ASSISTANTS, holds_kind(claude_code_protocol.THINKING)),
    ),
    "opens_with_origin": (typed_branch("opening_with_origin", USERS, *OPENING, ORIGIN_KIND + IS_NOT_NULL),),
    "opens_any_turn": (
        HUMAN_BRANCH,
        typed_branch("machine_wake", USERS, f"{ORIGIN_KIND} IN ({listed(sorted(columns.MACHINE_WAKE_ORIGINS))})"),
        Branch("idle_notice_text", blocks=string_text_opening(claude_code_protocol.IDLE_NOTICE)),
        Branch("peer_message_text", blocks=string_text_opening(claude_code_protocol.PEER_MESSAGE_OPEN)),
        NOTIFICATION_TEXT_BRANCH,
    ),
    "ends_operator_turn": (OPERATOR_TURN_END_BRANCH,),
    "gives_prose": (OPERATOR_TURN_END_BRANCH, RIDER_BRANCH),
    "operator_wrote": (HUMAN_BRANCH, typed_branch("goal_pin", ATTACHMENTS, GOAL_STATUS, f"{GOAL_SENTINEL} = 1")),
    "takes_input": (
        typed_branch("queue_operation", QUEUE_OPERATIONS),
        typed_branch("queued_command", ATTACHMENTS, equals(ATTACHMENT_TYPE, claude_code_protocol.QUEUED_COMMAND)),
        typed_branch("user_without_result", USERS, lacks_kind(claude_code_protocol.TOOL_RESULT)),
        RIDER_BRANCH,
    ),
    "main_request": (MAIN_REQUEST_BRANCH,),
    "unparsed": (Branch("unparsed", TYPE + " IS NULL"),),
    NOTIFIED_FLAG: (
        Branch("task_notification_origin", equals(ORIGIN_KIND, claude_code_protocol.TASK_NOTIFICATION)),
        Branch("notification_content", opens(CONTENT_LEAD, claude_code_protocol.NOTIFICATION_OPEN)),
        Branch("notification_prompt", opens(PROMPT_LEAD, claude_code_protocol.NOTIFICATION_OPEN)),
        NOTIFICATION_TEXT_BRANCH,
    ),
}
WORK_BRANCH = Branch(
    "work_use",
    blocks=all_of(USE_BLOCK, f"{NAME} NOT IN ({listed(sorted(tool_work.READ_ONLY_TOOLS))})"),
    excluded=frozenset(USERS),
)
STARTS_WORK = (
    Branch("launch_id", LAUNCH_ID + IS_NOT_NULL),
    Branch("launch_result", blocks=all_of(RESULT_BLOCK, opens(LEAD, columns.LAUNCH_OPEN))),
)
CALL_FLAG_BRANCHES: dict[str, tuple[Branch, ...]] = {
    "is_error": (Branch("error_result", blocks=ERROR_RESULT),),
    "rejected": (
        Branch(
            "rejected_result",
            blocks=all_of(
                ERROR_RESULT,
                any_of(
                    opens(LEAD, claude_code_protocol.REJECTION_SENTENCE),
                    opens(LEAD, claude_code_protocol.REJECTION_RESULT),
                ),
            ),
        ),
    ),
    "hook_refused": (
        Branch(
            "hook_refused_result",
            blocks=all_of(ERROR_RESULT, opens(LEAD, columns.HOOK_REFUSAL_OPEN)),
        ),
    ),
    "is_work": (WORK_BRANCH,),
    "works_request": (WORK_BRANCH,),
    "starts_task": STARTS_WORK,
    "starts_agent": STARTS_WORK,
}
LINE_FLAGS = tuple(LINE_FLAG_BRANCHES)
CALL_FLAGS = tuple(CALL_FLAG_BRANCHES)
NATIVE_FLAGS = (IS_META, IS_COMPACT_SUMMARY)
ROW_FLAGS = tuple(flag for flag in LINE_FLAGS if flag != NOTIFIED_FLAG)
TYPES_FIELD = "types"
LINE_SETS = (
    (HOOK_EVENT, "hook_events"),
    (ORIGIN_KIND, "origin_kinds"),
    (OPERATION_REASON, "operation_reasons"),
    (OPERATION, "operations"),
    (SUBTYPE, "subtypes"),
    (ATTACHMENT_TYPE, "attachment_types"),
    (TYPE, TYPES_FIELD),
)
BROAD_SET_COLUMNS = frozenset({ATTACHMENT_TYPE, TYPE})
CALL_SETS = ((TOOL_USE_ID, "tool_use_ids"),)
SET_FIELDS = tuple(field for _, field in (*LINE_SETS, *CALL_SETS))
BOOKKEEPING = frozenset(claude_code_protocol.BOOKKEEPING_TYPES)
UNTYPED = f"{TYPE} IS NULL OR {TYPE} NOT IN ({listed(sorted(BOOKKEEPING))})"
BROAD_TYPES = frozenset(
    {
        claude_code_protocol.USER,
        claude_code_protocol.ASSISTANT,
        claude_code_protocol.ATTACHMENT,
        claude_code_protocol.SYSTEM,
    }
)

INDEX_JOIN = "_"
CREATE_INDEX = "CREATE INDEX {name} ON {target}"
DROP_INDEX = "DROP INDEX IF EXISTS {name}"


NATIVE_TARGET = f"{{table}}({{column}}) WHERE {{column}}{IS_NOT_NULL}"
RECORDED_TARGET = f"{BLOCKS}({{column}}, {RECORD}) WHERE {{column}}{IS_NOT_NULL}"


def native_index(table: str, column: str) -> tuple[str, str]:
    return INDEX_JOIN.join((table, column)), NATIVE_TARGET.format(table=table, column=column)


SET_INDEXES: dict[str, tuple[str, str]] = {
    column: native_index(RECORDS, column) for column, _ in LINE_SETS if column != TYPE
}
SET_INDEXES[TYPE] = (INDEX_JOIN.join((RECORDS, TYPE)), f"{RECORDS}({TYPE})")
STAMP_INDEX = native_index(RECORDS, TIMESTAMP)
COMMAND_INDEX = native_index(RECORDS, COMMAND_UUID)
SOURCE_INDEX = native_index(RECORDS, SOURCE_UUID)
USE_INDEX = native_index(BLOCKS, TOOL_USE_ID)


def recorded_index(column: str) -> tuple[str, str]:
    return INDEX_JOIN.join((BLOCKS, column)), RECORDED_TARGET.format(column=column)


NAME_INDEX = recorded_index(NAME)
TARGET_INDEX = (
    INDEX_JOIN.join((BLOCKS, TARGET)),
    f"{BLOCKS}({NAME}, {TARGET}, {RECORD}) WHERE {TARGET}{IS_NOT_NULL}",
)
UNCLOSED = f"{CLOSED_BY} IS NULL"
WAITING = all_of(f"{TAKEN_BY} IS NULL", UNCLOSED)
TAKEN_OPEN = all_of(TAKEN_BY + IS_NOT_NULL, UNCLOSED)
QUEUE_CONTENT_INDEX = (INDEX_JOIN.join((QUEUE, CONTENT)), f"{QUEUE}({CONTENT}) WHERE {UNCLOSED}")
WAITING_NAME = "waiting"
QUEUE_WAITING_INDEX = (INDEX_JOIN.join((QUEUE, WAITING_NAME)), f"{QUEUE}({ENTRY}) WHERE {WAITING}")
TAKEN_NAME = "taken"
QUEUE_TAKEN_INDEX = (INDEX_JOIN.join((QUEUE, TAKEN_NAME)), f"{QUEUE}({ENTRY}) WHERE {TAKEN_OPEN}")
OPERATOR_QUEUED = f"{OPERATOR_ENTRY} = 1"
OPERATOR_TAKEN_INDEX = (
    INDEX_JOIN.join((QUEUE, OPERATOR_ENTRY, TAKEN_BY)),
    f"{QUEUE}({TAKEN_BY}) WHERE {all_of(TAKEN_OPEN, OPERATOR_QUEUED)}",
)
QUEUE_CLOSED_INDEX = native_index(QUEUE, CLOSED_BY)
DELIVERY_INDEX = (INDEX_JOIN.join((DELIVERIES, ADDRESS)), f"{DELIVERIES}({ADDRESS}, {RECORD})")
UNANSWERED = f"{DELIVERED} > {ANSWERED}"
UNANSWERED_INDEX = (INDEX_JOIN.join((ADDRESSES, "unanswered")), f"{ADDRESSES}({ADDRESS}) WHERE {UNANSWERED}")
SENT_INDEX = (INDEX_JOIN.join((ADDRESSES, ANSWERED)), f"{ADDRESSES}({ANSWERED})")


def doc_kind_is(*kinds: columns.DocKind) -> str:
    return VALUES_IN.format(column=KIND, values=listed(kinds))


DOC_KEYED = f"{DOC}{IS_NOT_NULL}"
DOC_LANDED = f"{IS_ERROR} = 0"
DOC_READ_DONE = all_of(doc_kind_is(columns.DocKind.RESULT), DOC_LANDED)
DOC_FOUND = all_of(doc_kind_is(columns.DocKind.FOUND), DOC_LANDED)
DOC_PUBLISHED = all_of(doc_kind_is(columns.DocKind.PUBLISHED), DOC_LANDED, f"{TARGET}{IS_NOT_NULL}")
DOC_BARE = all_of(
    doc_kind_is(columns.DocKind.WRITE), f"{DATA} IS NULL", f"{OP} IS NOT {literal(claude_code_protocol.STR_REPLACE)}"
)
DOC_KEY_INDEX = (INDEX_JOIN.join((DOCS, "key")), f"{DOCS}({COLLECTION}, {DOC}, {KIND}, {PAGE}) WHERE {DOC_KEYED}")
DOC_READ_DONE_INDEX = (
    INDEX_JOIN.join((DOCS, columns.DocKind.RESULT)),
    f"{DOCS}({PAGE}, {COLLECTION}, {RECORD}) WHERE {DOC_READ_DONE}",
)
DOC_FOUND_INDEX = (
    INDEX_JOIN.join((DOCS, columns.DocKind.FOUND)),
    f"{DOCS}({COLLECTION}, {PAGE}, {DOC}, {VERSION}) WHERE {DOC_FOUND}",
)
DOC_USE_INDEX = (
    INDEX_JOIN.join((DOCS, TOOL_USE_ID)),
    f"{DOCS}({TOOL_USE_ID}, {KIND}) WHERE {TOOL_USE_ID}{IS_NOT_NULL}",
)
DOC_PAGE_INDEX = (INDEX_JOIN.join((DOCS, PAGE)), f"{DOCS}({TARGET}, {PAGE}) WHERE {DOC_PUBLISHED}")
DOC_BARE_INDEX = (INDEX_JOIN.join((DOCS, "bare")), f"{DOCS}({COLLECTION}) WHERE {DOC_BARE}")
DOC_PLACE_INDEX = (INDEX_JOIN.join((DOCS, RECORD)), f"{DOCS}({RECORD}, {ORDINAL}, {ENTRY})")
DOC_WRITTEN = all_of(doc_kind_is(columns.DocKind.WRITE), DOC_KEYED)
DOC_WRITTEN_INDEX = (
    INDEX_JOIN.join((DOCS, columns.DocKind.WRITE)),
    f"{DOCS}({COLLECTION}, {DOC}) WHERE {DOC_WRITTEN}",
)
DOC_FOUND_KEY_INDEX = (
    INDEX_JOIN.join((DOCS, columns.DocKind.FOUND, DOC)),
    f"{DOCS}({COLLECTION}, {DOC}, {PAGE}) WHERE {DOC_FOUND}",
)
DOC_INDEXES = (
    DOC_KEY_INDEX,
    DOC_WRITTEN_INDEX,
    DOC_FOUND_KEY_INDEX,
    DOC_READ_DONE_INDEX,
    DOC_FOUND_INDEX,
    DOC_USE_INDEX,
    DOC_PAGE_INDEX,
    DOC_BARE_INDEX,
    DOC_PLACE_INDEX,
)
OPEN_INDEX = "open"
AGENT_INDEX = "agent"
TASK_UNNOTIFIED = f"{ENDED} IS NULL"
TASK_OPEN = all_of(TASK_UNNOTIFIED, f"{STOPPED} IS NULL")
TASK_AGENT_OPEN = all_of(TASK_UNNOTIFIED, f"{AGENT} = 1")
TASK_OPEN_INDEX = (INDEX_JOIN.join((TASKS, OPEN_INDEX)), f"{TASKS}({RECORD}) WHERE {TASK_OPEN}")
TASK_AGENT_INDEX = (INDEX_JOIN.join((TASKS, AGENT_INDEX)), f"{TASKS}({RECORD}) WHERE {TASK_AGENT_OPEN}")
USE_OPEN = f"{ANSWERED} IS NULL"
USE_OPEN_INDEX = (INDEX_JOIN.join((USES, OPEN_INDEX)), f"{USES}({NAME}, {RECORD}) WHERE {USE_OPEN}")
USE_SETTLED = f"{ANSWERED}{IS_NOT_NULL}"
USE_SETTLED_INDEX = (INDEX_JOIN.join((USES, SETTLED)), f"{USES}({NAME}, {SETTLED}) WHERE {USE_SETTLED}")
USE_NAMED_INDEX = (INDEX_JOIN.join((USES, NAME)), f"{USES}({NAME}, {RECORD})")
TARGET_NAME_INDEX = (
    INDEX_JOIN.join((BLOCKS, TARGET_NAME)),
    f"{BLOCKS}({NAME}, {TARGET_NAME}, {RECORD}) WHERE {TARGET_NAME}{IS_NOT_NULL}",
)
SHELL_EDIT_NAME_INDEX = (
    INDEX_JOIN.join((SHELL_EDITS, TARGET_NAME)),
    f"{SHELL_EDITS}({JUDGE}, {TARGET_NAME}, {RECORD}) WHERE {TARGET_NAME}{IS_NOT_NULL}",
)
NAMED_TARGET = "named_target"
NAMED_TARGET_INDEX = (
    INDEX_JOIN.join((BLOCKS, NAMED_TARGET)),
    f"{BLOCKS}({NAME}, {TARGET_NAME}, {TARGET}, {RECORD}) WHERE {TARGET_NAME}{IS_NOT_NULL}",
)
SHELL_EDIT_RECORD_INDEX = (INDEX_JOIN.join((SHELL_EDITS, RECORD)), f"{SHELL_EDITS}({JUDGE}, {RECORD})")
SHELL_EDIT_TARGET_INDEX = (
    INDEX_JOIN.join((SHELL_EDITS, TARGET)),
    f"{SHELL_EDITS}({JUDGE}, {TARGET}, {RECORD}) WHERE {TARGET}{IS_NOT_NULL}",
)
SETTLING_GATE = f"{PROBE} = 0"
SETTLING_GATE_INDEX = (
    INDEX_JOIN.join((HISTORY_GATES, RECORD)),
    f"{HISTORY_GATES}({JUDGE}, {HISTORY}, {RECORD}) WHERE {SETTLING_GATE}",
)
CHECKOUT_GATE = all_of(SETTLING_GATE, CHECKOUT + IS_NOT_NULL)
CHECKOUT_GATE_INDEX = (
    INDEX_JOIN.join((HISTORY_GATES, CHECKOUT)),
    f"{HISTORY_GATES}({JUDGE}, {HISTORY}, {CHECKOUT}, {RECORD}) WHERE {CHECKOUT_GATE}",
)
PINNED_CONDITION = GOAL_CONDITION + IS_NOT_NULL
GOAL_CONDITION_INDEX = (
    INDEX_JOIN.join((RECORDS, GOAL_CONDITION)),
    f"{RECORDS}({GOAL_CONDITION}, {START}) WHERE {PINNED_CONDITION}",
)
GOAL_REACHED = f"{GOAL_MET} = 1"
GOAL_REACHED_INDEX = (INDEX_JOIN.join((RECORDS, GOAL_MET)), f"{RECORDS}({START}) WHERE {GOAL_REACHED}")


FLAG_SET = "{flag} = 1"
FLAG_CLEAR = "{flag} = 0"


def native_flag_set(flag: str) -> str:
    return FLAG_SET.format(flag=flag)


NATIVE_FLAG_INDEXES = {
    flag: (INDEX_JOIN.join((RECORDS, flag)), f"{RECORDS}({START}) WHERE {native_flag_set(flag)}")
    for flag in NATIVE_FLAGS
}
STAMPED = TIMESTAMP + IS_NOT_NULL
STAMPED_INDEX = (INDEX_JOIN.join((RECORDS, "stamped")), f"{RECORDS}({START}) WHERE {STAMPED}")
NATIVE_INDEXES = (
    *SET_INDEXES.values(),
    *NATIVE_FLAG_INDEXES.values(),
    STAMP_INDEX,
    STAMPED_INDEX,
    COMMAND_INDEX,
    SOURCE_INDEX,
    USE_INDEX,
    NAME_INDEX,
    TARGET_INDEX,
    QUEUE_CONTENT_INDEX,
    QUEUE_WAITING_INDEX,
    QUEUE_TAKEN_INDEX,
    OPERATOR_TAKEN_INDEX,
    QUEUE_CLOSED_INDEX,
    DELIVERY_INDEX,
    UNANSWERED_INDEX,
    SENT_INDEX,
    *DOC_INDEXES,
    TASK_OPEN_INDEX,
    TASK_AGENT_INDEX,
    USE_OPEN_INDEX,
    USE_SETTLED_INDEX,
    USE_NAMED_INDEX,
    TARGET_NAME_INDEX,
    NAMED_TARGET_INDEX,
    SHELL_EDIT_NAME_INDEX,
    SHELL_EDIT_RECORD_INDEX,
    SHELL_EDIT_TARGET_INDEX,
    SETTLING_GATE_INDEX,
    CHECKOUT_GATE_INDEX,
    GOAL_CONDITION_INDEX,
    GOAL_REACHED_INDEX,
)


BLOCK_BRANCH_TARGET = f"{BLOCKS}({RECORD}) WHERE {{terms}}"
RECORD_BRANCH_TARGET = f"{RECORDS}({START}) WHERE {{terms}}"


def branch_index_target(branch: Branch) -> str:
    if branch.blocks is not None:
        return BLOCK_BRANCH_TARGET.format(terms=branch.blocks)
    return RECORD_BRANCH_TARGET.format(terms=branch.records)


FLAG_INDEX = "flag"


def branch_index_name(branch: Branch) -> str:
    return INDEX_JOIN.join((FLAG_INDEX, branch.name))


def flag_indexes() -> dict[str, str]:
    return {
        branch_index_name(branch): branch_index_target(branch)
        for branches in (*LINE_FLAG_BRANCHES.values(), *CALL_FLAG_BRANCHES.values())
        for branch in branches
    }


FLAG_INDEXES = flag_indexes()
INDEXES: dict[str, str] = {
    name: CREATE_INDEX.format(name=name, target=target) for name, target in (*NATIVE_INDEXES, *FLAG_INDEXES.items())
}
TABLE_KIND = "table"
INDEX_KIND = "index"
STORED_SCHEMA = f"SELECT type, name, tbl_name, sql FROM {sqlite_words.SCHEMA_TABLE} WHERE sql IS NOT NULL"
DROP_TABLE = "DROP TABLE IF EXISTS {name}"


INSERT = "{verb} INTO {table}({columns}) VALUES ({marks})"
PLAIN_INSERT = "INSERT"
KEEP_FIRST = "INSERT OR IGNORE"


def insert(table: str, stored: tuple[str, ...], verb: str = PLAIN_INSERT) -> str:
    return INSERT.format(verb=verb, table=table, columns=COLUMN_JOIN.join(stored), marks=marks(len(stored)))


INSERT_RECORD = insert(RECORDS, RECORD_COLUMNS)
NAME_AT = BLOCK_COLUMNS.index(NAME)
USED_NAME = (
    f"(SELECT used.{NAME} FROM {BLOCKS} AS used WHERE used.{TOOL_USE_ID} = {MARK} AND used.{KIND} = "
    f"{literal(claude_code_protocol.TOOL_USE)} AND used.{NAME}{IS_NOT_NULL} LIMIT 1)"
)
INSERT_BLOCK = (
    f"INSERT INTO {BLOCKS}({COLUMN_JOIN.join(BLOCK_COLUMNS)}) VALUES ({marks(NAME_AT)}, COALESCE({MARK}, "
    f"{USED_NAME}), {marks(len(BLOCK_COLUMNS) - NAME_AT - 1)})"
)
NAME_RESULTS = f"UPDATE {BLOCKS} SET {NAME} = ? WHERE {TOOL_USE_ID} = ? AND {NAME} IS NULL"
INSERT_DOC = insert(DOCS, DOC_COLUMNS)
USED = "used"
FROM_USE = (ACTION, PAGE, COLLECTION, DOC, TARGET)
OWN_DOC_COLUMNS = tuple(column for column in DOC_COLUMNS if column not in FROM_USE)
INSERT_RESULT_DOC = (
    f"INSERT INTO {DOCS}({COLUMN_JOIN.join((*OWN_DOC_COLUMNS, *FROM_USE))}) "
    f"SELECT {marks(len(OWN_DOC_COLUMNS))}, {USED}.{ACTION}, COALESCE({MARK}, {USED}.{PAGE}), {USED}.{COLLECTION}, "
    f"COALESCE({MARK}, {USED}.{DOC}), {USED}.{TARGET} FROM {DOCS} AS {USED} INDEXED BY {DOC_USE_INDEX[0]} "
    f"WHERE {USED}.{TOOL_USE_ID} = {MARK} AND {USED}.{KIND} = {MARK} LIMIT 1"
)
INSERT_ENTRY_FIELD = insert(ENTRY_FIELDS, ENTRY_FIELD_COLUMNS, KEEP_FIRST)
RESULT_USES = {
    columns.DocKind.FOUND: columns.DocKind.READ,
    columns.DocKind.RESULT: columns.DocKind.READ,
    columns.DocKind.PUBLISHED: columns.DocKind.PUBLISH,
}
INSERT_DELIVERY = insert(DELIVERIES, (RECORD, ORDINAL, ADDRESS))
INSERT_ADDRESS = insert(ADDRESSES, (ADDRESS,), KEEP_FIRST)
DELIVER = f"UPDATE {ADDRESSES} SET {DELIVERED} = ? WHERE {ADDRESS} = ?"
CALLER = "caller"
CALLED_BY_ASSISTANT = (
    f"EXISTS (SELECT 1 FROM {RECORDS} AS {CALLER} WHERE {CALLER}.{START} = {BLOCKS}.{RECORD} AND "
    f"{equals(f'{CALLER}.{TYPE}', claude_code_protocol.ASSISTANT)})"
)
EARLIER_COPY = (
    f"EXISTS (SELECT 1 FROM {BLOCKS} INDEXED BY {USE_INDEX[0]} WHERE {TOOL_USE_ID} = ? AND {RECORD} < ? AND "
    f"{equals(KIND, claude_code_protocol.TOOL_USE)} AND {CALLED_BY_ASSISTANT})"
)
ANSWER = f"UPDATE {ADDRESSES} SET {ANSWERED} = ? WHERE {ADDRESS} = ? AND NOT {EARLIER_COPY}"
LAUNCHED = (*columns.NativeTask._fields, RECORD)
RELAUNCHED = tuple(column for column in (*LAUNCHED, CALLED) if column != TASK)
EXCLUDED = "excluded"
SIGHT_LAUNCH = insert(LAUNCHES, (TOOL_USE_ID, RECORD), KEEP_FIRST)
OPEN_TASK = (
    f"INSERT INTO {TASKS}({COLUMN_JOIN.join((*LAUNCHED, CALLED))}) VALUES ({marks(len(LAUNCHED))}, "
    f"(SELECT {RECORD} FROM {LAUNCHES} WHERE {TOOL_USE_ID} = ?)) ON CONFLICT({TASK}) DO UPDATE SET "
    f"{COLUMN_JOIN.join(f'{column} = {EXCLUDED}.{column}' for column in RELAUNCHED)}, {ENDED} = NULL, "
    f"{STOPPED} = NULL WHERE {EXCLUDED}.{CALLED} > {TASKS}.{CALLED}"
)
END_TASK = f"UPDATE {TASKS} SET {ENDED} = ? WHERE {TASK} = ? AND {TASK_UNNOTIFIED}"
STOP_TARGET = (
    f"FROM {BLOCKS} INDEXED BY {USE_INDEX[0]} WHERE {TOOL_USE_ID} = ? AND {USE_BLOCK} AND "
    f"{equals(NAME, claude_code_protocol.TASK_STOP)} AND {TARGET}{IS_NOT_NULL} AND {CALLED_BY_ASSISTANT} LIMIT 1"
)
STOPPED_TASK = f"(SELECT {TARGET} {STOP_TARGET})"
STOP_TASK = f"UPDATE {TASKS} SET {STOPPED} = ? WHERE {TASK} = {STOPPED_TASK} AND {STOPPED} IS NULL"
NEWER_END = f"ON CONFLICT({TASK}) DO UPDATE SET {RECORD} = excluded.{RECORD}"
NOTE_END = f"{insert(ENDS, (RECORD, TASK))} {NEWER_END}"
NOTE_STOP = f"INSERT INTO {ENDS}({RECORD}, {TASK}) SELECT ?, {TARGET} {STOP_TARGET} {NEWER_END}"
ENDED_TASK = f"SELECT {TASK} FROM {ENDS} WHERE {TASK} = ?"
ANSWERING_RESULT = (
    f"(SELECT {RECORD} FROM {BLOCKS} INDEXED BY {USE_INDEX[0]} WHERE {TOOL_USE_ID} = ? AND {RESULT_BLOCK} LIMIT 1)"
)
OPEN_USE = (
    f"{KEEP_FIRST} INTO {USES}({COLUMN_JOIN.join(USE_COLUMNS)}) VALUES ({marks(len(USE_COLUMNS) - 2)}, "
    f"{ANSWERING_RESULT}, CASE WHEN {ANSWERING_RESULT} IS NULL THEN NULL ELSE ? END)"
)
ANSWER_USE = f"UPDATE {USES} SET {ANSWERED} = ?, {SETTLED} = ? WHERE {TOOL_USE_ID} = ? AND {USE_OPEN}"
ENQUEUE = insert(QUEUE, (ENTRY, CONTENT, OPERATOR_ENTRY))
RUN_CONTINUED = (
    f"SELECT CASE WHEN {GOAL_CONDITION} = ? THEN {RUN} END FROM {GOAL_RUNS} WHERE {RECORD} < ? "
    f"ORDER BY {RECORD} DESC LIMIT 1"
)
NOTE_GOAL_RUN = (
    f"INSERT INTO {GOAL_RUNS}({RECORD}, {GOAL_CONDITION}, {RUN}) VALUES (?, ?, COALESCE(({RUN_CONTINUED}), ?))"
)
RUN_OF = f"SELECT {RUN} FROM {GOAL_RUNS} WHERE {RECORD} = ?"
WAITING_HEAD = f"SELECT MIN({ENTRY}) FROM {QUEUE} WHERE {WAITING}"
WAITING_EQUAL = f"SELECT MIN({ENTRY}) FROM {QUEUE} WHERE {WAITING} AND {CONTENT} = ?"
TAKE_HEAD = f"UPDATE {QUEUE} SET {TAKEN_BY} = ? WHERE {ENTRY} = ({WAITING_HEAD})"
TAKE_EQUAL = f"UPDATE {QUEUE} SET {TAKEN_BY} = ? WHERE {ENTRY} = ({WAITING_EQUAL})"
CLOSE_WAITING = f"UPDATE {QUEUE} SET {CLOSED_BY} = ? WHERE {WAITING}"
OPEN_EQUAL = f"SELECT MIN({ENTRY}) FROM {QUEUE} WHERE {UNCLOSED} AND {CONTENT} = ?"
CLOSE_TAKEN_BEFORE = (
    f"UPDATE {QUEUE} INDEXED BY {QUEUE_TAKEN_INDEX[0]} SET {CLOSED_BY} = ? WHERE {TAKEN_OPEN} AND "
    f"{ENTRY} < COALESCE(({OPEN_EQUAL}), {FURTHEST})"
)
CLOSE_MATCH = f"UPDATE {QUEUE} SET {CLOSED_BY} = ? WHERE {ENTRY} = ({OPEN_EQUAL})"
SAVE_CURSOR = insert(CURSOR_TABLE, CURSOR_COLUMNS, "INSERT OR REPLACE")
READ_CURSOR = f"SELECT {REACHED}, {HEAD}, {TAIL} FROM {CURSOR_TABLE} WHERE {CURSOR_KEY} = ?"
NAME_TRANSCRIPT = insert(TRANSCRIPT_TABLE, (TRANSCRIPT_PATH,))
READ_TRANSCRIPT = f"SELECT {TRANSCRIPT_PATH} FROM {TRANSCRIPT_TABLE}"
SAVE_VERDICT = insert(VERDICTS, VERDICT_COLUMNS, KEEP_FIRST)
READ_VERDICTS = (
    f"SELECT {TOOL_USE_ID}, verdict FROM {VERDICTS} WHERE {JUDGE} = ? "
    f"AND {TOOL_USE_ID} IN (SELECT value FROM json_each(?))"
)
EMPTIED = "DELETE FROM {table}"
DROPPED: tuple[Statement, ...] = tuple((EMPTIED.format(table=table), NO_VALUES) for table in TABLES)
READ_RECORD = f"SELECT {START}, {LENGTH}, {BODY} FROM {RECORDS} WHERE {START} = ?"
CALLED_NAME = (
    f"SELECT {NAME} FROM {BLOCKS} INDEXED BY {USE_INDEX[0]} WHERE {TOOL_USE_ID} = ? AND {NAME}{IS_NOT_NULL} LIMIT 1"
)
MAIN_REQUEST_INDEX = branch_index_name(MAIN_REQUEST_BRANCH)
NEWEST_MAIN_REQUEST = (
    f"SELECT {START}, {TIMESTAMP} FROM {RECORDS} INDEXED BY {MAIN_REQUEST_INDEX} WHERE {MAIN_REQUEST} AND {START} < ? "
    f"ORDER BY {START} DESC LIMIT 1"
)
STARTS_BETWEEN = f"{START} > {{opened}} AND {START} < {{before}}"
RESEND_BETWEEN = (
    f"SELECT 1 FROM {RECORDS} INDEXED BY {SET_INDEXES[TYPE][0]} WHERE "
    f"{equals(TYPE, claude_code_protocol.API_REQUEST_SHAPE)} AND {STARTS_BETWEEN} UNION ALL SELECT 1 FROM {RECORDS} "
    f"INDEXED BY {SET_INDEXES[SUBTYPE][0]} WHERE {equals(SUBTYPE, claude_code_protocol.COMPACT_BOUNDARY)} "
    f"AND {STARTS_BETWEEN} LIMIT 1"
)


def resend_opened(opened: str, before: str) -> str:
    return RESEND_BETWEEN.format(opened=opened, before=before)


RESEND_OPENED = resend_opened(MARK, MARK)
COPIED = "copied"
REQUEST_BEFORE_COPY = (
    f"COALESCE((SELECT {START} FROM {RECORDS} INDEXED BY {MAIN_REQUEST_INDEX} WHERE {MAIN_REQUEST} AND "
    f"{START} < {COPIED}.{START} ORDER BY {START} DESC LIMIT 1), {NO_ROW})"
)
OPEN_COPIED_USE = (
    f"{KEEP_FIRST} INTO {USES}({COLUMN_JOIN.join(USE_COLUMNS)}) SELECT ?, {COPIED}.{START}, ?, {ANSWERING_RESULT}, "
    f"CASE WHEN {ANSWERING_RESULT} IS NULL THEN NULL ELSE {COPIED}.{START} END FROM {RECORDS} AS {COPIED} "
    f"WHERE {COPIED}.{START} = ? AND NOT EXISTS ({resend_opened(REQUEST_BEFORE_COPY, f'{COPIED}.{START}')})"
)
NEWEST_STAMP = f"SELECT MAX({TIMESTAMP}) FROM {RECORDS} INDEXED BY {STAMP_INDEX[0]} WHERE {TIMESTAMP}{IS_NOT_NULL}"
READ_SUBAGENT = f"SELECT {SIZE}, {CHANGED}, {GENERATION} FROM {SUBAGENTS} WHERE {SUBAGENT} = ?"
READ_ANSWER = f"SELECT {FOUND_ROWS} FROM {ANSWERS} WHERE " + all_of(*(f"{key} = ?" for key in ANSWER_KEY))
SAVE_SUBAGENT = (
    f"INSERT INTO {SUBAGENTS}({SUBAGENT}, {SIZE}, {CHANGED}, {GENERATION}) VALUES (?, ?, ?, {FIRST_GENERATION}) "
    f"ON CONFLICT({SUBAGENT}) DO UPDATE SET {SIZE} = excluded.{SIZE}, {CHANGED} = excluded.{CHANGED}, "
    f"{GENERATION} = {GENERATION} + 1"
)
NEXT_GENERATION = f"UPDATE {SUBAGENTS} SET {GENERATION} = {GENERATION} + 1 WHERE {SUBAGENT} = ?"
DROP_ANSWERS = f"DELETE FROM {ANSWERS} WHERE {SUBAGENT} = ?"
SAVE_ANSWER = insert(ANSWERS, ANSWER_COLUMNS, KEEP_FIRST)
ADD_ANSWER = (
    f"{KEEP_FIRST} INTO {ANSWERS}({COLUMN_JOIN.join(ANSWER_COLUMNS)}) SELECT {marks(len(ANSWER_COLUMNS))} "
    f"WHERE EXISTS (SELECT 1 FROM {SUBAGENTS} WHERE {SUBAGENT} = ? AND {GENERATION} = ?)"
)
SINCE_FLOOR = f"SELECT MIN({START}) FROM {RECORDS} INDEXED BY {STAMP_INDEX[0]} WHERE {TIMESTAMP} >= ?"


class Cursor(NamedTuple):
    offset: int
    head: str | None
    tail: str | None


class Stored(NamedTuple):
    rowid: int
    row: columns.Row


class Query(NamedTuple):
    types: frozenset[str] | None = None
    subtypes: frozenset[str] | None = None
    attachment_types: frozenset[str] | None = None
    origin_kinds: frozenset[str] | None = None
    operations: frozenset[str] | None = None
    operation_reasons: frozenset[str] | None = None
    hook_events: frozenset[str] | None = None
    tool_names: frozenset[str] | None = None
    tool_use_ids: frozenset[str] | None = None
    is_meta: bool | None = None
    is_compact_summary: bool | None = None
    carries_result: bool | None = None
    has_text: bool | None = None
    user_text: bool | None = None
    carries_rider: bool | None = None
    gives_stop_feedback: bool | None = None
    clears_goal: bool | None = None
    surfaces_mid_turn: bool | None = None
    answers_question: bool | None = None
    says_on_rejection: bool | None = None
    opens_turn: bool | None = None
    requests_matrix: bool | None = None
    pins_goal: bool | None = None
    decides_goal: bool | None = None
    starts_turn: bool | None = None
    makes_a_call: bool | None = None
    shows_words: bool | None = None
    opens_with_origin: bool | None = None
    opens_any_turn: bool | None = None
    ends_operator_turn: bool | None = None
    gives_prose: bool | None = None
    operator_wrote: bool | None = None
    takes_input: bool | None = None
    main_request: bool | None = None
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
    stamped: bool = False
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
            or any(getattr(self, field) is not None for field in sets)
            or any(getattr(self, flag) is True for flag in (*NATIVE_FLAGS, *LINE_FLAGS, *CALL_FLAGS))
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


class StoreFiles(ports.OpenedFiles, ports.RealPaths, Protocol):
    def stamp(self, path: str) -> tuple[int, int] | None: ...


class Transcripts(NamedTuple):
    files: StoreFiles
    stores: Stores
    root: str
    record: ErrorRecorder
    chunk_bytes: int = transcript_file.CHUNK_BYTES
    page_rows: int = PAGE_ROWS


type Source = Transcripts | Adapters


def process_transcripts(adapters: Adapters) -> Transcripts:
    return Transcripts(
        files=adapters.files,
        stores=adapters.stores,
        root=claude_temp.index_stores_root_of(adapters),
        record=adapters.record,
    )


@dataclasses.dataclass(frozen=True)
class Plan:
    terms: tuple[str, ...] = ()
    values: tuple[Any, ...] = ()
    index: str | None = None
    blocks: bool = False
    nested: bool = False
    lower: int = NO_ROW
    upper: int = FURTHEST
    types: frozenset[str] | None = None
    excluded: frozenset[str] = frozenset()

    def holds_type(self, record_type: str) -> bool:
        return (self.types is None or record_type in self.types) and record_type not in self.excluded

    def holds_any(self) -> bool:
        return self.types is None or bool(self.types - self.excluded)


def joined_term(plan: Plan, term: str, values: Sequence[Any] = NO_VALUES) -> Plan:
    return copy.replace(plan, terms=(*plan.terms, term), values=(*plan.values, *values))


def driven_by(plan: Plan, index: str, blocks: bool) -> Plan:
    return plan if plan.index is not None else copy.replace(plan, index=index, blocks=blocks)


HELD_BLOCK = "held"
HELD_BLOCK_TERM = (
    f"EXISTS (SELECT 1 FROM {BLOCKS} AS {HELD_BLOCK} WHERE {HELD_BLOCK}.{RECORD} = {RECORDS}.{START} AND ({{sql}}))"
)


def block_term(sql: str) -> str:
    return HELD_BLOCK_TERM.format(sql=sql)


def with_block_condition(plan: Plan, sql: str, values: Sequence[Any], index: str) -> Plan:
    if plan.index is None:
        return joined_term(copy.replace(plan, index=index, blocks=True), sql, values)
    return joined_term(plan, block_term(sql), values)


def narrowed(held: frozenset[str] | None, allowed: frozenset[str] | None) -> frozenset[str] | None:
    if held is None or allowed is None:
        return allowed if held is None else held
    return held & allowed


def with_branch(plan: Plan, branch: Branch) -> Plan:
    plan = copy.replace(plan, types=narrowed(plan.types, branch.types), excluded=plan.excluded | branch.excluded)
    if branch.blocks is not None:
        return with_block_condition(plan, branch.blocks, NO_VALUES, branch_index_name(branch))
    if branch.records is None:
        return plan
    return driven_by(joined_term(plan, branch.records), branch_index_name(branch), blocks=False)


def with_set_value(plan: Plan, column: str, value: str) -> Plan:
    if column == TYPE:
        plan = copy.replace(plan, types=narrowed(plan.types, frozenset({value})))
    return driven_by(joined_term(plan, f"{column} = ?", (value,)), SET_INDEXES[column][0], blocks=False)


RECORDS_OF_USES = (
    f"{RECORDS}.{START} IN "
    f"(SELECT {RECORD} FROM {BLOCKS} INDEXED BY {USE_INDEX[0]} WHERE {TOOL_USE_ID} IN ({{values}}))"
)


def grouped[V](values: Sequence[V]) -> Iterator[tuple[V, ...]]:
    return itertools.batched(values, PAGE_ROWS, strict=False)


def id_plans(plan: Plan, query: Query) -> list[Plan]:
    if query.tool_use_ids is None:
        return [plan]
    ids = sorted(query.tool_use_ids)
    if plan.index is None:
        seeking = copy.replace(plan, index=USE_INDEX[0], nested=True)
        return [joined_term(seeking, RECORDS_OF_USES.format(values=marks(len(group))), group) for group in grouped(ids)]
    return [joined_term(plan, block_term(VALUES_IN.format(column=TOOL_USE_ID, values=marks(len(ids)))), ids)]


def name_plans(plan: Plan, query: Query) -> list[Plan]:
    if query.tool_names is None:
        return [plan]
    names = sorted(artifact_db_calls.raw_names(query.tool_names))
    return [with_block_condition(plan, f"{NAME} = ?", (name,), NAME_INDEX[0]) for name in names]


def native_flagged(plan: Plan, query: Query) -> Plan:
    for flag in NATIVE_FLAGS:
        wanted = getattr(query, flag)
        if wanted is True:
            plan = driven_by(joined_term(plan, native_flag_set(flag)), NATIVE_FLAG_INDEXES[flag][0], blocks=False)
        elif wanted is False:
            plan = joined_term(plan, FLAG_CLEAR.format(flag=flag))
    return plan


def bound_plan(plan: Plan, query: Query, floor: int | None) -> Plan:
    if query.stamped:
        plan = driven_by(joined_term(plan, STAMPED), STAMPED_INDEX[0], blocks=False)
    if query.types is None:
        plan = joined_term(plan, UNTYPED)
    reached = [value - 1 for value in (query.from_offset, floor) if value is not None]
    lower = max((plan.lower, query.after, *reached))
    upper = min(value for value in (plan.upper, query.before, query.until_offset) if value is not None)
    if query.until_offset is not None:
        plan = joined_term(plan, f"{START} + {LENGTH} <= ?", (query.until_offset,))
    return copy.replace(plan, lower=lower, upper=upper)


type Reader = Callable[[str, Sequence[Any]], list[tuple[Any, ...]]]


def since_floor(read: Reader, since: datetime) -> int | None:
    [(floor,)] = read(SINCE_FLOOR, (columns.stamp_text(since),))
    return None if floor is None else int(floor)


def flag_branches(flag: str) -> tuple[Branch, ...]:
    return LINE_FLAG_BRANCHES[flag] if flag in LINE_FLAG_BRANCHES else CALL_FLAG_BRANCHES[flag]


def conditioned(plans: list[Plan], query: Query, floor: int | None) -> list[Plan]:
    found = [identified for plan in plans for identified in id_plans(plan, query)]
    for flag in (*LINE_FLAGS, *CALL_FLAGS):
        if getattr(query, flag) is True:
            found = [with_branch(plan, branch) for plan in found for branch in flag_branches(flag)]
    found = [named for plan in found if plan.holds_any() for named in name_plans(plan, query)]
    found = with_sets(found, query, narrow=True)
    found = with_sets([native_flagged(plan, query) for plan in found], query, narrow=False)
    return [bound_plan(plan, query, floor) for plan in found]


def with_sets(plans: list[Plan], query: Query, *, narrow: bool) -> list[Plan]:
    for column, field in LINE_SETS:
        allowed = getattr(query, field)
        if allowed is not None and (column not in BROAD_SET_COLUMNS) == narrow:
            plans = [
                with_set_value(plan, column, value)
                for plan in plans
                for value in sorted(allowed)
                if column != TYPE or plan.holds_type(value)
            ]
    return plans


def plans_of(read: Reader, query: Query, start: list[Plan]) -> list[Plan]:
    floor = None if query.since is None else since_floor(read, query.since)
    if query.since is not None and floor is None:
        return []
    found = conditioned(start, query, floor)
    if not query.either:
        return found
    return [plan for alternative in query.either for plan in plans_of(read, alternative, found)]


SELECT_CANDIDATES = f"SELECT {RECORDS}.{START}, {RECORDS}.{LENGTH}, {RECORDS}.{BODY} FROM "
BLOCKS_JOINED = f" JOIN {RECORDS} ON {RECORDS}.{START} = {BLOCKS}.{RECORD}"
CANDIDATE_SOURCES = {
    (True, True): f"{BLOCKS} INDEXED BY {{index}}{BLOCKS_JOINED}",
    (True, False): BLOCKS + BLOCKS_JOINED,
    (False, True): f"{RECORDS} INDEXED BY {{index}}",
    (False, False): RECORDS,
}
CANDIDATES = f"{SELECT_CANDIDATES}{{source}} WHERE {{where}} ORDER BY {{key}} {{order}} LIMIT ?"


def candidate_statement(plan: Plan, order: str) -> str:
    key = f"{BLOCKS}.{RECORD}" if plan.blocks else f"{RECORDS}.{START}"
    bounds = (f"{key} < ?", f"{key} > ?") if order == DESCENDING else (f"{key} > ?", f"{key} < ?")
    where = AND.join(f"({term})" for term in (*plan.terms, *bounds))
    source = CANDIDATE_SOURCES[(plan.blocks, plan.index is not None and not plan.nested)].format(index=plan.index)
    return CANDIDATES.format(source=source, where=where, key=key, order=order)


type Candidate = tuple[int, int, str]


class Paging(NamedTuple):
    order: str
    page: int
    first: int

    def sizes(self) -> Iterator[int]:
        size = self.first
        while size < self.page:
            yield size
            size *= PAGE_GROWTH
        yield from itertools.repeat(self.page)


def paging(order: str, page: int, limit: int | None = None) -> Paging:
    return Paging(order, page, page if limit is None else min(page, limit))


def first_cursor(plan: Plan, order: str) -> int:
    return plan.upper if order == DESCENDING else plan.lower


def candidate_values(plan: Plan, order: str, cursor: int, size: int) -> tuple[Any, ...]:
    far = plan.lower if order == DESCENDING else plan.upper
    return (*plan.values, cursor, far, size)


def plan_candidates(read: Reader, plan: Plan, paged: Paging) -> Iterator[Candidate]:
    statement = candidate_statement(plan, paged.order)
    cursor = first_cursor(plan, paged.order)
    for size in paged.sizes():
        found = [
            (int(start), int(length), str(body))
            for start, length, body in read(statement, candidate_values(plan, paged.order, cursor, size))
        ]
        yield from found
        if len(found) < size:
            return
        cursor = found[-1][0]


def candidates(read: Reader, query: Query, paged: Paging) -> Iterator[Candidate]:
    order = paged.order
    streams = [plan_candidates(read, plan, paged) for plan in plans_of(read, query, [Plan()])]
    merged = heapq.merge(*streams, key=lambda found: found[0], reverse=order == DESCENDING)
    return (next(same) for _, same in itertools.groupby(merged, key=lambda found: found[0]))


@dataclasses.dataclass
class Rows:
    read: Reader
    called: dict[str, str | None] = dataclasses.field(default_factory=dict)

    def stored(self, candidate: Candidate) -> tuple[Stored, bytes]:
        start, length, body = candidate
        line = body.encode(text_lines.UTF8) + LINE_BREAK
        row = copy.replace(columns.row_of(line, start), length=length)
        if row.type == claude_code_protocol.API_REQUEST_BLOB:
            row = columns.blob_row(row, self.request_before(start))
        return Stored(start, row), line

    def at(self, start: int) -> tuple[Stored, bytes]:
        [found] = self.read(READ_RECORD, (start,))
        start_at, length, body = found
        return self.stored((int(start_at), int(length), str(body)))

    def request_before(self, start: int) -> columns.Request:
        found = self.read(NEWEST_MAIN_REQUEST, (start,))
        opened = int(found[0][0]) if found else NO_ROW
        stamp = columns.instant(found[0][1]) if found else None
        resending = bool(self.read(RESEND_OPENED, (opened, start, opened, start)))
        return columns.Request(stamp, resending)

    def call_name(self, call: columns.Call) -> str | None:
        if call.role == columns.CallRole.USE:
            return call.name
        if call.tool_use_id not in self.called:
            found = self.read(CALLED_NAME, (call.tool_use_id,))
            self.called[call.tool_use_id] = artifact_db_calls.called_name(str(found[0][0])) if found else None
        return self.called[call.tool_use_id]


def call_named(query: Query, name: str | None) -> bool:
    return query.tool_names is None or name in query.tool_names


def call_matches(query: Query, call: columns.Call, rows: Rows) -> bool:
    if query.tool_use_ids is not None and call.tool_use_id not in query.tool_use_ids:
        return False
    if not call_named(query, rows.call_name(call)):
        return False
    return all(getattr(call, flag) == wanted for flag in CALL_FLAGS if (wanted := getattr(query, flag)) is not None)


def asks_calls(query: Query) -> bool:
    return (
        query.tool_use_ids is not None
        or query.tool_names is not None
        or any(getattr(query, flag) is not None for flag in CALL_FLAGS)
    )


def line_matches(query: Query, row: columns.Row) -> bool:
    if any(
        (allowed := getattr(query, field)) is not None and getattr(row, column) not in allowed
        for column, field in LINE_SETS
    ):
        return False
    if query.types is None and row.type in BOOKKEEPING:
        return False
    if any(
        (wanted := getattr(query, flag)) is not None and getattr(row, flag) != wanted
        for flag in (*NATIVE_FLAGS, *ROW_FLAGS)
    ):
        return False
    if query.has_notified is not None and (row.notified is not None) != query.has_notified:
        return False
    if query.stamped and row.timestamp is None:
        return False
    return query.since is None or (row.timestamp is not None and row.timestamp >= query.since)


def row_matches(query: Query, row: columns.Row, rows: Rows) -> bool:
    if not line_matches(query, row):
        return False
    if asks_calls(query) and not any(call_matches(query, call, rows) for call in row.calls):
        return False
    return not query.either or any(row_matches(alternative, row, rows) for alternative in query.either)


def matching(read: Reader, query: Query, paged: Paging) -> Iterator[tuple[Stored, bytes]]:
    rows = Rows(read)
    for candidate in candidates(read, query, paged):
        stored, line = rows.stored(candidate)
        if row_matches(query, stored.row, rows):
            yield stored, line


def walked(read: Reader, query: Query, page: int, limit: int | None, order: str) -> list[tuple[Stored, bytes]]:
    found = list(itertools.islice(matching(read, query, paging(order, page, limit)), limit))
    return found if order == ASCENDING else found[::-1]


def selected(read: Reader, query: Query, page: int) -> list[tuple[Stored, bytes]]:
    if query.newest is not None:
        return walked(read, query, page, query.newest, DESCENDING)
    return walked(read, query, page, query.oldest, ASCENDING)


def store_file(root: str, path: str, files: ports.RealPaths) -> str:
    identity = transcript_file.transcript_identity(path, files)
    key = sha256_digest.hex_of(identity.encode(text_lines.UTF8))
    return os.path.join(root, key + claude_temp.STORE_SUFFIX)


APPENDED_TABLES = frozenset({*DERIVED_TABLES, *CURSOR_TABLES})
KEPT_TABLES = frozenset({RECORDS, *CURSOR_TABLES})
REFILLED_TABLES = APPENDED_TABLES - KEPT_TABLES
REFILL_ID = CURSOR_ID + 1
STORED_BODIES = f"SELECT {START}, {BODY} FROM {RECORDS} WHERE {START} > ? ORDER BY {START} LIMIT {PAGE_ROWS}"
DROP_REFILL = f"DELETE FROM {CURSOR_TABLE} WHERE {CURSOR_KEY} = ?"


CHANGED_TABLE = (
    "the store table {name} differs from its landed definition, so every store on every machine lays it out again: "
    "keep the landed definition, or change {path} with it and say in the commit message what is read again"
)


def changed_tables(path: str, landed: str) -> list[str]:
    held = json.loads(landed)
    changed = sorted(name for name in {*held, *TABLES} if held.get(name) != TABLES.get(name))
    return [CHANGED_TABLE.format(name=name, path=path) for name in changed]


def table_group(present: frozenset[str]) -> frozenset[str]:
    if not present >= KEPT_TABLES:
        return frozenset(TABLES)
    groups = (REFILLED_TABLES, frozenset(JUDGED_TABLES), frozenset(NAMING_TABLES), frozenset(SUBAGENT_TABLES))
    return frozenset(name for group in groups if not group <= present for name in group)


def table_statements(present: frozenset[str], replaced: frozenset[str]) -> list[Statement]:
    dropped = [(DROP_TABLE.format(name=name), NO_VALUES) for name in sorted(present & replaced)]
    return [*dropped, *((sql, NO_VALUES) for name, sql in TABLES.items() if name in replaced)]


def index_statements(found: list[tuple[Any, ...]], replaced: frozenset[str]) -> list[Statement]:
    kept = {str(name): str(sql) for kind, name, table, sql in found if kind == INDEX_KIND and table not in replaced}
    return [
        *((DROP_INDEX.format(name=name), NO_VALUES) for name, sql in kept.items() if INDEXES.get(name) != sql),
        *((sql, NO_VALUES) for name, sql in INDEXES.items() if kept.get(name) != sql),
    ]


def laid_out(path: str, store: str, stores: Stores) -> None:
    found = stores.read(store, STORED_SCHEMA, NO_VALUES)
    existing = {str(name): str(sql) for kind, name, _, sql in found if kind == TABLE_KIND}
    present = frozenset(name for name, sql in existing.items() if TABLES.get(name) == sql)
    replaced = table_group(present)
    rereads = bool(replaced & KEPT_TABLES)
    refilling = [] if rereads or not replaced & REFILLED_TABLES else [(SAVE_CURSOR, (REFILL_ID, NO_ROW, None, None))]
    naming = [(NAME_TRANSCRIPT, (path,))] if TRANSCRIPT_TABLE in replaced else []
    statements = [
        *table_statements(frozenset(existing), replaced),
        *index_statements(found, replaced),
        *refilling,
        *naming,
    ]
    if statements:
        stores.write(store, statements)
    refilled(store, stores)


def named_transcript(store: str, stores: ports.StoreReads) -> str | None:
    try:
        if not any(name == TRANSCRIPT_TABLE for _, name, _, _ in stores.read(store, STORED_SCHEMA, NO_VALUES)):
            return None
        found = stores.read(store, READ_TRANSCRIPT, NO_VALUES)
    except StoreError as error:
        if not error.corrupt:
            raise
        return None
    return str(found[0][0]) if found else None


def refilled(store: str, stores: Stores) -> None:
    found = stores.read(store, READ_CURSOR, (REFILL_ID,))
    if not found:
        return
    through = found[0][0]
    while page := stores.read(store, STORED_BODIES, (through,)):
        through = page[-1][0]
        facts = [statement for start, body in page for statement in stored_statements(start, body)]
        stores.write(store, [*facts, (SAVE_CURSOR, (REFILL_ID, through, None, None))])
    stores.write(store, [(DROP_REFILL, (REFILL_ID,))])


def cursor_at(handle: BinaryIO, reached: int) -> Cursor:
    resume = handle.tell()
    head, tail = transcript_file.head_print(handle, reached), transcript_file.tail_print(handle, reached)
    handle.seek(resume)
    return Cursor(reached, head, tail)


def saved_cursor(store: str, stores: Stores) -> Cursor | None:
    found = stores.read(store, READ_CURSOR, (CURSOR_ID,))
    return Cursor(*found[0]) if found else None


def queue_statements(start: int, native: columns.Native) -> list[Statement]:
    if native.type != claude_code_protocol.QUEUE_OPERATION:
        return []
    match native.operation:
        case claude_code_protocol.ENQUEUE:
            text = columns.queue_text(native.content)
            return [(ENQUEUE, (start, text, int(operator_queued(text))))]
        case claude_code_protocol.DEQUEUE:
            return [(TAKE_HEAD, (start,))]
        case claude_code_protocol.REMOVE if native.content is None:
            return [(TAKE_HEAD, (start,))]
        case claude_code_protocol.REMOVE:
            return [(TAKE_EQUAL, (start, columns.queue_text(native.content)))]
        case claude_code_protocol.POP_ALL:
            return [(CLOSE_WAITING, (start,))]
    return []


def goal_run_statements(start: int, native: columns.Native) -> list[Statement]:
    if native.goal_met is None or (native.goal_met is False and native.goal_condition is None):
        return []
    condition = None if native.goal_met else native.goal_condition
    return [(NOTE_GOAL_RUN, (start, condition, condition, start, start))]


def said_statements(start: int, native: columns.Native) -> list[Statement]:
    text = columns.queue_text(native.said)
    statements: list[Statement] = []
    if native.origin_kind == claude_code_protocol.HUMAN:
        statements.append((CLOSE_TAKEN_BEFORE, (start, text)))
    if text is not None:
        statements.append((CLOSE_MATCH, (start, text)))
    return statements


def block_statements(start: int, native: columns.Native) -> list[Statement]:
    statements: list[Statement] = []
    for block in native.blocks:
        values = (start, *block)
        statements.append((INSERT_BLOCK, (*values[:NAME_AT], block.name, block.tool_use_id, *values[NAME_AT + 1 :])))
        if block.kind == claude_code_protocol.TOOL_USE and block.name is not None:
            statements.append((NAME_RESULTS, (block.name, block.tool_use_id)))
        statements.extend(answer_statements(start, native, block))
    return statements


def answer_statements(start: int, native: columns.Native, block: columns.NativeBlock) -> list[Statement]:
    sent = (
        native.type == claude_code_protocol.ASSISTANT
        and block.kind == claude_code_protocol.TOOL_USE
        and block.name == claude_code_protocol.SEND_MESSAGE
    )
    if not sent or block.target is None:
        return []
    return [(INSERT_ADDRESS, (block.target,)), (ANSWER, (start, block.target, block.tool_use_id, start))]


def delivery_statements(start: int, native: columns.Native) -> list[Statement]:
    statements: list[Statement] = []
    for ordinal, address in enumerate(native.deliveries):
        statements.extend(
            (
                (INSERT_DELIVERY, (start, ordinal, address)),
                (INSERT_ADDRESS, (address,)),
                (DELIVER, (start, address)),
            )
        )
    return statements


def doc_statements(start: int, native: columns.Native) -> list[Statement]:
    statements: list[Statement] = []
    for found in native.docs:
        values = {RECORD: start, **{name: getattr(found, name) for name in DOC_FIELDS}}
        used = RESULT_USES.get(columns.DocKind(found.kind))
        if used is None:
            statements.append((INSERT_DOC, tuple(values[column] for column in DOC_COLUMNS)))
        else:
            own = tuple(values[column] for column in OWN_DOC_COLUMNS)
            statements.append((INSERT_RESULT_DOC, (*own, found.page, found.doc, found.tool_use_id, used)))
        statements.extend(
            (INSERT_ENTRY_FIELD, (field, found.op, start, found.ordinal, found.entry)) for field in found.fields
        )
    return statements


def opening_statements(start: int, kind: str | None, block: columns.NativeBlock) -> list[Statement]:
    called = block.tool_use_id
    if kind == claude_code_protocol.ASSISTANT:
        return [(OPEN_USE, (called, start, block.name, called, called, start))]
    if kind == claude_code_protocol.API_REQUEST_BLOB:
        return [(OPEN_COPIED_USE, (called, block.name, called, called, start))]
    return []


def answering_statements(start: int, block: columns.NativeBlock) -> list[Statement]:
    answered = block.tool_use_id
    stopped = [] if block.is_error else [(STOP_TASK, (start, answered)), (NOTE_STOP, (start, answered))]
    return [(ANSWER_USE, (start, start, answered)), *stopped]


def use_statements(start: int, native: columns.Native) -> list[Statement]:
    statements: list[Statement] = []
    for block in native.blocks:
        if block.tool_use_id is None:
            continue
        if block.kind == claude_code_protocol.TOOL_USE:
            statements.extend(opening_statements(start, native.type, block))
        elif block.kind == claude_code_protocol.TOOL_RESULT and native.type != claude_code_protocol.ASSISTANT:
            statements.extend(answering_statements(start, block))
    return statements


def task_statements(start: int, native: columns.Native, ended: tuple[str, ...]) -> list[Statement]:
    return [
        *(
            statement
            for task in native.tasks
            for statement in (
                (SIGHT_LAUNCH, (task.tool_use_id, start)),
                (OPEN_TASK, (*task, start, task.tool_use_id)),
            )
        ),
        *((END_TASK, (start, task)) for task in ended),
        *((NOTE_END, (start, task)) for task in ended),
    ]


def record_facts(body: bytes) -> tuple[columns.Native, tuple[str, ...]]:
    record = columns.parsed(body)
    native = columns.UNPARSED_NATIVE if record is None else columns.native_of(record)
    return native, () if record is None else columns.notice_tasks(columns.notified_tasks(record, body))


def line_statements(line: bytes, start: int) -> list[Statement]:
    body = line.removesuffix(LINE_BREAK)
    native, ended = record_facts(body)
    text = body.decode(text_lines.UTF8, errors=text_lines.REPLACE)
    stored = (start, len(line), *(getattr(native, column) for column in NATIVE_COLUMNS), text)
    return [(INSERT_RECORD, stored), *native_statements(start, native, ended)]


def stored_statements(start: int, body: str) -> list[Statement]:
    return native_statements(start, *record_facts(body.encode(text_lines.UTF8)))


def native_statements(start: int, native: columns.Native, ended: tuple[str, ...]) -> list[Statement]:
    return [
        *block_statements(start, native),
        *use_statements(start, native),
        *task_statements(start, native, ended),
        *delivery_statements(start, native),
        *doc_statements(start, native),
        *queue_statements(start, native),
        *goal_run_statements(start, native),
        *said_statements(start, native),
    ]


def appended(handle: BinaryIO, held: Cursor, store: str, transcripts: Transcripts) -> bytes | None:
    pending: list[Statement] = []
    saved = [held.offset]

    def select(line: bytes, offset: int) -> None:
        if line.strip():
            pending.extend(line_statements(line, offset))

    def flush(position: int) -> None:
        if pending or position != saved[0]:
            cursor = cursor_at(handle, position)
            saving = (SAVE_CURSOR, (CURSOR_ID, cursor.offset, cursor.head, cursor.tail))
            transcripts.stores.write(store, [*pending, saving])
            saved[0] = position
        pending.clear()

    return transcript_file.scan(handle, held.offset, select, transcripts.chunk_bytes, flush)


def indexed(handle: BinaryIO, path: str, store: str, transcripts: Transcripts) -> bytes | None:
    stores = transcripts.stores
    laid_out(path, store, stores)
    held = saved_cursor(store, stores)
    if held is not None and not transcript_file.still_holds(held.offset, held.head, held.tail, handle):
        stores.write(store, [*DROPPED, (NAME_TRANSCRIPT, (path,))])
        held = None
    return appended(handle, held or Cursor(text_lines.FILE_START, None, None), store, transcripts)


class Missing(enum.Enum):
    TRANSCRIPT = enum.auto()


@dataclasses.dataclass(frozen=True)
class Pin:
    reached: int
    partial: bytes | None
    snapshot: object = dataclasses.field(compare=False, repr=False)
    closing: contextlib.ExitStack = dataclasses.field(compare=False, repr=False)
    written: dict[str, dict[str, bool]] = dataclasses.field(default_factory=dict, compare=False, repr=False)


@dataclasses.dataclass
class Places:
    sources: dict[int, tuple[Source, Transcripts]] = dataclasses.field(default_factory=dict)
    stores: dict[tuple[int, str], str] = dataclasses.field(default_factory=dict)

    def of(self, path: str, source: Source) -> tuple[Transcripts, str]:
        asked = id(source)
        if asked not in self.sources:
            self.sources[asked] = (source, built(source, process_transcripts))
        _, transcripts = self.sources[asked]
        if (asked, path) not in self.stores:
            self.stores[asked, path] = store_file(transcripts.root, path, transcripts.files)
        return transcripts, self.stores[asked, path]


@dataclasses.dataclass
class Scope:
    places: Places = dataclasses.field(default_factory=Places)
    pins: dict[tuple[Stores, str], Pin | Missing] = dataclasses.field(default_factory=dict)
    subagents: dict[tuple[Stores, str], Subagent | None] = dataclasses.field(default_factory=dict)
    once: dict[tuple[int, str], tuple[object, Any]] = dataclasses.field(default_factory=dict)
    stamps: dict[str, tuple[int, int]] = dataclasses.field(default_factory=dict)
    turn: threading.Lock = dataclasses.field(default_factory=threading.Lock)
    users: int = 0


SCOPES: list[Scope] = []
SCOPE_TURN = threading.Lock()


def once_per_read[R](owner: object, asked: str, found: Callable[[], R]) -> R:
    scope = next(iter(SCOPES), None)
    if scope is None:
        return found()
    key = (id(owner), asked)
    if key not in scope.once:
        scope.once[key] = (owner, found())
    _, held = scope.once[key]
    kept: R = held
    return kept


def note_stamps(stamps: Mapping[str, tuple[int, int]]) -> None:
    for scope in SCOPES:
        scope.stamps.update(stamps)


def closed_pins(scope: Scope) -> None:
    for pin in scope.pins.values():
        if isinstance(pin, Pin):
            pin.closing.close()


@contextlib.contextmanager
def one_read() -> Iterator[None]:
    with SCOPE_TURN:
        if not SCOPES:
            SCOPES.append(Scope())
        scope = SCOPES[0]
        scope.users += 1
    try:
        yield
    finally:
        with SCOPE_TURN:
            scope.users -= 1
            last = scope.users == 0
            if last:
                SCOPES.clear()
        if last:
            try:
                saved_answers(scope)
            finally:
                closed_pins(scope)


def advanced(handle: BinaryIO, path: str, store: str, transcripts: Transcripts) -> bytes | None:
    try:
        return indexed(handle, path, store, transcripts)
    except StoreError as error:
        if not error.corrupt:
            raise
    transcripts.stores.remove(store)
    return indexed(handle, path, store, transcripts)


def opened_pin(path: str, store: str, transcripts: Transcripts) -> Pin | Missing:
    stores = transcripts.stores
    closing = contextlib.ExitStack()
    try:
        with stores.locked(store), contextlib.ExitStack() as reading:
            try:
                handle = reading.enter_context(transcript_file.opened_file(path, transcripts.files))
            except FileNotFoundError:
                return Missing.TRANSCRIPT
            partial = advanced(handle, path, store, transcripts)
            snapshot = closing.enter_context(stores.snapshot(store))
            found = stores.pinned_read(store, snapshot, READ_CURSOR, (CURSOR_ID,))
            reached = int(found[0][0]) if found else text_lines.FILE_START
    except BaseException:
        closing.close()
        raise
    return Pin(reached, partial, snapshot, closing)


def scope_key(store: str, transcripts: Transcripts) -> tuple[Stores, str]:
    return transcripts.stores, store


def pinned(path: str, store: str, transcripts: Transcripts) -> Pin | Missing:
    scope = SCOPES[0]
    key = scope_key(store, transcripts)
    with scope.turn:
        if key not in scope.pins:
            scope.pins[key] = opened_pin(path, store, transcripts)
        return scope.pins[key]


def unpinned(pin: Pin, store: str, transcripts: Transcripts, *, removing: bool) -> None:
    scope = SCOPES[0]
    key = scope_key(store, transcripts)
    with scope.turn:
        if scope.pins.get(key) is not pin:
            return
        del scope.pins[key]
        pin.closing.close()
        if not removing:
            return
        with transcripts.stores.locked(store):
            transcripts.stores.remove(store)


class Opening(Protocol):
    def pin(self) -> Pin: ...

    def reached(self) -> int: ...

    def written(self) -> dict[str, dict[str, bool]]: ...

    def read(self, statement: str, values: Sequence[Any]) -> list[tuple[Any, ...]]: ...

    def wrote(self) -> None: ...


class Opened(NamedTuple):
    store: str
    transcripts: Transcripts
    held: Pin

    def pin(self) -> Pin:
        return self.held

    def reached(self) -> int:
        return self.held.reached

    def written(self) -> dict[str, dict[str, bool]]:
        return self.held.written

    def read(self, statement: str, values: Sequence[Any]) -> list[tuple[Any, ...]]:
        return self.transcripts.stores.pinned_read(self.store, self.held.snapshot, statement, values)

    def wrote(self) -> None:
        return None


type AnswerKey = tuple[str, str]
LAID_OUT = json.dumps([TABLES, INDEXES], sort_keys=True)


@functools.cache
def statement_key(statement: str) -> str:
    return sha256_digest.hex_of((LAID_OUT + statement).encode(text_lines.UTF8))


def found_rows(kept: str) -> list[tuple[Any, ...]]:
    return [tuple(row) for row in json.loads(kept)]


class Listed(NamedTuple):
    listing: str
    place: int


LISTING = "SELECT DISTINCT {lead}, {column} FROM {table} INDEXED BY {index} WHERE {column}" + IS_NOT_NULL
TOOL_TARGET_NAMES = LISTING.format(lead=NAME, column=TARGET_NAME, table=BLOCKS, index=TARGET_NAME_INDEX[0])
SHELL_TARGET_NAMES = LISTING.format(lead=JUDGE, column=TARGET_NAME, table=SHELL_EDITS, index=SHELL_EDIT_NAME_INDEX[0])
TOOL_TARGET_PATHS = LISTING.format(lead=NAME, column=TARGET, table=BLOCKS, index=TARGET_INDEX[0])
SHELL_TARGET_PATHS = LISTING.format(lead=JUDGE, column=TARGET, table=SHELL_EDITS, index=SHELL_EDIT_TARGET_INDEX[0])
TASKS_NAMED = f"SELECT {TASK} FROM {TASKS}"
TASKS_ENDED = f"SELECT {TASK} FROM {ENDS}"
USES_NAMED = f"SELECT {TOOL_USE_ID} FROM {USES}"
CHECKOUTS_GATED = (
    f"SELECT DISTINCT {JUDGE}, {HISTORY}, {CHECKOUT} FROM {HISTORY_GATES} INDEXED BY {CHECKOUT_GATE_INDEX[0]} "
    f"WHERE {CHECKOUT_GATE}"
)
CHECKOUT_PLACE = 2


@functools.cache
def listed_reads() -> dict[str, Listed]:
    return {
        NAMED_TASK: Listed(TASKS_NAMED, 0),
        ENDED_TASK: Listed(TASKS_ENDED, 0),
        KNOWN_USE: Listed(USES_NAMED, 0),
        TOOL_EDITS_NAMED: Listed(TOOL_TARGET_NAMES, 1),
        NAMED_TOOL_TARGETS.first: Listed(TOOL_TARGET_NAMES, 1),
        SHELL_EDITS_NAMED: Listed(SHELL_TARGET_NAMES, 1),
        TOOL_TARGETS.newest: Listed(TOOL_TARGET_PATHS, 1),
        SHELL_TARGETS.newest: Listed(SHELL_TARGET_PATHS, 1),
        CHECKOUT_PAGE: Listed(CHECKOUTS_GATED, CHECKOUT_PLACE),
    }


NO_FLOOR: tuple[Any, ...] = (None,)


@dataclasses.dataclass
class Subagent:
    path: str
    store: str
    transcripts: Transcripts
    session: Opened
    stamp: tuple[int, int]
    generation: int | None
    gathered: dict[AnswerKey, str] = dataclasses.field(default_factory=dict)
    opened: bool = False
    changed: bool = False
    listings: dict[str, frozenset[Any]] = dataclasses.field(default_factory=dict)
    verdicts: dict[str, dict[str, bool]] = dataclasses.field(default_factory=dict)

    def pin(self) -> Pin:
        pin = pinned(self.path, self.store, self.transcripts)
        if isinstance(pin, Missing):
            raise StoreError(GONE_SUBAGENT, corrupt=False, stale=True)
        self.opened = True
        return pin

    def reached(self) -> int:
        found = self.read(READ_CURSOR, (CURSOR_ID,))
        return int(found[0][0]) if found else text_lines.FILE_START

    def written(self) -> dict[str, dict[str, bool]]:
        return self.verdicts

    def listed(self, listing: str) -> frozenset[Any]:
        if listing not in self.listings:
            self.listings[listing] = frozenset(value for *_, value in self.read(listing, NO_VALUES))
        return self.listings[listing]

    def ruled_out(self, statement: str, values: Sequence[Any]) -> list[tuple[Any, ...]] | None:
        keyed = listed_reads().get(statement)
        if keyed is not None and values[keyed.place] not in self.listed(keyed.listing):
            return []
        if statement == SINCE_FLOOR and not any(
            newest is not None and newest >= values[0] for newest in self.listed(NEWEST_STAMP)
        ):
            return [NO_FLOOR]
        return None

    def read(self, statement: str, values: Sequence[Any]) -> list[tuple[Any, ...]]:
        key = (statement_key(statement), json.dumps(list(values)))
        if key in self.gathered:
            return found_rows(self.gathered[key])
        ruled_out = self.ruled_out(statement, values)
        if ruled_out is not None:
            return ruled_out
        if self.generation is not None and not self.opened:
            kept = self.session.read(READ_ANSWER, (self.store, *key))
            if kept:
                return found_rows(kept[0][0])
        rows = self.transcripts.stores.pinned_read(self.store, self.pin().snapshot, statement, values)
        self.gathered[key] = json.dumps(rows)
        return rows

    def saving(self, statements: Sequence[Statement]) -> None:
        stores = self.transcripts.stores
        with stores.locked(self.session.store):
            stores.write(self.session.store, statements)

    def wrote(self) -> None:
        self.changed = True
        self.saving([(NEXT_GENERATION, (self.store,)), (DROP_ANSWERS, (self.store,))])

    def saved(self) -> list[Statement]:
        if self.changed or not self.gathered:
            return []
        answers = [(self.store, *key, rows) for key, rows in self.gathered.items()]
        if self.generation is not None:
            return [(ADD_ANSWER, (*answer, self.store, self.generation)) for answer in answers]
        return [
            (SAVE_SUBAGENT, (self.store, *self.stamp)),
            (DROP_ANSWERS, (self.store,)),
            *((SAVE_ANSWER, answer) for answer in answers),
        ]


def known_generation(session: Opened, store: str, stamp: tuple[int, int]) -> int | None:
    for size, changed, generation in session.read(READ_SUBAGENT, (store,)):
        if (size, changed) == stamp:
            return int(generation)
    return None


def found_subagent(path: str, store: str, source: Source, transcripts: Transcripts) -> Subagent | None:
    parent = transcript_file.session_transcript(path)
    if parent is None:
        return None
    stamp = SCOPES[0].stamps.get(path) or transcripts.files.stamp(path)
    _, session_store = SCOPES[0].places.of(parent, source)
    try:
        pin = pinned(parent, session_store, transcripts)
        if stamp is None or isinstance(pin, Missing):
            return None
        session = Opened(session_store, transcripts, pin)
        return Subagent(path, store, transcripts, session, stamp, known_generation(session, store, stamp))
    except OSError as error:
        transcripts.record(error)
        return None


def subagent_of(path: str, store: str, source: Source, transcripts: Transcripts) -> Subagent | None:
    subagents, key = SCOPES[0].subagents, scope_key(store, transcripts)
    if key not in subagents:
        subagents.setdefault(key, found_subagent(path, store, source, transcripts))
    return subagents[key]


def saved_answers(scope: Scope) -> None:
    by_session: dict[tuple[Stores, str], tuple[Transcripts, list[Statement]]] = {}
    for subagent in scope.subagents.values():
        statements = [] if subagent is None else subagent.saved()
        if subagent is not None and statements:
            key = scope_key(subagent.session.store, subagent.transcripts)
            by_session.setdefault(key, (subagent.transcripts, []))[1].extend(statements)
    for (stores, store), (transcripts, statements) in by_session.items():
        try:
            with stores.locked(store):
                stores.write(store, statements)
        except OSError as error:
            transcripts.record(error)


class Held(NamedTuple):
    store: str
    transcripts: Transcripts
    opening: Opening

    @property
    def pin(self) -> Pin:
        return self.opening.pin()

    def read(self, statement: str, values: Sequence[Any]) -> list[tuple[Any, ...]]:
        return self.opening.read(statement, values)

    def reached(self) -> int:
        return self.opening.reached()

    def selected(self, query: Query) -> list[tuple[Stored, bytes]]:
        return selected(self.read, query, self.transcripts.page_rows)

    def written_then_read(
        self, statements: Sequence[Statement], statement: str, values: Sequence[Any]
    ) -> list[tuple[Any, ...]]:
        stores = self.transcripts.stores
        with stores.locked(self.store):
            stores.write(self.store, statements)
            rows = stores.read(self.store, statement, values)
        self.opening.wrote()
        return rows


type Work[R] = Callable[[Held], R]


def opened_held(store: str, transcripts: Transcripts, pin: Pin) -> Held:
    return Held(store, transcripts, Opened(store, transcripts, pin))


def held_work[R](path: str, store: str, transcripts: Transcripts, work: Work[R]) -> R | Missing:
    pin = pinned(path, store, transcripts)
    return pin if isinstance(pin, Missing) else work(opened_held(store, transcripts, pin))


def worked[R](path: str, store: str, transcripts: Transcripts, work: Work[R]) -> R | Missing:
    pin = pinned(path, store, transcripts)
    if isinstance(pin, Missing):
        return pin
    try:
        return work(opened_held(store, transcripts, pin))
    except StoreError as error:
        if not error.corrupt and not error.stale:
            raise
        unpinned(pin, store, transcripts, removing=error.corrupt)
    return held_work(path, store, transcripts, work)


def subagent_worked[R](subagent: Subagent, work: Work[R]) -> R | Missing:
    try:
        return work(Held(subagent.store, subagent.transcripts, subagent))
    except StoreError as error:
        if not error.corrupt and not error.stale:
            raise
        SCOPES[0].subagents[scope_key(subagent.store, subagent.transcripts)] = None
    return worked(subagent.path, subagent.store, subagent.transcripts, work)


def in_snapshot[R](path: str | None, source: Source, work: Work[R], nothing: R) -> R | Missing | None:
    if path is None:
        return nothing
    transcripts, store = next(iter(SCOPES), Scope()).places.of(path, source)
    try:
        with one_read():
            subagent = subagent_of(path, store, source, transcripts)
            if subagent is not None:
                return subagent_worked(subagent, work)
            return worked(path, store, transcripts, work)
    except OSError as error:
        transcripts.record(error)
        return None


class Boundary(NamedTuple):
    query: Query
    nth: int = NEWEST

    def seek(self) -> Query:
        return copy.replace(self.query, newest=self.nth)


type Placed = tuple[Stored | None, bytes]
type NewestLine = tuple[Stored, bytes] | None


def boundary_found(held: Held, boundary: Boundary) -> NewestLine:
    found = held.selected(boundary.seek())
    return found[0] if len(found) == boundary.nth else None


def after_row(held: Held, query: Query, after: int) -> list[tuple[Stored, bytes]]:
    return held.selected(copy.replace(query, after=max(query.after, after)))


def newest_judged(judged: list[tuple[Stored, bytes]]) -> int:
    return max(stored.rowid for stored, _ in judged)


def since_stored(
    path: str | None,
    boundary: Boundary | None,
    query: Query,
    *,
    transcripts: Source,
    include_partial: bool = False,
    include_spoken: bool = False,
) -> list[Placed] | Missing | None:
    if not query.bounded():
        raise ValueError(UNBOUNDED_QUERY)
    if boundary is None and not query.narrow():
        raise ValueError(UNNARROWED_SINCE)

    def read(held: Held) -> list[Placed]:
        found = None if boundary is None else boundary_found(held, boundary)
        lines: list[Placed] = [] if found is None else [found]
        after = NO_ROW if found is None else found[0].rowid
        lines.extend(after_row(held, query, after))
        if include_spoken:
            lines.extend(spoken_after(held, after))
        if include_partial and held.pin.partial:
            lines.append((None, held.pin.partial))
        return lines

    return in_snapshot(path, transcripts, read, [])


JSON_ROOT = "$"
JSON_PATH_JOIN = "."


def json_path(*keys: str) -> str:
    return literal(JSON_PATH_JOIN.join((JSON_ROOT, *keys)))


MESSAGE_CONTENT = json_path(claude_code_protocol.MESSAGE, claude_code_protocol.CONTENT)
WRITTEN_BODIES = COLUMN_JOIN.join(
    json_path(claude_code_protocol.TOOL_INPUT_FIELD, field)
    for field in (
        claude_code_protocol.CONTENT,
        claude_code_protocol.OLD_STRING,
        claude_code_protocol.NEW_STRING,
        claude_code_protocol.NEW_SOURCE,
    )
)
SPOKEN_KINDS = listed((claude_code_protocol.TEXT, claude_code_protocol.TOOL_USE))
SPOKEN_BLOCKS = (
    f"SELECT json_group_array(json_remove(piece.value, {WRITTEN_BODIES}) ORDER BY piece.id) "
    f"FROM json_each({BODY}, {MESSAGE_CONTENT}) AS piece "
    f"WHERE CASE piece.type WHEN 'object' THEN piece.value ->> {json_path(claude_code_protocol.TYPE)} END "
    f"IN ({SPOKEN_KINDS})"
)
SPOKEN_RECORD = (
    f"json_object({literal(claude_code_protocol.TYPE)}, {TYPE}, "
    f"{literal(claude_code_protocol.TIMESTAMP)}, {BODY} -> {json_path(claude_code_protocol.TIMESTAMP)}, "
    f"{literal(claude_code_protocol.MESSAGE)}, "
    f"json_object({literal(claude_code_protocol.CONTENT)}, json(({SPOKEN_BLOCKS}))))"
)
SPOKEN_BODY = f"CASE json_valid({BODY}) WHEN 1 THEN {SPOKEN_RECORD} ELSE {BODY} END"
SPOKEN_STARTS = " UNION ".join(
    f"SELECT {START} FROM {RECORDS} INDEXED BY {branch_index_name(branch)} WHERE ({branch.records}) AND {START} > ?"
    for branch in (ASSISTANT_TEXT_BRANCH, ASSISTANT_USE_BRANCH)
)
SPOKEN_SINCE = f"SELECT {START}, {SPOKEN_BODY} FROM {RECORDS} WHERE {START} IN ({SPOKEN_STARTS}) ORDER BY {START}"


def spoken_after(held: Held, after: int) -> list[Placed]:
    lines = (
        (int(start), str(body).encode(text_lines.UTF8) + LINE_BREAK)
        for start, body in held.read(SPOKEN_SINCE, (after, after))
    )
    return [(Stored(start, columns.row_of(line, start)), line) for start, line in lines]


class SurfacedPin(NamedTuple):
    surfaced_at: int
    place: int
    said: str


class GoalReads(NamedTuple):
    decided: NewestLine = None
    typed: NewestLine = None
    surfaced: SurfacedPin | None = None


NO_GOAL_READS = GoalReads()
PINNED_REMOVES = Query(
    types=frozenset({claude_code_protocol.QUEUE_OPERATION}),
    operations=frozenset({claude_code_protocol.REMOVE}),
    operation_reasons=frozenset({claude_code_protocol.ABSORBED_MID_TURN}),
    pins_goal=True,
)
SURFACING = Query(surfaces_mid_turn=True)
SURFACED_PINS = "surfaced_pins"


def newest_line(held: Held, query: Query) -> NewestLine:
    found = held.selected(copy.replace(query, newest=NEWEST))
    return found[0] if found else None


def absorbed_before(held: Held, said: str, before: int) -> bool:
    rows = Rows(held.read)
    query = copy.replace(PINNED_REMOVES, before=before)
    for candidate in candidates(held.read, query, paging(DESCENDING, held.transcripts.page_rows, NEWEST)):
        stored, _ = rows.stored(candidate)
        record = stored.row.record
        if record is not None and row_matches(query, stored.row, rows) and columns.absorbed_said(record) == said:
            return True
    return False


def absorbed_pin(held: Held, stored: Stored) -> SurfacedPin | None:
    record = stored.row.record
    texts = columns.surfaced_said(record) if record is not None else []
    for place, said in reversed(list(enumerate(texts))):
        if columns.goal_pinned(said) is not None and absorbed_before(held, said, stored.rowid):
            return SurfacedPin(stored.rowid, place, said)
    return None


def judged_surfacing(held: Held, after: int) -> dict[int, bool]:
    query = copy.replace(SURFACING, after=after)
    paged = paging(ASCENDING, held.transcripts.page_rows)
    return {stored.rowid: absorbed_pin(held, stored) is not None for stored, _ in matching(held.read, query, paged)}


def surfaced_pin(held: Held, floor: int, before: int | None = None) -> SurfacedPin | None:
    judge = judge_names.judge_name(absorbed_pin)
    through = held.read(JUDGED_THROUGH, (judge, SURFACED_PINS))
    judged = judged_surfacing(held, int(through[0][0]) if through else NO_ROW)
    asked = (judge, SURFACED_PINS, floor, held.reached() if before is None else before) * len(ASK_ENDS)
    if judged:
        saved: list[Statement] = [
            (SAVE_ASK, (judge, SURFACED_PINS, rowid)) for rowid, pinned_goal in judged.items() if pinned_goal
        ]
        saved.append((SAVE_JUDGED, (judge, SURFACED_PINS, max(judged))))
        bounds = ask_bounds(held.written_then_read(saved, ASK_BOUNDS, asked))
    else:
        bounds = ask_bounds(held.read(ASK_BOUNDS, asked))
    if bounds is None:
        return None
    _, newest = bounds
    stored, _ = Rows(held.read).at(newest)
    return absorbed_pin(held, stored)


def pins_of(held: Held, typed: Query, before: int | None = None) -> tuple[NewestLine, SurfacedPin | None]:
    typed_line = newest_line(held, copy.replace(typed, before=before))
    floor = NO_ROW if typed_line is None else typed_line[0].rowid
    return typed_line, surfaced_pin(held, floor, before)


def goal_reads(path: str | None, decided: Query, typed: Query, *, transcripts: Source) -> GoalReads | Missing | None:
    def read(held: Held) -> GoalReads:
        return GoalReads(newest_line(held, decided), *pins_of(held, typed))

    return in_snapshot(path, transcripts, read, NO_GOAL_READS)


class PinRank(enum.IntEnum):
    TYPED = 0
    SURFACED = 1
    RIDER = 2


OWN_PLACE = 0


class PinAt(NamedTuple):
    start: int
    rank: PinRank
    place: int
    pin: str


def typed_pin(found: NewestLine) -> PinAt | None:
    record = found[0].row.record if found is not None else None
    if found is None or record is None:
        return None
    start = found[0].row.start
    typed = columns.goal_pinned(columns.typed_said(record))
    if typed is not None:
        return PinAt(start, PinRank.TYPED, OWN_PLACE, typed)
    rider = columns.goal_pinned(columns.rider_said(record))
    return None if rider is None else PinAt(start, PinRank.RIDER, OWN_PLACE, rider)


def surfaced_pin_at(found: SurfacedPin | None) -> PinAt | None:
    pin = columns.goal_pinned(found.said) if found is not None else None
    if found is None or pin is None:
        return None
    return PinAt(found.surfaced_at, PinRank.SURFACED, found.place, pin)


def newest_pin(typed: NewestLine, surfaced: SurfacedPin | None) -> PinAt | None:
    pins = [pin for pin in (typed_pin(typed), surfaced_pin_at(surfaced)) if pin is not None]
    return max(pins, key=lambda pin: (pin.start, pin.rank, pin.place)) if pins else None


def decided_command(found: NewestLine) -> str | None:
    record = found[0].row.record if found is not None else None
    return columns.goal_condition(record) if record is not None and columns.goal_met(record) is False else None


def goal_achieved(found: NewestLine) -> bool:
    record = found[0].row.record if found is not None else None
    return record is not None and columns.goal_met(record) is True


def pin_run_start(held: Held, typed: Query, pin: PinAt) -> PinAt:
    first = pin
    while (earlier := newest_pin(*pins_of(held, typed, first.start))) is not None and earlier.pin == pin.pin:
        first = earlier
    return first


def goal_moment(path: str | None, decided: Query, typed: Query, *, transcripts: Source) -> datetime | Missing | None:
    def read(held: Held) -> datetime | None:
        found = newest_line(held, decided)
        if found is not None and decided_command(found) is not None:
            start = found_start(held, RUN_OF, (found[0].rowid,))
        else:
            pin = newest_pin(*pins_of(held, typed))
            if pin is None:
                return None
            start = max(pin_run_start(held, typed, pin).start, found_start(held, NEWEST_REACHED, ()))
        record = Rows(held.read).at(start)[0].row.record if start != NO_ROW else None
        return None if record is None else columns.record_at(record)

    return in_snapshot(path, transcripts, read, None)


class InputLine(NamedTuple):
    start: int
    order: int
    record: dict[str, Any]
    queued_from: int | None = None
    rider: bool = False


class InputReads(NamedTuple):
    taken: InputLine | None = None
    base: InputLine | None = None


NO_INPUT_READS = InputReads()
INPUT_BASES = Query(
    either=(
        Query(origin_kinds=frozenset({claude_code_protocol.HUMAN})),
        Query(carries_rider=True),
    )
)
CLOSED_MATCH = (
    f"SELECT {ENTRY}, {TAKEN_BY} FROM {QUEUE} INDEXED BY {QUEUE_CLOSED_INDEX[0]} WHERE {CLOSED_BY} = ? AND "
    f"{CONTENT} = ? ORDER BY {ENTRY} LIMIT 1"
)
NEWEST_TAKEN = (
    f"SELECT {ENTRY}, {TAKEN_BY} FROM {QUEUE} INDEXED BY {OPERATOR_TAKEN_INDEX[0]} WHERE "
    f"{all_of(TAKEN_OPEN, OPERATOR_QUEUED)} AND {TAKEN_BY} < ? ORDER BY {TAKEN_BY} DESC LIMIT 1"
)


def operator_queued(content: object) -> bool:
    return isinstance(content, str) and not content.lstrip().startswith(claude_code_protocol.NOT_OPERATOR_QUEUE_OPENS)


def input_base(held: Held) -> InputLine | None:
    rows = Rows(held.read)
    for candidate in candidates(held.read, INPUT_BASES, paging(DESCENDING, held.transcripts.page_rows, NEWEST)):
        stored, _ = rows.stored(candidate)
        record = stored.row.record
        if record is None:
            continue
        if columns.origin_kind(record) == claude_code_protocol.HUMAN:
            matched = held.read(CLOSED_MATCH, (stored.rowid, columns.queue_text(columns.plain_content(record))))
            if not matched:
                return InputLine(stored.rowid, stored.rowid, record)
            [(entry, taken_by)] = matched
            order = stored.rowid if taken_by is None else int(taken_by)
            return InputLine(stored.rowid, order, record, int(entry))
        if columns.rider_said(record) is not None:
            return InputLine(stored.rowid, stored.rowid, record, rider=True)
    return None


def newest_taken(held: Held) -> InputLine | None:
    before = FURTHEST
    while found := held.read(NEWEST_TAKEN, (before,)):
        [(entry, taken_by)] = found
        record = Rows(held.read).at(int(entry))[0].row.record
        if record is not None and operator_queued(record.get(claude_code_protocol.CONTENT)):
            return InputLine(int(entry), int(taken_by), record, int(entry))
        before = int(taken_by)
    return None


def input_reads(path: str | None, *, transcripts: Source) -> InputReads | Missing | None:
    def read(held: Held) -> InputReads:
        return InputReads(newest_taken(held), input_base(held))

    return in_snapshot(path, transcripts, read, NO_INPUT_READS)


type PeerAsk = tuple[str, dict[str, Any]]
type PendingAsk = tuple[int, str, dict[str, Any]]
UNANSWERED_ADDRESSES = (
    f"SELECT {ADDRESS}, {ANSWERED} FROM {ADDRESSES} INDEXED BY {UNANSWERED_INDEX[0]} WHERE {UNANSWERED}"
)
SENT_FROM = f"SELECT {ADDRESS} FROM {ADDRESSES} INDEXED BY {SENT_INDEX[0]} WHERE {ANSWERED} >= ?"
DELIVERED_AFTER = (
    f"SELECT {RECORD} FROM {DELIVERIES} INDEXED BY {DELIVERY_INDEX[0]} WHERE {ADDRESS} = ? AND "
    f"{RECORD} > ? ORDER BY {RECORD}"
)
JUDGED_THROUGH = f"SELECT {THROUGH} FROM {JUDGED} WHERE {JUDGE} = ? AND {ADDRESS} = ?"
SAVE_ASK = insert(ASKS, (JUDGE, ADDRESS, RECORD), KEEP_FIRST)
SAVE_JUDGED = (
    f"INSERT INTO {JUDGED}({JUDGE}, {ADDRESS}, {THROUGH}) VALUES (?, ?, ?) ON CONFLICT({JUDGE}, {ADDRESS}) "
    f"DO UPDATE SET {THROUGH} = MAX({THROUGH}, excluded.{THROUGH})"
)
ASKED_RANGE = f"FROM {ASKS} WHERE {JUDGE} = ? AND {ADDRESS} = ? AND {RECORD} > ? AND {RECORD} < ?"
ASK_ENDS = ("MIN", "MAX")
ASK_BOUNDS = " UNION ALL ".join(f"SELECT {end}({RECORD}) {ASKED_RANGE}" for end in ASK_ENDS)
ECHOED = (
    f"SELECT 1 FROM {RECORDS} INDEXED BY {COMMAND_INDEX[0]} WHERE {COMMAND_UUID} = ? AND {START} < ? AND NOT EXISTS "
    f"(SELECT 1 FROM {RECORDS} AS earlier INDEXED BY {SOURCE_INDEX[0]} WHERE earlier.{SOURCE_UUID} = ? AND "
    f"earlier.{START} < ?) LIMIT 1"
)


def echoes(held: Held, start: int, record: dict[str, Any]) -> bool:
    echo_of = columns.source_uuid(record)
    return echo_of is not None and bool(held.read(ECHOED, (echo_of, start, echo_of, start)))


type AsksReply = Callable[[str], bool]


def asks_of(held: Held, rows: Rows, start: int, address: str, asks: AsksReply) -> bool:
    stored, _ = rows.at(start)
    record = stored.row.record
    if record is None or echoes(held, stored.rowid, record):
        return False
    return any(
        block.address == address and block.body is not None and asks(block.body)
        for block in columns.peer_blocks(record)
    )


def ask_bounds(found: list[tuple[Any, ...]]) -> tuple[int, int] | None:
    (oldest,), (newest,) = found
    return None if oldest is None or newest is None else (int(oldest), int(newest))


def judged_asks(held: Held, judge: str, address: str, answered: int, asks: AsksReply) -> tuple[int, int] | None:
    rows = Rows(held.read)
    through = held.read(JUDGED_THROUGH, (judge, address))
    floor = max(answered, int(through[0][0])) if through else answered
    unjudged = list(dict.fromkeys(int(start) for (start,) in held.read(DELIVERED_AFTER, (address, floor))))
    asked = (judge, address, answered, held.reached()) * len(ASK_ENDS)
    if not unjudged:
        return ask_bounds(held.read(ASK_BOUNDS, asked))
    saved: list[Statement] = [
        (SAVE_ASK, (judge, address, start)) for start in unjudged if asks_of(held, rows, start, address, asks)
    ]
    saved.append((SAVE_JUDGED, (judge, address, max(unjudged))))
    return ask_bounds(held.written_then_read(saved, ASK_BOUNDS, asked))


def open_asks(held: Held, judge: str, address: str, answered: int, asks: AsksReply) -> PendingAsk | None:
    bounds = judged_asks(held, judge, address, answered, asks)
    if bounds is None:
        return None
    oldest, newest = bounds
    stored, _ = Rows(held.read).at(newest)
    record = stored.row.record
    return None if record is None else (oldest, address, record)


def asked_first(pending: PendingAsk) -> tuple[int, str]:
    oldest, address, _ = pending
    return oldest, address


def pending_peer_asks(path: str | None, asks: AsksReply, *, transcripts: Source) -> list[PeerAsk] | Missing | None:
    judge = judge_names.judge_name(asks)

    def read(held: Held) -> list[PeerAsk]:
        pending: list[PendingAsk] = []
        for address, answered in held.read(UNANSWERED_ADDRESSES, NO_VALUES):
            asked = open_asks(held, judge, str(address), int(answered), asks)
            if asked is not None:
                pending.append(asked)
        return [(address, record) for _, address, record in sorted(pending, key=asked_first)]

    return in_snapshot(path, transcripts, read, [])


type RecordTest = Callable[[dict[str, Any]], bool]


TALLY_HELD = f"SELECT {THROUGH}, {TALLY} FROM {TALLIES} WHERE {JUDGE} = ? AND {ADDRESS} = ?"
SAVE_TALLY = (
    f"INSERT INTO {TALLIES}({JUDGE}, {ADDRESS}, {THROUGH}, {TALLY}) VALUES (?, ?, ?, ?) "
    f"ON CONFLICT({JUDGE}, {ADDRESS}) DO UPDATE SET {THROUGH} = excluded.{THROUGH}, "
    f"{TALLY} = {TALLY} + excluded.{TALLY} WHERE {THROUGH} = ?"
)
NO_TALLY = 0
type RecordWeight = Callable[[dict[str, Any]], int]


def tallied(held: Held, judge: str, key: str, query: Query, weigh: RecordWeight) -> int:
    found = held.read(TALLY_HELD, (judge, key))
    floor, tally = (int(found[0][0]), int(found[0][1])) if found else (NO_ROW, NO_TALLY)
    unjudged = after_row(held, query, floor)
    if not unjudged:
        return tally
    added = sum(weigh(stored.row.record) for stored, _ in unjudged if stored.row.record is not None)
    saved: list[Statement] = [(SAVE_TALLY, (judge, key, newest_judged(unjudged), added, floor))]
    [(_, total)] = held.written_then_read(saved, TALLY_HELD, (judge, key))
    return int(total)


def judged_tally(
    path: str | None, judge: str, key: str, query: Query, weigh: RecordWeight, *, transcripts: Source
) -> int | Missing | None:
    def read(held: Held) -> int:
        return tallied(held, judge, key, query, weigh)

    return in_snapshot(path, transcripts, read, NO_TALLY)


SOURCED = f"SELECT {START} FROM {RECORDS} INDEXED BY {SOURCE_INDEX[0]} WHERE {SOURCE_UUID} = ? AND {START} < ?"


def sourced_starts(held: Held, found: list[tuple[Stored, bytes]]) -> set[int]:
    commands = {command for stored, _ in found for command in [stored_command(stored)] if command is not None}
    return {int(start) for command in commands for (start,) in held.read(SOURCED, (command, held.reached()))}


def stored_command(stored: Stored) -> str | None:
    return None if stored.row.record is None else columns.command_uuid(stored.row.record)


def placed_order(placed: tuple[Stored, bytes]) -> int:
    stored, _ = placed
    return stored.rowid


NEXT_CHARACTER = 1
SAVE_PHRASE = insert(PHRASES, (JUDGE, LEAD, RECORD), KEEP_FIRST)
PHRASE_RECORDS = f"SELECT {RECORD} FROM {PHRASES} WHERE {JUDGE} = ? AND {LEAD} >= ? AND {LEAD} < ? AND {RECORD} < ?"
type RecordLeads = Callable[[dict[str, Any]], Iterable[str]]


def past(prefix: str) -> str:
    return prefix[:-NEXT_CHARACTER] + chr(ord(prefix[-NEXT_CHARACTER]) + NEXT_CHARACTER)


class Phrase(NamedTuple):
    judge: str
    leads: RecordLeads
    seek: str
    test: RecordTest


class NewLines(NamedTuple):
    through: int
    rows: list[tuple[Stored, bytes]]
    saved: list[Statement]


type FindNewLines = Callable[[Held, int], NewLines | None]


def lines_of(query: Query) -> FindNewLines:
    def find(held: Held, floor: int) -> NewLines | None:
        rows = after_row(held, query, floor)
        return NewLines(newest_judged(rows), rows, []) if rows else None

    return find


PROMPTS_AFTER = (
    f"SELECT {START}, {BODY} ->> {literal(claude_code_protocol.LAST_PROMPT)} FROM {RECORDS} "
    f"INDEXED BY {SET_INDEXES[TYPE][0]} WHERE {equals(TYPE, claude_code_protocol.LAST_PROMPT_RECORD)} "
    f"AND {START} > ? ORDER BY {START}"
)
PHRASE_HELD = f"SELECT 1 FROM {PHRASES} WHERE {JUDGE} = ? AND {LEAD} = ? LIMIT 1"
WHOLE_PROMPT = ".whole"


def distinct_prompts(judge: str) -> FindNewLines:
    whole = judge + WHOLE_PROMPT

    def find(held: Held, floor: int) -> NewLines | None:
        written = held.read(PROMPTS_AFTER, (floor,))
        if not written:
            return None
        first: dict[str, int] = {}
        for start, text in written:
            if text is not None:
                first.setdefault(str(text), int(start))
        fresh = {text: start for text, start in first.items() if not held.read(PHRASE_HELD, (whole, text))}
        rows = Rows(held.read)
        kept: list[Statement] = [(SAVE_PHRASE, (whole, text, start)) for text, start in fresh.items()]
        return NewLines(int(written[-1][0]), [rows.at(start) for start in fresh.values()], kept)

    return find


def phrase_starts(held: Held, find: FindNewLines, phrase: Phrase) -> set[int]:
    judge, leads, seek, _ = phrase
    through = held.read(JUDGED_THROUGH, (judge, PHRASES))
    floor = int(through[0][0]) if through else NO_ROW
    asked = (judge, seek, past(seek), held.reached())
    unjudged = find(held, floor)
    if unjudged is None:
        return {int(record) for (record,) in held.read(PHRASE_RECORDS, asked)}
    saved: list[Statement] = [
        (SAVE_PHRASE, (judge, lead, stored.rowid))
        for stored, _ in unjudged.rows
        if stored.row.record is not None
        for lead in leads(stored.row.record)
    ]
    saved += [*unjudged.saved, (SAVE_JUDGED, (judge, PHRASES, unjudged.through))]
    return {int(record) for (record,) in held.written_then_read(saved, PHRASE_RECORDS, asked)}


def phrase_matches(
    path: str | None, query: Query, phrase: Phrase, *, transcripts: Source
) -> list[tuple[Stored, bytes]] | Missing | None:
    return found_phrases(path, lines_of(query), phrase, transcripts=transcripts)


def prompt_matches(
    path: str | None, phrase: Phrase, *, transcripts: Source
) -> list[tuple[Stored, bytes]] | Missing | None:
    return found_phrases(path, distinct_prompts(phrase.judge), phrase, transcripts=transcripts)


def found_phrases(
    path: str | None, find: FindNewLines, phrase: Phrase, *, transcripts: Source
) -> list[tuple[Stored, bytes]] | Missing | None:
    def read(held: Held) -> list[tuple[Stored, bytes]]:
        rows = Rows(held.read)
        starts = sorted(phrase_starts(held, find, phrase))
        found = [
            (stored, line)
            for stored, line in (rows.at(start) for start in starts)
            if stored.row.record is not None and phrase.test(stored.row.record)
        ]
        known = {stored.rowid for stored, _ in found}
        found += [rows.at(start) for start in sorted(sourced_starts(held, found) - known)]
        return sorted(found, key=placed_order)

    return in_snapshot(path, transcripts, read, [])


def sent_since(path: str | None, since: datetime | None, *, transcripts: Source) -> list[str] | Missing | None:
    def read(held: Held) -> list[str]:
        floor = text_lines.FILE_START if since is None else since_floor(held.read, since)
        return [] if floor is None else sorted(str(address) for (address,) in held.read(SENT_FROM, (floor,)))

    return in_snapshot(path, transcripts, read, [])


class DocRow(NamedTuple):
    rowid: int
    record: int
    ordinal: int
    entry: int
    tool_use_id: str | None
    kind: str
    action: str | None
    op: str | None
    page: str | None
    collection: str | None
    doc: str | None
    version: str | None
    data: str | None
    target: str | None
    is_error: bool | None


CANDIDATE = "candidate"
WRITTEN = "written"


def doc_select(table: str) -> str:
    return COLUMN_JOIN.join(f"{table}.{column}" for column in (ROWID, *DOC_COLUMNS))


DOC_PAGE = f"SELECT {{columns}} FROM {DOCS} INDEXED BY {{index}} WHERE {{terms}} ORDER BY {ROWID} {{order}} LIMIT ?"
DOC_STEP = f"SELECT {{columns}} FROM {DOCS} INDEXED BY {{index}} WHERE {{terms}} ORDER BY {{keys}} LIMIT 1"
FIELD_DOCS_JOINED = (
    f"SELECT {{columns}} FROM {ENTRY_FIELDS} AS {WRITTEN} JOIN {DOCS} AS {CANDIDATE} INDEXED BY {{index}} "
    f"ON {{placed}} WHERE {{terms}} AND {CANDIDATE}.{COLLECTION} = ?"
)


def doc_page(index: tuple[str, str], terms: tuple[str, ...], order: str) -> str:
    return DOC_PAGE.format(columns=doc_select(DOCS), index=index[0], terms=AND.join(terms), order=order)


KEY_TERMS = (f"{COLLECTION} = ?", f"{DOC} = ?", f"{KIND} = ?")
KEY_DOCS = doc_page(DOC_KEY_INDEX, (*KEY_TERMS, f"{PAGE} IS ?", f"{ROWID} < ?"), DESCENDING)
READ_DONE_DOCS = (
    f"SELECT {doc_select(DOCS)} FROM {DOCS} INDEXED BY {DOC_READ_DONE_INDEX[0]} WHERE "
    f"{AND.join((DOC_READ_DONE, f'{PAGE} IS ?', f'{COLLECTION} = ?', f'{RECORD} > ?'))} ORDER BY {RECORD} LIMIT ?"
)
BARE_DOCS = doc_page(DOC_BARE_INDEX, (DOC_BARE, f"{COLLECTION} = ?", f"{ROWID} > ?"), ASCENDING)
WRITES_OF_USE = (
    f"SELECT {doc_select(DOCS)} FROM {DOCS} INDEXED BY {DOC_USE_INDEX[0]} WHERE "
    f"{AND.join((f'{TOOL_USE_ID} = ?', DOC_WRITTEN))} ORDER BY {ROWID}"
)
ROW_DOCS = f"SELECT {doc_select(DOCS)} FROM {DOCS} WHERE {ROWID} = ?"
PREFIX_DOCS = (
    f"SELECT {doc_select(DOCS)} FROM {DOCS} INDEXED BY {DOC_WRITTEN_INDEX[0]} WHERE "
    f"{AND.join((DOC_WRITTEN, f'{COLLECTION} = ?', f'{DOC} >= ?', f'{DOC} < ?'))}"
)


def field_docs(*terms: str) -> str:
    placed = AND.join(f"{CANDIDATE}.{column} = {WRITTEN}.{column}" for column in (RECORD, ORDINAL, ENTRY))
    return FIELD_DOCS_JOINED.format(
        columns=doc_select(CANDIDATE), index=DOC_PLACE_INDEX[0], placed=placed, terms=AND.join(terms)
    )


FIELD_DOCS = field_docs(f"{WRITTEN}.{FIELD} = ?")
FIELD_OP_DOCS = field_docs(f"{WRITTEN}.{FIELD} = ?", f"{WRITTEN}.{OP} = ?")


class DistinctDocs(NamedTuple):
    keys: tuple[str, ...]
    first: str
    afters: tuple[str, ...]


def distinct_step(index: tuple[str, str], terms: tuple[str, ...], keys: tuple[str, ...]) -> str:
    return DOC_STEP.format(
        columns=doc_select(DOCS), index=index[0], terms=AND.join(terms), keys=COLUMN_JOIN.join((*keys, ROWID))
    )


def later_at(terms: tuple[str, ...], keys: tuple[str, ...], place: int) -> tuple[str, ...]:
    return (*terms, *(f"{key} = ?" for key in keys[:place]), f"{keys[place]} > ?")


def distinct_docs(
    index: tuple[str, str], fixed: tuple[str, ...], keys: tuple[str, ...], floor: tuple[str, ...] = ()
) -> DistinctDocs:
    terms = (*fixed, *(f"{key}{IS_NOT_NULL}" for key in keys))
    afters = tuple(distinct_step(index, later_at(terms, keys, place), keys) for place in reversed(range(len(keys))))
    return DistinctDocs(keys, distinct_step(index, (*terms, *floor), keys), afters)


FOUND_VERSIONS = distinct_docs(DOC_FOUND_INDEX, (DOC_FOUND, f"{COLLECTION} = ?", f"{PAGE} IS ?"), (DOC, VERSION))
PUBLISHED_PAIRS = distinct_docs(DOC_PAGE_INDEX, (DOC_PUBLISHED,), (TARGET, PAGE))
WRITTEN_DOCS = distinct_docs(DOC_WRITTEN_INDEX, (DOC_WRITTEN, f"{COLLECTION} = ?"), (DOC,))
FOUND_RANGE = distinct_docs(
    DOC_FOUND_KEY_INDEX, (DOC_FOUND, f"{COLLECTION} = ?", f"{DOC} < ?"), (DOC, PAGE), (f"{DOC} >= ?",)
)
DOC_WALKS = (FOUND_VERSIONS, PUBLISHED_PAIRS, WRITTEN_DOCS, FOUND_RANGE)
DOC_STATEMENTS = frozenset(
    {
        KEY_DOCS,
        READ_DONE_DOCS,
        BARE_DOCS,
        ROW_DOCS,
        PREFIX_DOCS,
        FIELD_DOCS,
        FIELD_OP_DOCS,
        *(step for walk in DOC_WALKS for step in (walk.first, *walk.afters)),
    }
)


def doc_rows(
    path: str | None, statement: str, values: Sequence[Any], *, transcripts: Source
) -> list[DocRow] | Missing | None:
    if statement not in DOC_STATEMENTS:
        raise ValueError(UNBOUNDED_QUERY)

    def read(held: Held) -> list[DocRow]:
        return [DocRow(*row) for row in held.read(statement, values)]

    return in_snapshot(path, transcripts, read, [])


def newest_ask(path: str | None, judge: str, address: str, *, transcripts: Source) -> int | Missing | None:
    def read(held: Held) -> int:
        bounds = ask_bounds(held.read(ASK_BOUNDS, (judge, address, NO_ROW, FURTHEST) * len(ASK_ENDS)))
        return NO_ROW if bounds is None else bounds[1]

    return in_snapshot(path, transcripts, read, NO_ROW)


class TaskRow(NamedTuple):
    task: str
    tool_use_id: str
    output_file: str | None
    agent: bool
    record: int
    called: int | None
    ended: int | None
    stopped: int | None


class UseRow(NamedTuple):
    tool_use_id: str
    record: int
    name: str | None
    answered: int | None
    settled: int | None


OPEN_USES = (
    f"SELECT {COLUMN_JOIN.join(USE_COLUMNS)} FROM {USES} INDEXED BY {USE_OPEN_INDEX[0]} WHERE {USE_OPEN} AND "
    f"{NAME} = ? ORDER BY {RECORD}"
)


TASK_SELECT = (
    f"SELECT {COLUMN_JOIN.join(TASK_COLUMNS)} FROM {TASKS} INDEXED BY {{index}} WHERE {{terms}} ORDER BY {RECORD}"
)


def task_select(index: tuple[str, str], open_term: str) -> str:
    return TASK_SELECT.format(index=index[0], terms=open_term)


OPEN_TASKS = task_select(TASK_OPEN_INDEX, TASK_OPEN)
OPEN_AGENTS = task_select(TASK_AGENT_INDEX, TASK_AGENT_OPEN)
NAMED_TASK = f"SELECT {COLUMN_JOIN.join(TASK_COLUMNS)} FROM {TASKS} WHERE {TASK} = ?"


def open_uses(path: str | None, name: str, *, transcripts: Source) -> list[UseRow] | Missing | None:
    def read(held: Held) -> list[UseRow]:
        return [UseRow(*row) for row in held.read(OPEN_USES, (name,))]

    return in_snapshot(path, transcripts, read, [])


def task_rows(
    path: str | None, statement: str, values: Sequence[Any], *, transcripts: Source
) -> list[TaskRow] | Missing | None:
    def read(held: Held) -> list[TaskRow]:
        return [TaskRow(*row) for row in held.read(statement, values)]

    return in_snapshot(path, transcripts, read, [])


def open_tasks(path: str | None, *, transcripts: Source) -> list[TaskRow] | Missing | None:
    return task_rows(path, OPEN_TASKS, NO_VALUES, transcripts=transcripts)


def open_agents(path: str | None, *, transcripts: Source) -> list[TaskRow] | Missing | None:
    return task_rows(path, OPEN_AGENTS, NO_VALUES, transcripts=transcripts)


KNOWN_USE = f"SELECT {TOOL_USE_ID} FROM {USES} WHERE {TOOL_USE_ID} = ?"


def keys_held(
    path: str | None, statement: str, keys: Collection[str], transcripts: Source
) -> set[str] | Missing | None:
    def read(held: Held) -> set[str]:
        return {row[0] for key in sorted(keys) for row in held.read(statement, (key,))}

    return in_snapshot(path, transcripts, read, set())


def known_uses(path: str | None, ids: Collection[str], *, transcripts: Source) -> set[str] | Missing | None:
    return keys_held(path, KNOWN_USE, ids, transcripts)


def ended_among(path: str | None, tasks: Collection[str], *, transcripts: Source) -> set[str] | Missing | None:
    return keys_held(path, ENDED_TASK, tasks, transcripts)


def named_task(path: str | None, task: str, *, transcripts: Source) -> list[TaskRow] | Missing | None:
    return task_rows(path, NAMED_TASK, (task,), transcripts=transcripts)


SETTLED_USES = (
    f"SELECT {TOOL_USE_ID}, {SETTLED} FROM {USES} INDEXED BY {USE_SETTLED_INDEX[0]} WHERE {USE_SETTLED} AND "
    f"{NAME} = ? AND {SETTLED} > ? ORDER BY {SETTLED}"
)
NAMED_USES_AFTER = (
    f"SELECT {TOOL_USE_ID}, {RECORD} FROM {USES} INDEXED BY {USE_NAMED_INDEX[0]} WHERE {NAME} = ? AND {RECORD} > ? "
    f"ORDER BY {RECORD}"
)
FIRST_PIN = (
    f"SELECT {START} FROM {RECORDS} INDEXED BY {GOAL_CONDITION_INDEX[0]} WHERE {PINNED_CONDITION} AND "
    f"{GOAL_CONDITION} = ? ORDER BY {START} LIMIT 1"
)
NEWEST_REACHED = (
    f"SELECT {START} FROM {RECORDS} INDEXED BY {GOAL_REACHED_INDEX[0]} WHERE {GOAL_REACHED} "
    f"ORDER BY {START} DESC LIMIT 1"
)
NEWEST_USES = (
    f"SELECT {TOOL_USE_ID}, {RECORD} FROM {USES} INDEXED BY {USE_NAMED_INDEX[0]} WHERE {NAME} = ? AND {RECORD} < ? "
    f"ORDER BY {RECORD} DESC LIMIT ?"
)
SAVE_SHELL_EDIT = insert(SHELL_EDITS, SHELL_EDIT_COLUMNS, KEEP_FIRST)
SAVE_HISTORY_GATE = insert(HISTORY_GATES, HISTORY_GATE_COLUMNS, KEEP_FIRST)
HISTORY_PAGE = (
    f"SELECT {RECORD}, {TOOL_USE_ID} FROM {HISTORY_GATES} INDEXED BY {SETTLING_GATE_INDEX[0]} WHERE "
    f"{SETTLING_GATE} AND {JUDGE} = ? AND {HISTORY} = ? AND {RECORD} < ? ORDER BY {RECORD} DESC LIMIT ?"
)
CHECKOUT_PAGE = (
    f"SELECT {RECORD}, {TOOL_USE_ID} FROM {HISTORY_GATES} INDEXED BY {CHECKOUT_GATE_INDEX[0]} WHERE "
    f"{CHECKOUT_GATE} AND {JUDGE} = ? AND {HISTORY} = ? AND {CHECKOUT} = ? AND {RECORD} < ? "
    f"ORDER BY {RECORD} DESC LIMIT ?"
)


EDIT_SELECT = f"SELECT {RECORD}, {TARGET}, {TOOL_USE_ID} FROM {{table}} INDEXED BY {{index}} WHERE {{terms}}"
LEAST_TARGET = f"SELECT MIN({TARGET}) FROM {{table}} INDEXED BY {{index}} WHERE {{terms}}"
NEWEST_FIRST = f" ORDER BY {RECORD} DESC LIMIT ?"


def edit_select(table: str, index: tuple[str, str], terms: str) -> str:
    return EDIT_SELECT.format(table=table, index=index[0], terms=terms)


TOOL_EDITS_NAMED = edit_select(BLOCKS, TARGET_NAME_INDEX, all_of(f"{NAME} = ?", f"{TARGET_NAME} = ?", USE_BLOCK))
TOOL_EDITS_FROM = edit_select(BLOCKS, NAME_INDEX, all_of(f"{NAME} = ?", f"{RECORD} >= ?", USE_BLOCK))


class TargetWalk(NamedTuple):
    first: str
    following: str
    newest: str


def target_walk(table: str, index: tuple[str, str], keys: Sequence[str], *narrowing: str) -> TargetWalk:
    keyed = all_of(*(f"{key} = ?" for key in keys))
    newest = edit_select(table, index, all_of(keyed, f"{TARGET} = ?", f"{RECORD} < ?", *narrowing))
    return TargetWalk(
        LEAST_TARGET.format(table=table, index=index[0], terms=all_of(keyed, TARGET + IS_NOT_NULL)),
        LEAST_TARGET.format(table=table, index=index[0], terms=all_of(keyed, f"{TARGET} > ?")),
        newest + NEWEST_FIRST,
    )


TOOL_TARGETS = target_walk(BLOCKS, TARGET_INDEX, (NAME,), USE_BLOCK)
SHELL_TARGETS = target_walk(SHELL_EDITS, SHELL_EDIT_TARGET_INDEX, (JUDGE,))
NAMED_TOOL_TARGETS = target_walk(BLOCKS, NAMED_TARGET_INDEX, (NAME, TARGET_NAME), USE_BLOCK)
SHELL_EDITS_NAMED = edit_select(SHELL_EDITS, SHELL_EDIT_NAME_INDEX, all_of(f"{JUDGE} = ?", f"{TARGET_NAME} = ?"))
SHELL_EDITS_FROM = edit_select(SHELL_EDITS, SHELL_EDIT_RECORD_INDEX, all_of(f"{JUDGE} = ?", f"{RECORD} >= ?"))


USE_ROW = "used"
ANSWER_ROW = "answer"
EDIT_USES = (
    f"SELECT {USES}.{RECORD}, {USES}.{TOOL_USE_ID}, {USE_ROW}.{TARGET}, {USES}.{ANSWERED}, {ANSWER_ROW}.{IS_ERROR} "
    f"FROM {{source}} LEFT JOIN {BLOCKS} AS {USE_ROW} INDEXED BY {USE_INDEX[0]} ON "
    f"{USE_ROW}.{TOOL_USE_ID} = {USES}.{TOOL_USE_ID} AND {USE_ROW}.{RECORD} = {USES}.{RECORD} AND "
    f"{equals(f'{USE_ROW}.{KIND}', claude_code_protocol.TOOL_USE)} "
    f"LEFT JOIN {BLOCKS} AS {ANSWER_ROW} INDEXED BY {USE_INDEX[0]} ON "
    f"{ANSWER_ROW}.{TOOL_USE_ID} = {USES}.{TOOL_USE_ID} AND {ANSWER_ROW}.{RECORD} = {USES}.{ANSWERED} AND "
    f"{equals(f'{ANSWER_ROW}.{KIND}', claude_code_protocol.TOOL_RESULT)} WHERE {{terms}}"
)
EDIT_USES_FROM = EDIT_USES.format(
    source=f"{USES} INDEXED BY {USE_NAMED_INDEX[0]}", terms=all_of(f"{USES}.{NAME} = ?", f"{USES}.{RECORD} >= ?")
)


NAMED_USES = f"{USES}.{TOOL_USE_ID} IN ({{values}})"
RECORDS_AT = f"SELECT {START}, {LENGTH}, {BODY} FROM {RECORDS} WHERE {START} IN ({{values}})"


CALLS_AFTER = all_of(f"{RECORD} > ?", USE_BLOCK, TOOL_USE_ID + IS_NOT_NULL, CALLED_BY_ASSISTANT)
NEWEST_CALLS_AFTER = (
    f"SELECT {TOOL_USE_ID} FROM {BLOCKS} WHERE {CALLS_AFTER} ORDER BY {RECORD} DESC, {ORDINAL} DESC LIMIT ?"
)


def newest_calls_after(path: str | None, after: int, count: int, *, transcripts: Source) -> list[str] | Missing | None:
    def read(held: Held) -> list[str]:
        return [str(used) for (used,) in held.read(NEWEST_CALLS_AFTER, (after, count))]

    return in_snapshot(path, transcripts, read, [])


def edit_uses_of(count: int) -> str:
    return EDIT_USES.format(source=USES, terms=NAMED_USES.format(values=marks(count)))


def records_at(count: int) -> str:
    return RECORDS_AT.format(values=marks(count))


class EditUse(NamedTuple):
    record: int
    tool_use_id: str
    target: str | None
    answered: bool
    failed: bool


def edit_uses(
    path: str | None, tools: Collection[str], floor: int, ids: Collection[str], *, transcripts: Source
) -> list[EditUse] | Missing | None:
    asks: list[Statement] = [(EDIT_USES_FROM, (tool, floor)) for tool in sorted(tools)]
    asks.extend((edit_uses_of(len(group)), group) for group in grouped(sorted(ids)))

    def read(held: Held) -> list[EditUse]:
        return [
            EditUse(int(at), str(used), target, answered is not None, bool(failed))
            for statement, values in asks
            for at, used, target, answered, failed in held.read(statement, values)
        ]

    return in_snapshot(path, transcripts, read, [])


def rows_at(path: str | None, starts: Collection[int], *, transcripts: Source) -> list[Stored] | Missing | None:
    def read(held: Held) -> list[Stored]:
        rows = Rows(held.read)
        return [
            rows.stored((int(start), int(length), str(body)))[0]
            for group in grouped(sorted(starts))
            for start, length, body in held.read(records_at(len(group)), group)
        ]

    return in_snapshot(path, transcripts, read, [])


class Unjudged(NamedTuple):
    through: int
    uses: list[tuple[str, int]]


class JudgeAsk(NamedTuple):
    judge: str
    scope: str
    statement: str
    names: Collection[str]


def first_pin(path: str | None, condition: str, *, transcripts: Source) -> int | Missing | None:
    def read(held: Held) -> int:
        found = held.read(FIRST_PIN, (condition,))
        return int(found[0][0]) if found else NO_ROW

    return in_snapshot(path, transcripts, read, NO_ROW)


def found_start(held: Held, statement: str, values: Sequence[Any]) -> int:
    found = held.read(statement, values)
    return NO_ROW if not found or found[0][0] is None else int(found[0][0])


def uses_read(held: Held, statement: str, names: Collection[str], values: Sequence[Any]) -> list[tuple[str, int]]:
    stored = sorted(artifact_db_calls.raw_names(frozenset(names)))
    return [(str(used), int(at)) for name in stored for used, at in held.read(statement, (name, *values))]


def unjudged_read(held: Held, judge: str, scope: str, statement: str, names: Collection[str]) -> Unjudged:
    found = held.read(JUDGED_THROUGH, (judge, scope))
    through = int(found[0][0]) if found else NO_ROW
    return Unjudged(through, uses_read(held, statement, names, (through,)))


def unjudged_uses(
    path: str | None, judge: str, scope: str, statement: str, names: Collection[str], *, transcripts: Source
) -> Unjudged | Missing | None:
    def read(held: Held) -> Unjudged:
        return unjudged_read(held, judge, scope, statement, names)

    return in_snapshot(path, transcripts, read, Unjudged(NO_ROW, []))


def unjudged_by(path: str | None, asks: Sequence[JudgeAsk], *, transcripts: Source) -> list[Unjudged] | Missing | None:
    def read(held: Held) -> list[Unjudged]:
        return [unjudged_read(held, *ask) for ask in asks]

    return in_snapshot(path, transcripts, read, [])


class UnjudgedWrites(NamedTuple):
    uses: list[tuple[str, int]]
    rows: list[DocRow]


def first_writes(held: Held, used: str) -> list[DocRow]:
    rows = [DocRow(*row) for row in held.read(WRITES_OF_USE, (used,))]
    return [row for row in rows if row.record == rows[0].record]


def unjudged_writes(
    path: str | None, judge: str, scope: str, names: Collection[str], *, transcripts: Source
) -> UnjudgedWrites | Missing | None:
    def read(held: Held) -> UnjudgedWrites:
        uses = unjudged_read(held, judge, scope, SETTLED_USES, names).uses
        return UnjudgedWrites(uses, [row for used, _ in uses for row in first_writes(held, used)])

    return in_snapshot(path, transcripts, read, UnjudgedWrites([], []))


def named_uses(
    path: str | None, statement: str, names: Collection[str], values: Sequence[Any], *, transcripts: Source
) -> list[tuple[str, int]] | Missing | None:
    def read(held: Held) -> list[tuple[str, int]]:
        return uses_read(held, statement, names, values)

    return in_snapshot(path, transcripts, read, [])


def save_judged(
    path: str | None, judge: str, scope: str, through: int, saved: Sequence[Statement], *, transcripts: Source
) -> bool | Missing | None:
    written = [*saved, (SAVE_JUDGED, (judge, scope, through))]

    def write(held: Held) -> bool:
        return bool(held.written_then_read(written, JUDGED_THROUGH, (judge, scope)))

    return in_snapshot(path, transcripts, write, False)


type Verdicts = tuple[str, Mapping[str, bool]]


def save_judged_by(
    path: str | None,
    reached: Sequence[tuple[str, str, int]],
    saved: Sequence[Statement],
    verdicts: Sequence[Verdicts],
    *,
    transcripts: Source,
) -> bool | Missing | None:
    written = [
        *((SAVE_VERDICT, (judge, used, verdict)) for judge, fresh in verdicts for used, verdict in fresh.items()),
        *saved,
        *((SAVE_JUDGED, through) for through in reached),
    ]

    def write(held: Held) -> bool:
        *judging, _ = reached[-1]
        found = bool(held.written_then_read(written, JUDGED_THROUGH, judging))
        for judge, fresh in verdicts:
            held.opening.written().setdefault(judge, {}).update(fresh)
        return found

    return in_snapshot(path, transcripts, write, False)


def history_page(
    path: str | None, judge: str, history: str, checkout: str | None, before: int, limit: int, *, transcripts: Source
) -> list[tuple[int, str]] | Missing | None:
    asked = (
        (HISTORY_PAGE, (judge, history, before, limit))
        if checkout is None
        else (CHECKOUT_PAGE, (judge, history, checkout, before, limit))
    )

    def read(held: Held) -> list[tuple[int, str]]:
        return [(int(at), str(used)) for at, used in held.read(*asked)]

    return in_snapshot(path, transcripts, read, [])


type EditRow = tuple[int, str | None, str]


def edited_targets(
    path: str | None, walk: TargetWalk, keys: tuple[str, ...], *, transcripts: Source
) -> list[str] | Missing | None:
    def read(held: Held) -> list[str]:
        found: list[str] = []
        row = held.read(walk.first, keys)
        while row and row[0][0] is not None:
            found.append(str(row[0][0]))
            row = held.read(walk.following, (*keys, found[-1]))
        return found

    return in_snapshot(path, transcripts, read, [])


def edit_rows(
    path: str | None, asks: Sequence[tuple[str, Sequence[Any]]], *, transcripts: Source
) -> list[EditRow] | Missing | None:
    def read(held: Held) -> list[EditRow]:
        return [
            (int(at), target, str(used))
            for statement, values in asks
            for at, target, used in held.read(statement, values)
        ]

    return in_snapshot(path, transcripts, read, [])


def floor_since(path: str | None, since: datetime, *, transcripts: Source) -> int | Missing | None:
    def read(held: Held) -> int:
        floor = since_floor(held.read, since)
        return held.reached() if floor is None else floor

    return in_snapshot(path, transcripts, read, NO_ROW)


def indexed_rows(path: str | None, query: Query, *, transcripts: Source) -> list[Stored] | Missing | None:
    if not query.narrow():
        raise ValueError(UNNARROWED_SINCE)

    def read(held: Held) -> list[Stored]:
        return [stored for stored, _ in held.selected(query)]

    return in_snapshot(path, transcripts, read, [])


def judged(found: Sequence[tuple[Any, ...]]) -> dict[str, bool]:
    return {tool_use_id: bool(verdict) for tool_use_id, verdict in found}


def verdicts_asked(judge: str, ids: Collection[str]) -> tuple[str, str]:
    return judge, json.dumps(sorted(ids))


def stored_verdicts(
    path: str | None, judge: str, ids: Collection[str], *, transcripts: Source
) -> dict[str, bool] | Missing | None:
    def read(held: Held) -> dict[str, bool]:
        written = held.opening.written().get(judge, {})
        return judged(held.read(READ_VERDICTS, verdicts_asked(judge, ids))) | {
            tool_use_id: verdict for tool_use_id, verdict in written.items() if tool_use_id in ids
        }

    return in_snapshot(path, transcripts, read, {})


def kept_verdicts(
    path: str | None, judge: str, verdicts: Mapping[str, bool], *, transcripts: Source
) -> dict[str, bool] | Missing | None:
    saved = [(SAVE_VERDICT, (judge, tool_use_id, verdict)) for tool_use_id, verdict in verdicts.items()]

    def write(held: Held) -> dict[str, bool]:
        found = judged(held.written_then_read(saved, READ_VERDICTS, verdicts_asked(judge, verdicts)))
        held.opening.written().setdefault(judge, {}).update(verdicts)
        return found

    return in_snapshot(path, transcripts, write, dict(verdicts))


def records(path: str | None, query: Query, *, transcripts: Source) -> list[tuple[Stored, bytes]] | Missing | None:
    if not (query.bounded() and query.sized()):
        raise ValueError(UNSIZED_RECORDS)

    def read(held: Held) -> list[tuple[Stored, bytes]]:
        return held.selected(query)

    return in_snapshot(path, transcripts, read, [])
