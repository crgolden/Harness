import os
from typing import Any

from harness.hooks import stop_check as check
from harness.testing import generated
from tests import picks
from tests.fakes import bound, fake_adapters
from tests.hooks.stop_bench import Raising, Recorder
from tests.words import folder, line, word


class Origin:
    def __init__(self) -> None:
        self.sha, self.moment = generated.hex_token(), generated.number()
        self.head: tuple[str, Any, str] | None = (self.sha, self.moment, word())
        self.landed_answer = False
        self.landed_asked: list[tuple[str, str]] = []

    def origin_head(self, checkout: str) -> tuple[str, Any, str] | None:
        return self.head

    def parse_timestamp(self, value: Any) -> Any:
        return value

    def landed(self, checkout: str, sha: str) -> bool:
        self.landed_asked.append((checkout, sha))
        return self.landed_answer


class Bench:
    def __init__(self) -> None:
        self.origin = Origin()
        self.repo, self.workspace, self.session = word(), folder(word()), generated.session_id()
        self.checkout = os.path.join(self.workspace, self.repo)
        self.text = line(word(), self.checkout)
        self.green: dict[str, Any] = {
            check.VERDICT: check.PASSED,
            check.SESSION: generated.session_id(),
            check.COMPLETEDAT: self.origin.moment + generated.number(),
        }
        self.reader: Any = Recorder(self.green)
        self.errors: list[BaseException] = []

    @property
    def greens(self) -> check.PeerGreens:
        return check.PeerGreens(peer_green_record=self.reader, record=self.errors.append)

    def held(self) -> bool:
        return check.held_by_a_peer_green(
            self.origin, self.repo, self.workspace, self.session, self.text, greens=self.greens
        )


def test_must_hold_the_main_checkout_for_a_peer_green_newer_than_origin_and_not_landed() -> None:
    assert Bench().held() is True


def test_must_read_the_record_of_the_repo_at_its_main_checkout() -> None:
    bench = Bench()
    bench.held()
    assert bench.reader.args == (bench.repo, bench.checkout)


def test_must_ask_whether_the_checkout_landed_origins_head() -> None:
    bench = Bench()
    bench.held()
    assert bench.origin.landed_asked == [(bench.checkout, bench.origin.sha)]


def test_control_an_ask_naming_another_checkout_holds_nothing_and_reads_no_record() -> None:
    bench = Bench()
    bench.text = line(word(), folder(word()))
    assert (bench.held(), bench.reader.asked) == (False, False)


def test_control_this_sessions_own_green_holds_nothing() -> None:
    bench = Bench()
    bench.green[check.SESSION] = bench.session
    assert bench.held() is False


def test_control_a_record_that_did_not_pass_holds_nothing() -> None:
    bench = Bench()
    bench.green[check.VERDICT] = word()
    assert bench.held() is False


def test_control_a_record_that_is_no_mapping_holds_nothing() -> None:
    bench = Bench()
    bench.reader.answer = word()
    assert bench.held() is False


def test_control_a_green_completed_at_origins_head_holds_nothing() -> None:
    bench = Bench()
    bench.green[check.COMPLETEDAT] = bench.origin.moment
    assert bench.held() is False


def test_control_a_green_older_than_origins_head_holds_nothing() -> None:
    bench = Bench()
    bench.green[check.COMPLETEDAT] = bench.origin.moment - generated.number()
    assert bench.held() is False


def test_control_a_green_with_no_completion_time_holds_nothing() -> None:
    bench = Bench()
    del bench.green[check.COMPLETEDAT]
    assert bench.held() is False


def test_control_an_unreadable_origin_holds_nothing() -> None:
    bench = Bench()
    bench.origin.head = None
    assert bench.held() is False


def test_control_an_origin_head_with_no_time_holds_nothing() -> None:
    bench = Bench()
    bench.origin.head = (bench.origin.sha, None, word())
    assert bench.held() is False


def test_control_a_change_already_landed_holds_nothing() -> None:
    bench = Bench()
    bench.origin.landed_answer = True
    assert bench.held() is False


def test_must_record_a_record_read_that_raised_and_hold_nothing() -> None:
    bench, raising = Bench(), Raising()
    bench.reader = raising
    assert (bench.held(), str(picks.first(bench.errors))) == (False, raising.message)


def test_must_build_the_live_bundle_from_the_module_reader() -> None:
    adapters = fake_adapters()
    reader = check.process_peer_greens(adapters).peer_green_record
    assert bound(reader) == (check.peer_green_record, dict(adapters=adapters))
