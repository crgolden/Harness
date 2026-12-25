import dataclasses
import functools
import itertools
import os
from typing import Any

from harness.hooks import master_session
from harness.hooks import stop_check as check
from harness.shared import env_names, exit_codes, plain_words
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeRun, dropped, fake_adapters
from tests.hooks.stop_bench import FakeCadence, Raising, Recorder, open_item
from tests.words import folder, line, word

COMMA = ","
QUOTE = '"'
MASTER = {master_session.MASTER_SESSION_VARIABLE: master_session.SET}
WAKE = {master_session.MASTER_WAKE_VARIABLE: master_session.SET}
POKE = {master_session.POKE_VARIABLE: master_session.SET}


@dataclasses.dataclass
class Bench:
    declaration: Recorder
    scheduled: Recorder
    errors: list[BaseException]
    workspace: str
    idles: check.Idles


def bench(declaration: tuple[str, str] | None = None, scheduled: bool = True) -> Bench:
    declaration_check, schedule_check = Recorder(declaration), Recorder(scheduled)
    errors: list[BaseException] = []
    workspace = folder(word())
    idles = check.Idles(
        cadence_module=FakeCadence,
        declaration_problem=declaration_check,
        wake_task_scheduled=schedule_check,
        workspace_root=lambda: workspace,
        record=errors.append,
    )
    return Bench(declaration_check, schedule_check, errors, workspace, idles)


def replaced(found: Bench, **checks: Any) -> Bench:
    return dataclasses.replace(found, idles=dataclasses.replace(found.idles, **checks))


def idle_line(*words: str) -> str:
    return check.IDLE_TOKEN + plain_words.SPACE + line(*words)


def message(*lines: str) -> str:
    return os.linesep.join(lines)


def fenced(text: str) -> str:
    return message(plain_words.FENCE, text, plain_words.FENCE)


def idle(text: str, found: Bench, environ: dict[str, str] | None = None, **options: Any) -> bool:
    return check.master_idle(
        text, handle.named(folder(word())), environ=MASTER if environ is None else environ, idles=found.idles, **options
    )


def test_must_earn_an_idle_stop_for_the_master_with_its_work_closed_and_its_wake_scheduled() -> None:
    assert idle(idle_line(word()), bench()) is True


def test_control_an_idle_from_another_session_earns_nothing() -> None:
    assert idle(idle_line(word()), bench(), environ={}) is False


def test_control_an_idle_from_a_master_variable_not_set_earns_nothing() -> None:
    assert idle(idle_line(word()), bench(), environ={master_session.MASTER_SESSION_VARIABLE: word()}) is False


def test_control_an_idle_with_the_wake_unscheduled_earns_nothing() -> None:
    assert idle(idle_line(word()), bench(scheduled=False)) is False


def test_must_refuse_an_idle_while_the_declaration_is_open() -> None:
    assert idle(idle_line(word()), bench(declaration=open_item())) is False


def test_control_an_open_declaration_never_asks_the_wake_task() -> None:
    found = bench(declaration=open_item())
    idle(idle_line(word()), found)
    assert found.scheduled.asked is False


def test_control_an_idle_token_mid_line_earns_nothing() -> None:
    assert idle(line(word(), check.IDLE_TOKEN, word()), bench()) is False


def test_control_a_fenced_idle_line_earns_nothing() -> None:
    assert idle(fenced(idle_line(word())), bench()) is False


def test_control_an_idle_with_no_transcript_earns_nothing() -> None:
    assert check.master_idle(idle_line(word()), handle.EMPTY, environ=MASTER, idles=bench().idles) is False


def test_must_read_an_idle_line_after_prose() -> None:
    assert idle(message(line(word()), idle_line(word())), bench()) is True


def test_must_judge_the_declaration_at_the_workspace_the_idles_name() -> None:
    found = bench()
    idle(idle_line(word()), found)
    assert picks.last(found.declaration.args) == found.workspace


def test_must_judge_the_declaration_at_the_workspace_the_caller_names() -> None:
    found, workspace = bench(), folder(word())
    idle(idle_line(word()), found, workspace=workspace)
    assert picks.last(found.declaration.args) == workspace


def test_control_an_idle_with_no_cadence_hook_earns_nothing() -> None:
    assert idle(idle_line(word()), replaced(bench(), cadence_module=lambda: None)) is False


def test_must_record_a_check_that_raised_and_earn_nothing() -> None:
    raising = Raising()
    found = replaced(bench(), wake_task_scheduled=raising)
    assert (idle(idle_line(word()), found), [str(error) for error in found.errors]) == (False, [raising.message])


def test_must_send_the_wake_through_the_message_this_turn() -> None:
    assert check.master_wake_sent(True, environ=WAKE) is True


def test_control_a_wake_with_no_message_earns_nothing() -> None:
    assert check.master_wake_sent(False, environ=WAKE) is False


def test_control_a_message_from_no_wake_process_earns_nothing() -> None:
    assert check.master_wake_sent(True, environ={}) is False


def test_must_send_the_poke_through_the_message_this_turn() -> None:
    assert check.poke_sent(True, environ=POKE) is True


def test_control_a_poke_with_no_message_earns_nothing() -> None:
    assert check.poke_sent(False, environ=POKE) is False


def test_control_a_poke_marker_other_than_set_earns_nothing() -> None:
    assert check.poke_sent(True, environ={master_session.POKE_VARIABLE: word()}) is False


def task_row(next_run: str, status: str) -> str:
    columns = [word() for _ in range(check.NEXT_RUN_COLUMN + check.STATUS_COLUMN + generated.count())]
    columns[check.NEXT_RUN_COLUMN], columns[check.STATUS_COLUMN] = next_run, status
    return COMMA.join(QUOTE + column + QUOTE for column in columns)


def query(returncode: int | None, stdout: str) -> Recorder:
    return Recorder(FakeRun(returncode, stdout, word()))


TASK = word()


def scheduled(runner: Recorder) -> bool:
    return check.wake_task_scheduled(runner=runner, record=dropped, task=TASK)


def test_must_read_a_ready_task_with_a_next_run_as_scheduled() -> None:
    assert scheduled(query(exit_codes.SUCCEEDED, task_row(word(), word()))) is True


def test_must_ask_schtasks_for_the_wake_task_verbosely_as_csv() -> None:
    runner = query(exit_codes.SUCCEEDED, task_row(word(), word()))
    scheduled(runner)
    assert runner.args == (check.wake_task_query(TASK),)


def test_must_name_the_configured_task_in_the_query() -> None:
    query_words = check.wake_task_query(TASK)
    assert (check.TASK_NAME_OPTION, TASK) in itertools.pairwise(query_words)


def test_control_no_configured_wake_task_is_unscheduled_and_asks_nothing() -> None:
    runner = query(exit_codes.SUCCEEDED, task_row(word(), word()))
    assert (check.wake_task_scheduled(runner=runner, record=dropped, task=None), runner.calls) == (False, [])


def test_control_a_task_with_no_next_run_is_unscheduled() -> None:
    assert scheduled(query(exit_codes.SUCCEEDED, task_row(check.NO_NEXT_RUN, word()))) is False


def test_control_a_task_with_a_blank_next_run_is_unscheduled() -> None:
    assert scheduled(query(exit_codes.SUCCEEDED, task_row(generated.blank(), word()))) is False


def test_control_a_disabled_task_is_unscheduled() -> None:
    assert scheduled(query(exit_codes.SUCCEEDED, task_row(word(), check.DISABLED.upper()))) is False


def test_control_a_task_never_registered_is_unscheduled() -> None:
    assert scheduled(query(exit_codes.FAILED, word())) is False


def test_control_a_row_short_of_the_status_column_is_unscheduled() -> None:
    short = COMMA.join(QUOTE + word() + QUOTE for _ in range(check.STATUS_COLUMN))
    assert scheduled(query(exit_codes.SUCCEEDED, short)) is False


def test_must_record_a_query_that_cannot_start_and_read_it_unscheduled() -> None:
    errors: list[BaseException] = []
    said = word()
    runner = Recorder(FakeRun(None, None, said))
    assert (check.wake_task_scheduled(runner=runner, record=errors.append, task=TASK), [str(e) for e in errors]) == (
        False,
        [said],
    )


def test_must_query_the_configured_wake_task_through_the_handed_runner_in_the_live_bundle() -> None:
    task = word()
    adapters = fake_adapters(environ={env_names.HARNESS_MASTER_WAKE_TASK: task})
    scheduled = check.process_idles(adapters).wake_task_scheduled
    assert isinstance(scheduled, functools.partial)
    assert (scheduled.func, scheduled.args) == (check.wake_task_scheduled, (adapters.run, adapters.record, task))
