from harness.hooks import master_session
from harness.hooks import stop_check as check
from tests.fakes import dropped
from tests.hooks.test_turn_origin import Bench, notification, tool_result, typed

MASTER = {master_session.MASTER_SESSION_VARIABLE: master_session.SET}


def held(records: list[dict[str, object]], environ: dict[str, str]) -> bool:
    bench = Bench()
    bench.write(records)
    return check.master_write_held(bench.transcript, environ, turns=bench.turns(), record=dropped)


def test_must_hold_the_masters_owed_page_write_in_a_notification_turn() -> None:
    assert held([typed(), notification(), tool_result()], MASTER) is True


def test_control_an_owed_page_write_in_a_typed_turn_is_not_held() -> None:
    assert held([notification(), typed()], MASTER) is False


def test_control_another_sessions_owed_page_write_is_not_held() -> None:
    assert held([notification()], {}) is False


def test_must_record_a_turn_read_that_raised_and_hold_nothing() -> None:
    errors: list[BaseException] = []
    held_write = check.master_write_held(Bench().transcript, MASTER, turns=None, record=errors.append)
    assert (held_write, [type(error) for error in errors]) == (False, [AttributeError])
