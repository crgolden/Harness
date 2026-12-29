import copy
import dataclasses
from collections.abc import Sequence
from typing import Any

import pytest

from harness.shared import claude_code_protocol as protocol
from harness.shared import pytest_args, stop_tokens, text_lines
from harness.testing import generated
from harness.testing.sql_words import EXPLAIN, SCANNED, SEARCHED, SORTED, USING
from harness.transcripts import session, store, transcript_file
from tests import picks
from tests.fakes import NOTHING_COUNTED, FakeStores, RecordedFiles
from tests.transcript_records import Record, compact_lines, user
from tests.transcripts.growth_traffic import delivery, peer_address, traffic
from tests.words import folder, word

FLAGS = (*store.NATIVE_FLAGS, *store.LINE_FLAGS, *store.CALL_FLAGS)


def marked(statement: str, *bounds: int) -> tuple[Any, ...]:
    return (*(generated.text() for _ in range(statement.count(store.MARK) - len(bounds))), *bounds)


FIXED_READS = (
    (store.NEWEST_MAIN_REQUEST, (store.FURTHEST,)),
    (store.RESEND_OPENED, (store.NO_ROW, store.FURTHEST, store.NO_ROW, store.FURTHEST)),
    (store.SINCE_FLOOR, (generated.text(),)),
    (store.NEWEST_STAMP, store.NO_VALUES),
    (store.READ_SUBAGENT, (generated.text(),)),
    (store.READ_ANSWER, marked(store.READ_ANSWER)),
    (store.TOOL_TARGET_NAMES, store.NO_VALUES),
    (store.SHELL_TARGET_NAMES, store.NO_VALUES),
    (store.TOOL_TARGET_PATHS, store.NO_VALUES),
    (store.SHELL_TARGET_PATHS, store.NO_VALUES),
    (store.CHECKOUTS_GATED, store.NO_VALUES),
    (store.CALLED_NAME, (generated.text(),)),
    (store.READ_RECORD, (text_lines.FILE_START,)),
    (store.CLOSED_MATCH, (text_lines.FILE_START, generated.text())),
    (store.NEWEST_TAKEN, (store.FURTHEST,)),
    (store.UNANSWERED_ADDRESSES, store.NO_VALUES),
    (store.DELIVERED_AFTER, (generated.text(), store.NO_ROW)),
    (store.JUDGED_THROUGH, (generated.text(), generated.text())),
    (store.ASK_BOUNDS, (generated.text(), generated.text(), store.NO_ROW, store.FURTHEST) * len(store.ASK_ENDS)),
    (store.ECHOED, (generated.text(), store.FURTHEST, generated.text(), store.FURTHEST)),
    (store.PHRASE_RECORDS, marked(store.PHRASE_RECORDS, store.FURTHEST)),
    (store.PROMPTS_AFTER, (store.NO_ROW,)),
    (store.PHRASE_HELD, marked(store.PHRASE_HELD)),
    (store.SOURCED, (generated.text(), store.FURTHEST)),
    (store.TALLY_HELD, (generated.text(), generated.text())),
    (store.KEY_DOCS, marked(store.KEY_DOCS, store.FURTHEST, store.PAGE_ROWS)),
    (store.READ_DONE_DOCS, marked(store.READ_DONE_DOCS, store.NO_ROW, store.NEWEST)),
    (store.BARE_DOCS, marked(store.BARE_DOCS, store.NO_ROW, store.PAGE_ROWS)),
    (store.WRITES_OF_USE, marked(store.WRITES_OF_USE)),
    (store.ROW_DOCS, (store.NO_ROW,)),
    (store.FIELD_DOCS, marked(store.FIELD_DOCS)),
    (store.FIELD_OP_DOCS, marked(store.FIELD_OP_DOCS)),
    *((step, marked(step)) for walk in store.DOC_WALKS for step in (walk.first, *walk.afters)),
    *(
        step
        for walk in (store.TOOL_TARGETS, store.SHELL_TARGETS, store.NAMED_TOOL_TARGETS)
        for step in (
            (walk.first, marked(walk.first)),
            (walk.following, marked(walk.following)),
            (walk.newest, marked(walk.newest, store.FURTHEST, store.NEWEST)),
        )
    ),
    (store.PREFIX_DOCS, marked(store.PREFIX_DOCS)),
    (store.SENT_FROM, marked(store.SENT_FROM, store.NO_ROW)),
    (store.FIRST_PIN, marked(store.FIRST_PIN)),
    (store.NEWEST_REACHED, marked(store.NEWEST_REACHED)),
    (store.RUN_OF, (text_lines.FILE_START,)),
    (store.NEWEST_USES, marked(store.NEWEST_USES, store.FURTHEST, store.NEWEST)),
    (store.OPEN_USES, marked(store.OPEN_USES)),
    (store.OPEN_TASKS, store.NO_VALUES),
    (store.OPEN_AGENTS, store.NO_VALUES),
    (store.NAMED_TASK, marked(store.NAMED_TASK)),
    (store.ENDED_TASK, marked(store.ENDED_TASK)),
    (store.KNOWN_USE, marked(store.KNOWN_USE)),
    (store.SETTLED_USES, marked(store.SETTLED_USES, store.NO_ROW)),
    (store.NAMED_USES_AFTER, marked(store.NAMED_USES_AFTER, store.NO_ROW)),
    (store.HISTORY_PAGE, marked(store.HISTORY_PAGE, store.FURTHEST, store.PAGE_ROWS)),
    (store.CHECKOUT_PAGE, marked(store.CHECKOUT_PAGE, store.FURTHEST, store.PAGE_ROWS)),
    (store.TOOL_EDITS_NAMED, marked(store.TOOL_EDITS_NAMED)),
    (store.TOOL_EDITS_FROM, marked(store.TOOL_EDITS_FROM, store.NO_ROW)),
    (store.EDIT_USES_FROM, marked(store.EDIT_USES_FROM, store.NO_ROW)),
    (store.NEWEST_CALLS_AFTER, (store.NO_ROW, store.PAGE_ROWS)),
    (store.edit_uses_of(store.PREVIOUS), marked(store.edit_uses_of(store.PREVIOUS))),
    (store.records_at(store.PREVIOUS), marked(store.records_at(store.PREVIOUS))),
    (store.SHELL_EDITS_NAMED, marked(store.SHELL_EDITS_NAMED)),
    (store.SHELL_EDITS_FROM, marked(store.SHELL_EDITS_FROM, store.NO_ROW)),
)
FIXED_WRITES = (
    (store.TAKE_HEAD, (text_lines.FILE_START,)),
    (store.SAVE_SUBAGENT, marked(store.SAVE_SUBAGENT)),
    (store.NEXT_GENERATION, (generated.text(),)),
    (store.DROP_ANSWERS, (generated.text(),)),
    (store.SAVE_ANSWER, marked(store.SAVE_ANSWER)),
    (store.ADD_ANSWER, marked(store.ADD_ANSWER, store.FIRST_GENERATION)),
    (store.NOTE_GOAL_RUN, marked(store.NOTE_GOAL_RUN, text_lines.FILE_START, text_lines.FILE_START)),
    (store.TAKE_EQUAL, (text_lines.FILE_START, generated.text())),
    (store.CLOSE_WAITING, (text_lines.FILE_START,)),
    (store.CLOSE_TAKEN_BEFORE, (text_lines.FILE_START, generated.text())),
    (store.CLOSE_MATCH, (text_lines.FILE_START, generated.text())),
    (store.NAME_RESULTS, (generated.text(), generated.text())),
    (store.DELIVER, (text_lines.FILE_START, generated.text())),
    (store.ANSWER, (text_lines.FILE_START, generated.text(), generated.text(), text_lines.FILE_START)),
    (store.SAVE_ASK, (generated.text(), generated.text(), text_lines.FILE_START)),
    (store.SAVE_JUDGED, (generated.text(), generated.text(), text_lines.FILE_START)),
    (
        store.SAVE_TALLY,
        (generated.text(), generated.text(), text_lines.FILE_START, store.NO_TALLY, store.NO_ROW),
    ),
    (store.INSERT_RESULT_DOC, marked(store.INSERT_RESULT_DOC)),
    (store.OPEN_USE, marked(store.OPEN_USE)),
    (store.OPEN_COPIED_USE, marked(store.OPEN_COPIED_USE, text_lines.FILE_START)),
    (store.ANSWER_USE, (text_lines.FILE_START, text_lines.FILE_START, generated.text())),
    (store.SIGHT_LAUNCH, (generated.text(), text_lines.FILE_START)),
    (store.OPEN_TASK, marked(store.OPEN_TASK)),
    (store.END_TASK, (text_lines.FILE_START, generated.text())),
    (store.STOP_TASK, (text_lines.FILE_START, generated.text())),
    (store.NOTE_END, (text_lines.FILE_START, generated.text())),
    (store.NOTE_STOP, (text_lines.FILE_START, generated.text())),
    (store.SAVE_SHELL_EDIT, marked(store.SAVE_SHELL_EDIT)),
    (store.SAVE_HISTORY_GATE, marked(store.SAVE_HISTORY_GATE)),
    (store.SAVE_PHRASE, (generated.text(), generated.text(), text_lines.FILE_START)),
    (store.INSERT_BLOCK, marked(store.INSERT_BLOCK)),
    (store.ENQUEUE, marked(store.ENQUEUE)),
)


SESSION_ASKS = {
    name: value.seek() if isinstance(value, store.Boundary) else value
    for name, value in vars(session).items()
    if isinstance(value, (store.Query, store.Boundary))
}


@dataclasses.dataclass
class Held:
    files: RecordedFiles
    stores: FakeStores
    path: str
    transcripts: store.Transcripts
    last: int

    def store_file(self) -> str:
        return store.store_file(self.transcripts.root, self.path, self.files)

    def read(self, statement: str, values: Sequence[Any]) -> list[tuple[Any, ...]]:
        return self.stores.read(self.store_file(), statement, values)

    def details(self, statement: str, values: Sequence[Any]) -> list[str]:
        return [str(row[-1]) for row in self.read(EXPLAIN + statement, values)]

    def steps(self, ask: store.Query) -> int:
        self.stores.steps, self.stores.counting = NOTHING_COUNTED, True
        store.records(self.path, ask, transcripts=self.transcripts)
        self.stores.counting = False
        return self.stores.steps


def held(*records: Record) -> Held:
    files, stores, path = RecordedFiles(transcript_file.CHUNK_BYTES), FakeStores(), folder(word())
    files.write_bytes(path, compact_lines(*records))
    transcripts = store.Transcripts(files, stores, folder(word()), list[BaseException]().append)
    found = Held(files, stores, path, transcripts, len(compact_lines(*records[: -store.NEWEST])))
    store.records(path, store.Query(types=frozenset({protocol.USER}), newest=store.NEWEST), transcripts=transcripts)
    return found


def flagged(flag: str) -> store.Query:
    fields: dict[str, Any] = {flag: True}
    return store.Query(**fields)


def asked(field: str) -> store.Query:
    fields: dict[str, Any] = {field: frozenset({generated.text()})}
    return store.Query(**fields)


def newest_page(plan: store.Plan) -> tuple[Any, ...]:
    cursor = store.first_cursor(plan, store.DESCENDING)
    return store.candidate_values(plan, store.DESCENDING, cursor, store.PAGE_ROWS)


def plan_problems_of(found: Held, plans: list[store.Plan]) -> list[str]:
    problems: list[str] = []
    for plan in plans:
        statement = store.candidate_statement(plan, store.DESCENDING)
        details = found.details(statement, newest_page(plan))
        problems.extend(line for line in details if line.startswith(SCANNED) or SORTED in line)
        problems.extend([] if any(f"{plan.seeks}" in line for line in details) else [statement])
    return problems


def plan_problems(found: Held, ask: store.Query) -> list[str]:
    plans = store.plans_of(found.read, ask, [store.Plan()])
    return plan_problems_of(found, plans) if plans else [EXPLAIN]


def unindexed(details: list[str]) -> list[str]:
    return [line for line in details if (line.startswith((SCANNED, SEARCHED)) and USING not in line) or SORTED in line]


@pytest.fixture(scope=pytest_args.MODULE_SCOPE)
def laid_out() -> Held:
    return held(user(word()))


@pytest.mark.parametrize("flag", FLAGS)
def test_must_seek_a_flag_s_rows_through_its_own_index(laid_out: Held, flag: str) -> None:
    assert plan_problems(laid_out, flagged(flag)) == []


@pytest.mark.parametrize("field", store.SET_FIELDS)
def test_must_seek_a_named_set_s_rows_through_its_own_index(laid_out: Held, field: str) -> None:
    assert plan_problems(laid_out, asked(field)) == []


def asked_many(field: str) -> store.Query:
    fields: dict[str, Any] = {field: frozenset({generated.text(), generated.text()})}
    return store.Query(**fields)


@pytest.mark.parametrize("field", store.SET_FIELDS)
def test_must_seek_a_named_set_of_several_values_through_its_own_index(laid_out: Held, field: str) -> None:
    assert plan_problems(laid_out, asked_many(field)) == []


def test_control_an_indexed_seek_sorted_on_an_unindexed_column_is_reported(laid_out: Held) -> None:
    index, _ = store.SET_INDEXES[store.TYPE]
    source = store.CANDIDATE_SOURCES[(False, True)].format(index=index)
    where = store.type_term((protocol.USER,))
    statement = store.CANDIDATES.format(source=source, where=where, key=store.BODY, order=store.ASCENDING)
    details = laid_out.details(statement, (store.PAGE_ROWS,))
    assert [line for line in unindexed(details) if SORTED in line] != []


def test_must_seek_a_named_tool_s_rows_through_its_own_index(laid_out: Held) -> None:
    assert plan_problems(laid_out, store.Query(tool_names=frozenset({generated.text()}))) == []


def test_control_a_plan_whose_index_the_statement_never_names_is_reported(laid_out: Held) -> None:
    ask = store.Query(tool_names=frozenset({generated.text()}))
    plan = picks.first(store.plans_of(laid_out.read, ask, [store.Plan()]))
    unnamed = copy.replace(plan, seeks=None)
    assert plan_problems_of(laid_out, [unnamed]) != []


@pytest.mark.parametrize(("statement", "values"), [*FIXED_READS, *FIXED_WRITES])
def test_must_reach_every_table_a_fixed_statement_reads_through_an_index(
    laid_out: Held, statement: str, values: tuple[Any, ...]
) -> None:
    assert unindexed(laid_out.details(statement, values)) == []


def test_control_a_plan_with_no_index_is_reported(laid_out: Held) -> None:
    source = store.CANDIDATE_SOURCES[(False, False)]
    statement = store.CANDIDATES.format(source=source, where=store.UNTYPED, key=store.START, order=store.DESCENDING)
    assert unindexed(laid_out.details(statement, (store.PAGE_ROWS,))) != []


@dataclasses.dataclass(frozen=True)
class Grown:
    small: Held
    large: Held


@pytest.fixture(scope=pytest_args.MODULE_SCOPE)
def grown() -> Grown:
    times = generated.count() + store.NEWEST
    return Grown(held(*traffic(times)), held(*traffic(times * session.WALK_ROWS)))


@pytest.mark.parametrize("flag", FLAGS)
def test_must_cost_a_newest_seek_the_same_steps_after_the_traffic_grows(grown: Grown, flag: str) -> None:
    ask = copy.replace(flagged(flag), newest=store.NEWEST)
    assert grown.large.steps(ask) == grown.small.steps(ask)


@pytest.fixture(scope=pytest_args.MODULE_SCOPE)
def started() -> Grown:
    times = generated.count() + store.NEWEST
    opening = user(word())
    return Grown(held(opening, *traffic(times)), held(opening, *traffic(times * session.WALK_ROWS)))


@pytest.mark.parametrize("flag", FLAGS)
def test_must_cost_a_newest_seek_matching_only_at_the_start_the_same_steps_after_the_traffic_grows(
    started: Grown, flag: str
) -> None:
    ask = copy.replace(flagged(flag), newest=store.NEWEST)
    assert started.large.steps(ask) == started.small.steps(ask)


@pytest.mark.parametrize("flag", FLAGS)
def test_must_cost_an_oldest_seek_the_same_steps_after_the_traffic_grows(grown: Grown, flag: str) -> None:
    ask = copy.replace(flagged(flag), oldest=store.NEWEST)
    assert grown.large.steps(ask) == grown.small.steps(ask)


@pytest.mark.parametrize("flag", FLAGS)
def test_must_cost_a_newest_user_seek_on_a_flag_the_same_steps_after_the_traffic_grows(grown: Grown, flag: str) -> None:
    ask = copy.replace(flagged(flag), types=frozenset({protocol.USER}), newest=store.NEWEST)
    assert grown.large.steps(ask) == grown.small.steps(ask)


def seeking(ask: store.Query) -> store.Query:
    return ask if ask.sized() else copy.replace(ask, newest=store.NEWEST)


@pytest.mark.parametrize("name", SESSION_ASKS)
def test_must_cost_a_newest_seek_of_every_session_ask_the_same_steps_after_the_traffic_grows(
    grown: Grown, name: str
) -> None:
    ask = seeking(SESSION_ASKS[name])
    assert grown.large.steps(ask) == grown.small.steps(ask)


@pytest.mark.parametrize("name", SESSION_ASKS)
def test_must_cost_every_session_ask_after_the_last_record_the_same_steps_after_the_traffic_grows(
    grown: Grown, name: str
) -> None:
    def after_last(found: Held) -> store.Query:
        return copy.replace(seeking(SESSION_ASKS[name]), after=found.last)

    assert grown.large.steps(after_last(grown.large)) == grown.small.steps(after_last(grown.small))


def asks_a_question(body: str) -> bool:
    return body.endswith(stop_tokens.QUESTION_MARK)


@dataclasses.dataclass
class Judging:
    bodies: list[str] = dataclasses.field(default_factory=list)

    def __call__(self, body: str) -> bool:
        self.bodies.append(body)
        return asks_a_question(body)


def asked_of(found: Held, judge: Judging) -> object:
    return store.pending_peer_asks(found.path, judge, transcripts=found.transcripts)


def test_must_judge_each_peer_delivery_once_over_two_asks() -> None:
    silent, judge = peer_address(), Judging()
    deliveries = [delivery(silent), delivery(silent)]
    found = held(*deliveries, user(word()))
    asked_of(found, judge)
    judged = list(judge.bodies)
    asked_of(found, judge)
    assert (len(judged), judge.bodies) == (len(deliveries), judged)


def test_must_report_an_asking_delivery_on_every_ask_while_judging_it_once() -> None:
    silent, judge = peer_address(), Judging()
    asking = [delivery(silent, word() + stop_tokens.QUESTION_MARK)]
    found = held(*asking, user(word()))
    first = asked_of(found, judge)
    second = asked_of(found, judge)
    assert (len(judge.bodies), second, bool(first)) == (len(asking), first, True)


def test_control_a_delivery_after_the_first_ask_is_judged_on_the_next() -> None:
    silent, judge, body = peer_address(), Judging(), word()
    records = [delivery(silent), user(word())]
    found = held(*records)
    asked_of(found, judge)
    judged = list(judge.bodies)
    found.files.write_bytes(found.path, compact_lines(*records, delivery(silent, body)))
    asked_of(found, judge)
    assert judge.bodies == [*judged, body]


def test_control_a_question_for_every_result_costs_more_steps_after_the_traffic_grows(grown: Grown) -> None:
    ask = store.Query(carries_result=True, newest=store.FURTHEST)
    assert grown.large.steps(ask) > grown.small.steps(ask)
