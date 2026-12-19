import dataclasses
from datetime import UTC, datetime, time

import pytest

from harness.ports import StoreError
from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines
from harness.testing import generated
from harness.transcripts import columns, queries, store, transcript_file
from tests import picks
from tests.fakes import FakeStores, RecordedFiles
from tests.transcript_records import (
    Record,
    assistant,
    bookkeeping_opened_where_json_loads_keeps_the_last_type,
    compact_line,
    tool_result,
    tool_use,
    user,
)
from tests.words import folder, word

CHUNK = transcript_file.CHECK_BYTES + generated.count()
USERS = store.Query(types=frozenset({protocol.USER}))
ASSISTANTS = store.Query(types=frozenset({protocol.ASSISTANT}))
SELECTION_START = store.SELECTED.partition("{")[0] + store.LINE_PREFIX


def kept_text(state: list[str], _stored: store.Stored, line: bytes) -> list[str]:
    return [*state, line.decode(text_lines.UTF8)]


def counted(state: int, _stored: store.Stored, _line: bytes) -> int:
    return state + 1


def no_lines() -> list[str]:
    return []


def no_count() -> int:
    return 0


def users(count: int) -> list[Record]:
    return [user(word()) for _ in range(count)]


def lines_of(*records: Record) -> bytes:
    return b"".join(compact_line(record) for record in records)


@dataclasses.dataclass
class Bench:
    files: RecordedFiles
    stores: FakeStores
    path: str
    transcripts: store.Transcripts
    errors: list[BaseException]

    def append(self, data: bytes) -> None:
        self.files.write_bytes(self.path, self.files.read_bytes(self.path) + data)

    def lines(self, query: store.Query) -> list[bytes] | None:
        found = store.fold(self.path, word(), query, no_lines, kept_text, transcripts=self.transcripts)
        return None if found is None else [line.encode(text_lines.UTF8) for line in found]

    def count(self, kind: str, query: store.Query) -> int | None:
        return store.fold(self.path, kind, query, no_count, counted, transcripts=self.transcripts)

    def found(self, query: store.Query) -> list[tuple[store.Stored, bytes]]:
        return store.records(self.path, query, transcripts=self.transcripts) or []

    def store_file(self) -> str:
        return store.store_file(self.transcripts.root, self.path, self.files)


def bench(data: bytes, batch_rows: int = store.APPEND_BATCH_ROWS, page_rows: int = store.FOLD_PAGE_ROWS) -> Bench:
    files, stores, path, errors = RecordedFiles(CHUNK), FakeStores(), folder(word()), []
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
    held = bench(lines_of(first, assistant(word()), second))
    assert held.lines(USERS) == [compact_line(first), compact_line(second)]


def test_must_fold_across_pages_in_transcript_order() -> None:
    records = users(generated.count() + generated.count())
    held = bench(lines_of(*records), page_rows=1)
    assert held.lines(USERS) == [compact_line(record) for record in records]


def test_must_read_only_the_bytes_appended_since_the_last_call() -> None:
    held = bench(lines_of(user(word())))
    held.lines(USERS)
    added = lines_of(user(word()), assistant(word()))
    held.append(added)
    held.files.chunks.clear()
    held.lines(USERS)
    assert b"".join(held.files.chunks) == added


def test_control_a_lost_store_reads_the_whole_transcript_again() -> None:
    held = bench(lines_of(user(word())))
    held.lines(USERS)
    held.stores.remove(held.store_file())
    held.files.chunks.clear()
    held.lines(USERS)
    assert b"".join(held.files.chunks) == held.files.read_bytes(held.path)


def test_must_step_a_warm_fold_only_over_rows_past_its_saved_row() -> None:
    before, added, kind = generated.count(), generated.count(), word()
    held = bench(lines_of(*users(before)))
    held.count(kind, USERS)
    held.append(lines_of(*users(added)))
    assert held.count(kind, USERS) == before + added


def test_control_a_new_fold_kind_steps_over_every_row_it_selects() -> None:
    before = generated.count()
    held = bench(lines_of(*users(before)))
    held.count(word(), USERS)
    assert held.count(word(), USERS) == before


def test_must_start_a_fold_fresh_once_its_transcript_is_rewritten() -> None:
    kind, rewritten = word(), generated.count()
    held = bench(lines_of(*users(generated.count())))
    held.count(kind, USERS)
    held.files.write_bytes(held.path, lines_of(*users(rewritten)))
    assert held.count(kind, USERS) == rewritten


def test_must_never_index_a_bookkeeping_line() -> None:
    kept = user(word())
    held = bench(bookkeeping_opened_where_json_loads_keeps_the_last_type(user(word())) + compact_line(kept))
    assert held.lines(USERS) == [compact_line(kept)]


def test_must_never_index_a_last_line_still_being_written() -> None:
    held = bench(lines_of(assistant(word())))
    *writing, _ = compact_line(user(word()))
    held.append(bytes(writing))
    assert held.lines(USERS) == []


def test_must_index_a_line_once_its_writing_ends() -> None:
    line = compact_line(user(word()))
    *writing, end = line
    held = bench(lines_of(assistant(word())) + bytes(writing))
    held.lines(USERS)
    held.append(bytes([end]))
    assert held.lines(USERS) == [line]


def test_must_index_a_line_longer_than_a_read_chunk_whole_and_read_it_once() -> None:
    longer = user(generated.lowercase_token(CHUNK + generated.count()))
    held = bench(lines_of(assistant(word()), longer))
    assert held.lines(USERS) == [compact_line(longer)]
    held.files.chunks.clear()
    assert held.lines(USERS) == [compact_line(longer)]
    assert not any(held.files.chunks)


def test_must_find_a_line_by_each_result_id_it_carries() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    record = two_results(first, second)
    held = bench(lines_of(user(word()), record))
    by_first = [line for _, line in held.found(store.Query(tool_use_ids=frozenset({first})))]
    by_second = [line for _, line in held.found(store.Query(tool_use_ids=frozenset({second})))]
    assert (by_first, by_second) == ([compact_line(record)], [compact_line(record)])


def test_must_find_a_tool_use_by_its_tool_name() -> None:
    name = word()
    call = tool_use(name, tool_id=generated.lowercase_token())
    held = bench(lines_of(tool_use(word(), tool_id=generated.lowercase_token()), call))
    assert held.lines(store.Query(tool_names=frozenset({name}))) == [compact_line(call)]


def test_must_find_the_results_of_a_named_tool_beside_its_use() -> None:
    name, tool_id = word(), generated.lowercase_token()
    call, result = tool_use(name, tool_id=tool_id), tool_result(tool_id=tool_id)
    held = bench(lines_of(call, tool_result(tool_id=generated.lowercase_token()), result))
    assert held.lines(store.Query(tool_names=frozenset({name}))) == [compact_line(call), compact_line(result)]


def test_must_fold_either_alternative_in_transcript_order() -> None:
    name, summary = word(), {**user(word()), protocol.IS_COMPACT_SUMMARY: True}
    call = tool_use(name, tool_id=generated.lowercase_token())
    held = bench(lines_of(call, user(word()), summary))
    either = store.Query(either=(store.Query(tool_names=frozenset({name})), store.Query(is_compact_summary=True)))
    assert held.lines(either) == [compact_line(call), compact_line(summary)]


def test_must_refuse_either_when_an_alternative_names_no_column() -> None:
    held = bench(lines_of(user(word())))
    with pytest.raises(ValueError, match=store.UNBOUNDED_QUERY):
        held.lines(store.Query(either=(USERS, store.Query())))


def test_must_find_a_failed_result_by_its_error_flag() -> None:
    failed = failed_result(generated.lowercase_token())
    held = bench(lines_of(tool_result(tool_id=generated.lowercase_token()), failed))
    assert held.lines(store.Query(is_error=True)) == [compact_line(failed)]


def test_must_return_only_the_newest_lines_asked_for_oldest_first() -> None:
    older, newest = users(generated.count()), users(generated.count())
    held = bench(lines_of(*older, *newest))
    found = held.found(dataclasses.replace(USERS, newest=len(newest)))
    assert [line for _, line in found] == [compact_line(record) for record in newest]


def test_must_return_only_the_lines_after_a_row() -> None:
    first, second = user(word()), user(word())
    held = bench(lines_of(first, second))
    after = picks.first(held.found(dataclasses.replace(USERS, newest=len([first, second]))))[0].rowid
    assert held.lines(dataclasses.replace(USERS, after=after)) == [compact_line(second)]


def test_must_refuse_a_fold_whose_query_names_no_column() -> None:
    held = bench(lines_of(user(word())))
    with pytest.raises(ValueError, match=store.UNBOUNDED_QUERY):
        held.lines(store.Query())


def test_must_refuse_records_for_a_query_no_size_bounds() -> None:
    held = bench(lines_of(user(word())))
    with pytest.raises(ValueError, match=store.UNSIZED_RECORDS):
        held.found(USERS)


def test_must_replace_a_store_found_corrupt_on_its_selection_and_answer_from_the_rebuild() -> None:
    record = user(word())
    held = bench(lines_of(record))
    held.lines(USERS)
    held.stores.fail(held.store_file(), SELECTION_START, StoreError(word(), corrupt=True))
    assert (held.lines(USERS), held.stores.removed) == ([compact_line(record)], [held.store_file()])


def test_must_answer_unavailable_when_the_rebuild_is_corrupt_too() -> None:
    held = bench(lines_of(user(word())))
    corrupt = (StoreError(word(), corrupt=True), StoreError(word(), corrupt=True))
    held.stores.fail(held.store_file(), store.TABLES_PRESENT, *corrupt)
    assert (held.lines(USERS), held.stores.removed) == (None, [held.store_file()])


def test_control_a_store_that_is_only_unavailable_is_never_removed() -> None:
    held = bench(lines_of(user(word())))
    held.lines(USERS)
    held.stores.fail(held.store_file(), SELECTION_START, StoreError(word(), corrupt=False))
    assert (held.lines(USERS), held.stores.removed) == (None, [])


def test_must_answer_unavailable_when_the_transcript_is_gone() -> None:
    held = bench(lines_of(user(word())))
    del held.files.texts[held.path]
    assert held.lines(USERS) is None


def test_must_record_the_error_behind_an_unavailable_answer() -> None:
    held = bench(lines_of(user(word())))
    held.lines(USERS)
    refusal = StoreError(word(), corrupt=False)
    held.stores.fail(held.store_file(), SELECTION_START, refusal)
    held.lines(USERS)
    assert held.errors == [refusal]


def test_control_an_answered_read_records_no_error() -> None:
    held = bench(lines_of(user(word())))
    held.lines(USERS)
    assert held.errors == []


def test_must_restart_a_warm_fold_at_a_boundary_appended_after_it() -> None:
    mark = generated.lowercase_token()
    held = bench(lines_of(user(mark), *users(generated.count())))
    kind, boundary = word(), boundary_of(mark)
    store.fold(held.path, kind, USERS, no_count, counted, transcripts=held.transcripts, boundary=boundary)
    later = users(generated.count())
    held.append(lines_of(user(mark), *later))
    found = store.fold(held.path, kind, USERS, no_count, counted, transcripts=held.transcripts, boundary=boundary)
    assert found == len(later) + 1


def test_control_a_warm_fold_with_no_new_boundary_keeps_its_state() -> None:
    mark, before = generated.lowercase_token(), users(generated.count())
    held = bench(lines_of(user(mark), *before))
    kind, boundary = word(), boundary_of(mark)
    store.fold(held.path, kind, USERS, no_count, counted, transcripts=held.transcripts, boundary=boundary)
    later = users(generated.count())
    held.append(lines_of(*later))
    found = store.fold(held.path, kind, USERS, no_count, counted, transcripts=held.transcripts, boundary=boundary)
    assert found == len(before) + len(later) + 1


def test_must_refuse_a_fold_anchored_at_an_older_boundary() -> None:
    held = bench(lines_of(user(word())))
    older = dataclasses.replace(boundary_of(word()), nth=store.NEWEST + 1)
    with pytest.raises(ValueError, match=store.OLDER_FOLD_BOUNDARY):
        store.fold(held.path, word(), USERS, no_count, counted, transcripts=held.transcripts, boundary=older)


def test_must_write_nothing_when_no_line_was_appended() -> None:
    held = bench(lines_of(user(word())))
    held.lines(USERS)
    held.stores.writes.clear()
    held.lines(store.Query(types=frozenset({word()})))
    assert held.stores.writes == []


def test_must_rebuild_stored_columns_with_their_own_types() -> None:
    tool_id = generated.lowercase_token()
    at = datetime.combine(generated.calendar_day(), time.min, UTC).isoformat()
    stamped = {**failed_result(tool_id), protocol.IS_META: True, protocol.TIMESTAMP: at}
    held = bench(lines_of(stamped))
    stored, _ = picks.first(held.found(store.Query(tool_use_ids=frozenset({tool_id}))))
    call = picks.first(stored.row.calls)
    kinds = (type(stored.row.is_meta), type(call.role), type(call.is_error), type(stored.row.timestamp))
    assert kinds == (bool, columns.CallRole, bool, datetime)


def test_must_answer_unavailable_when_a_corrupt_store_cannot_be_removed() -> None:
    held = bench(lines_of(user(word())))
    held.stores.fail(held.store_file(), SELECTION_START, StoreError(word(), corrupt=True))
    held.stores.remove_refusals.append(PermissionError(word()))
    assert held.lines(USERS) is None


def test_must_skip_a_tool_result_when_the_query_asks_for_no_tool_use_result() -> None:
    typed = user(word())
    held = bench(lines_of({**tool_result(), protocol.TOOL_USE_RESULT: {}}, typed))
    assert held.lines(dataclasses.replace(USERS, has_tool_use_result=False)) == [compact_line(typed)]


def test_must_find_the_operator_s_rider_by_its_text_flag() -> None:
    rider = tool_result()
    rider[protocol.MESSAGE][protocol.CONTENT].append({protocol.TYPE: protocol.TEXT, protocol.TEXT: word()})
    held = bench(lines_of(tool_result(), rider))
    assert held.lines(queries.RIDERS) == [compact_line(rider)]


def test_control_a_bare_result_is_no_rider() -> None:
    held = bench(lines_of(tool_result()))
    assert held.lines(queries.RIDERS) == []


def test_control_a_user_type_query_alone_keeps_a_tool_result() -> None:
    result = {**tool_result(), protocol.TOOL_USE_RESULT: {}}
    held = bench(lines_of(result))
    assert held.lines(USERS) == [compact_line(result)]


def keep_pair(state: object, _stored: store.Stored, _line: bytes) -> object:
    return state


def test_must_refuse_a_fold_state_json_would_change() -> None:
    held = bench(lines_of(user(word())))
    with pytest.raises(store.FoldStateError):
        store.fold(held.path, word(), USERS, lambda: (word(),), keep_pair, transcripts=held.transcripts)


def test_must_refuse_a_fold_state_json_cannot_carry() -> None:
    held = bench(lines_of(user(word())))
    with pytest.raises(store.FoldStateError):
        store.fold(held.path, word(), USERS, lambda: {word()}, keep_pair, transcripts=held.transcripts)


def test_control_a_json_native_fold_state_folds_the_same_cold_and_warm() -> None:
    kind, records = word(), users(generated.count())
    held = bench(lines_of(*records))
    cold = held.count(kind, USERS)
    assert held.count(kind, USERS) == cold == len(records)


def boundary_of(text: str) -> store.Boundary:
    return store.Boundary(USERS, lambda line: text.encode(text_lines.UTF8) in line)


def test_must_start_a_cold_fold_at_the_newest_boundary_line() -> None:
    mark = word()
    marked, later = user(mark), user(word())
    held = bench(lines_of(*users(generated.count()), marked, later))
    found = store.fold(
        held.path, word(), USERS, no_lines, kept_text, transcripts=held.transcripts, boundary=boundary_of(mark)
    )
    assert found == [compact_line(marked).decode(text_lines.UTF8), compact_line(later).decode(text_lines.UTF8)]


def test_control_a_cold_fold_with_no_boundary_line_starts_at_the_first_row() -> None:
    records = users(generated.count())
    held = bench(lines_of(*records))
    found = store.fold(
        held.path, word(), USERS, no_count, counted, transcripts=held.transcripts, boundary=boundary_of(word())
    )
    assert found == len(records)


def test_must_return_every_line_since_the_boundary_and_the_unended_tail() -> None:
    mark = word()
    marked, after = user(mark), assistant(word())
    *writing, _ = compact_line(user(word()))
    held = bench(lines_of(user(word()), marked, after) + bytes(writing))
    turn = store.Query(either=(USERS, ASSISTANTS))
    found = store.since(held.path, boundary_of(mark), turn, transcripts=held.transcripts, include_partial=True)
    assert found == [compact_line(marked), compact_line(after), bytes(writing)]


def test_must_return_only_the_lines_its_query_selects_since_the_boundary() -> None:
    mark = word()
    marked = user(mark)
    held = bench(lines_of(marked, assistant(word())))
    assert store.since(held.path, boundary_of(mark), USERS, transcripts=held.transcripts) == [compact_line(marked)]


def planted_fold(held: Bench, kind: str, state: str) -> None:
    [(_, _, _, generation)] = held.stores.read(held.store_file(), store.READ_CURSOR, (store.CURSOR_ID,))
    planted = (kind, store.NO_ROW, state, store.CURSOR_ID, generation)
    held.stores.write(held.store_file(), ((store.SAVE_FOLD, planted),))


def test_must_fold_cold_when_its_saved_state_is_unreadable() -> None:
    kind, records = word(), users(generated.count())
    held = bench(lines_of(*records))
    held.count(kind, USERS)
    planted_fold(held, kind, word())
    assert held.count(kind, USERS) == len(records)


def test_control_a_readable_saved_state_is_resumed() -> None:
    kind, records, kept = word(), users(generated.count()), generated.count()
    held = bench(lines_of(*records))
    held.count(kind, USERS)
    planted_fold(held, kind, str(kept))
    assert held.count(kind, USERS) == kept + len(records)


def test_control_lines_since_a_boundary_leave_the_unended_tail_out_unless_asked() -> None:
    mark = word()
    marked = user(mark)
    *writing, _ = compact_line(user(word()))
    held = bench(lines_of(marked) + bytes(writing))
    assert store.since(held.path, boundary_of(mark), USERS, transcripts=held.transcripts) == [compact_line(marked)]


def test_must_answer_the_same_lines_when_a_build_is_written_in_batches() -> None:
    records = users(generated.count() + generated.count())
    held = bench(lines_of(*records), batch_rows=1)
    assert held.lines(USERS) == [compact_line(record) for record in records]


def test_must_write_the_batches_of_a_build_in_more_than_one_transaction() -> None:
    records = users(generated.count() + generated.count())
    held = bench(lines_of(*records), batch_rows=1)
    held.lines(USERS)
    assert len(held.stores.writes) > len(records)
