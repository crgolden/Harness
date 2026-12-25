import dataclasses

from harness.shared import process_liveness, utc_marks
from harness.testing import generated


@dataclasses.dataclass(frozen=True)
class State:
    opened: bool = True
    access_denied: bool = False
    created: int | None = None
    active: bool = True
    began: float | None = None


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


def test_must_not_run_a_process_that_began_after_its_record_was_written() -> None:
    written = float(generated.number())
    later = written + process_liveness.START_RESOLUTION_SECONDS + generated.number()
    assert process_liveness.runs(State(began=later), None, written) is False


def test_control_a_process_begun_within_the_clocks_resolution_of_its_record_runs() -> None:
    written = float(generated.number())
    began = written + process_liveness.START_RESOLUTION_SECONDS
    assert process_liveness.runs(State(began=began), None, written) is True


def test_control_a_start_or_a_record_time_that_is_unread_decides_nothing() -> None:
    moment = float(generated.number())
    assert (
        process_liveness.runs(State(), None, moment),
        process_liveness.runs(State(began=moment), None),
    ) == (True, True)


def test_must_read_a_record_time_from_milliseconds() -> None:
    seconds = generated.number()
    assert process_liveness.written_at(seconds * utc_marks.MILLISECONDS_PER_SECOND) == seconds


def test_control_a_record_time_that_is_no_number_is_unread() -> None:
    assert process_liveness.written_at(generated.lowercase_token()) is None


def test_must_not_run_an_exited_process() -> None:
    assert process_liveness.runs(State(active=False), None) is False
