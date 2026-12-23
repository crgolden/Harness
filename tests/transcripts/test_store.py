import dataclasses
import re
from datetime import UTC, datetime, time

import pytest

from harness.ports import StoreError
from harness.shared import claude_code_protocol as protocol
from harness.shared import sqlite_words, text_lines
from harness.testing import generated
from harness.transcripts import columns, store
from tests import picks
from tests.fakes import FakeStores, RecordedFiles, RefusingOpens
from tests.transcript_records import (
    Record,
    assistant,
    bookkeeping_opened_where_json_loads_keeps_the_last_type,
    compact_line,
    compact_lines,
    tool_result,
    tool_use,
    user,
)
from tests.transcripts.store_reads import CHUNK, SELECTION_START
from tests.words import folder, word

USERS = store.Query(types=frozenset({protocol.USER}))
ASSISTANTS = store.Query(types=frozenset({protocol.ASSISTANT}))
RIDERS = store.Query(types=frozenset({protocol.USER}), has_text=True)
HUMANS = store.Query(types=frozenset({protocol.USER}), origin_kinds=frozenset({protocol.HUMAN}))
LAST_TWO_SPANS = store.NEWEST + store.NEWEST


def no_line(_line: bytes) -> bool:
    return False


def test_must_spell_only_columns_the_store_keeps() -> None:
    spelled = {
        store.ROWID,
        store.TIMESTAMP,
        store.START,
        store.LENGTH,
        store.NAME,
        store.NOTIFIED,
        store.LINE_START,
        store.TOOL_USE_ID,
        store.ROLE,
        store.TYPE_COLUMN,
        store.SUBTYPE_COLUMN,
        store.ATTACHMENT_COLUMN,
        store.ORIGIN_COLUMN,
        store.OPERATION_COLUMN,
        store.REASON_COLUMN,
        store.HOOK_EVENT_COLUMN,
    }
    assert spelled - {*store.LINE_COLUMNS, *store.STORED_CALL_COLUMNS} == set()


def test_must_name_each_indexed_set_by_a_query_field() -> None:
    assert set(store.SET_FIELDS) - {field.name for field in dataclasses.fields(store.Query)} == set()


def users(count: int) -> list[Record]:
    return [user(word()) for _ in range(count)]


def listed[T](found: list[T] | store.Missing | None) -> list[T]:
    return found if isinstance(found, list) else []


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
        unmatched = store.Boundary(query, no_line)
        return store.since(self.path, unmatched, query, transcripts=self.transcripts)

    def rows(self, query: store.Query) -> list[store.Stored] | store.Missing | None:
        return store.indexed_rows(self.path, query, transcripts=self.transcripts)

    def found(self, query: store.Query) -> list[tuple[store.Stored, bytes]]:
        return listed(store.records(self.path, query, transcripts=self.transcripts))

    def store_file(self) -> str:
        return store.store_file(self.transcripts.root, self.path, self.files)


def bench(data: bytes, batch_rows: int = store.APPEND_BATCH_ROWS, page_rows: int = store.PAGE_ROWS) -> Bench:
    files, stores, path = RecordedFiles(CHUNK), FakeStores(), folder(word())
    errors: list[BaseException] = []
    files.write_bytes(path, data)
    held = store.Transcripts(
        files,
        stores,
        folder(word()),
        errors.append,
        chunk_bytes=CHUNK,
        batch_rows=batch_rows,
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


def test_must_read_only_the_bytes_appended_since_the_last_call() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    added = compact_lines(user(word()), assistant(word()))
    held.append(added)
    held.files.chunks.clear()
    held.lines(USERS)
    assert b"".join(held.files.chunks) == added


def selections(held: Bench) -> int:
    return len([read for read in held.stores.reads if read.startswith(SELECTION_START)])


def warmed_humans(count: int) -> Bench:
    held = bench(compact_lines(*users(count)), page_rows=text_lines.ONE_LINE)
    held.rows(HUMANS)
    held.stores.reads.clear()
    return held


def test_must_answer_an_oldest_query_with_one_selection_however_many_lines_match() -> None:
    held = warmed_humans(generated.count() + 1)
    found = listed(held.rows(dataclasses.replace(HUMANS, oldest=text_lines.ONE_LINE)))
    assert ([stored.row.start for stored in found], selections(held)) == ([text_lines.FILE_START], len(found))


def test_control_an_unlimited_query_pages_through_every_match() -> None:
    count = generated.count() + 1
    held = warmed_humans(count)
    held.rows(HUMANS)
    assert selections(held) == count + 1


def test_control_a_lost_store_reads_the_whole_transcript_again() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    held.stores.remove(held.store_file())
    held.files.chunks.clear()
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


def test_must_never_index_a_bookkeeping_line() -> None:
    kept = user(word())
    held = bench(bookkeeping_opened_where_json_loads_keeps_the_last_type(user(word())) + compact_line(kept))
    assert held.lines(USERS) == [compact_line(kept)]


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


def test_must_fold_either_alternative_in_transcript_order() -> None:
    name, summary = word(), {**user(word()), protocol.IS_COMPACT_SUMMARY: True}
    call = tool_use(name, tool_id=generated.lowercase_token())
    held = bench(compact_lines(call, user(word()), summary))
    either = store.Query(either=(store.Query(tool_names=frozenset({name})), store.Query(is_compact_summary=True)))
    assert held.lines(either) == [compact_line(call), compact_line(summary)]


def test_must_refuse_either_when_an_alternative_names_no_column() -> None:
    held = bench(compact_lines(user(word())))
    either = store.Query(either=(USERS, store.Query()))
    with pytest.raises(ValueError, match=re.escape(store.UNBOUNDED_QUERY)):
        held.lines(either)


def test_must_find_a_failed_result_by_its_error_flag() -> None:
    failed = failed_result(generated.lowercase_token())
    held = bench(compact_lines(tool_result(tool_id=generated.lowercase_token()), failed))
    assert held.lines(store.Query(is_error=True)) == [compact_line(failed)]


def test_must_return_only_the_newest_lines_asked_for_oldest_first() -> None:
    older, newest = users(generated.count()), users(generated.count())
    held = bench(compact_lines(*older, *newest))
    found = held.found(dataclasses.replace(USERS, newest=len(newest)))
    assert [line for _, line in found] == [compact_line(record) for record in newest]


def test_must_return_only_the_lines_after_a_row() -> None:
    first, second = user(word()), user(word())
    held = bench(compact_lines(first, second))
    after = picks.first(held.found(dataclasses.replace(USERS, newest=len([first, second]))))[0].rowid
    assert held.lines(dataclasses.replace(USERS, after=after)) == [compact_line(second)]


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
    held.stores.fail(held.store_file(), SELECTION_START, StoreError(word(), corrupt=True))
    assert (held.lines(USERS), held.stores.removed) == ([compact_line(record)], [held.store_file()])


def test_must_answer_unavailable_when_the_rebuild_is_corrupt_too() -> None:
    held = bench(compact_lines(user(word())))
    corrupt = (StoreError(word(), corrupt=True), StoreError(word(), corrupt=True))
    held.stores.fail(held.store_file(), store.STORED_LAYOUT, *corrupt)
    assert (held.lines(USERS), held.stores.removed) == (None, [held.store_file()])


def test_control_a_store_that_is_only_unavailable_is_never_removed() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    held.stores.fail(held.store_file(), SELECTION_START, StoreError(word(), corrupt=False))
    assert (held.lines(USERS), held.stores.removed) == (None, [])


def test_must_answer_missing_for_a_transcript_never_written_and_record_no_error() -> None:
    held = dataclasses.replace(bench(compact_lines(user(word()))), path=folder(word()))
    assert (held.lines(USERS), held.errors) == (store.Missing.TRANSCRIPT, [])


def test_control_a_transcript_that_cannot_be_opened_answers_unavailable_and_records_why() -> None:
    held = bench(compact_lines(user(word())))
    refused = dataclasses.replace(held, transcripts=dataclasses.replace(held.transcripts, files=RefusingOpens()))
    assert (refused.lines(USERS), [type(error) for error in held.errors]) == (None, [OSError])


def test_must_answer_a_session_with_no_transcript_as_an_empty_transcript() -> None:
    held = bench(compact_lines(user(word())))
    found = store.since(None, store.Boundary(USERS, no_line), USERS, transcripts=held.transcripts)
    assert (found, held.errors) == ([], [])


def test_must_record_the_error_behind_an_unavailable_answer() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    refusal = StoreError(word(), corrupt=False)
    held.stores.fail(held.store_file(), SELECTION_START, refusal)
    held.lines(USERS)
    assert held.errors == [refusal]


def test_control_an_answered_read_records_no_error() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    assert held.errors == []


def test_must_answer_from_a_boundary_appended_after_an_earlier_read() -> None:
    mark = generated.lowercase_token()
    held = bench(compact_lines(user(mark), *users(generated.count())))
    since(held, mark)
    marked, later = user(mark), users(generated.count())
    held.append(compact_lines(marked, *later))
    assert since(held, mark) == [compact_line(record) for record in (marked, *later)]


def test_must_refuse_since_with_no_boundary_over_a_query_only_the_line_type_narrows() -> None:
    held = bench(compact_lines(user(word())))
    with pytest.raises(ValueError, match=re.escape(store.UNNARROWED_SINCE)):
        store.since(held.path, None, USERS, transcripts=held.transcripts)


def test_control_since_with_no_boundary_answers_a_query_the_index_narrows() -> None:
    name = word()
    call = tool_use(name, tool_id=generated.lowercase_token())
    held = bench(compact_lines(user(word()), call))
    named = store.Query(tool_names=frozenset({name}))
    assert store.since(held.path, None, named, transcripts=held.transcripts) == [compact_line(call)]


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


def test_must_rebuild_a_store_whose_tables_hold_another_layout() -> None:
    record = user(word())
    held = bench(compact_lines(record))
    held.lines(USERS)
    added = sqlite_words.ADD_COLUMN.format(table=store.CALLS, column=word())
    held.stores.write(held.store_file(), ((added, store.NO_VALUES),))
    held.files.chunks.clear()
    found = held.lines(USERS)
    assert (found, b"".join(held.files.chunks)) == ([compact_line(record)], held.files.read_bytes(held.path))


def test_must_rebuild_a_store_whose_cursor_lacks_a_column_this_code_reads() -> None:
    record = user(word())
    held = bench(compact_lines(record))
    held.lines(USERS)
    *_, dropped = store.CURSOR_COLUMNS
    removed = sqlite_words.DROP_COLUMN.format(table=store.CURSOR_TABLE, column=dropped)
    held.stores.write(held.store_file(), ((removed, store.NO_VALUES),))
    held.files.chunks.clear()
    found = held.lines(USERS)
    assert (found, b"".join(held.files.chunks)) == ([compact_line(record)], held.files.read_bytes(held.path))


def test_must_rebuild_a_store_holding_a_table_an_earlier_layout_kept() -> None:
    record = user(word())
    held = bench(compact_lines(record))
    held.lines(USERS)
    kept = sqlite_words.CREATE_TABLE.format(table=store.FOLDS, columns=word())
    held.stores.write(held.store_file(), ((kept, store.NO_VALUES),))
    held.files.chunks.clear()
    found = held.lines(USERS)
    assert (found, b"".join(held.files.chunks)) == ([compact_line(record)], held.files.read_bytes(held.path))


def test_must_read_the_stored_layout_once_per_question() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    held.stores.reads.clear()
    held.lines(USERS)
    first, *rest = held.stores.reads
    assert (first, store.STORED_LAYOUT in rest) == (store.STORED_LAYOUT, False)


def test_control_a_store_in_the_current_layout_is_kept() -> None:
    held = bench(compact_lines(user(word())))
    held.lines(USERS)
    held.files.chunks.clear()
    held.lines(USERS)
    assert not any(held.files.chunks)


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
    held.stores.fail(held.store_file(), SELECTION_START, StoreError(word(), corrupt=True))
    held.stores.remove_refusals.append(PermissionError(word()))
    assert held.lines(USERS) is None


def test_must_skip_a_tool_result_when_the_query_asks_for_no_tool_result() -> None:
    typed = user(word())
    held = bench(compact_lines(tool_result(), typed))
    assert held.lines(dataclasses.replace(USERS, carries_result=False)) == [compact_line(typed)]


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


def boundary_of(text: str) -> store.Boundary:
    return store.Boundary(USERS, lambda line: text.encode(text_lines.UTF8) in line)


def since(held: Bench, mark: str) -> list[bytes] | store.Missing | None:
    return store.since(held.path, boundary_of(mark), USERS, transcripts=held.transcripts)


def test_must_start_at_the_newest_boundary_line() -> None:
    mark = word()
    marked, later = user(mark), user(word())
    held = bench(compact_lines(user(mark), *users(generated.count()), marked, later))
    assert since(held, mark) == [compact_line(marked), compact_line(later)]


def test_must_read_from_the_first_row_when_no_boundary_line_exists() -> None:
    records = users(generated.count())
    held = bench(compact_lines(*records))
    assert since(held, word()) == [compact_line(record) for record in records]


def test_must_read_from_the_first_row_when_fewer_lines_than_its_nth_boundary_exist() -> None:
    mark = word()
    records = [user(word()), user(mark), user(word())]
    held = bench(compact_lines(*records))
    back = dataclasses.replace(boundary_of(mark), nth=LAST_TWO_SPANS)
    assert store.since(held.path, back, USERS, transcripts=held.transcripts) == [compact_line(r) for r in records]


def test_control_an_nth_boundary_present_starts_at_that_line() -> None:
    mark = word()
    marked, later = user(mark), user(mark)
    held = bench(compact_lines(user(word()), marked, user(word()), later))
    back = dataclasses.replace(boundary_of(mark), nth=LAST_TWO_SPANS)
    found = listed(store.since(held.path, back, USERS, transcripts=held.transcripts))
    assert picks.first(found) == compact_line(marked)
    assert len(found) == LAST_TWO_SPANS + store.NEWEST


def test_must_return_every_line_since_the_boundary_and_the_unended_tail() -> None:
    mark = word()
    marked, after = user(mark), assistant(word())
    *writing, _ = compact_line(user(word()))
    held = bench(compact_lines(user(word()), marked, after) + bytes(writing))
    turn = store.Query(either=(USERS, ASSISTANTS))
    found = store.since(held.path, boundary_of(mark), turn, transcripts=held.transcripts, include_partial=True)
    assert found == [compact_line(marked), compact_line(after), bytes(writing)]


def test_must_return_only_the_lines_its_query_selects_since_the_boundary() -> None:
    mark = word()
    marked = user(mark)
    held = bench(compact_lines(marked, assistant(word())))
    assert store.since(held.path, boundary_of(mark), USERS, transcripts=held.transcripts) == [compact_line(marked)]


def test_control_lines_since_a_boundary_leave_the_unended_tail_out_unless_asked() -> None:
    mark = word()
    marked = user(mark)
    *writing, _ = compact_line(user(word()))
    held = bench(compact_lines(marked) + bytes(writing))
    assert store.since(held.path, boundary_of(mark), USERS, transcripts=held.transcripts) == [compact_line(marked)]


def test_must_answer_the_same_lines_when_a_build_is_written_in_batches() -> None:
    records = users(generated.count() + generated.count())
    held = bench(compact_lines(*records), batch_rows=generated.positive_below(len(records)))
    assert held.lines(USERS) == [compact_line(record) for record in records]


def test_must_write_the_batches_of_a_build_in_more_than_one_transaction() -> None:
    records = [chunk_long_user(), chunk_long_user()]
    batched = bench(compact_lines(*records), batch_rows=generated.positive_below(len(records)))
    whole = bench(compact_lines(*records))
    batched.lines(USERS)
    whole.lines(USERS)
    assert len(batched.stores.writes) > len(whole.stores.writes)
