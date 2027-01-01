import concurrent.futures
import copy
import dataclasses
import itertools
import json
import math
import re
from collections import Counter
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, time
from typing import Any

import pytest

from harness.ports import StoreError
from harness.shared import claude_code_protocol as protocol
from harness.shared import plain_words, text_lines
from harness.testing import generated, sql_words
from harness.transcripts import audit_rows, columns, store
from tests import picks
from tests.fakes import FakeSnapshot, FakeStores, GrowingFiles, RecordedFiles, RefusingOpens
from tests.transcript_records import (
    Record,
    assistant,
    compact_line,
    compact_lines,
    goal_status,
    last_prompt,
    task_notification,
    tool_result,
    tool_use,
    user,
)
from tests.transcripts.store_reads import CHUNK
from tests.words import folder, word

USERS = store.Query(types=frozenset({protocol.USER}))
ASSISTANTS = store.Query(types=frozenset({protocol.ASSISTANT}))
RIDERS = store.Query(types=frozenset({protocol.USER}), has_text=True)
HUMANS = store.Query(types=frozenset({protocol.USER}), origin_kinds=frozenset({protocol.HUMAN}))
LAST_TWO_SPANS = store.NEWEST + store.NEWEST
JUDGE = generated.lowercase_token()


def test_must_name_each_indexed_set_by_a_query_field() -> None:
    assert set(store.SET_FIELDS) - set(store.Query._fields) == set()


def test_must_name_each_flag_by_a_query_field() -> None:
    flags = {*store.NATIVE_FLAGS, *store.LINE_FLAGS, *store.CALL_FLAGS}
    assert flags - set(store.Query._fields) == set()


def users(count: int) -> list[Record]:
    return [user(word()) for _ in range(count)]


def listed[T](found: list[T] | store.Missing | None) -> list[T]:
    return found if isinstance(found, list) else []


def never() -> store.Boundary:
    return store.Boundary(store.Query(tool_use_ids=frozenset({generated.lowercase_token()})))


def lines_since(
    path: str | None,
    boundary: store.Boundary | None,
    query: store.Query,
    transcripts: store.Transcripts,
    *,
    include_partial: bool = False,
) -> list[bytes] | store.Missing | None:
    found = store.since_stored(path, boundary, query, transcripts=transcripts, include_partial=include_partial)
    return found if found is None or isinstance(found, store.Missing) else [line for _, line in found]


@dataclasses.dataclass
class Bench:
    files: RecordedFiles
    stores: FakeStores
    path: str
    transcripts: store.Transcripts
    errors: list[BaseException]

    def append(self, data: bytes) -> None:
        self.files.write_bytes(self.path, self.files.read_bytes(self.path) + data)

    def lines(self, query: store.Query) -> list[bytes] | store.Missing | None:
        return lines_since(self.path, never(), query, self.transcripts)

    def rows(self, query: store.Query) -> list[store.Stored] | store.Missing | None:
        return store.indexed_rows(self.path, query, transcripts=self.transcripts)

    def found(self, query: store.Query) -> list[tuple[store.Stored, bytes]]:
        return listed(store.records(self.path, query, transcripts=self.transcripts))

    def store_file(self) -> str:
        return store.store_file(self.transcripts.root, self.path, self.files)

    def index_names(self) -> set[str]:
        found = self.stores.read(self.store_file(), store.STORED_SCHEMA, store.NO_VALUES)
        return {str(name) for kind, name, _, _ in found if kind == store.INDEX_KIND}

    def table_sql(self) -> dict[str, str]:
        found = self.stores.read(self.store_file(), store.STORED_SCHEMA, store.NO_VALUES)
        return {str(name): str(sql) for kind, name, _, sql in found if kind == store.TABLE_KIND}

    def index_sql(self) -> dict[str, str]:
        found = self.stores.read(self.store_file(), store.STORED_SCHEMA, store.NO_VALUES)
        return {str(name): str(sql) for kind, name, _, sql in found if kind == store.INDEX_KIND}

    def every_row(self) -> dict[str, Counter[tuple[Any, ...]]]:
        read = self.stores.read
        return {
            table: Counter(read(self.store_file(), sql_words.EVERY_ROW.format(table=table), store.NO_VALUES))
            for table in store.TABLES
        }

    def lost(self, table: str) -> None:
        self.stores.write(self.store_file(), [(store.DROP_TABLE.format(name=table), store.NO_VALUES)])
        self.restarted()

    def restarted(self) -> None:
        self.files.chunks.clear()


def bench(
    data: bytes,
    page_rows: int = store.PAGE_ROWS,
    files: RecordedFiles | None = None,
    stores: FakeStores | None = None,
    path: str | None = None,
) -> Bench:
    files = RecordedFiles(CHUNK) if files is None else files
    stores = FakeStores() if stores is None else stores
    path = folder(word()) if path is None else path
    errors: list[BaseException] = []
    files.write_bytes(path, data)
    held = store.Transcripts(
        files,
        stores,
        folder(word()),
        errors.append,
        chunk_bytes=CHUNK,
        page_rows=page_rows,
    )
    return Bench(files, stores, path, held, errors)


def two_results(first: str, second: str) -> Record:
    record = tool_result(tool_id=first)
    record[protocol.MESSAGE][protocol.CONTENT].append(
        {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: second, protocol.CONTENT: word()}
    )
    return record


def failed_result(tool_id: str) -> Record:
    record = tool_result(tool_id=tool_id)
    picks.first(record[protocol.MESSAGE][protocol.CONTENT])[protocol.IS_ERROR] = True
    return record


def launch(task: str, tool_id: str | None = None) -> list[Record]:
    called = generated.lowercase_token() if tool_id is None else tool_id
    result = tool_result(tool_id=called)
    result[protocol.TOOL_USE_RESULT] = {protocol.BACKGROUND_TASK_ID: task}
    return [tool_use(protocol.POWERSHELL, {protocol.RUN_IN_BACKGROUND: True}, called), result]


def stopped(task: str, failed: bool = False) -> list[Record]:
    tool_id = generated.lowercase_token()
    result = failed_result(tool_id) if failed else tool_result(tool_id=tool_id)
    return [tool_use(protocol.TASK_STOP, {protocol.TASK_ID: task}, tool_id), result]


def open_task_ids(held: Bench) -> list[str]:
    return [row.task for row in listed(store.open_tasks(held.path, transcripts=held.transcripts))]


def test_must_hold_a_launched_task_open() -> None:
    task = generated.lowercase_token()
    assert open_task_ids(bench(compact_lines(*launch(task)))) == [task]


def test_control_a_noticed_task_is_not_open() -> None:
    task = generated.lowercase_token()
    assert open_task_ids(bench(compact_lines(*launch(task), task_notification(task)))) == []


def test_must_open_a_task_again_when_a_newer_launch_names_it() -> None:
    task = generated.lowercase_token()
    assert open_task_ids(bench(compact_lines(*launch(task), task_notification(task), *launch(task)))) == [task]


def test_control_a_request_copy_of_an_ended_launch_reopens_nothing() -> None:
    task, tool_id = generated.lowercase_token(), generated.lowercase_token()
    records = launch(task, tool_id)
    copy = {**picks.last(records), protocol.TYPE: protocol.API_REQUEST_BLOB}
    assert open_task_ids(bench(compact_lines(*records, task_notification(task), copy))) == []


def test_must_hold_a_launch_first_seen_in_a_request_copy_open() -> None:
    task = generated.lowercase_token()
    copy = {**picks.last(launch(task)), protocol.TYPE: protocol.API_REQUEST_BLOB}
    assert open_task_ids(bench(compact_line(copy))) == [task]


def test_control_the_late_record_of_a_launch_a_notice_ended_reopens_nothing() -> None:
    task, tool_id = generated.lowercase_token(), generated.lowercase_token()
    records = launch(task, tool_id)
    copy = {**picks.last(records), protocol.TYPE: protocol.API_REQUEST_BLOB}
    assert open_task_ids(bench(compact_lines(copy, task_notification(task), *records))) == []


def test_must_close_a_task_a_landed_stop_names() -> None:
    task = generated.lowercase_token()
    assert open_task_ids(bench(compact_lines(*launch(task), *stopped(task)))) == []


def test_control_a_failed_stop_leaves_its_task_open() -> None:
    task = generated.lowercase_token()
    assert open_task_ids(bench(compact_lines(*launch(task), *stopped(task, failed=True)))) == [task]


def test_must_note_an_end_in_a_file_that_never_launched_the_task() -> None:
    task = generated.lowercase_token()
    held = bench(compact_lines(task_notification(task)))
    assert store.ended_among(held.path, {task}, transcripts=held.transcripts) == {task}


def test_control_an_unended_task_is_among_no_ends() -> None:
    held = bench(compact_lines(*launch(generated.lowercase_token())))
    assert store.ended_among(held.path, {generated.lowercase_token()}, transcripts=held.transcripts) == set()


def test_must_hold_a_use_open_until_its_result_arrives() -> None:
    name, tool_id = word(), generated.lowercase_token()
    held = bench(compact_line(tool_use(name, {}, tool_id)))
    before = [row.tool_use_id for row in listed(store.open_uses(held.path, name, transcripts=held.transcripts))]
    held.append(compact_line(tool_result(tool_id=tool_id)))
    after = listed(store.open_uses(held.path, name, transcripts=held.transcripts))
    assert (before, after) == ([tool_id], [])


def test_must_answer_a_use_whose_result_came_first() -> None:
    name, tool_id = word(), generated.lowercase_token()
    held = bench(compact_lines(tool_result(tool_id=tool_id), tool_use(name, {}, tool_id)))
    assert listed(store.open_uses(held.path, name, transcripts=held.transcripts)) == []


@dataclasses.dataclass
class Leading:
    led: list[str | None] = dataclasses.field(default_factory=list)

    def __call__(self, record: dict[str, Any]) -> set[str]:
        said = columns.typed_said(record)
        self.led.append(said)
        return set() if said is None else {said}


@dataclasses.dataclass(frozen=True)
class Leads:
    lead: str

    def __call__(self, _record: dict[str, Any]) -> set[str]:
        return {self.lead}


def every_record(_record: dict[str, Any]) -> bool:
    return True


def no_record(_record: dict[str, Any]) -> bool:
    return False


def phrased(
    held: Bench,
    seek: str,
    leads: store.RecordLeads,
    test: store.RecordTest = every_record,
    query: store.Query = HUMANS,
) -> list[int]:
    asked = store.Phrase(JUDGE, leads, seek, test)
    found = listed(store.phrase_matches(held.path, query, asked, transcripts=held.transcripts))
    return [stored.rowid for stored, _ in found]


def typed_bench(*texts: str) -> tuple[Bench, list[int]]:
    held = bench(compact_lines(*(user(text) for text in texts)))
    return held, [stored.rowid for stored, _ in held.found(copy.replace(HUMANS, oldest=len(texts)))]


def test_must_answer_the_records_holding_a_lead_the_seek_opens() -> None:
    other, matching = word(), word()
    held, starts = typed_bench(other, plain_words.SPACE.join((matching, word())))
    assert phrased(held, matching, Leading()) == starts[1:]


def test_control_a_seek_longer_than_every_lead_answers_nothing() -> None:
    matching = word()
    held, _ = typed_bench(matching)
    assert phrased(held, plain_words.SPACE.join((matching, word())), Leading()) == []


def test_control_a_record_the_test_refuses_is_not_answered() -> None:
    matching = word()
    held, _ = typed_bench(matching)
    assert phrased(held, matching, Leading(), no_record) == []


def test_must_read_no_record_again_for_a_seek_never_asked() -> None:
    other, matching = word(), word()
    held, starts = typed_bench(other, matching)
    leading = Leading()
    phrased(held, other, leading)
    assert (phrased(held, matching, leading), leading.led) == (starts[1:], [other, matching])


def test_must_read_only_the_records_appended_since_the_last_ask() -> None:
    other, appended = word(), word()
    held, _ = typed_bench(other)
    leading = Leading()
    phrased(held, other, leading)
    held.append(compact_line(user(appended)))
    phrased(held, word(), leading)
    assert leading.led == [other, appended]


def test_control_another_judge_reads_every_record_again() -> None:
    other = word()
    held, _ = typed_bench(other)
    leading = Leading()
    phrased(held, other, leading)
    asked = store.Phrase(word(), leading, other, every_record)
    listed(store.phrase_matches(held.path, HUMANS, asked, transcripts=held.transcripts))
    assert leading.led == [other, other]


@dataclasses.dataclass
class LeadingPrompt:
    led: list[str | None] = dataclasses.field(default_factory=list)

    def __call__(self, record: dict[str, Any]) -> set[str]:
        prompt = audit_rows.last_prompt_text(record)
        self.led.append(prompt)
        return set() if prompt is None else {prompt}


def prompted(held: Bench, seek: str, leads: store.RecordLeads) -> list[str | None]:
    asked = store.Phrase(JUDGE, leads, seek, every_record)
    found = listed(store.prompt_matches(held.path, asked, transcripts=held.transcripts))
    return [audit_rows.last_prompt_text(stored.row.record or {}) for stored, _ in found]


def test_must_judge_one_copy_of_a_prompt_recorded_many_times() -> None:
    repeated, other, leading = word(), word(), LeadingPrompt()
    held = bench(compact_lines(*map(last_prompt, (repeated, repeated, other, repeated))))
    assert (prompted(held, repeated, leading), leading.led) == ([repeated], [repeated, other])


def test_must_judge_no_copy_of_a_prompt_recorded_again_after_it_was_judged() -> None:
    repeated, leading = word(), LeadingPrompt()
    held = bench(compact_line(last_prompt(repeated)))
    prompted(held, repeated, leading)
    held.append(compact_line(last_prompt(repeated)))
    assert (prompted(held, repeated, leading), leading.led) == ([repeated], [repeated])


def test_control_a_new_prompt_recorded_after_the_last_ask_is_judged_and_answered() -> None:
    first, second, leading = word(), word(), LeadingPrompt()
    held = bench(compact_line(last_prompt(first)))
    prompted(held, first, leading)
    held.append(compact_line(last_prompt(second)))
    assert (prompted(held, second, leading), leading.led) == ([second], [first, second])


def test_control_a_typed_message_is_no_recorded_prompt() -> None:
    typed, leading = word(), LeadingPrompt()
    assert (prompted(bench(compact_line(user(typed))), typed, leading), leading.led) == ([], [])


@dataclasses.dataclass
class Weighing:
    weighed: list[str | None] = dataclasses.field(default_factory=list)

    def __call__(self, record: dict[str, Any]) -> int:
        said = columns.typed_said(record)
        self.weighed.append(said)
        return len(said or ())


def tally(held: Bench, key: str, weigh: store.RecordWeight) -> int | store.Missing | None:
    return store.judged_tally(held.path, JUDGE, key, HUMANS, weigh, transcripts=held.transcripts)


def test_must_tally_the_weight_of_every_record_a_query_selects() -> None:
    first, second = word(), word()
    held, _ = typed_bench(first, second)
    assert tally(held, word(), Weighing()) == len(first + second)


def test_must_weigh_no_record_again_when_asked_again() -> None:
    first, second, key = word(), word(), word()
    held, _ = typed_bench(first, second)
    weighing = Weighing()
    tally(held, key, weighing)
    assert (tally(held, key, weighing), weighing.weighed) == (len(first + second), [first, second])


def test_must_weigh_only_the_records_appended_since_the_last_ask() -> None:
    first, appended, key = word(), word(), word()
    held, _ = typed_bench(first)
    weighing = Weighing()
    tally(held, key, weighing)
    held.append(compact_line(user(appended)))
    assert (tally(held, key, weighing), weighing.weighed) == (len(first + appended), [first, appended])


def test_control_another_key_weighs_every_record_again() -> None:
    first = word()
    held, _ = typed_bench(first)
    weighing = Weighing()
    tally(held, word(), weighing)
    tally(held, word(), weighing)
    assert weighing.weighed == [first, first]


def absorbed_removal(command: str) -> Record:
    return {
        protocol.TYPE: protocol.QUEUE_OPERATION,
        protocol.OPERATION: protocol.REMOVE,
        protocol.OPERATION_REASON: protocol.ABSORBED_MID_TURN,
        protocol.CONTENT: word(),
        protocol.COMMAND_UUID: command,
    }


def queued_from(source: str) -> Record:
    attachment = {protocol.TYPE: protocol.QUEUED_COMMAND, protocol.PROMPT: word(), protocol.SOURCE_UUID: source}
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}


REMOVALS = store.Query(operations=frozenset({protocol.REMOVE}))
ATTACHMENTS = store.Query(types=frozenset({protocol.ATTACHMENT}))
ONE_FOUND = 1


def test_must_answer_beside_a_positive_record_the_record_its_command_sourced() -> None:
    command, lead = generated.lowercase_token(), word()
    held = bench(compact_lines(absorbed_removal(command), queued_from(command)))
    starts = [
        stored.rowid
        for query in (REMOVALS, ATTACHMENTS)
        for stored, _ in held.found(copy.replace(query, oldest=ONE_FOUND))
    ]
    assert phrased(held, lead, Leads(lead), query=REMOVALS) == starts


def test_control_a_record_another_command_sourced_is_not_answered() -> None:
    lead = word()
    held = bench(compact_lines(absorbed_removal(generated.lowercase_token()), queued_from(word())))
    removal = [stored.rowid for stored, _ in held.found(copy.replace(REMOVALS, oldest=ONE_FOUND))]
    assert phrased(held, lead, Leads(lead), query=REMOVALS) == removal


def test_must_fold_the_lines_a_query_selects_in_transcript_order() -> None:
    first, second = user(word()), user(word())
    held = bench(compact_lines(first, assistant(word()), second))
    assert held.lines(USERS) == [compact_line(first), compact_line(second)]


def hook_context(event: str) -> Record:
    attachment = {protocol.TYPE: protocol.HOOK_ADDITIONAL_CONTEXT, protocol.HOOK_EVENT: event}
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}


def test_must_select_only_the_lines_of_the_hook_events_a_query_names() -> None:
    wanted, other = word(), word()
    named = hook_context(wanted)
    held = bench(compact_lines(hook_context(other), named, hook_context(other)))
    assert held.lines(store.Query(hook_events=frozenset({wanted}))) == [compact_line(named)]


def test_must_fold_across_pages_in_transcript_order() -> None:
    records = users(generated.count() + generated.count())
    held = bench(compact_lines(*records), page_rows=generated.positive_below(len(records)))
    assert held.lines(USERS) == [compact_line(record) for record in records]


def test_must_double_each_page_from_the_first_until_the_page_size() -> None:
    first = generated.count()
    page = first * store.PAGE_GROWTH * store.PAGE_GROWTH
    sizes = store.Paging(store.DESCENDING, page, first).sizes()
    grown = [first, first * store.PAGE_GROWTH, page, page]
    assert [next(sizes) for _ in grown] == grown


def test_must_read_only_the_bytes_appended_since_the_last_call() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    added = compact_lines(user(word()), assistant(word()))
    held.append(added)
    held.files.chunks.clear()
    held.lines(USERS)
    assert b"".join(held.files.chunks) == added


def selections(held: Bench) -> int:
    return len([read for read in held.stores.reads if read.startswith(store.SELECT_CANDIDATES)])


def warmed_humans(count: int) -> Bench:
    held = bench(compact_lines(*users(count)), page_rows=text_lines.ONE_LINE)
    held.rows(HUMANS)
    held.stores.reads.clear()
    return held


def test_must_answer_an_oldest_query_with_one_selection_however_many_lines_match() -> None:
    held = warmed_humans(generated.count() + 1)
    found = listed(held.rows(copy.replace(HUMANS, oldest=text_lines.ONE_LINE)))
    assert ([stored.row.start for stored in found], selections(held)) == ([text_lines.FILE_START], len(found))


def test_must_answer_a_newest_query_with_a_one_row_page_however_large_its_pages_are() -> None:
    held = bench(compact_lines(*users(generated.count() + 1)))
    held.rows(HUMANS)
    held.stores.reads.clear()
    held.rows(copy.replace(HUMANS, newest=store.NEWEST))
    assert selections(held) == store.NEWEST


def test_control_an_unlimited_query_pages_through_every_match() -> None:
    count = generated.count() + 1
    held = warmed_humans(count)
    held.rows(HUMANS)
    assert selections(held) == count + 1


def test_control_a_lost_store_reads_the_whole_transcript_again() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    held.stores.remove(held.store_file())
    held.restarted()
    held.lines(USERS)
    assert b"".join(held.files.chunks) == held.files.read_bytes(held.path)


def test_must_answer_appended_lines_beside_the_indexed_ones() -> None:
    before, added = users(generated.count()), users(generated.count())
    held = bench(compact_lines(*before))
    held.lines(USERS)
    held.append(compact_lines(*added))
    assert held.lines(USERS) == [compact_line(record) for record in (*before, *added)]


def test_must_index_a_rewritten_transcript_afresh() -> None:
    rewritten = users(generated.count())
    held = bench(compact_lines(*users(generated.count())))
    held.lines(USERS)
    held.files.write_bytes(held.path, compact_lines(*rewritten))
    assert held.lines(USERS) == [compact_line(record) for record in rewritten]


def bookkeeping() -> Record:
    return {protocol.TYPE: picks.first(protocol.BOOKKEEPING_TYPES), protocol.IS_META: True}


def test_must_end_the_operator_turn_on_string_and_text_block_content_alike() -> None:
    typed = user(word())
    blocks = {**typed, protocol.MESSAGE: {protocol.CONTENT: [{protocol.TYPE: protocol.TEXT, protocol.TEXT: word()}]}}
    held = bench(compact_lines(typed, tool_result(), blocks))
    assert held.lines(store.Query(ends_operator_turn=True)) == [compact_line(typed), compact_line(blocks)]


def test_must_find_the_user_prose_of_a_string_a_text_block_and_a_rider_and_no_bare_result() -> None:
    typed, riding = user(word()), tool_result()
    riding[protocol.MESSAGE][protocol.CONTENT].append({protocol.TYPE: protocol.TEXT, protocol.TEXT: word()})
    blocks = {**typed, protocol.MESSAGE: {protocol.CONTENT: [{protocol.TYPE: protocol.TEXT, protocol.TEXT: word()}]}}
    held = bench(compact_lines(typed, tool_result(), blocks, assistant(word()), riding))
    assert held.lines(store.Query(gives_prose=True)) == [compact_line(record) for record in (typed, blocks, riding)]


def test_must_keep_a_bookkeeping_record_out_of_a_query_naming_no_type() -> None:
    meta = {**user(word()), protocol.IS_META: True}
    held = bench(compact_lines(bookkeeping(), meta))
    assert held.lines(store.Query(is_meta=True)) == [compact_line(meta)]


def test_control_a_query_naming_the_bookkeeping_type_finds_its_record() -> None:
    kept = bookkeeping()
    held = bench(compact_lines(kept, {**user(word()), protocol.IS_META: True}))
    named = store.Query(types=frozenset({picks.first(protocol.BOOKKEEPING_TYPES)}), is_meta=True)
    assert held.lines(named) == [compact_line(kept)]


def test_must_never_index_a_last_line_still_being_written() -> None:
    held = bench(compact_lines(assistant(word())))
    *writing, _ = compact_line(user(word()))
    held.append(bytes(writing))
    assert held.lines(USERS) == []


def test_must_index_a_line_once_its_writing_ends() -> None:
    line = compact_line(user(word()))
    *writing, end = line
    held = bench(compact_lines(assistant(word())) + bytes(writing))
    held.lines(USERS)
    held.append(bytes([end]))
    assert held.lines(USERS) == [line]


def grown_during_the_first_read(data: bytes, growth: bytes) -> Bench:
    files = GrowingFiles(CHUNK)
    held = bench(data, files=files)
    files.growth.append(growth)
    return held


def test_must_answer_a_line_written_while_the_transcript_is_read() -> None:
    before, during = user(word()), user(word())
    held = grown_during_the_first_read(compact_lines(before), compact_lines(during))
    assert held.lines(USERS) == [compact_line(before), compact_line(during)]


def test_must_answer_a_line_whose_writing_ends_while_the_transcript_is_read() -> None:
    line = compact_line(user(word()))
    *writing, end = line
    held = grown_during_the_first_read(compact_lines(assistant(word())) + bytes(writing), bytes([end]))
    assert held.lines(USERS) == [line]


def test_must_answer_a_line_written_while_a_kept_store_reads_the_transcript_again() -> None:
    before, during = user(word()), user(word())
    files = GrowingFiles(CHUNK)
    held = bench(compact_lines(before), files=files)
    held.lines(USERS)
    files.growth.append(compact_lines(during))
    assert held.lines(USERS) == [compact_line(before), compact_line(during)]


def test_must_hand_over_whole_an_unended_tail_written_while_the_transcript_is_read() -> None:
    mark = word()
    marked = hook_context(mark)
    *writing, _ = compact_line(user(word()))
    held = grown_during_the_first_read(compact_lines(marked), bytes(writing))
    turn = turn_of(mark, ASSISTANTS)
    found = lines_since(held.path, boundary_of(mark), turn, held.transcripts, include_partial=True)
    assert found == [compact_line(marked), bytes(writing)]


def spoken(record: Record) -> bytes:
    held = bench(compact_lines(record))
    found = store.since_stored(held.path, never(), USERS, transcripts=held.transcripts, include_spoken=True)
    return picks.first([line for _, line in listed(found)])


def spoken_blocks(record: Record) -> list[dict[str, Any]]:
    return columns.blocks_of(json.loads(spoken(record)))


def speech(*blocks: Record) -> Record:
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [*blocks]}}


def text_block() -> Record:
    return {protocol.TYPE: protocol.TEXT, protocol.TEXT: word()}


@pytest.mark.parametrize("field", [protocol.CONTENT, protocol.OLD_STRING, protocol.NEW_STRING, protocol.NEW_SOURCE])
def test_must_hand_over_a_call_without_the_text_it_writes(field: str) -> None:
    kept = {protocol.FILE_PATH: folder(word())}
    block = picks.first(spoken_blocks(tool_use(protocol.EDIT, {**kept, field: word()})))
    assert columns.tool_use(block) == (protocol.EDIT, kept)


def test_must_hand_over_every_other_input_a_call_carries() -> None:
    given = {protocol.COMMAND: word(), protocol.MESSAGE: word(), generated.lowercase_token(): [word()]}
    assert columns.tool_use(picks.first(spoken_blocks(tool_use(protocol.POWERSHELL, given)))) == (
        protocol.POWERSHELL,
        given,
    )


def test_must_hand_over_the_texts_in_order_and_leave_the_reasoning_out() -> None:
    first, second = text_block(), text_block()
    thought = {protocol.TYPE: protocol.THINKING, protocol.THINKING: word()}
    assert spoken_blocks(speech(first, thought, second)) == [first, second]


def test_must_hand_over_when_a_record_was_written() -> None:
    stamp = datetime.now(UTC).isoformat()
    record = json.loads(spoken({**assistant(word()), protocol.TIMESTAMP: stamp}))
    assert columns.record_at(record) == datetime.fromisoformat(stamp)


def test_must_hand_over_whole_a_record_the_strict_parser_refuses() -> None:
    record = tool_use(protocol.POWERSHELL, {protocol.COMMAND: word(), generated.lowercase_token(): math.nan})
    assert spoken(record) == compact_line(record)


def test_control_a_record_silent_but_for_reasoning_is_not_handed_over() -> None:
    held = bench(compact_lines(speech({protocol.TYPE: protocol.THINKING, protocol.THINKING: word()})))
    found = store.since_stored(held.path, never(), USERS, transcripts=held.transcripts, include_spoken=True)
    assert found == []


def chunk_long_user() -> Record:
    return user(generated.lowercase_token(CHUNK + generated.count()))


def test_must_index_a_line_longer_than_a_read_chunk_whole_and_read_it_once() -> None:
    longer = chunk_long_user()
    held = bench(compact_lines(assistant(word()), longer))
    assert held.lines(USERS) == [compact_line(longer)]
    held.files.chunks.clear()
    assert held.lines(USERS) == [compact_line(longer)]
    assert not any(held.files.chunks)


def test_must_find_a_line_by_each_result_id_it_carries() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    record = two_results(first, second)
    held = bench(compact_lines(user(word()), record))
    by_first = [line for _, line in held.found(store.Query(tool_use_ids=frozenset({first})))]
    by_second = [line for _, line in held.found(store.Query(tool_use_ids=frozenset({second})))]
    assert (by_first, by_second) == ([compact_line(record)], [compact_line(record)])


def test_must_find_a_tool_use_by_its_tool_name() -> None:
    name = word()
    call = tool_use(name, tool_id=generated.lowercase_token())
    held = bench(compact_lines(tool_use(word(), tool_id=generated.lowercase_token()), call))
    assert held.lines(store.Query(tool_names=frozenset({name}))) == [compact_line(call)]


def test_must_find_the_results_of_a_named_tool_beside_its_use() -> None:
    name, tool_id = word(), generated.lowercase_token()
    call, result = tool_use(name, tool_id=tool_id), tool_result(tool_id=tool_id)
    held = bench(compact_lines(call, tool_result(tool_id=generated.lowercase_token()), result))
    assert held.lines(store.Query(tool_names=frozenset({name}))) == [compact_line(call), compact_line(result)]


def test_must_find_a_result_written_before_its_named_use() -> None:
    name, tool_id = word(), generated.lowercase_token()
    result, call = tool_result(tool_id=tool_id), tool_use(name, tool_id=tool_id)
    held = bench(compact_lines(result, call))
    assert held.lines(store.Query(tool_names=frozenset({name}))) == [compact_line(result), compact_line(call)]


def test_must_find_the_result_of_a_named_use_held_before_the_row_a_query_starts_after() -> None:
    name, tool_id = word(), generated.lowercase_token()
    call, result = tool_use(name, tool_id=tool_id), tool_result(tool_id=tool_id)
    held = bench(compact_lines(call, user(word()), result))
    named = store.Query(tool_names=frozenset({name}))
    after = picks.first(held.found(copy.replace(ASSISTANTS, newest=store.NEWEST)))[0].rowid
    assert held.lines(copy.replace(named, after=after)) == [compact_line(result)]


def test_control_a_named_use_before_the_row_a_query_starts_after_is_not_found() -> None:
    name = word()
    call, later = tool_use(name, tool_id=generated.lowercase_token()), user(word())
    held = bench(compact_lines(call, later))
    after = picks.first(held.found(copy.replace(USERS, newest=store.NEWEST)))[0].rowid
    assert held.lines(copy.replace(store.Query(tool_names=frozenset({name})), after=after)) == []


def named_use(name: str) -> Record:
    return tool_use(name, tool_id=generated.lowercase_token())


def test_must_find_only_the_named_uses_before_the_row_a_query_ends_before() -> None:
    name = word()
    earlier, later = named_use(name), named_use(name)
    held = bench(compact_lines(earlier, user(word()), later))
    before = picks.first(held.found(copy.replace(USERS, newest=store.NEWEST)))[0].rowid
    named = store.Query(tool_names=frozenset({name}))
    assert held.lines(copy.replace(named, before=before)) == [compact_line(earlier)]


def test_must_hand_the_row_a_query_ends_before_to_each_alternative() -> None:
    name, summary = word(), {**user(word()), protocol.IS_COMPACT_SUMMARY: True}
    earlier, later = named_use(name), named_use(name)
    held = bench(compact_lines(earlier, user(word()), later, summary))
    typed = copy.replace(USERS, is_compact_summary=False, newest=store.NEWEST)
    before = picks.first(held.found(typed))[0].rowid
    either = store.Query(either=(store.Query(tool_names=frozenset({name})), store.Query(is_compact_summary=True)))
    assert held.lines(copy.replace(either, before=before)) == [compact_line(earlier)]


def test_must_fold_either_alternative_in_transcript_order() -> None:
    name, summary = word(), {**user(word()), protocol.IS_COMPACT_SUMMARY: True}
    call = tool_use(name, tool_id=generated.lowercase_token())
    held = bench(compact_lines(call, user(word()), summary))
    either = store.Query(either=(store.Query(tool_names=frozenset({name})), store.Query(is_compact_summary=True)))
    assert held.lines(either) == [compact_line(call), compact_line(summary)]


def test_must_answer_a_line_two_alternatives_select_once() -> None:
    summary = {**user(word()), protocol.IS_COMPACT_SUMMARY: True}
    held = bench(compact_lines(summary))
    either = store.Query(either=(USERS, store.Query(is_compact_summary=True)))
    assert held.lines(either) == [compact_line(summary)]


def test_must_refuse_either_when_an_alternative_names_no_column() -> None:
    held = bench(compact_lines(user(word())))
    either = store.Query(either=(USERS, store.Query()))
    with pytest.raises(ValueError, match=re.escape(store.UNBOUNDED_QUERY)):
        held.lines(either)


def test_must_find_a_failed_result_by_its_error_flag() -> None:
    failed = failed_result(generated.lowercase_token())
    held = bench(compact_lines(tool_result(tool_id=generated.lowercase_token()), failed))
    assert held.lines(store.Query(is_error=True)) == [compact_line(failed)]


def test_must_find_a_changing_call_as_work() -> None:
    edit = tool_use(protocol.EDIT, {protocol.FILE_PATH: word()}, generated.lowercase_token())
    held = bench(compact_lines(edit))
    assert held.lines(store.Query(is_work=True)) == [compact_line(edit)]


def test_control_a_read_only_call_is_no_work() -> None:
    held = bench(compact_lines(tool_use(protocol.READ, {protocol.FILE_PATH: word()}, generated.lowercase_token())))
    assert held.lines(store.Query(is_work=True)) == []


def test_must_return_only_the_newest_lines_asked_for_oldest_first() -> None:
    older, newest = users(generated.count()), users(generated.count())
    held = bench(compact_lines(*older, *newest))
    found = held.found(copy.replace(USERS, newest=len(newest)))
    assert [line for _, line in found] == [compact_line(record) for record in newest]


def test_must_return_only_the_lines_after_a_row() -> None:
    first, second = user(word()), user(word())
    held = bench(compact_lines(first, second))
    after = picks.first(held.found(copy.replace(USERS, newest=len([first, second]))))[0].rowid
    assert held.lines(copy.replace(USERS, after=after)) == [compact_line(second)]


def test_must_place_each_row_at_its_line_s_byte_offset() -> None:
    first, second = user(word()), user(word())
    held = bench(compact_lines(first, second))
    found = held.found(copy.replace(USERS, newest=len([first, second])))
    assert [stored.rowid for stored, _ in found] == [text_lines.FILE_START, len(compact_line(first))]


def test_must_refuse_a_fold_whose_query_names_no_column() -> None:
    held = bench(compact_lines(user(word())))
    with pytest.raises(ValueError, match=re.escape(store.UNBOUNDED_QUERY)):
        held.lines(store.Query())


def test_must_refuse_records_for_a_query_no_size_bounds() -> None:
    held = bench(compact_lines(user(word())))
    with pytest.raises(ValueError, match=re.escape(store.UNSIZED_RECORDS)):
        held.found(USERS)


def test_must_replace_a_store_found_corrupt_on_its_selection_and_answer_from_the_rebuild() -> None:
    record = user(word())
    held = bench(compact_lines(record))
    held.lines(USERS)
    held.stores.fail(held.store_file(), store.SELECT_CANDIDATES, StoreError(word(), corrupt=True))
    assert (held.lines(USERS), held.stores.removed) == ([compact_line(record)], [held.store_file()])


def test_must_answer_unavailable_when_the_rebuild_is_corrupt_too() -> None:
    held = bench(compact_lines(user(word())))
    corrupt = (StoreError(word(), corrupt=True), StoreError(word(), corrupt=True))
    held.stores.fail(held.store_file(), store.STORED_SCHEMA, *corrupt)
    assert (held.lines(USERS), held.stores.removed) == (None, [held.store_file()])


def test_control_a_store_that_is_only_unavailable_is_never_removed() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    held.stores.fail(held.store_file(), store.SELECT_CANDIDATES, StoreError(word(), corrupt=False))
    assert (held.lines(USERS), held.stores.removed) == (None, [])


def test_must_answer_missing_for_a_transcript_never_written_and_record_no_error() -> None:
    held = copy.replace(bench(compact_lines(user(word()))), path=folder(word()))
    assert (held.lines(USERS), held.errors) == (store.Missing.TRANSCRIPT, [])


def test_control_a_transcript_that_cannot_be_opened_answers_unavailable_and_records_why() -> None:
    held = bench(compact_lines(user(word())))
    refused = copy.replace(held, transcripts=copy.replace(held.transcripts, files=RefusingOpens()))
    assert (refused.lines(USERS), [type(error) for error in held.errors]) == (None, [OSError])


def test_must_answer_a_session_with_no_transcript_as_an_empty_transcript() -> None:
    held = bench(compact_lines(user(word())))
    found = lines_since(None, never(), USERS, held.transcripts)
    assert (found, held.errors) == ([], [])


def test_must_record_the_error_behind_an_unavailable_answer() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    refusal = StoreError(word(), corrupt=False)
    held.stores.fail(held.store_file(), store.SELECT_CANDIDATES, refusal)
    held.lines(USERS)
    assert held.errors == [refusal]


def test_control_an_answered_read_records_no_error() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    assert held.errors == []


def test_must_refuse_since_with_no_boundary_over_a_query_only_the_line_type_narrows() -> None:
    held = bench(compact_lines(user(word())))
    with pytest.raises(ValueError, match=re.escape(store.UNNARROWED_SINCE)):
        lines_since(held.path, None, USERS, held.transcripts)


def test_control_since_with_no_boundary_answers_a_query_the_index_narrows() -> None:
    name = word()
    call = tool_use(name, tool_id=generated.lowercase_token())
    held = bench(compact_lines(user(word()), call))
    named = store.Query(tool_names=frozenset({name}))
    assert lines_since(held.path, None, named, held.transcripts) == [compact_line(call)]


def test_must_refuse_indexed_rows_for_a_query_only_the_line_type_narrows() -> None:
    held = bench(compact_lines(user(word())))
    with pytest.raises(ValueError, match=re.escape(store.UNNARROWED_SINCE)):
        held.rows(USERS)


def test_must_answer_indexed_rows_without_reading_a_line() -> None:
    name = word()
    held = bench(compact_lines(tool_use(name, tool_id=generated.lowercase_token())))
    held.rows(store.Query(tool_names=frozenset({name})))
    held.files.chunks.clear()
    found = listed(held.rows(store.Query(tool_names=frozenset({name}))))
    assert ([stored.row.start for stored in found], any(held.files.chunks)) == ([text_lines.FILE_START], False)


def test_must_answer_a_question_never_asked_on_a_kept_store_without_reading_the_transcript() -> None:
    held = bench(compact_lines(user(word()), tool_use(word(), tool_id=generated.lowercase_token())))
    held.lines(USERS)
    held.restarted()
    held.rows(store.Query(requests_matrix=True))
    assert not any(held.files.chunks)


def test_must_hold_every_index_the_layout_names() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    assert held.index_names() == set(store.INDEXES)


def test_must_create_an_index_missing_from_a_kept_store_from_its_rows() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    missing = picks.first(list(store.INDEXES))
    held.stores.write(held.store_file(), [(store.DROP_INDEX.format(name=missing), store.NO_VALUES)])
    held.restarted()
    held.lines(USERS)
    assert (missing in held.index_names(), any(held.files.chunks)) == (True, False)


def test_must_recreate_an_index_another_process_dropped_after_this_one_laid_the_store_out() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    missing = picks.last(list(store.INDEXES))
    held.stores.write(held.store_file(), [(store.DROP_INDEX.format(name=missing), store.NO_VALUES)])
    held.lines(USERS)
    assert missing in held.index_names()


def test_must_name_each_flag_index_by_its_branch_so_one_name_holds_one_condition() -> None:
    branches = {
        branch for found in (*store.LINE_FLAG_BRANCHES.values(), *store.CALL_FLAG_BRANCHES.values()) for branch in found
    }
    assert len({branch.name for branch in branches}) == len(branches)


def test_must_drop_an_index_the_layout_no_longer_names() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    stale = generated.lowercase_token()
    created = store.CREATE_INDEX.format(name=stale, target=store.native_index(store.RECORDS, store.TYPE)[1])
    held.stores.write(held.store_file(), [(created, store.NO_VALUES)])
    held.restarted()
    held.lines(USERS)
    assert (stale in held.index_names(), any(held.files.chunks)) == (False, False)


def test_must_drop_a_table_the_layout_no_longer_names_without_reading_the_transcript() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    retired, created = store.created_table(generated.lowercase_token(), generated.lowercase_token())
    held.stores.write(held.store_file(), [(created, store.NO_VALUES)])
    held.restarted()
    held.lines(USERS)
    assert (retired in held.table_sql(), any(held.files.chunks)) == (False, False)


def test_control_every_table_the_layout_names_stays_when_another_is_dropped() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    kept = held.every_row()
    _, created = store.created_table(generated.lowercase_token(), generated.lowercase_token())
    held.stores.write(held.store_file(), [(created, store.NO_VALUES)])
    held.restarted()
    held.lines(USERS)
    assert (held.table_sql(), held.every_row()) == (store.TABLES, kept)


def called_bench() -> tuple[Bench, store.Query]:
    tool_id, name = generated.lowercase_token(), generated.lowercase_token()
    held = bench(compact_lines(user(word()), tool_use(name, tool_id=tool_id), tool_result(tool_id=tool_id)))
    return held, store.Query(tool_names=frozenset({name}))


def stored_starts(found: list[store.Stored] | store.Missing | None) -> list[int]:
    return [stored.row.start for stored in listed(found)]


@pytest.mark.parametrize("table", sorted(store.JUDGED_TABLES))
def test_must_judge_again_what_a_lost_judged_table_held_without_reading_the_transcript(table: str) -> None:
    other, matching, key = word(), word(), word()
    held, _ = typed_bench(other, matching)
    expected = (phrased(held, matching, Leading()), tally(held, key, Weighing()))
    held.lost(table)
    found = (phrased(held, matching, Leading()), tally(held, key, Weighing()))
    assert (found, held.table_sql()[table], any(held.files.chunks)) == (expected, store.TABLES[table], False)


def test_must_create_again_an_index_whose_definition_changed_without_reading_the_transcript() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    changed = picks.first(list(store.INDEXES))
    replaced = store.CREATE_INDEX.format(name=changed, target=store.native_index(store.RECORDS, store.LENGTH)[1])
    held.stores.write(
        held.store_file(), [(store.DROP_INDEX.format(name=changed), store.NO_VALUES), (replaced, store.NO_VALUES)]
    )
    held.restarted()
    held.lines(USERS)
    assert (held.index_sql()[changed], any(held.files.chunks)) == (store.INDEXES[changed], False)


def test_must_keep_no_row_of_a_rewritten_transcript_in_any_table() -> None:
    rewritten = compact_lines(*users(generated.count()))
    held = bench(compact_lines(*users(generated.count()), goal_status()))
    tally(held, word(), Weighing())
    held.files.write_bytes(held.path, rewritten)
    held.lines(USERS)
    fresh = bench(rewritten, path=held.path)
    fresh.lines(USERS)
    assert held.every_row() == fresh.every_row()


@pytest.mark.parametrize(
    "landed",
    [
        {**store.TABLES, store.RECORDS: word()},
        {name: sql for name, sql in store.TABLES.items() if name != store.RECORDS},
    ],
)
def test_must_name_a_table_whose_definition_is_not_the_landed_one(landed: dict[str, str]) -> None:
    path = word()
    found = store.changed_tables(path, json.dumps(landed))
    assert found == [store.CHANGED_TABLE.format(name=store.RECORDS, path=path)]


def test_must_name_a_landed_table_the_code_no_longer_has() -> None:
    path, dropped = word(), word()
    found = store.changed_tables(path, json.dumps({**store.TABLES, dropped: word()}))
    assert found == [store.CHANGED_TABLE.format(name=dropped, path=path)]


def test_control_tables_as_landed_name_nothing() -> None:
    assert store.changed_tables(word(), json.dumps(store.TABLES)) == []


def test_must_name_the_transcript_a_store_was_built_from() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    assert store.named_transcript(held.store_file(), held.stores) == held.path


def test_must_name_the_transcript_in_a_store_that_never_did_without_reading_it() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    held.lost(store.TRANSCRIPT_TABLE)
    held.lines(USERS)
    named = store.named_transcript(held.store_file(), held.stores)
    assert (named, any(held.files.chunks)) == (held.path, False)


def test_control_a_store_naming_no_transcript_answers_none() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    held.lost(store.TRANSCRIPT_TABLE)
    assert store.named_transcript(held.store_file(), held.stores) is None


def test_must_answer_no_transcript_for_a_corrupt_store() -> None:
    held = bench(compact_lines(user(word())))
    held.stores.fail(held.store_file(), store.STORED_SCHEMA, StoreError(word(), corrupt=True))
    assert store.named_transcript(held.store_file(), held.stores) is None


def test_control_a_store_that_cannot_be_read_names_no_transcript_and_says_so() -> None:
    held = bench(compact_lines(user(word())))
    reason, path = word(), held.store_file()
    held.stores.fail(path, store.STORED_SCHEMA, StoreError(reason, corrupt=False))
    with pytest.raises(StoreError, match=reason):
        store.named_transcript(path, held.stores)


def cursor_saved(stores: FakeStores, path: str) -> bool:
    return path in stores.live and store.saved_cursor(path, stores) is not None


class StoppedStores(FakeStores):
    def __init__(self) -> None:
        super().__init__()
        self.stopping = True

    def write(self, store: str, statements: Sequence[tuple[str, Sequence[object]]]) -> None:
        if self.stopping and cursor_saved(self, store):
            raise StoreError(word(), corrupt=False)
        super().write(store, statements)


def test_must_go_on_from_where_a_killed_first_build_stopped() -> None:
    data = compact_lines(user(word() * CHUNK), user(word() * CHUNK))
    stopped_stores = StoppedStores()
    held = bench(data, stores=stopped_stores)
    assert held.lines(USERS) is None
    saved = store.saved_cursor(held.store_file(), held.stores)
    assert saved is not None
    reached = saved.offset
    stopped_stores.stopping = False
    held.restarted()
    held.lines(USERS)
    assert (b"".join(held.files.chunks), reached) == (data[reached:], len(picks.first(data.splitlines(keepends=True))))


@pytest.mark.parametrize("table", sorted(store.REFILLED_TABLES))
def test_must_refill_a_lost_derived_table_from_the_stored_records_without_reading_the_transcript(table: str) -> None:
    held, called = called_bench()
    expected = (held.lines(USERS), stored_starts(held.rows(called)), held.every_row())
    held.lost(table)
    found = (held.lines(USERS), stored_starts(held.rows(called)), held.every_row())
    assert (found, any(held.files.chunks)) == (expected, False)


def test_must_finish_a_refill_a_killed_process_left_without_reading_the_transcript() -> None:
    held, called = called_bench()
    expected = (held.lines(USERS), stored_starts(held.rows(called)), held.every_row())
    emptied = [(store.EMPTIED.format(table=table), store.NO_VALUES) for table in sorted(store.REFILLED_TABLES)]
    resumed = (store.SAVE_CURSOR, (store.REFILL_ID, store.NO_ROW, None, None))
    held.stores.write(held.store_file(), [*emptied, resumed])
    held.restarted()
    found = (held.lines(USERS), stored_starts(held.rows(called)), held.every_row())
    assert (found, any(held.files.chunks)) == (expected, False)


@pytest.mark.parametrize("table", sorted(store.KEPT_TABLES))
def test_must_read_the_transcript_again_when_an_appended_table_is_lost(table: str) -> None:
    held, called = called_bench()
    expected = (held.lines(USERS), stored_starts(held.rows(called)))
    held.lost(table)
    found = (held.lines(USERS), stored_starts(held.rows(called)))
    assert (found, b"".join(held.files.chunks)) == (expected, held.files.read_bytes(held.path))


@pytest.mark.parametrize("table", sorted(store.TABLES))
def test_must_lay_out_again_a_table_whose_columns_changed(table: str) -> None:
    held, called = called_bench()
    expected = (held.lines(USERS), stored_starts(held.rows(called)))
    _, changed = store.created_table(table, generated.lowercase_token())
    held.stores.write(
        held.store_file(), [(store.DROP_TABLE.format(name=table), store.NO_VALUES), (changed, store.NO_VALUES)]
    )
    held.restarted()
    found = (held.lines(USERS), stored_starts(held.rows(called)))
    assert (found, held.table_sql()[table]) == (expected, store.TABLES[table])


def test_must_write_nothing_when_no_line_was_appended() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    held.stores.writes.clear()
    held.lines(store.Query(types=frozenset({word()})))
    assert held.stores.writes == []


def test_must_rebuild_stored_columns_with_their_own_types() -> None:
    tool_id = generated.lowercase_token()
    at = datetime.combine(generated.calendar_day(), time.min, UTC).isoformat()
    stamped = {**failed_result(tool_id), protocol.IS_META: True, protocol.TIMESTAMP: at}
    held = bench(compact_lines(stamped))
    stored, _ = picks.first(held.found(store.Query(tool_use_ids=frozenset({tool_id}))))
    call = picks.first(stored.row.calls)
    kinds = (type(stored.row.is_meta), type(call.role), type(call.is_error), type(stored.row.timestamp))
    assert kinds == (bool, columns.CallRole, bool, datetime)


def test_must_answer_unavailable_when_a_corrupt_store_cannot_be_removed() -> None:
    held = bench(compact_lines(user(word())))
    held.stores.fail(held.store_file(), store.SELECT_CANDIDATES, StoreError(word(), corrupt=True))
    held.stores.remove_refusals.append(PermissionError(word()))
    assert held.lines(USERS) is None


def test_must_skip_a_tool_result_when_the_query_asks_for_no_tool_result() -> None:
    typed = user(word())
    held = bench(compact_lines(tool_result(), typed))
    assert held.lines(copy.replace(USERS, carries_result=False)) == [compact_line(typed)]


def test_must_find_the_operator_s_rider_by_its_text_flag() -> None:
    rider = tool_result()
    rider[protocol.MESSAGE][protocol.CONTENT].append({protocol.TYPE: protocol.TEXT, protocol.TEXT: word()})
    held = bench(compact_lines(tool_result(), rider))
    assert held.lines(RIDERS) == [compact_line(rider)]


def test_control_a_bare_result_is_no_rider() -> None:
    held = bench(compact_lines(tool_result()))
    assert held.lines(RIDERS) == []


def test_control_a_user_type_query_alone_keeps_a_tool_result() -> None:
    result = {**tool_result(), protocol.TOOL_USE_RESULT: {}}
    held = bench(compact_lines(result))
    assert held.lines(USERS) == [compact_line(result)]


def boundary_of(event: str, nth: int = store.NEWEST) -> store.Boundary:
    return store.Boundary(store.Query(hook_events=frozenset({event})), nth)


def turn_of(event: str, *more: store.Query) -> store.Query:
    return store.Query(either=(USERS, store.Query(hook_events=frozenset({event})), *more))


def since(held: Bench, event: str, nth: int = store.NEWEST) -> list[bytes] | store.Missing | None:
    return lines_since(held.path, boundary_of(event, nth), turn_of(event), held.transcripts)


def test_must_answer_from_a_boundary_appended_after_an_earlier_read() -> None:
    mark = word()
    held = bench(compact_lines(hook_context(mark), *users(generated.count())))
    since(held, mark)
    later = [hook_context(mark), *users(generated.count())]
    held.append(compact_lines(*later))
    assert since(held, mark) == [compact_line(record) for record in later]


def test_must_start_at_the_newest_boundary_line() -> None:
    mark = word()
    marked, later = hook_context(mark), user(word())
    held = bench(compact_lines(hook_context(mark), *users(generated.count()), marked, later))
    assert since(held, mark) == [compact_line(marked), compact_line(later)]


def test_must_read_from_the_first_row_when_no_boundary_line_exists() -> None:
    records = users(generated.count())
    held = bench(compact_lines(*records))
    assert since(held, word()) == [compact_line(record) for record in records]


def test_must_read_from_the_first_row_when_fewer_lines_than_its_nth_boundary_exist() -> None:
    mark = word()
    records = [user(word()), hook_context(mark), user(word())]
    held = bench(compact_lines(*records))
    assert since(held, mark, LAST_TWO_SPANS) == [compact_line(record) for record in records]


def test_control_an_nth_boundary_present_starts_at_that_line() -> None:
    mark = word()
    marked, later = hook_context(mark), hook_context(mark)
    held = bench(compact_lines(user(word()), marked, user(word()), later))
    found = listed(since(held, mark, LAST_TWO_SPANS))
    assert (picks.first(found), len(found)) == (compact_line(marked), LAST_TWO_SPANS + store.NEWEST)


def test_must_return_every_line_since_the_boundary_and_the_unended_tail() -> None:
    mark = word()
    marked, after = hook_context(mark), assistant(word())
    *writing, _ = compact_line(user(word()))
    held = bench(compact_lines(user(word()), marked, after) + bytes(writing))
    turn = turn_of(mark, ASSISTANTS)
    found = lines_since(held.path, boundary_of(mark), turn, held.transcripts, include_partial=True)
    assert found == [compact_line(marked), compact_line(after), bytes(writing)]


def test_must_return_only_the_lines_its_query_selects_since_the_boundary() -> None:
    mark = word()
    marked = hook_context(mark)
    held = bench(compact_lines(marked, assistant(word())))
    assert lines_since(held.path, boundary_of(mark), USERS, held.transcripts) == [compact_line(marked)]


def test_control_lines_since_a_boundary_leave_the_unended_tail_out_unless_asked() -> None:
    mark = word()
    marked = hook_context(mark)
    *writing, _ = compact_line(user(word()))
    held = bench(compact_lines(marked) + bytes(writing))
    assert lines_since(held.path, boundary_of(mark), USERS, held.transcripts) == [compact_line(marked)]


def test_must_answer_every_line_of_a_build_written_one_chunk_at_a_time() -> None:
    records = [chunk_long_user(), chunk_long_user()]
    held = bench(compact_lines(*records))
    assert held.lines(USERS) == [compact_line(record) for record in records]


def test_must_commit_each_chunk_of_a_build_in_its_own_transaction() -> None:
    chunks = bench(compact_lines(chunk_long_user(), chunk_long_user()))
    one = bench(compact_lines(user(word())))
    chunks.lines(USERS)
    one.lines(USERS)
    assert len(chunks.stores.writes) > len(one.stores.writes)


def queue_step(operation: str, content: str | None = None) -> Record:
    record: Record = {protocol.TYPE: protocol.QUEUE_OPERATION, protocol.OPERATION: operation}
    if content is not None:
        record[protocol.CONTENT] = content
    return record


def reads(*records: Record) -> store.InputReads | store.Missing | None:
    held = bench(compact_lines(*records))
    return store.input_reads(held.path, transcripts=held.transcripts)


def starts(*records: Record) -> list[int]:
    return list(itertools.accumulate((len(compact_line(record)) for record in records), initial=text_lines.FILE_START))


def reads_when_marked_the_operator_s(queued: Record, taken: Record) -> store.InputReads | store.Missing | None:
    held = bench(compact_lines(queued, taken))
    held.lines(USERS)
    entry, taken_by, _ = starts(queued, taken)
    emptied = (store.EMPTIED.format(table=store.QUEUE), store.NO_VALUES)
    marked = (store.ENQUEUE, (entry, queued[protocol.CONTENT], True))
    held.stores.write(held.store_file(), [emptied, marked, (store.TAKE_HEAD, (taken_by,))])
    return store.input_reads(held.path, transcripts=held.transcripts)


def test_must_take_no_notice_an_older_store_marked_as_operator_input() -> None:
    notice, taken = queue_step(protocol.ENQUEUE, protocol.PEER_NOTICE_OPEN + word()), queue_step(protocol.DEQUEUE)
    assert reads_when_marked_the_operator_s(notice, taken) == store.NO_INPUT_READS


def test_control_a_message_an_older_store_marked_as_operator_input_is_taken() -> None:
    queued, taken = queue_step(protocol.ENQUEUE, word()), queue_step(protocol.DEQUEUE)
    entry, taken_by, _ = starts(queued, taken)
    found = store.InputReads(store.InputLine(entry, taken_by, queued, entry))
    assert reads_when_marked_the_operator_s(queued, taken) == found


def test_must_take_the_head_on_a_dequeue() -> None:
    head, later, taken = (
        queue_step(protocol.ENQUEUE, word()),
        queue_step(protocol.ENQUEUE, word()),
        queue_step(protocol.DEQUEUE),
    )
    entry, _, taken_by, _ = starts(head, later, taken)
    assert reads(head, later, taken) == store.InputReads(store.InputLine(entry, taken_by, head, entry))


def test_must_close_every_waiting_entry_on_a_pop_all() -> None:
    entries = [queue_step(protocol.ENQUEUE, word()) for _ in range(generated.count())]
    assert reads(*entries, queue_step(protocol.POP_ALL), queue_step(protocol.DEQUEUE)) == store.NO_INPUT_READS


def test_must_take_the_entry_a_removal_names() -> None:
    head, named = queue_step(protocol.ENQUEUE, word()), queue_step(protocol.ENQUEUE, word())
    removal = queue_step(protocol.REMOVE, named[protocol.CONTENT])
    _, entry, taken_by, _ = starts(head, named, removal)
    assert reads(head, named, removal) == store.InputReads(store.InputLine(entry, taken_by, named, entry))


def test_must_leave_the_head_waiting_when_a_removal_names_a_later_entry() -> None:
    head, named = queue_step(protocol.ENQUEUE, word()), queue_step(protocol.ENQUEUE, word())
    removal, taken = queue_step(protocol.REMOVE, named[protocol.CONTENT]), queue_step(protocol.DEQUEUE)
    entry, _, _, taken_by, _ = starts(head, named, removal, taken)
    assert reads(head, named, removal, taken) == store.InputReads(store.InputLine(entry, taken_by, head, entry))


def test_control_a_removal_naming_nothing_takes_the_head() -> None:
    head, later, removal = (
        queue_step(protocol.ENQUEUE, word()),
        queue_step(protocol.ENQUEUE, word()),
        queue_step(protocol.REMOVE),
    )
    entry, _, taken_by, _ = starts(head, later, removal)
    assert reads(head, later, removal) == store.InputReads(store.InputLine(entry, taken_by, head, entry))


def test_must_close_a_taken_entry_on_the_operator_line_that_says_it() -> None:
    text = word()
    queued, taken, typed = queue_step(protocol.ENQUEUE, text), queue_step(protocol.DEQUEUE), user(text)
    entry, taken_by, said_at, _ = starts(queued, taken, typed)
    base = store.InputLine(said_at, taken_by, typed, entry)
    assert reads(queued, taken, typed) == store.InputReads(base=base)


def test_control_an_operator_line_no_entry_said_closes_the_taken_entries_before_it() -> None:
    queued, taken, typed = queue_step(protocol.ENQUEUE, word()), queue_step(protocol.DEQUEUE), user(word())
    _, _, said_at, _ = starts(queued, taken, typed)
    base = store.InputLine(said_at, said_at, typed)
    assert reads(queued, taken, typed) == store.InputReads(base=base)


def test_must_take_one_lock_and_one_snapshot_for_every_question_of_one_read() -> None:
    held = bench(compact_lines(user(word())))
    with store.one_read():
        held.lines(USERS)
        held.lines(ASSISTANTS)
    pinned = [held.store_file()]
    assert (held.stores.snapshots, held.stores.locks, held.stores.pinned, store.SCOPES) == (pinned, pinned, {}, [])


def test_must_answer_every_question_of_one_read_from_the_same_transcript_state() -> None:
    first = user(word())
    held = bench(compact_lines(first))
    with store.one_read():
        before = held.lines(USERS)
        held.append(compact_lines(user(word())))
        after = held.lines(USERS)
    assert (before, after) == ([compact_line(first)], [compact_line(first)])


def test_control_questions_outside_one_read_each_see_the_lines_appended_before_them() -> None:
    first, second = user(word()), user(word())
    held = bench(compact_lines(first))
    held.lines(USERS)
    held.append(compact_lines(second))
    found = held.lines(USERS)
    pinned = [held.store_file(), held.store_file()]
    assert (found, held.stores.snapshots) == ([compact_line(first), compact_line(second)], pinned)


def test_must_share_one_snapshot_between_threads_asking_inside_one_read() -> None:
    record = user(word())
    held = bench(compact_lines(record))
    with store.one_read(), concurrent.futures.ThreadPoolExecutor() as pool:
        first, second = pool.submit(held.lines, USERS), pool.submit(held.lines, USERS)
        answers = (first.result(), second.result())
    assert (answers, held.stores.snapshots) == (([compact_line(record)], [compact_line(record)]), [held.store_file()])


def test_must_read_back_its_own_verdict_write_inside_one_read() -> None:
    held = bench(compact_lines(user(word())))
    judge, earlier, later = word(), generated.lowercase_token(), generated.lowercase_token()
    store.kept_verdicts(held.path, judge, {earlier: True}, transcripts=held.transcripts)
    with store.one_read():
        stored = store.stored_verdicts(held.path, judge, {earlier, later}, transcripts=held.transcripts)
        kept = store.kept_verdicts(held.path, judge, {later: False}, transcripts=held.transcripts)
    assert (stored, kept) == ({earlier: True}, {later: False})


def test_must_read_a_verdict_written_earlier_in_the_same_read() -> None:
    held = bench(compact_lines(user(word())))
    judge, kept = word(), generated.lowercase_token()
    with store.one_read():
        store.kept_verdicts(held.path, judge, {kept: True}, transcripts=held.transcripts)
        stored = store.stored_verdicts(held.path, judge, {kept}, transcripts=held.transcripts)
    assert stored == {kept: True}


def test_must_read_only_the_verdicts_of_the_asked_calls() -> None:
    held = bench(compact_lines(user(word())))
    judge, asked, other = word(), generated.lowercase_token(), generated.lowercase_token()
    store.kept_verdicts(held.path, judge, {asked: True, other: False}, transcripts=held.transcripts)
    assert store.stored_verdicts(held.path, judge, {asked}, transcripts=held.transcripts) == {asked: True}


def closed(stores: FakeStores, store_file: str) -> None:
    del stores.pinned[store_file]


def replaced(stores: FakeStores, store_file: str) -> None:
    stores.pinned[store_file] = FakeSnapshot(stores.image(store_file))


@pytest.mark.parametrize("lost", [closed, replaced])
def test_must_pin_again_without_removing_the_store_when_its_snapshot_is_lost_inside_one_read(
    lost: Callable[[FakeStores, str], None],
) -> None:
    first, second = user(word()), user(word())
    held = bench(compact_lines(first))
    with store.one_read():
        held.lines(USERS)
        lost(held.stores, held.store_file())
        held.append(compact_lines(second))
        found = held.lines(USERS)
    pinned = [held.store_file(), held.store_file()]
    assert (found, held.stores.snapshots, held.stores.removed) == (
        [compact_line(first), compact_line(second)],
        pinned,
        [],
    )


def test_must_append_the_transcript_again_to_a_store_removed_after_an_earlier_read() -> None:
    record = user(word())
    held = bench(compact_lines(record))
    held.lines(USERS)
    held.stores.remove(held.store_file())
    assert held.lines(USERS) == [compact_line(record)]


def test_must_hand_the_unended_tail_from_the_snapshot_without_reopening_the_transcript() -> None:
    record = user(word())
    *writing, _ = compact_line(user(word()))
    held = bench(compact_lines(record) + bytes(writing))
    with store.one_read():
        held.lines(USERS)
        found = lines_since(held.path, never(), USERS, held.transcripts, include_partial=True)
    assert (found, held.stores.locks) == ([compact_line(record), bytes(writing)], [held.store_file()])
