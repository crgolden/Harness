import dataclasses
import functools
from collections.abc import Callable, Mapping, Sequence

import pytest

from harness.shared import claude_code_protocol as protocol
from harness.shared import pytest_args
from harness.testing import generated
from harness.transcripts import columns, session, store
from tests.fakes import NOTHING_COUNTED, FakeFiles, FakeStores, fake_adapters
from tests.transcript_records import Record, assistant, compact_lines, signed, tool_result, tool_use, user
from tests.transcripts import transcript_fixtures
from tests.transcripts.growth_traffic import compaction, main_request
from tests.words import folder, word

EDIT_TOOLS = (protocol.EDIT, protocol.WRITE)
SHELL_TOOLS = (protocol.POWERSHELL,)
SHELL_TARGET = folder(generated.lowercase_token())
SHARED_FILES = (folder(generated.lowercase_token()), folder(generated.uppercase_token()))
THOUSANDS = store.PAGE_ROWS * session.WALK_ROWS // len(SHARED_FILES)


@dataclasses.dataclass
class Bench:
    files: FakeFiles = dataclasses.field(default_factory=FakeFiles)
    stores: FakeStores = dataclasses.field(default_factory=FakeStores)
    errors: list[BaseException] = dataclasses.field(default_factory=list)

    def __post_init__(self) -> None:
        self.adapters = fake_adapters(self.files, self.errors, stores=self.stores)
        self.transcript = transcript_fixtures.placed(folder(word()), word())
        self.held: list[Record] = []

    def add(self, *records: Record) -> None:
        self.held.extend(records)
        transcript_fixtures.write_bytes(self.files, self.transcript, compact_lines(*self.held))
        session.known(session.newest_result(self.transcript, transcripts=self.adapters))

    def reads_of(self, ask: Callable[[], object]) -> int:
        self.stores.reads.clear()
        ask()
        return len(self.stores.reads)

    def record_reads_of(self, ask: Callable[[], object]) -> int:
        self.reads_of(ask)
        return len([read for read in self.stores.reads if read.startswith(store.SELECT_CANDIDATES)])

    def rows_of(self, ask: Callable[[], object]) -> int:
        self.stores.returned, self.stores.counting = NOTHING_COUNTED, True
        ask()
        self.stores.counting = False
        return self.stores.returned

    def turn(self) -> session.Turn:
        return session.known(session.current_turn(self.transcript, transcripts=self.adapters))

    def facts(self) -> session.TurnFacts:
        return session.known(session.turn_facts(self.transcript, transcripts=self.adapters))

    def writes_of(self, ask: Callable[[], object]) -> int:
        self.stores.writes.clear()
        ask()
        return len(self.stores.writes)

    def edits_past(self, marks: Mapping[str, session.EditMark]) -> session.EditsPast:
        return session.known(session.edits_past(self.transcript, EDIT_TOOLS, marks, transcripts=self.adapters))

    def gather(self) -> session.EditsPast:
        return self.edits_past({})

    def judge(self) -> int:
        return session.known(
            session.keep_judged(self.transcript, HISTORY_JUDGING, EDIT_JUDGINGS, transcripts=self.adapters)
        )


def answered(name: str, given: Record) -> tuple[Record, Record]:
    tool_id = generated.lowercase_token()
    return tool_use(name, given, tool_id), tool_result(word(), tool_id)


def edits(targets: Sequence[str]) -> list[Record]:
    return [record for target in targets for record in answered(protocol.EDIT, {protocol.FILE_PATH: target})]


def commands(count: int) -> list[Record]:
    return [record for _ in range(count) for record in answered(protocol.POWERSHELL, {protocol.COMMAND: word()})]


def distinct_files(count: int) -> list[str]:
    return [folder(generated.session_id()) for _ in range(count)]


def filled(*records: Record) -> Bench:
    bench = Bench()
    bench.add(user(word()), *records)
    return bench


@functools.cache
def edited(count: int) -> Bench:
    return filled(*edits(SHARED_FILES * count))


def launched(call: session.ToolCall) -> str:
    return str(call.input[protocol.COMMAND])


def accepted(_command: str) -> bool:
    return True


def refused(_command: str) -> bool:
    return False


def nowhere(_command: str) -> None:
    return None


def shell_target(_call: session.ToolCall) -> tuple[str, ...]:
    return (SHELL_TARGET,)


HISTORY_JUDGING = session.HistoryJudging(
    SHELL_TOOLS,
    launched,
    generated.lowercase_token(),
    accepted,
    generated.uppercase_token(),
    accepted,
    nowhere,
    refused,
)
EDIT_JUDGINGS = tuple(
    session.EditJudging((), SHELL_TOOLS, shell_target, judge)
    for judge in (generated.lowercase_token(), generated.uppercase_token(), generated.hex_token())
)


def test_must_gather_thousands_of_edits_in_the_reads_a_few_take() -> None:
    few, many = edited(store.NEWEST), edited(THOUSANDS)
    assert many.reads_of(many.gather) == few.reads_of(few.gather)


def test_must_answer_the_newest_of_thousands_of_edits_of_each_file() -> None:
    many = edited(THOUSANDS)
    places = {target: file.position for target, file in many.gather().landed.items()}
    newest = {columns.spelled_path(file) for file in SHARED_FILES}
    mark = many.gather().marks[session.session_id(many.transcript)]
    assert (set(places), max(places.values())) == (newest, mark.at)


def test_control_edits_of_more_files_than_one_page_holds_take_one_more_read() -> None:
    page = distinct_files(store.PAGE_ROWS)
    held, over = filled(*edits(page)), filled(*edits([*page, folder(word())]))
    assert over.reads_of(over.gather) == held.reads_of(held.gather) + store.NEWEST


def test_must_name_each_edited_file_as_the_call_spelled_it() -> None:
    target = folder(generated.uppercase_token())
    bench = filled(*edits([target]))
    assert [file.path for file in bench.gather().landed.values()] == [target]


def test_must_open_no_record_past_the_marks_when_no_edit_was_made() -> None:
    many = edited(THOUSANDS)
    marks = many.gather().marks
    assert many.reads_of(lambda: many.edits_past(marks)) < many.reads_of(many.gather)


def begun(target: str) -> Record:
    return tool_use(protocol.EDIT, {protocol.FILE_PATH: target}, generated.lowercase_token())


def request_copy(*calls: Record) -> Record:
    content = [block for call in calls for block in call[protocol.MESSAGE][protocol.CONTENT]]
    message = {protocol.ROLE: protocol.ASSISTANT, protocol.CONTENT: content}
    return {protocol.TYPE: protocol.API_REQUEST_BLOB, protocol.MESSAGE: message}


def test_must_keep_an_edit_at_its_own_record_when_a_later_copy_carries_it_beside_another() -> None:
    first, second = folder(generated.lowercase_token()), folder(generated.uppercase_token())
    recorded, copied = begun(first), begun(second)
    waiting = filled(recorded, main_request(), request_copy(copied, recorded)).gather().waiting
    assert waiting[columns.spelled_path(first)].position < waiting[columns.spelled_path(second)].position


def test_must_place_an_edit_a_compaction_re_sends_at_the_record_that_makes_it() -> None:
    target = folder(word())
    made = begun(target)
    bench = filled(main_request(), compaction(), request_copy(made), made)
    place = len(compact_lines(*bench.held[: -store.NEWEST]))
    assert bench.gather().waiting[columns.spelled_path(target)].position == place


def test_control_an_edit_only_a_compaction_re_sends_is_no_edit() -> None:
    found = filled(main_request(), compaction(), request_copy(begun(folder(word())))).gather()
    assert (found.landed, found.waiting) == ({}, {})


def test_must_answer_a_turn_of_thousands_of_calls_from_the_rows_a_shorter_one_takes() -> None:
    few = filled(*commands(store.PAGE_ROWS), assistant(word()))
    many = filled(*commands(THOUSANDS), assistant(word()))
    assert many.rows_of(many.turn) == few.rows_of(few.turn)


def reasoning(count: int) -> list[Record]:
    block = {
        protocol.TYPE: protocol.THINKING,
        protocol.THINKING: word(),
        protocol.SIGNATURE: signed(protocol.THINKING),
    }
    return [{protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [block]}} for _ in range(count)]


def test_must_answer_a_turn_of_silent_reasoning_from_the_rows_an_empty_one_takes() -> None:
    silent, empty = filled(*reasoning(store.PAGE_ROWS)), filled()
    assert silent.rows_of(silent.turn) == empty.rows_of(empty.turn)


def results(count: int) -> list[Record]:
    return [tool_result(word(), generated.lowercase_token()) for _ in range(count)]


def test_must_read_the_facts_of_a_turn_of_many_results_from_the_rows_one_result_takes() -> None:
    many, one = filled(*results(store.PAGE_ROWS)), filled(*results(store.NEWEST))
    assert many.rows_of(many.facts) == one.rows_of(one.facts)


def test_must_read_the_facts_of_a_turn_of_silent_reasoning_from_the_rows_one_thought_takes() -> None:
    many, one = filled(*reasoning(store.PAGE_ROWS)), filled(*reasoning(store.NEWEST))
    assert many.rows_of(many.facts) == one.rows_of(one.facts)


def newest_kinds(*records: Record) -> list[tuple[str | None, tuple[str, ...]]]:
    return [(newest.type, newest.block_types) for newest in (filled(*records).facts().newest,) if newest is not None]


def test_must_name_the_newest_record_though_it_is_a_bare_result() -> None:
    assert newest_kinds(*commands(store.NEWEST)) == [(protocol.USER, (protocol.TOOL_RESULT,))]


def test_control_an_attachment_after_the_newest_record_is_never_named_newest() -> None:
    attachment = {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: {protocol.TYPE: word()}}
    assert newest_kinds(assistant(word()), attachment) == [(protocol.ASSISTANT, (protocol.TEXT,))]


def test_must_name_only_the_calls_made_since_the_operator_wrote() -> None:
    made = tool_use(protocol.POWERSHELL, {protocol.COMMAND: word()}, generated.uppercase_token())
    bench = filled(*commands(store.NEWEST), user(word()), made)
    assert bench.turn().calls == tuple(columns.use_id(block) for block in columns.tool_uses(made))


def test_control_a_request_copy_of_an_earlier_call_is_no_call_of_the_turn() -> None:
    made = begun(folder(word()))
    assert filled(made, user(word()), request_copy(made)).turn().calls == ()


@pytest.fixture(scope=pytest_args.MODULE_SCOPE)
def judged_thousands() -> Bench:
    bench = filled(*commands(THOUSANDS))
    bench.judge()
    return bench


def test_must_judge_a_new_command_for_every_judge_in_one_read_and_one_write(judged_thousands: Bench) -> None:
    judged_thousands.add(*commands(store.NEWEST))
    reads = judged_thousands.record_reads_of(judged_thousands.judge)
    judged_thousands.add(*commands(store.NEWEST))
    assert (reads, judged_thousands.writes_of(judged_thousands.judge)) == (store.NEWEST, store.NEWEST)


def test_must_judge_a_new_command_after_thousands_in_the_reads_a_few_take(judged_thousands: Bench) -> None:
    few = filled(*commands(store.NEWEST))
    few.judge()
    few.add(*commands(store.NEWEST))
    judged_thousands.add(*commands(store.NEWEST))
    assert judged_thousands.reads_of(judged_thousands.judge) == few.reads_of(few.judge)


def test_must_save_the_first_judging_of_many_commands_in_one_write() -> None:
    bench = filled(*commands(store.PAGE_ROWS))
    assert bench.writes_of(bench.judge) == store.NEWEST


def test_control_a_judging_with_nothing_new_writes_nothing(judged_thousands: Bench) -> None:
    judged_thousands.judge()
    assert judged_thousands.writes_of(judged_thousands.judge) == NOTHING_COUNTED


def test_must_answer_every_gate_and_edit_a_judging_keeps() -> None:
    bench = filled(*commands(store.NEWEST))
    assert bench.judge() == store.NEWEST + len(EDIT_JUDGINGS)


def test_must_first_judge_many_commands_in_fewer_reads_than_commands() -> None:
    bench = filled(*commands(store.PAGE_ROWS))
    assert bench.record_reads_of(bench.judge) < store.PAGE_ROWS
