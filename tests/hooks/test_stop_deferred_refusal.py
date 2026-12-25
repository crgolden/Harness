import json
import os

from harness.hooks import stop_check as check
from harness.testing import generated
from tests.fakes import FakeFiles
from tests.words import word


class RefusingWrites(FakeFiles):
    def write_text(self, path: str, text: str) -> None:
        raise PermissionError(path)


class Desk:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.root = os.path.join(self.files.temp, word())
        self.session = generated.session_id()
        self.marker = word()
        self.notice = generated.text()
        self.errors: list[BaseException] = []

    def defer(self) -> None:
        check.defer_refusal(self.root, self.session, self.marker, self.notice, self.files, self.errors.append)

    def take(self, marker: str | None) -> str | None:
        return check.take_deferred_refusal(self.root, self.session, marker, self.files)


def test_must_hand_back_a_deferred_refusal_under_the_same_operator_message() -> None:
    desk = Desk()
    desk.defer()
    assert desk.take(desk.marker) == desk.notice


def test_must_hand_back_a_deferred_refusal_once() -> None:
    desk = Desk()
    desk.defer()
    desk.take(desk.marker)
    assert desk.take(desk.marker) is None


def test_control_a_refusal_deferred_under_another_operator_message_is_dropped() -> None:
    desk = Desk()
    desk.defer()
    assert (desk.take(word()), desk.files.exists(check.deferred_refusal_path(desk.root, desk.session))) == (None, False)


def test_must_record_a_deferred_refusal_that_could_not_be_kept() -> None:
    desk = Desk()
    desk.files = RefusingWrites()
    desk.defer()
    assert [type(error) for error in desk.errors] == [PermissionError]


def test_control_no_deferred_refusal_hands_back_nothing() -> None:
    assert Desk().take(word()) is None


def test_control_a_deferred_refusal_that_is_no_json_hands_back_nothing() -> None:
    desk = Desk()
    desk.files.write_text(check.deferred_refusal_path(desk.root, desk.session), word())
    assert desk.take(desk.marker) is None


def test_control_a_deferred_refusal_with_no_notice_hands_back_nothing() -> None:
    desk = Desk()
    kept = json.dumps({check.DEFERRED_MARKER: desk.marker})
    desk.files.write_text(check.deferred_refusal_path(desk.root, desk.session), kept)
    assert desk.take(desk.marker) is None


def test_must_cut_an_errors_text_at_its_width() -> None:
    kept = generated.lowercase_token(check.ERROR_WIDTH)
    summary = check.error_summary(LookupError(kept + word()))
    assert summary == LookupError.__name__ + check.ERROR_JOIN + kept
