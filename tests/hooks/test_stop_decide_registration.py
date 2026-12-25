import os

from harness.hooks import coordination, master_session
from harness.hooks import stop_check as check
from harness.shared import session_home
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles
from tests.hooks.stop_bench import quiet
from tests.words import folder, phrase, word


def held(signal: str | None, board: coordination.Board | None = None) -> tuple[str | None, str | None]:
    return check.registration_hold(signal, handle.named(folder()), word(), folder(), board or unconfigured())


def unconfigured() -> coordination.Board:
    return coordination.Board(
        files=FakeFiles(),
        row_writes=lambda *_: [],
        calls=lambda *_: [],
        unprompted=lambda *_: False,
        machine=word(),
        url=None,
    )


def test_must_hold_no_registration_against_the_operator_s_grant() -> None:
    assert held(check.GRANT_SIGNAL) == (None, None)


def test_must_hold_no_registration_against_a_stop_with_no_text() -> None:
    assert held(check.NO_TEXT_SIGNAL) == (None, None)


def test_must_hold_no_registration_against_a_messenger_s_stop() -> None:
    assert held(check.POKE_SIGNAL) == (None, None)


def test_must_hold_no_registration_against_a_refusal() -> None:
    assert held(check.REFUSAL_PREFIX + word()) == (None, None)


def test_must_hold_no_registration_while_no_board_is_configured() -> None:
    assert held(check.QUESTION_SIGNAL, unconfigured()) == (None, None)


def test_must_refuse_an_unregistered_session_naming_the_problem() -> None:
    problem = phrase()
    reason, tag = picks.first(check.every_refusal(quiet(unregistered=True, unregistered_problem=problem)))
    assert (tag, problem in reason) == (check.UNREGISTERED_TAG, True)


def test_must_refuse_an_unconsented_session_naming_the_problem() -> None:
    problem = phrase()
    reason, tag = picks.first(check.every_refusal(quiet(unconsented=True, unconsented_problem=problem)))
    assert (tag, problem in reason) == (check.UNCONSENTED_TAG, True)


def test_must_refuse_an_ask_it_could_not_record_naming_the_path() -> None:
    path = os.path.join(folder(), word() + session_home.QUESTION_SUFFIX)
    reason, tag = check.refusal_reason(quiet(), path)
    assert (tag, path in reason) == (check.PENDING_UNSAVED_TAG, True)


def test_must_read_a_stop_naming_the_unrecorded_path_as_naming_it() -> None:
    path = os.path.join(folder(), word())
    assert check.names_unsaved_path(phrase() + " " + path, path) is True


def test_control_a_stop_not_naming_the_unrecorded_path_names_nothing() -> None:
    assert check.names_unsaved_path(phrase(), os.path.join(folder(), word())) is False


def test_must_read_a_poke_process_that_messaged_as_a_poke() -> None:
    assert check.poke_sent(True, environ={master_session.POKE_VARIABLE: master_session.SET}) is True


def test_control_a_process_with_no_poke_marker_sends_no_poke() -> None:
    assert check.poke_sent(True, environ={}) is False


def test_control_a_poke_process_that_messaged_nobody_sends_no_poke() -> None:
    assert check.poke_sent(False, environ={master_session.POKE_VARIABLE: master_session.SET}) is False
