import os

from harness.hooks import master_session
from harness.hooks import stop_check as check
from harness.shared import session_home
from tests import picks
from tests.hooks.stop_bench import quiet
from tests.words import folder, phrase, word


def test_must_refuse_a_session_with_no_record() -> None:
    refusal = picks.first(check.every_refusal(quiet(no_record=True)))
    assert refusal == (check.refused(check.NO_RECORD_STOP_REASON), check.NO_RECORD_TAG)


def test_control_a_session_with_a_record_is_not_refused() -> None:
    assert check.every_refusal(quiet(no_record=False)) == []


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
