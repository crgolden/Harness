from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.hooks import declaration_fields, parked_questions, parking_lot_fields, question_mentions, record_rules
from harness.hooks import stop_check as check
from harness.shared import plain_words, stop_tokens, text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles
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
        self.unrecorded = Recorder([])
        self.stale = Recorder(None)
        self.recorded: list[dict[str, Any]] | None = None
        self.at = datetime.fromtimestamp(generated.number(), UTC)
        self.marks: Any = dict[str, list[datetime | None]]()
        self.marks_read: Any = lambda path: self.marks if path == self.cadence.path else {}

    def declaration_data(self, path: str) -> Any:
        self.reads.append(path)
        return self.data

    @property
    def declared(self) -> check.Declared:
        return check.Declared(
            cadence_module=lambda: self.cadence,
            declaration_data=self.reader,
            made_work_item=self.made_work,
            unrecorded_messages=self.unrecorded,
            stale_report=self.stale,
            recorded=lambda transcript: self.recorded if transcript == self.transcript else None,
            pending_marks=self.marks_read,
        )

    def pending(self) -> tuple[int, list[str]] | None:
        return check.pending_items(self.transcript, declared=self.declared)

    def blocking(self) -> list[str] | None:
        return check.blocking_pending_ids(self.transcript, declared=self.declared)

    def parks(self, *ids: str) -> None:
        self.recorded = [{parking_lot_fields.ROW_ID: doc, record_rules.ASKEDAT: self.at.isoformat()} for doc in ids]
        self.marks = {doc: [self.at] for doc in ids}

    def marked(self, *ids: str) -> bool:
        return check.parked_before_marked(self.transcript, ids, declared=self.declared)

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


def test_must_count_a_pending_question_the_session_record_holds() -> None:
    bench, (doc, _) = Bench(), question()
    bench.parks(doc)
    assert bench.marked(doc) is True


def test_must_match_a_pending_id_in_any_case() -> None:
    bench, (doc, _) = Bench(), question()
    bench.parks(doc)
    assert bench.marked(doc.upper()) is True


def test_control_an_item_marked_before_its_question_was_parked_does_not_count() -> None:
    bench, (doc, _) = Bench(), question()
    bench.parks(doc)
    bench.marks = {doc: [bench.at, bench.at - timedelta.resolution]}
    assert bench.marked(doc) is False


def test_control_a_mark_no_event_dates_does_not_count() -> None:
    bench, (doc, _) = Bench(), question()
    bench.parks(doc)
    bench.marks = {doc: [None]}
    assert bench.marked(doc) is False


def test_control_a_parked_question_no_item_is_marked_with_does_not_count() -> None:
    bench, (doc, _) = Bench(), question()
    bench.parks(doc)
    bench.marks = {}
    assert bench.marked(doc) is False


def test_control_marks_that_cannot_be_read_do_not_count() -> None:
    bench, (doc, _) = Bench(), question()
    bench.parks(doc)
    bench.marks_read = Refusing(OSError)
    assert bench.marked(doc) is False


def test_control_no_cadence_hook_counts_no_mark() -> None:
    bench, (doc, _) = Bench(), question()
    bench.parks(doc)
    bench.cadence = None
    assert bench.marked(doc) is False


def test_control_a_question_missing_from_the_session_record_does_not_count() -> None:
    bench = Bench()
    bench.parks(picks.first(question()))
    assert bench.marked(picks.first(question())) is False


def test_control_a_question_whose_number_only_starts_the_pending_one_does_not_count() -> None:
    bench, (doc, short) = Bench(), question()
    bench.parks(short + str(generated.number()) + parking_lot_fields.ID_JOIN + word())
    assert bench.marked(doc) is False


def test_control_every_pending_question_must_be_in_the_record() -> None:
    bench, (first, _), (second, _) = Bench(), question(), question()
    bench.parks(first)
    assert bench.marked(first, second) is False


def test_control_a_session_with_no_record_parked_nothing() -> None:
    assert Bench().marked(picks.first(question())) is False


def test_must_find_audit_work_while_an_operator_message_has_no_verdict() -> None:
    bench = Bench()
    bench.unrecorded.answer = [word()]
    assert (bench.audit_left(), bench.unrecorded.args) == (True, (bench.session,))


def test_must_find_audit_work_while_the_audit_report_is_stale() -> None:
    bench = Bench()
    bench.stale.answer = word()
    assert (bench.audit_left(), bench.stale.args) == (True, (bench.session,))


def test_control_an_audit_with_every_verdict_and_a_current_report_leaves_nothing() -> None:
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

    @property
    def pending(self) -> check.PendingWait:
        return check.PendingWait(
            audit_work_left=self.audit,
            pending_items=self.items,
            blocking_pending_ids=self.blocking,
            parked_before_marked=self.parked,
        )

    def declared(self, text: str, signal: str = check.BLOCKER_SIGNAL) -> tuple[list[str], set[str]]:
        return check.declared_wait(text, signal, self.transcript, pending=self.pending)

    def waits(self, text: str, signal: str = check.BLOCKER_SIGNAL, goal: str | None = None) -> bool:
        return check.waits_on_parked_answers(text, signal, self.transcript, goal, pending=self.pending)

    def reasks(self, text: str, signal: str = check.BLOCKER_SIGNAL, goal: str | None = None) -> bool:
        return check.reasks_a_declared_wait(text, signal, self.transcript, goal, pending=self.pending)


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


def test_control_a_pending_question_never_parked_stands_no_wait() -> None:
    wait = Waiting()
    wait.parked.answer = False
    assert wait.waits(needed(wait.short)) is False


def test_must_ask_whether_every_pending_question_is_parked() -> None:
    wait, (other, _) = Waiting(), question()
    wait.items.answer = (check.NO_COUNT, [wait.doc, other])
    wait.waits(needed(wait.short))
    assert wait.parked.args == (wait.transcript, [wait.doc, other])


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
