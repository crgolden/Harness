import dataclasses

from harness.shared import process_liveness
from harness.testing import generated


@dataclasses.dataclass(frozen=True)
class State:
    opened: bool = True
    access_denied: bool = False
    created: int | None = None
    active: bool = True


def test_must_run_a_process_whose_opening_is_refused_as_access_denied() -> None:
    assert process_liveness.runs(State(opened=False, access_denied=True), None) is True


def test_control_a_process_that_cannot_be_opened_otherwise_does_not_run() -> None:
    assert process_liveness.runs(State(opened=False), None) is False


def test_must_not_run_a_reused_pid() -> None:
    created = generated.number()
    assert process_liveness.runs(State(created=created + generated.number()), str(created)) is False


def test_control_the_recorded_process_runs() -> None:
    created = generated.number()
    assert process_liveness.runs(State(created=created), str(created)) is True


def test_control_an_unread_creation_time_decides_nothing() -> None:
    assert process_liveness.runs(State(), str(generated.number())) is True


def test_control_no_recorded_start_decides_nothing() -> None:
    assert process_liveness.runs(State(created=generated.number()), None) is True


def test_must_not_run_an_exited_process() -> None:
    assert process_liveness.runs(State(active=False), None) is False
