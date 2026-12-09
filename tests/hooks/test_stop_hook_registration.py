import os
from collections.abc import Callable, Sequence
from typing import Any

from harness.hooks import coordination
from harness.hooks import stop_check as gate
from harness.testing import generated
from tests.fakes import FakeFiles


class Desk:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.session = generated.session_id()
        self.state = os.path.join(self.files.temp, generated.lowercase_token())
        self.transcript = os.path.join(self.files.temp, generated.lowercase_token())
        self.url = generated.lowercase_token()
        self.machine = generated.lowercase_token()

    def fold(
        self,
        path: str,
        kind: str,
        needles: Sequence[bytes],
        initial: Callable[[], dict[str, Any]],
        step: coordination.Step,
    ) -> dict[str, Any]:
        return initial()

    def board(self) -> coordination.Board:
        return coordination.Board(files=self.files, fold=self.fold, machine=self.machine, url=self.url)

    def unconfigured(self) -> coordination.Board:
        return coordination.Board(files=self.files, fold=self.fold, machine=self.machine, url=None)

    def latch(self, suffix: str) -> None:
        self.files.write_text(coordination.latch_path(self.state, self.session, suffix), self.transcript)

    def hold(self, signal: str | None, board: coordination.Board) -> tuple[str | None, str | None]:
        return gate.registration_hold(signal, self.transcript, self.session, self.state, board)


def test_must_hold_an_unregistered_session_for_its_row_naming_the_board() -> None:
    desk = Desk()
    board = desk.board()
    expected = (coordination.unregistered_reason(desk.session, board), None)
    assert desk.hold(gate.BLOCKER_SIGNAL, board) == expected


def test_must_hold_a_question_from_an_unregistered_session() -> None:
    desk = Desk()
    board = desk.board()
    expected = (coordination.unregistered_reason(desk.session, board), None)
    assert desk.hold(gate.QUESTION_SIGNAL, board) == expected


def test_must_hold_an_unsignalled_stop_from_an_unregistered_session() -> None:
    desk = Desk()
    board = desk.board()
    expected = (coordination.unregistered_reason(desk.session, board), None)
    assert desk.hold(None, board) == expected


def test_must_hold_a_registered_session_for_consent() -> None:
    desk = Desk()
    desk.latch(coordination.REGISTERED_SUFFIX)
    board = desk.board()
    expected = (None, coordination.unconsented_reason(desk.session, board))
    assert desk.hold(gate.BLOCKER_SIGNAL, board) == expected


def test_control_a_registered_consented_session_is_not_held() -> None:
    desk = Desk()
    desk.latch(coordination.REGISTERED_SUFFIX)
    desk.latch(coordination.CONSENTED_SUFFIX)
    assert desk.hold(gate.BLOCKER_SIGNAL, desk.board()) == (None, None)


def test_control_no_board_configured_holds_no_session() -> None:
    desk = Desk()
    assert desk.hold(gate.BLOCKER_SIGNAL, desk.unconfigured()) == (None, None)


def test_control_the_grant_is_never_held() -> None:
    desk = Desk()
    assert desk.hold(gate.GRANT_SIGNAL, desk.board()) == (None, None)


def test_control_an_empty_reply_is_never_held() -> None:
    desk = Desk()
    assert desk.hold(gate.NO_TEXT_SIGNAL, desk.board()) == (None, None)


def test_control_a_refusal_is_never_held() -> None:
    desk = Desk()
    assert desk.hold(gate.REFUSAL_PREFIX + generated.lowercase_token(), desk.board()) == (None, None)


def test_control_a_poke_is_never_held() -> None:
    desk = Desk()
    assert desk.hold(gate.POKE_SIGNAL, desk.board()) == (None, None)


def test_control_a_master_wake_is_never_held() -> None:
    desk = Desk()
    assert desk.hold(gate.MASTER_WAKE_SIGNAL, desk.board()) == (None, None)
