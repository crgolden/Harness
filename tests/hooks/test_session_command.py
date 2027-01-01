import json
from collections.abc import Callable
from typing import Any

import pytest

from harness.hooks import caretaker_run, session_command, session_states
from harness.shared import exit_codes
from harness.testing import generated
from tests import picks
from tests.hooks.caretaker_bench import Bench, Script, nothing, printed
from tests.words import word

type Row = dict[str, Any]


class Worker:
    def __init__(self, code: int | None) -> None:
        self.code = code

    def poll(self) -> int | None:
        return self.code


class Office(Bench):
    def __init__(self) -> None:
        super().__init__()
        self.id = generated.session_id()
        self.text = generated.text()
        self.events: list[Row] = []
        self.worker: Worker | None = Worker(None)
        self.on_start: Script = nothing
        self.on_pause: Script = nothing
        self.end: Callable[[int], str | None] = self.end_process

    def begin(self, event: str) -> Worker | None:
        self.events.append(json.loads(event))
        self.on_start()
        return self.worker

    def wait_a_moment(self) -> None:
        self.on_pause()

    def end_process(self, pid: int) -> None:
        del self.processes[pid]

    def works_through(self) -> None:
        caretaker_run.kept_outcome(picks.last(self.events), self.place)
        self.worker = Worker(exit_codes.SUCCEEDED)

    def carry_out(self, action: str) -> Row:
        desk = session_command.Desk(self.adapters, self.begin, self.end, self.wait_a_moment)
        request = {
            session_command.ID: self.id,
            session_command.SESSION_ID: self.session,
            session_command.ACTION: action,
            session_command.MESSAGE: self.text,
        }
        return session_command.carried_out(request, desk)


def refused(detail: str) -> Row:
    return {session_command.OUTCOME: session_command.REFUSED, session_command.DETAIL: detail}


DONE = {session_command.OUTCOME: session_command.DONE, session_command.DETAIL: None}


def test_must_answer_as_soon_as_the_started_session_is_open() -> None:
    office = Office()
    office.on_pause = office.run_here
    assert office.carry_out(session_command.START) == DONE


def test_must_give_a_started_session_the_operators_message_as_its_goal() -> None:
    office = Office()
    office.on_start = office.works_through
    office.carry_out(session_command.START)
    assert office.started_run.prompt == caretaker_run.GOAL_COMMAND + office.text


def test_must_resume_with_the_message_though_a_question_was_deferred() -> None:
    office = Office()
    office.during = office.defer
    office.outcome()
    office.said({})
    office.during, office.ran, office.on_start = office.finish_items, printed(), office.works_through
    found = office.carry_out(session_command.RESUME)
    assert (found, office.text in str(office.started_run.prompt)) == (DONE, True)


def test_must_say_why_a_run_ended_before_its_session_opened() -> None:
    office, said = Office(), generated.text()
    office.ran, office.on_start = printed(said=said, failed=True), office.works_through
    assert office.carry_out(session_command.START) == refused(said)


def test_must_not_read_an_earlier_runs_end_as_this_ones() -> None:
    office = Office()
    office.during = office.finish_items
    caretaker_run.kept_outcome(office.request(), office.place)
    office.worker = Worker(exit_codes.FAILED)
    assert office.carry_out(session_command.START) == refused(session_command.ENDED_AT_ONCE)


def test_must_say_the_run_could_not_be_started() -> None:
    office = Office()
    office.worker = None
    assert office.carry_out(session_command.START) == refused(session_command.NOT_STARTED)


@pytest.mark.parametrize("action", [session_command.START, session_command.RESUME])
def test_must_never_run_a_session_that_is_still_open(action: str) -> None:
    office = Office()
    office.said({})
    office.run_here()
    assert (office.carry_out(action), office.events) == (refused(session_command.STILL_OPEN), [])


def test_must_not_resume_a_session_this_machine_never_ran() -> None:
    office = Office()
    assert (office.carry_out(session_command.RESUME), office.events) == (refused(session_command.NEVER_RAN), [])


def test_must_not_start_a_session_that_has_run() -> None:
    office = Office()
    office.said({})
    assert (office.carry_out(session_command.START), office.events) == (refused(session_command.ALREADY_RAN), [])


def test_must_end_the_process_of_a_running_session() -> None:
    office = Office()
    office.run_here()
    found = office.carry_out(session_command.STOP)
    assert (found, session_states.running_pids(office.session, office.adapters)) == (DONE, [])


def test_must_say_a_process_could_not_be_ended() -> None:
    office, failure = Office(), generated.text()
    office.run_here()
    office.end = lambda _: failure
    detail = str(office.carry_out(session_command.STOP)[session_command.DETAIL])
    assert (session_command.STILL_RUNS in detail, failure in detail) == (True, True)


def test_control_a_session_that_is_not_running_is_not_stopped() -> None:
    assert Office().carry_out(session_command.STOP) == refused(session_command.NOT_RUNNING)


def test_control_an_action_off_the_list_does_nothing() -> None:
    office, action = Office(), word()
    assert (office.carry_out(action), office.events) == (refused(session_command.NO_ACTION.format(action)), [])


def test_control_a_name_that_is_no_session_id_does_nothing() -> None:
    office = Office()
    office.session = word()
    found = office.carry_out(session_command.START)
    assert (found, office.events) == (refused(session_command.NO_SESSION.format(office.session)), [])
