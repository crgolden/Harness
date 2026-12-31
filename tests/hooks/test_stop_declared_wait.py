import json
from collections.abc import Iterable
from typing import Any

from harness.hooks import declaration_fields, parked_questions, parking_lot_fields, question_mentions
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, plain_words, session_home, stop_tokens, text_lines
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.stop_bench import Recorder
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, quoted, word

NEEDED = stop_tokens.NEEDED + stop_tokens.TOKEN_COLON


def question() -> tuple[str, str]:
    short = parking_lot_fields.QUESTION_LETTER + str(generated.number())
    return short + parking_lot_fields.ID_JOIN + word(), short


def open_item() -> dict[str, Any]:
    return {declaration_fields.ITEM: word(), declaration_fields.DONE: False, declaration_fields.NAMED: word()}


def done_item() -> dict[str, Any]:
    return {declaration_fields.ITEM: word(), declaration_fields.DONE: True, declaration_fields.NAMED: word()}


def pending_item(doc_id: str) -> dict[str, Any]:
    return {**open_item(), declaration_fields.PENDING: doc_id}


def done_pending_item(doc_id: str) -> dict[str, Any]:
    return {**done_item(), declaration_fields.PENDING: doc_id}


def declaration(*repos: list[Any]) -> dict[str, Any]:
    return {declaration_fields.REPOS: {word(): items for items in repos}}


class Refusing:
    def __init__(self, error: type[Exception]) -> None:
        self.error = error

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        raise self.error(word())


class Planted:
    def __init__(self, files: FakeFiles) -> None:
        self.files = files
        self.lines: list[bytes] = []
        self.results: list[dict[str, Any]] = []
        self.park_args: tuple[Any, ...] = ()
        self.mark_args: tuple[Any, ...] = ()

    def plant(self, transcript: handle.Session) -> None:
        written = [*self.lines, *(raw_record(found) for found in self.results)]
        transcript_fixtures.write_bytes(
            self.files, transcript, b"".join(line + text_lines.LINE_END.encode() for line in written)
        )

    def parks(self, transcript: handle.Session, wanted: set[str]) -> list[session.DocCall]:
        self.park_args = (transcript, set(wanted))
        self.plant(transcript)
        return check.question_writes(transcript, wanted, adapters=fake_adapters(self.files))

    def marks(self, transcript: handle.Session, declaration: str) -> list[session.ToolCall]:
        self.mark_args = (transcript, declaration)
        self.plant(transcript)
        return check.declaration_edits(transcript, declaration, adapters=fake_adapters(self.files))


class DeclaredCadence:
    def __init__(self) -> None:
        self.path = folder(word())
        self.edits = {folder(word()): float(generated.number())}
        self.changes = [word()]
        self.seen = float(generated.number())
        self.path_reads: list[handle.Session] = []
        self.edit_reads: list[handle.Session] = []
        self.item_reads: list[list[str | None]] = []
        self.change_reads: list[str] = []
        self.first_seen_reads: list[tuple[str, str, list[str]]] = []

    def work_product_path(self, transcript: handle.Session) -> str:
        self.path_reads.append(transcript)
        return self.path

    def item_edit_times(self, transcript: handle.Session, items: Iterable[str | None]) -> dict[str, float]:
        self.edit_reads.append(transcript)
        self.item_reads.append(list(items))
        return self.edits

    def declaration_changes(self, path: str) -> list[str]:
        self.change_reads.append(path)
        return self.changes

    def item_first_seen(self, repo: str, item: str, changes: list[str]) -> float:
        self.first_seen_reads.append((repo, item, changes))
        return self.seen


class PathOnly:
    def __init__(self, path: str) -> None:
        self.path = path

    def work_product_path(self, transcript: handle.Session) -> str:
        return self.path


class Bench:
    def __init__(self) -> None:
        self.session = generated.session_id()
        self.files = FakeFiles()
        self.transcript = transcript_fixtures.placed(self.files.temp, self.session)
        self.cadence: Any = DeclaredCadence()
        self.data: Any = declaration()
        self.reads: list[str] = []
        self.reader: Any = self.declaration_data
        self.made_work = Recorder(False)
        self.planted = Planted(self.files)
        self.parks: Any = self.planted.parks
        self.marks: Any = self.planted.marks
        self.unrecorded = Recorder([])
        self.stale = Recorder(None)
        self.recorded: list[dict[str, Any]] | None = None

    def declaration_data(self, path: str) -> Any:
        self.reads.append(path)
        return self.data

    @property
    def declared(self) -> check.Declared:
        return check.Declared(
            cadence_module=lambda: self.cadence,
            declaration_data=self.reader,
            made_work_item=self.made_work,
            parks=self.parks,
            marks=self.marks,
            unrecorded_messages=self.unrecorded,
            stale_page=self.stale,
            recorded=lambda transcript: self.recorded if transcript == self.transcript else None,
        )

    def pending(self) -> tuple[int, list[str]] | None:
        return check.pending_items(self.transcript, declared=self.declared)

    def blocking(self) -> list[str] | None:
        return check.blocking_pending_ids(self.transcript, declared=self.declared)

    def marked(self, ids: list[str], page: str | None) -> bool:
        return check.parked_before_marked(self.transcript, ids, page, declared=self.declared)

    def audit_left(self) -> bool:
        return check.audit_work_left(self.transcript, declared=self.declared)


def test_must_count_an_open_item_pending_on_a_parked_question_as_pending() -> None:
    doc, _ = question()
    assert check.pending_of(declaration([pending_item(doc)])) == (check.NO_COUNT, [doc])


def test_must_count_an_open_item_naming_no_question_as_unpended() -> None:
    items = [open_item()]
    assert check.pending_of(declaration(items)) == (len(items), [])


def test_must_list_a_done_item_s_question_since_its_approval_waits() -> None:
    doc, _ = question()
    assert check.pending_of(declaration([done_pending_item(doc)])) == (check.NO_COUNT, [doc])


def test_control_a_done_item_naming_no_question_is_neither() -> None:
    assert check.pending_of(declaration([done_item()])) == (check.NO_COUNT, [])


def test_control_a_pending_that_is_no_question_id_is_unpended() -> None:
    items = [pending_item(word())]
    assert check.pending_of(declaration(items)) == (len(items), [])


def test_control_a_question_id_ending_in_its_join_is_unpended() -> None:
    doc, _ = question()
    items = [pending_item(doc + parking_lot_fields.ID_JOIN)]
    assert check.pending_of(declaration(items)) == (len(items), [])


def test_must_read_a_question_id_whose_slug_has_several_words() -> None:
    doc = picks.first(question()) + parking_lot_fields.ID_JOIN + word()
    assert check.pending_of(declaration([pending_item(doc)])) == (check.NO_COUNT, [doc])


def test_must_read_a_question_id_in_capitals() -> None:
    doc = picks.first(question()).upper()
    assert check.pending_of(declaration([pending_item(doc)])) == (check.NO_COUNT, [doc])


def test_must_count_the_items_of_every_repo() -> None:
    doc, _ = question()
    opened = (open_item(), open_item())
    assert check.pending_of(declaration([picks.first(opened)], [pending_item(doc)], [picks.last(opened)])) == (
        len(opened),
        [doc],
    )


def test_control_an_item_that_is_no_mapping_is_passed_over() -> None:
    assert check.pending_of(declaration([word()])) == (check.NO_COUNT, [])


def test_control_a_repo_whose_items_are_no_list_is_passed_over() -> None:
    assert check.pending_of({declaration_fields.REPOS: {word(): word()}}) == (check.NO_COUNT, [])


def test_control_a_declaration_whose_repos_are_no_mapping_is_none() -> None:
    assert check.pending_of({declaration_fields.REPOS: [word()]}) is None


def test_control_a_declaration_that_is_no_mapping_is_none() -> None:
    assert check.pending_of([word()]) is None


def test_must_read_the_declaration_the_cadence_hook_names_for_this_transcript() -> None:
    bench, (doc, _) = Bench(), question()
    bench.data = declaration([pending_item(doc)])
    assert (bench.pending(), bench.cadence.path_reads, bench.reads) == (
        (check.NO_COUNT, [doc]),
        [bench.transcript],
        [bench.cadence.path],
    )


def test_control_no_cadence_hook_reads_no_pending_items() -> None:
    bench = Bench()
    bench.cadence = None
    assert bench.pending() is None


def test_control_no_transcript_reads_no_declaration() -> None:
    bench = Bench()
    assert (check.pending_items(handle.EMPTY, declared=bench.declared), bench.reads) == (None, [])


def test_control_a_declaration_that_cannot_be_opened_reads_no_pending_items() -> None:
    bench = Bench()
    bench.reader = Refusing(OSError)
    assert bench.pending() is None


def test_control_no_declaration_reads_no_pending_items() -> None:
    bench = Bench()
    bench.reader = Refusing(ValueError)
    assert bench.pending() is None


def test_must_hold_back_an_open_item_pending_on_a_question_that_is_no_made_work() -> None:
    bench, (doc, _) = Bench(), question()
    bench.data = declaration([pending_item(doc)])
    assert bench.blocking() == [doc]


def test_must_hold_nothing_back_for_an_open_item_that_is_made_work() -> None:
    bench, (doc, _) = Bench(), question()
    bench.data = declaration([pending_item(doc)])
    bench.made_work.answer = True
    assert bench.blocking() == []


def test_must_judge_made_work_by_the_item_s_files_the_edits_and_when_it_appeared() -> None:
    bench, (doc, _) = Bench(), question()
    entry = pending_item(doc)
    bench.data = declaration([entry])
    bench.blocking()
    assert bench.made_work.args == (entry[declaration_fields.NAMED], bench.cadence.edits, bench.cadence.seen)


def test_must_read_the_edit_times_of_only_the_files_the_waiting_items_name() -> None:
    bench, (doc, _) = Bench(), question()
    entry = pending_item(doc)
    bench.data = declaration([entry, done_item()])
    bench.blocking()
    assert bench.cadence.item_reads == [[entry[declaration_fields.NAMED]]]


def test_must_ask_when_the_item_first_appeared_by_its_repo_and_its_stripped_text() -> None:
    bench, (doc, _), repo, text = Bench(), question(), word(), word()
    entry = {**pending_item(doc), declaration_fields.ITEM: plain_words.SPACE + text + plain_words.SPACE}
    bench.data = {declaration_fields.REPOS: {repo: [entry]}}
    bench.blocking()
    assert bench.cadence.first_seen_reads == [(repo, text, bench.cadence.changes)]


def test_must_read_the_edits_of_this_transcript_and_the_changes_of_its_declaration() -> None:
    bench, (doc, _) = Bench(), question()
    bench.data = declaration([pending_item(doc)])
    bench.blocking()
    assert (bench.cadence.edit_reads, bench.cadence.change_reads) == ([bench.transcript], [bench.cadence.path])


def test_control_a_done_item_holds_nothing_back_and_reads_no_edits() -> None:
    bench, (doc, _) = Bench(), question()
    bench.data = declaration([done_pending_item(doc)])
    assert (bench.blocking(), bench.cadence.edit_reads) == ([], [])


def test_control_a_declaration_with_no_repos_map_holds_back_none() -> None:
    bench = Bench()
    bench.data = {declaration_fields.REPOS: [word()]}
    assert bench.blocking() is None


def test_control_a_declaration_that_cannot_be_opened_holds_back_none() -> None:
    bench = Bench()
    bench.reader = Refusing(OSError)
    assert bench.blocking() is None


def test_control_no_declaration_holds_back_none() -> None:
    bench = Bench()
    bench.reader = Refusing(ValueError)
    assert bench.blocking() is None


def test_control_no_cadence_hook_holds_back_none() -> None:
    bench = Bench()
    bench.cadence = None
    assert bench.blocking() is None


def test_control_a_cadence_hook_that_cannot_read_the_edits_holds_back_none() -> None:
    bench, (doc, _) = Bench(), question()
    bench.cadence = PathOnly(folder(word()))
    bench.data = declaration([pending_item(doc)])
    assert bench.blocking() is None


def test_control_no_transcript_holds_back_none() -> None:
    bench = Bench()
    assert check.blocking_pending_ids(handle.EMPTY, declared=bench.declared) is None


def tool_call(name: str, use_id: str, data: dict[str, Any]) -> dict[str, Any]:
    return {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: use_id,
        protocol.TOOL_NAME_FIELD: name,
        protocol.TOOL_INPUT_FIELD: data,
    }


def raw_record(record: dict[str, Any]) -> bytes:
    return json.dumps(record, separators=protocol.RECORD_SEPARATORS).encode()


def raw(*parts: dict[str, Any]) -> bytes:
    return raw_record({protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: list(parts)}})


def parking(doc_id: str) -> dict[str, Any]:
    return {
        protocol.ACTION: protocol.ARTIFACT_SET,
        protocol.COLLECTION: parking_lot_fields.QUESTIONS,
        protocol.DOC_ID: doc_id,
    }


def park(use_id: str, doc_id: str, page: str) -> dict[str, Any]:
    return tool_call(protocol.ARTIFACT_DATA, use_id, {**parking(doc_id), protocol.ARTIFACT_URL: page})


def batch_park(use_id: str, doc_id: str, page: str) -> dict[str, Any]:
    data = {protocol.ACTION: protocol.ARTIFACT_BATCH, protocol.ARTIFACT_URL: page, protocol.WRITES: [parking(doc_id)]}
    return tool_call(protocol.ARTIFACT_DATA, use_id, data)


def declaration_path() -> str:
    return folder(word(), claude_temp.WORK_PRODUCTS, word() + session_home.JSON_SUFFIX)


def mark(bench: Bench, doc_id: str) -> dict[str, Any]:
    data = {protocol.FILE_PATH: bench.cadence.path, protocol.NEW_STRING: line(word(), doc_id)}
    return tool_call(protocol.EDIT, word(), data)


def result(use_id: str, *, error: bool = False) -> dict[str, Any]:
    part = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: use_id, protocol.IS_ERROR: error}
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: [part]}}


def in_order(bench: Bench, *lines: bytes) -> None:
    bench.planted.lines = list(lines)


def parked_then_marked(bench: Bench, page: str) -> str:
    use_id, (doc, _) = word(), question()
    in_order(bench, raw(park(use_id, doc, page)), raw(mark(bench, doc)))
    bench.planted.results = [result(use_id)]
    return doc


def test_must_count_a_question_parked_before_its_item_was_marked() -> None:
    bench, page = Bench(), word()
    assert bench.marked([parked_then_marked(bench, page)], page) is True


def test_must_count_a_question_the_session_record_holds_with_no_page_write() -> None:
    bench, (doc, _) = Bench(), question()
    bench.recorded = [{parking_lot_fields.ROW_ID: doc}]
    assert bench.marked([doc.upper()], None) is True


def test_control_a_question_missing_from_the_session_record_does_not_count() -> None:
    bench, page = Bench(), word()
    doc = parked_then_marked(bench, page)
    bench.recorded = [{parking_lot_fields.ROW_ID: picks.first(question())}]
    assert bench.marked([doc], page) is False


def test_control_a_question_parked_after_its_item_was_marked_does_not_count() -> None:
    bench, use_id, (doc, _), page = Bench(), word(), question(), word()
    in_order(bench, raw(mark(bench, doc)), raw(park(use_id, doc, page)))
    bench.planted.results = [result(use_id)]
    assert bench.marked([doc], page) is False


def test_control_a_park_in_the_same_line_as_its_mark_does_not_count() -> None:
    bench, use_id, (doc, _), page = Bench(), word(), question(), word()
    in_order(bench, raw(park(use_id, doc, page), mark(bench, doc)))
    bench.planted.results = [result(use_id)]
    assert bench.marked([doc], page) is False


def test_control_a_question_never_parked_does_not_count() -> None:
    bench, (doc, _), page = Bench(), question(), word()
    in_order(bench, raw(mark(bench, doc)))
    assert bench.marked([doc], page) is False


def test_control_an_item_never_marked_does_not_count() -> None:
    bench, use_id, (doc, _), page = Bench(), word(), question(), word()
    in_order(bench, raw(park(use_id, doc, page)))
    bench.planted.results = [result(use_id)]
    assert bench.marked([doc], page) is False


def test_control_a_park_on_another_page_does_not_count() -> None:
    bench, use_id, (doc, _) = Bench(), word(), question()
    in_order(bench, raw(park(use_id, doc, word())), raw(mark(bench, doc)))
    bench.planted.results = [result(use_id)]
    assert bench.marked([doc], word()) is False


def test_must_count_a_park_on_any_page_while_none_is_recorded() -> None:
    bench = Bench()
    assert bench.marked([parked_then_marked(bench, word())], None) is True


def test_control_a_park_whose_write_failed_does_not_count() -> None:
    bench, use_id, (doc, _), page = Bench(), word(), question(), word()
    in_order(bench, raw(park(use_id, doc, page)), raw(mark(bench, doc)))
    bench.planted.results = [result(use_id, error=True)]
    assert bench.marked([doc], page) is False


def test_control_a_park_with_no_result_does_not_count() -> None:
    bench, use_id, (doc, _), page = Bench(), word(), question(), word()
    in_order(bench, raw(park(use_id, doc, page)), raw(mark(bench, doc)))
    assert bench.marked([doc], page) is False


def test_must_count_a_question_parked_in_a_batch() -> None:
    bench, use_id, (doc, _), page = Bench(), word(), question(), word()
    in_order(bench, raw(batch_park(use_id, doc, page)), raw(mark(bench, doc)))
    bench.planted.results = [result(use_id)]
    assert bench.marked([doc], page) is True


def test_must_count_a_question_parked_under_its_id_in_capitals() -> None:
    bench, use_id, (doc, _), page = Bench(), word(), question(), word()
    in_order(bench, raw(park(use_id, doc.upper(), page)), raw(mark(bench, doc)))
    bench.planted.results = [result(use_id)]
    assert bench.marked([doc], page) is True


def test_control_a_read_of_the_question_parks_nothing() -> None:
    bench, use_id, (doc, _), page = Bench(), word(), question(), word()
    read = {**parking(doc), protocol.ACTION: protocol.ARTIFACT_GET, protocol.ARTIFACT_URL: page}
    in_order(bench, raw(tool_call(protocol.ARTIFACT_DATA, use_id, read)), raw(mark(bench, doc)))
    bench.planted.results = [result(use_id)]
    assert bench.marked([doc], page) is False


def test_control_a_question_whose_number_only_starts_the_pending_one_parks_nothing() -> None:
    bench, use_id, (doc, short), page = Bench(), word(), question(), word()
    longer = short + str(generated.number()) + parking_lot_fields.ID_JOIN + word()
    in_order(bench, raw(park(use_id, longer, page)), raw(mark(bench, doc)))
    bench.planted.results = [result(use_id)]
    assert bench.marked([doc], page) is False


def test_control_a_write_to_another_collection_parks_nothing() -> None:
    bench, use_id, (doc, _), page = Bench(), word(), question(), word()
    elsewhere = {**parking(doc), protocol.COLLECTION: word(), protocol.ARTIFACT_URL: page}
    in_order(bench, raw(tool_call(protocol.ARTIFACT_DATA, use_id, elsewhere)), raw(mark(bench, doc)))
    bench.planted.results = [result(use_id)]
    assert bench.marked([doc], page) is False


def test_must_count_a_mark_a_write_of_the_declaration_made() -> None:
    bench, use_id, (doc, _), page = Bench(), word(), question(), word()
    written = tool_call(protocol.WRITE, word(), {protocol.FILE_PATH: bench.cadence.path, protocol.CONTENT: doc})
    in_order(bench, raw(park(use_id, doc, page)), raw(written))
    bench.planted.results = [result(use_id)]
    assert bench.marked([doc], page) is True


def test_control_an_edit_of_another_file_marks_nothing() -> None:
    bench, use_id, (doc, _), page = Bench(), word(), question(), word()
    elsewhere = {protocol.FILE_PATH: folder(word(), word() + session_home.JSON_SUFFIX), protocol.NEW_STRING: doc}
    in_order(bench, raw(park(use_id, doc, page)), raw(tool_call(protocol.EDIT, word(), elsewhere)))
    bench.planted.results = [result(use_id)]
    assert bench.marked([doc], page) is False


def test_control_an_edit_of_another_sessions_declaration_marks_nothing() -> None:
    bench, use_id, (doc, _), page = Bench(), word(), question(), word()
    peers = {protocol.FILE_PATH: declaration_path(), protocol.NEW_STRING: doc}
    in_order(bench, raw(park(use_id, doc, page)), raw(tool_call(protocol.EDIT, word(), peers)))
    bench.planted.results = [result(use_id)]
    assert bench.marked([doc], page) is False


def test_control_no_declaration_path_marks_nothing() -> None:
    bench, page = Bench(), word()
    doc = parked_then_marked(bench, page)
    bench.cadence = None
    assert bench.marked([doc], page) is False


def test_must_match_a_pending_id_in_any_case() -> None:
    bench, page = Bench(), word()
    assert bench.marked([parked_then_marked(bench, page).upper()], page) is True


def test_control_every_pending_id_needs_its_own_park() -> None:
    bench, use_id, (first, _), (second, _), page = Bench(), word(), question(), question(), word()
    in_order(bench, raw(park(use_id, first, page)), raw(mark(bench, first)), raw(mark(bench, second)))
    bench.planted.results = [result(use_id)]
    assert bench.marked([first, second], page) is False


def test_control_an_index_that_cannot_be_read_counts_nothing() -> None:
    bench = Bench()
    bench.parks = Refusing(OSError)
    assert bench.marked([picks.first(question())], word()) is False


def test_control_an_index_handed_no_transcript_counts_nothing() -> None:
    bench = Bench()
    bench.marks = Refusing(TypeError)
    assert bench.marked([picks.first(question())], word()) is False


def test_must_ask_the_store_for_the_parks_and_marks_of_the_stop_s_transcript() -> None:
    bench, (doc, _) = Bench(), question()
    bench.marked([doc], word())
    assert bench.planted.park_args == (bench.transcript, {doc.lower()})
    assert bench.planted.mark_args == (bench.transcript, bench.cadence.path)


def test_control_a_line_that_is_no_record_is_passed_over() -> None:
    bench, use_id, (doc, _), page = Bench(), word(), question(), word()
    in_order(bench, raw(park(use_id, doc, page)), word().encode(), raw(mark(bench, doc)))
    bench.planted.results = [result(use_id)]
    assert bench.marked([doc], page) is True


def test_control_a_tool_call_with_no_input_is_passed_over() -> None:
    bench, use_id, (doc, _), page = Bench(), word(), question(), word()
    no_input = {**tool_call(protocol.ARTIFACT_DATA, use_id, {}), protocol.TOOL_INPUT_FIELD: word()}
    in_order(bench, raw(no_input), raw(mark(bench, doc)))
    bench.planted.results = [result(use_id)]
    assert bench.marked([doc], page) is False


def test_must_find_audit_work_while_an_operator_message_has_no_verdict() -> None:
    bench = Bench()
    bench.unrecorded.answer = [word()]
    assert (bench.audit_left(), bench.unrecorded.args) == (True, (bench.session,))


def test_must_find_audit_work_while_the_audit_page_is_stale() -> None:
    bench = Bench()
    bench.stale.answer = word()
    assert (bench.audit_left(), bench.stale.args) == (True, (bench.session,))


def test_control_an_audit_with_every_verdict_and_a_current_page_leaves_nothing() -> None:
    assert Bench().audit_left() is False


def test_control_no_transcript_leaves_no_audit_work_and_asks_nothing() -> None:
    bench = Bench()
    assert (check.audit_work_left(handle.EMPTY, declared=bench.declared), bench.unrecorded.asked) == (False, False)


class Waiting:
    def __init__(self) -> None:
        self.doc, self.short = question()
        self.audit = Recorder(False)
        self.items = Recorder((check.NO_COUNT, [self.doc]))
        self.blocking = Recorder([self.doc])
        self.parked = Recorder(True)
        self.transcript = handle.named(folder(word()))
        self.page = word()

    @property
    def pending(self) -> check.PendingWait:
        return check.PendingWait(
            audit_work_left=self.audit,
            pending_items=self.items,
            blocking_pending_ids=self.blocking,
            parked_before_marked=self.parked,
        )

    def declared(self, text: str, signal: str = check.BLOCKER_SIGNAL) -> tuple[list[str], set[str]]:
        return check.declared_wait(text, signal, self.transcript, self.page, pending=self.pending)

    def waits(self, text: str, signal: str = check.BLOCKER_SIGNAL, goal: str | None = None) -> bool:
        return check.waits_on_parked_answers(text, signal, self.transcript, self.page, goal, pending=self.pending)

    def reasks(self, text: str, signal: str = check.BLOCKER_SIGNAL, goal: str | None = None) -> bool:
        return check.reasks_a_declared_wait(text, signal, self.transcript, self.page, goal, pending=self.pending)


def needed(*words: str) -> str:
    return line(NEEDED, *words)


def test_must_stand_a_needed_naming_the_held_question_by_its_short_id() -> None:
    wait = Waiting()
    assert wait.waits(needed(wait.short, word())) is True


def test_must_give_the_payload_and_the_held_short_id() -> None:
    wait, rest = Waiting(), word()
    assert wait.declared(needed(wait.short, rest)) == ([line(wait.short, rest)], {wait.short})


def test_control_a_stop_that_is_no_needed_asks_no_check() -> None:
    wait = Waiting()
    assert (wait.waits(needed(wait.short), check.QUESTION_SIGNAL), wait.audit.asked) == (False, False)


def test_control_audit_work_left_stands_no_wait() -> None:
    wait = Waiting()
    wait.audit.answer = True
    assert wait.waits(needed(wait.short)) is False


def test_control_an_open_item_pending_on_nothing_stands_no_wait() -> None:
    wait = Waiting()
    wait.items.answer = (generated.number(), [wait.doc])
    assert wait.waits(needed(wait.short)) is False


def test_control_no_pending_question_stands_no_wait() -> None:
    wait = Waiting()
    wait.items.answer = (check.NO_COUNT, [])
    assert wait.waits(needed(wait.short)) is False


def test_control_no_declaration_stands_no_wait() -> None:
    wait = Waiting()
    wait.items.answer = None
    assert wait.waits(needed(wait.short)) is False


def test_must_hold_back_every_pending_question_when_the_holding_cannot_be_read() -> None:
    wait = Waiting()
    wait.blocking.answer = None
    assert wait.waits(needed(wait.short)) is True


def test_control_made_work_holds_back_nothing_and_stands_no_wait() -> None:
    wait = Waiting()
    wait.blocking.answer = []
    assert wait.waits(needed(wait.short)) is False


def test_control_a_question_parked_after_its_item_was_marked_stands_no_wait() -> None:
    wait = Waiting()
    wait.parked.answer = False
    assert wait.waits(needed(wait.short)) is False


def test_must_ask_whether_every_pending_question_was_parked_before_its_mark_on_the_page() -> None:
    wait, (other, _) = Waiting(), question()
    wait.items.answer = (check.NO_COUNT, [wait.doc, other])
    wait.waits(needed(wait.short))
    assert wait.parked.args == (wait.transcript, [wait.doc, other], wait.page)


def test_control_a_pending_question_that_holds_back_no_work_is_not_the_wait() -> None:
    wait, (other, other_short) = Waiting(), question()
    wait.items.answer = (check.NO_COUNT, [wait.doc, other])
    assert wait.waits(needed(other_short)) is False


def test_control_a_line_naming_another_question_is_not_the_wait() -> None:
    wait = Waiting()
    assert wait.waits(needed(picks.second(question()))) is False


def test_control_a_line_naming_no_short_id_is_not_the_wait() -> None:
    wait = Waiting()
    assert wait.waits(needed(word())) is False


def test_control_a_needed_declaring_nothing_is_no_wait() -> None:
    wait = Waiting()
    assert wait.waits(needed(parked_questions.NEGATED_WORD, wait.short)) is False


def test_must_pass_over_a_needed_declaring_nothing_beside_the_wait() -> None:
    wait = Waiting()
    assert wait.waits(needed(wait.short) + text_lines.LINE_END + needed(parked_questions.NEGATED_WORD)) is True


def test_control_a_fenced_needed_is_no_wait() -> None:
    wait = Waiting()
    fenced = plain_words.FENCE + text_lines.LINE_END + needed(wait.short) + text_lines.LINE_END + plain_words.FENCE
    assert wait.waits(fenced) is False


def test_control_every_needed_line_must_name_a_held_question() -> None:
    wait = Waiting()
    assert wait.waits(needed(wait.short) + text_lines.LINE_END + needed(word())) is False


def test_must_read_the_short_id_in_any_case() -> None:
    wait = Waiting()
    assert wait.waits(needed(wait.short.upper())) is True


def test_control_a_wait_line_asking_a_question_does_not_stand() -> None:
    wait = Waiting()
    assert wait.waits(needed(wait.short, word() + stop_tokens.QUESTION_MARK)) is False


def test_must_stand_a_wait_line_quoting_the_goal_that_ends_in_a_question_mark() -> None:
    wait, goal = Waiting(), line(word(), word(), word() + stop_tokens.QUESTION_MARK)
    assert wait.waits(needed(wait.short, quoted(goal)), goal=goal) is True


def test_must_name_a_wait_line_asking_its_held_question_again_as_a_reask() -> None:
    wait = Waiting()
    assert wait.reasks(needed(wait.short, word() + stop_tokens.QUESTION_MARK)) is True


def test_must_name_a_question_sentence_naming_no_question_as_a_reask() -> None:
    wait = Waiting()
    assert wait.reasks(needed(wait.short + plain_words.FULL_STOP, word() + stop_tokens.QUESTION_MARK)) is True


def test_control_a_question_sentence_naming_only_another_question_is_no_reask() -> None:
    wait, other = Waiting(), picks.second(question())
    asked = needed(wait.short + plain_words.FULL_STOP, other, word() + stop_tokens.QUESTION_MARK)
    assert wait.reasks(asked) is False


def test_control_a_wait_that_asks_nothing_is_no_reask() -> None:
    wait = Waiting()
    assert wait.reasks(needed(wait.short, word())) is False


def test_control_a_stop_that_is_no_declared_wait_is_no_reask() -> None:
    wait = Waiting()
    asked = needed(wait.short, word() + stop_tokens.QUESTION_MARK)
    assert wait.reasks(asked, check.QUESTION_SIGNAL) is False


def test_must_hear_a_held_question_in_a_sentence_naming_it() -> None:
    _, short = question()
    assert check.asks_the_held_question(line(short, word() + stop_tokens.QUESTION_MARK), {short}) is True


def test_must_hear_a_held_question_in_a_sentence_naming_no_question() -> None:
    assert check.asks_the_held_question(word() + stop_tokens.QUESTION_MARK, {picks.second(question())}) is True


def test_control_a_sentence_naming_only_another_question_asks_no_held_one() -> None:
    asked = line(picks.second(question()), word() + stop_tokens.QUESTION_MARK)
    assert check.asks_the_held_question(asked, {picks.second(question())}) is False


def test_control_a_sentence_with_no_question_mark_asks_nothing() -> None:
    _, short = question()
    assert check.asks_the_held_question(line(short, word()), {short}) is False


def test_must_remove_a_quoted_span_holding_the_goal() -> None:
    first, goal, rest = word(), line(word(), word()), word()
    assert (
        check.without_quoted_goal(line(first, quoted(goal), rest), goal)
        == first + plain_words.SPACE + plain_words.SPACE + rest
    )


def test_must_remove_a_curly_quoted_goal() -> None:
    first, goal = word(), line(word(), word())
    curly = plain_words.CURLY_OPEN + goal + plain_words.CURLY_CLOSE
    assert check.without_quoted_goal(line(first, curly), goal) == first + plain_words.SPACE


def test_must_match_the_goal_s_words_in_any_case() -> None:
    first, goal = word(), line(word(), word())
    assert check.without_quoted_goal(line(first, quoted(goal.upper())), goal) == first + plain_words.SPACE


def test_control_a_quoted_span_holding_other_words_is_kept() -> None:
    kept = line(word(), quoted(line(word(), word())))
    assert check.without_quoted_goal(kept, line(word(), word())) == kept


def test_control_no_goal_keeps_the_line() -> None:
    kept = line(word(), quoted(line(word(), word())))
    assert check.without_quoted_goal(kept, None) == kept


def test_control_no_goal_keeps_a_quoted_span_holding_no_word() -> None:
    kept = line(word(), quoted(stop_tokens.QUESTION_MARK * question_mentions.QUOTED_SPAN_MIN))
    assert check.without_quoted_goal(kept, None) == kept
