import json
import os
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.hooks import command_history
from harness.hooks import gate_cadence_check as cadence_words
from harness.hooks import stop_check as check
from harness.shared import claude_temp, hook_marks, plain_words, session_home, utc_marks
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks import cadence_bench
from tests.hooks.stop_bench import FakeCadence, Recorder
from tests.transcript_records import compact_lines, user
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, quoted, word


class DeclarationError(Exception):
    pass


class Declarations:
    DeclarationError = DeclarationError


class ScanCadence(FakeCadence):
    script_call = staticmethod(cadence_words.script_call)

    def __getattr__(self, name: str) -> Any:
        if name.isupper():
            return getattr(cadence_words, name)
        raise AttributeError(name)

    def __init__(self, holder: object = None) -> None:
        super().__init__(holder=holder)
        self.tasks: list[dict[str, Any]] = []
        self.gates: set[str] = set()
        self.ended: list[dict[str, Any]] = []
        self.moments: list[float] = []
        self.opened: list[handle.Session] = []
        self.launches: list[Any] = []
        self.work_product: Any = None
        self.unreadable = False
        self.recorded: dict[str, list[str]] = {}

    def classify(self, command: str | None) -> bool:
        return command in self.gates

    def open_gates(self, transcript: handle.Session, launches: Any) -> list[dict[str, Any]]:
        self.opened.append(transcript)
        self.launches.append(launches)
        return [task for task in self.tasks if launches(task[command_history.GATE_COMMAND])]

    def is_live(self, task: dict[str, Any], now: float) -> bool:
        self.moments.append(now)
        return not any(task is ended for ended in self.ended)

    def work_product_path(self, transcript: handle.Session) -> str:
        return folder(word())

    def read_work_product(self, path: str) -> Any:
        if self.unreadable:
            raise DeclarationError(word())
        return self.work_product

    def declaration_module(self) -> Declarations:
        return Declarations()

    def gate_checkouts(self, repo: str, workspace: str) -> list[str]:
        return self.recorded.get(repo, [])


class Bench:
    def __init__(self, holder: object = None) -> None:
        self.cadence = ScanCadence(holder)
        self.files = FakeFiles()
        self.clock = Recorder(float(generated.number()))
        self.agents = Recorder([])
        self.requests: list[str] = []
        self.readings: dict[tuple[Any, ...], bool] = {}
        self.session = generated.session_id()
        self.transcript = transcript_fixtures.placed(self.files.temp, self.session)
        self.workspace = folder(word())

    @property
    def reads(self) -> check.WorkReads:
        return check.WorkReads(
            files=self.files,
            clock=self.clock,
            running_agents=self.agents,
            matrix_requests=check.process_matrix_requests(fake_adapters(self.files)),
            readings=self.readings,
        )

    def request(self, request: str) -> None:
        self.requests.append(request)
        said = [user(line(hook_marks.MATRIX_REQUEST_WORDS, named)) for named in self.requests]
        transcript_fixtures.write_bytes(self.files, self.transcript, compact_lines(*said))

    def open_repo(self, repo: str) -> None:
        self.cadence.work_product = ({repo: [(word(), False, None)]}, {})

    def running(self) -> bool:
        return check.own_gate_running(self.cadence, self.transcript, reads=self.reads)

    def working(self) -> bool:
        return check.own_work_reading(self.cadence, self.transcript, reads=self.reads)

    def remembered(self) -> bool:
        return check.own_work_running(self.cadence, self.transcript, reads=self.reads)

    def covers(self) -> bool:
        return check.own_gate_covers_open_items(self.cadence, self.transcript, self.workspace, reads=self.reads)

    def matrix_open(self) -> bool:
        return check.own_matrix_open(self.transcript, reads=self.reads)


def background(bench: Bench, command: str) -> dict[str, Any]:
    task = cadence_bench.Bench().opened(command)
    bench.cadence.tasks.append(task)
    return task


def gate_launch(bench: Bench, checkout: str) -> dict[str, Any]:
    command = line(cadence_words.PWSH, cadence_words.FILE_OPTION, quoted(os.path.join(checkout, word())))
    bench.cadence.gates.add(command)
    return background(bench, command)


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number() * generated.number(), UTC)


def matrix_request(bench: Bench, requested: datetime) -> str:
    stamp = requested.strftime(check.MATRIX_STAMP_FORMAT)
    request = folder(word(), word(), hook_marks.MATRIX_FILE_PREFIX + stamp + session_home.JSON_SUFFIX)
    bench.request(request)
    return request


def run_file(request: str) -> str:
    return os.path.join(os.path.dirname(os.path.dirname(request)), check.MATRIX_RUN_FILE)


def started(
    bench: Bench,
    request: str,
    at: datetime,
    suffix: str | None = utc_marks.UTC_OFFSET,
    mark: str | None = None,
    fraction: str | None = None,
) -> None:
    stamp = "".join(part for part in (at.strftime(check.SECOND_FORMAT), fraction, suffix) if part is not None)
    record = json.dumps({check.STARTEDAT: stamp})
    bench.files.texts[run_file(request)] = record if mark is None else mark + record


def fraction_of_a_second() -> str:
    return os.extsep + str(generated.number())


def slot_holder(session_id: str) -> dict[str, str]:
    return {claude_temp.GATE_SLOT_OWNER: line(word(), check.SLOT_OWNER_SESSION + session_id)}


def test_must_count_a_live_background_gate_as_its_own_gate_running() -> None:
    bench = Bench()
    gate_launch(bench, folder(word()))
    assert bench.running() is True


def test_control_a_gate_run_in_the_foreground_is_no_running_gate() -> None:
    bench = Bench()
    gate_launch(bench, folder(word()))[cadence_words.STATE] = word()
    assert bench.running() is False


def test_control_a_background_gate_no_longer_live_is_no_running_gate() -> None:
    bench = Bench()
    bench.cadence.ended.append(gate_launch(bench, folder(word())))
    assert bench.running() is False


def test_control_a_live_background_task_that_is_no_gate_is_no_running_gate() -> None:
    bench = Bench()
    background(bench, word())
    assert bench.running() is False


def test_must_judge_a_launch_live_at_the_clock_it_is_handed() -> None:
    bench = Bench()
    gate_launch(bench, folder(word()))
    bench.running()
    assert bench.cadence.moments == [bench.clock.answer]


def test_must_ask_once_for_the_open_launches_of_the_session() -> None:
    bench = Bench()
    bench.running()
    assert bench.cadence.opened == [bench.transcript]


def test_must_ask_the_same_read_whether_it_looks_for_a_gate_or_for_any_work() -> None:
    bench = Bench()
    bench.running()
    bench.working()
    assert bench.cadence.launches == [check.any_command, check.any_command]


def test_must_count_any_live_background_task_as_its_own_work() -> None:
    bench = Bench()
    background(bench, word())
    assert bench.working() is True


def test_must_count_its_own_gate_holding_the_slot_as_its_own_work() -> None:
    bench = Bench()
    bench.cadence.holder = slot_holder(bench.session)
    assert bench.working() is True


def test_control_a_slot_another_session_holds_is_not_its_own_work() -> None:
    bench = Bench()
    bench.cadence.holder = slot_holder(generated.session_id())
    assert bench.working() is False


def test_must_count_a_running_agent_as_its_own_work_asked_of_its_transcript() -> None:
    bench = Bench()
    bench.agents.answer = [word()]
    assert bench.working() is True
    assert bench.agents.args == (bench.transcript,)


def test_must_count_an_open_matrix_as_its_own_work() -> None:
    bench = Bench()
    request = matrix_request(bench, moment())
    bench.files.texts[request] = word()
    assert bench.working() is True


def test_control_nothing_running_is_no_work_of_its_own() -> None:
    assert Bench().working() is False


def test_must_read_an_unchanged_transcript_once_for_its_work() -> None:
    bench = Bench()
    transcript_fixtures.write_text(bench.files, bench.transcript, word())
    before = bench.remembered()
    background(bench, word())
    assert (before, bench.remembered()) == (False, False)


def test_must_read_a_changed_transcript_again_for_its_work() -> None:
    bench = Bench()
    transcript_fixtures.write_text(bench.files, bench.transcript, word())
    before = bench.remembered()
    transcript_fixtures.write_text(bench.files, bench.transcript, word() + word())
    background(bench, word())
    assert (before, bench.remembered()) == (False, True)


def test_control_a_transcript_with_no_stamp_is_never_remembered() -> None:
    bench = Bench()
    before = bench.remembered()
    background(bench, word())
    assert (before, bench.remembered()) == (False, True)


def test_must_hold_a_matrix_open_while_its_request_file_waits() -> None:
    bench = Bench()
    request = matrix_request(bench, moment())
    bench.files.texts[request] = word()
    assert bench.matrix_open() is True


def test_control_a_matrix_whose_request_was_taken_and_never_started_is_closed() -> None:
    bench = Bench()
    matrix_request(bench, moment())
    assert bench.matrix_open() is False


def test_must_hold_a_matrix_open_whose_run_started_at_the_second_it_was_requested() -> None:
    bench = Bench()
    requested = moment()
    started(bench, matrix_request(bench, requested), requested)
    assert bench.matrix_open() is True


def test_must_hold_a_matrix_open_whose_run_start_carries_a_fraction_of_its_second() -> None:
    bench = Bench()
    requested = moment()
    started(bench, matrix_request(bench, requested), requested, fraction=fraction_of_a_second())
    assert bench.matrix_open() is True


def test_control_a_run_started_before_the_request_holds_nothing_open() -> None:
    bench = Bench()
    requested = moment()
    started(bench, matrix_request(bench, requested), requested - timedelta(seconds=generated.number()))
    assert bench.matrix_open() is False


def test_must_read_a_run_record_opening_with_a_byte_order_mark() -> None:
    bench = Bench()
    requested = moment()
    started(bench, matrix_request(bench, requested), requested, mark=plain_words.BYTE_ORDER_MARK)
    assert bench.matrix_open() is True


def test_must_read_a_run_start_in_zulu_time() -> None:
    bench = Bench()
    requested = moment()
    started(bench, matrix_request(bench, requested), requested, suffix=utc_marks.ZULU)
    assert bench.matrix_open() is True


def test_control_a_run_start_with_no_zone_holds_nothing_open() -> None:
    bench = Bench()
    requested = moment()
    started(bench, matrix_request(bench, requested), requested, suffix=None)
    assert bench.matrix_open() is False


def test_control_an_unparsable_run_record_holds_nothing_open() -> None:
    bench = Bench()
    bench.files.texts[run_file(matrix_request(bench, moment()))] = word()
    assert bench.matrix_open() is False


def test_control_no_matrix_request_holds_nothing_open() -> None:
    assert Bench().matrix_open() is False


def test_must_judge_only_the_newest_matrix_request() -> None:
    bench = Bench()
    older_at = moment()
    older = matrix_request(bench, older_at)
    matrix_request(bench, older_at + timedelta(seconds=generated.number()))
    bench.files.texts[older] = word()
    assert bench.matrix_open() is False


def test_must_cover_an_open_repo_whose_checkout_a_live_gate_runs_in() -> None:
    bench = Bench()
    repo, checkout = word(), folder(word())
    bench.open_repo(repo)
    bench.cadence.recorded[repo] = [checkout]
    gate_launch(bench, checkout)
    assert bench.covers() is True


def test_control_a_live_gate_in_another_checkout_covers_nothing() -> None:
    bench = Bench()
    repo = word()
    bench.open_repo(repo)
    bench.cadence.recorded[repo] = [folder(word())]
    gate_launch(bench, folder(word()))
    assert bench.covers() is False


def test_must_read_a_relative_gate_path_from_the_working_folder() -> None:
    bench = Bench()
    repo, relative = word(), word()
    bench.open_repo(repo)
    bench.cadence.recorded[repo] = [os.path.join(bench.files.working, relative)]
    gate_launch(bench, relative)
    assert bench.covers() is True


def test_must_cover_a_repo_with_no_recorded_checkout_at_its_workspace_folder() -> None:
    bench = Bench()
    repo = word()
    bench.open_repo(repo)
    gate_launch(bench, os.path.join(bench.workspace, repo))
    assert bench.covers() is True


def test_control_no_live_gate_covers_nothing() -> None:
    bench = Bench()
    bench.open_repo(word())
    assert bench.covers() is False


def test_control_an_unreadable_declaration_covers_nothing() -> None:
    bench = Bench()
    bench.cadence.unreadable = True
    gate_launch(bench, folder(word()))
    assert bench.covers() is False


def test_must_cover_a_declaration_with_every_item_done() -> None:
    bench = Bench()
    bench.cadence.work_product = ({word(): [(word(), True, None)]}, {})
    gate_launch(bench, folder(word()))
    assert bench.covers() is True


def test_must_see_its_own_gate_hold_the_slot() -> None:
    bench = Bench()
    bench.cadence.holder = slot_holder(bench.session)
    assert check.own_gate_holds_slot(bench.cadence, bench.transcript) is True


def test_control_no_holder_is_no_slot_of_its_own() -> None:
    bench = Bench()
    assert check.own_gate_holds_slot(bench.cadence, bench.transcript) is False


def test_control_no_transcript_holds_no_slot() -> None:
    bench = Bench()
    bench.cadence.holder = slot_holder(bench.session)
    assert check.own_gate_holds_slot(bench.cadence, handle.EMPTY) is False
