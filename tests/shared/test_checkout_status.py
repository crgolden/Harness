import functools
import os
from collections.abc import Callable

import pytest

from harness.shared import checkout_status, exit_codes, plain_words
from harness.testing import generated
from tests.fakes import FakeRun
from tests.words import folder, status_entry, status_printed, word


class Asks:
    def __init__(self) -> None:
        self.checkouts: list[str] = []

    def status(self, checkout: str) -> FakeRun:
        self.checkouts.append(checkout)
        return FakeRun(exit_codes.SUCCEEDED, status_printed(word()))


def succeeded(printed: str) -> FakeRun:
    return FakeRun(exit_codes.SUCCEEDED, printed)


@pytest.mark.parametrize("kind", sorted(checkout_status.FIELDS_BEFORE_PATH))
def test_must_read_the_whole_path_after_the_fields_of_each_entry_kind(kind: str) -> None:
    path = plain_words.SPACE.join((word(), word()))
    fields = [word() for _ in range(checkout_status.FIELDS_BEFORE_PATH[kind] - len([kind]))]
    assert checkout_status.entry_path(plain_words.SPACE.join((kind, *fields, path))) == path


def test_control_an_entry_of_a_kind_it_does_not_know_names_no_path() -> None:
    assert checkout_status.entry_path(plain_words.SPACE.join((word(), word()))) is None


def test_must_list_every_changed_path_and_no_header() -> None:
    first, second = word(), word()
    printed = checkout_status.COMMIT_HEADER + generated.commit_sha() + checkout_status.SEPARATOR
    assert checkout_status.changed_paths(succeeded(printed + status_printed(first, second))) == [first, second]


def test_control_a_status_git_could_not_answer_lists_none() -> None:
    assert checkout_status.changed_paths(FakeRun(exit_codes.FAILED, status_printed(word()))) is None


def test_must_tell_the_commit_header_from_the_other_headers_and_the_entries() -> None:
    commit, other = checkout_status.COMMIT_HEADER + generated.commit_sha(), checkout_status.HEADER + word()
    entry = status_entry(word())
    printed = checkout_status.SEPARATOR.join((commit, other, entry))
    assert (checkout_status.commits(printed), checkout_status.entries(printed)) == ([commit], [entry])


def test_must_read_one_status_for_a_checkout_however_it_is_spelled_while_a_decision_is_open() -> None:
    asks, parent, name = Asks(), folder(word()), word()
    checkout, respelled = os.path.join(parent, name), os.path.join(parent, word(), os.pardir, name)
    checkout_status.begin_decision()
    first = checkout_status.read(checkout, asks.status)
    again = checkout_status.read(respelled, asks.status)
    assert (again, asks.checkouts) == (first, [checkout])


def test_must_ask_only_for_the_checkouts_the_decision_has_not_read() -> None:
    asks, held, unread = Asks(), folder(word()), folder(word())
    checkout_status.begin_decision()
    checkout_status.read(held, asks.status)
    found = checkout_status.read_all([held, unread], asks.status)
    assert (list(found), asks.checkouts) == ([held, unread], [held, unread])


def test_must_read_a_checkout_afresh_and_hand_that_reading_to_the_rest_of_the_decision() -> None:
    asks, checkout = Asks(), folder(word())
    checkout_status.begin_decision()
    checkout_status.read(checkout, asks.status)
    fresh = checkout_status.read_afresh(checkout, asks.status)
    assert (checkout_status.read(checkout, asks.status), asks.checkouts) == (fresh, [checkout, checkout])


def begun_ahead(asks: Asks, checkout: str, stamp: str) -> None:
    checkout_status.begin_decision()
    checkout_status.read_ahead([checkout], asks.status, lambda _: stamp)


def planned(asks: Asks, checkout: str) -> None:
    checkout_status.begin_decision()
    checkout_status.plan_ahead([checkout], asks.status, lambda _: word())


def test_control_a_decision_that_asks_for_no_status_starts_none_it_planned() -> None:
    asks = Asks()
    planned(asks, folder(word()))
    checkout_status.read_all([], asks.status)
    checkout_status.finish_ahead()
    assert asks.checkouts == []


def test_must_start_every_planned_status_with_the_first_one_asked() -> None:
    asks, ahead, asked = Asks(), folder(word()), folder(word())
    planned(asks, ahead)
    checkout_status.read(asked, asks.status)
    checkout_status.finish_ahead()
    assert sorted(asks.checkouts) == sorted([ahead, asked])


def test_must_ask_a_planned_checkout_once_when_it_is_the_first_one_asked() -> None:
    asks, checkout = Asks(), folder(word())
    planned(asks, checkout)
    checkout_status.read(checkout, asks.status)
    checkout_status.read_all([checkout, folder(word())], asks.status)
    assert asks.checkouts.count(checkout) == len([checkout])


def test_must_wait_for_a_status_read_ahead_that_no_check_asked_for() -> None:
    asks, checkout = Asks(), folder(word())
    checkout_status.begin_decision()
    checkout_status.AHEAD[checkout] = checkout_status.Ahead(word(), functools.partial(asks.status, checkout))
    checkout_status.finish_ahead()
    assert asks.checkouts == [checkout]


@pytest.mark.parametrize("closing", [checkout_status.begin_decision, checkout_status.end_decision])
def test_control_the_next_decision_or_none_starts_nothing_the_last_one_planned(closing: Callable[[], None]) -> None:
    asks, ahead, asked = Asks(), folder(word()), folder(word())
    planned(asks, ahead)
    closing()
    checkout_status.read(asked, asks.status)
    assert asks.checkouts == [asked]


def test_must_answer_a_checkout_read_ahead_with_no_other_status() -> None:
    asks, checkout = Asks(), folder(word())
    begun_ahead(asks, checkout, word())
    checkout_status.read_all([checkout], asks.status)
    assert asks.checkouts == [checkout]


def test_must_take_the_stamp_of_a_checkout_before_its_status_is_asked() -> None:
    asks, checkout = Asks(), folder(word())
    checkout_status.begin_decision()
    checkout_status.read_ahead([checkout], asks.status, lambda _: tuple(asks.checkouts))
    checkout_status.read(checkout, asks.status)
    assert (checkout_status.stamp_ahead(checkout), asks.checkouts) == ((), [checkout])


def started_early(asks: Asks, checkout: str, stamp: str) -> None:
    checkout_status.end_decision()
    checkout_status.start_early([checkout], asks.status, lambda _: stamp)


def test_must_answer_a_status_started_before_the_decision_with_no_other_status() -> None:
    asks, checkout, stamp = Asks(), folder(word()), word()
    started_early(asks, checkout, stamp)
    checkout_status.begin_decision()
    checkout_status.read(checkout, asks.status)
    assert (checkout_status.stamp_ahead(checkout), asks.checkouts) == (stamp, [checkout])


def test_must_keep_a_status_started_early_when_each_reader_opens_the_decision() -> None:
    asks, checkout = Asks(), folder(word())
    started_early(asks, checkout, word())
    checkout_status.begin_decision()
    checkout_status.begin_decision()
    checkout_status.read(checkout, asks.status)
    assert asks.checkouts == [checkout]


def test_must_not_plan_a_second_status_for_one_started_before_the_decision() -> None:
    asks, checkout = Asks(), folder(word())
    started_early(asks, checkout, word())
    planned(asks, checkout)
    checkout_status.read(checkout, asks.status)
    assert asks.checkouts == [checkout]


def test_control_the_next_decision_reads_again_a_checkout_started_before_the_last_one() -> None:
    asks, checkout = Asks(), folder(word())
    started_early(asks, checkout, word())
    checkout_status.begin_decision()
    checkout_status.finish_ahead()
    checkout_status.end_decision()
    checkout_status.begin_decision()
    checkout_status.read(checkout, asks.status)
    assert asks.checkouts == [checkout, checkout]


@pytest.mark.parametrize("before", [checkout_status.begin_decision, checkout_status.finish_ahead])
def test_must_hand_out_a_status_started_early_whether_or_not_the_decision_has_opened(
    before: Callable[[], None],
) -> None:
    asks, checkout = Asks(), folder(word())
    started_early(asks, checkout, word())
    before()
    status = checkout_status.status_ahead(checkout)
    assert status is not None
    status()
    assert asks.checkouts == [checkout]


def test_control_a_checkout_nothing_started_has_no_status_ahead() -> None:
    started_early(Asks(), folder(word()), word())
    assert checkout_status.status_ahead(folder(word())) is None


def test_control_a_checkout_not_read_ahead_has_no_stamp() -> None:
    begun_ahead(Asks(), folder(word()), word())
    assert checkout_status.stamp_ahead(folder(word())) is None


def test_must_list_only_the_checkouts_the_decision_asked_for() -> None:
    asks, ahead, asked = Asks(), folder(word()), folder(word())
    begun_ahead(asks, ahead, word())
    checkout_status.read(asked, asks.status)
    assert checkout_status.read_checkouts() == [checkout_status.checkout_key(asked)]


def read_and_left_unplanned(checkout: str) -> None:
    checkout_status.begin_decision()
    checkout_status.leave_unplanned([checkout])
    checkout_status.read(checkout, Asks().status)


def test_must_leave_out_of_the_list_a_checkout_the_next_stop_must_not_plan() -> None:
    read_and_left_unplanned(folder(word()))
    assert checkout_status.read_checkouts() == []


def test_control_the_next_decision_lists_a_checkout_the_last_one_left_unplanned() -> None:
    checkout = folder(word())
    read_and_left_unplanned(checkout)
    checkout_status.begin_decision()
    checkout_status.read(checkout, Asks().status)
    assert checkout_status.read_checkouts() == [checkout_status.checkout_key(checkout)]


def test_control_no_open_decision_lists_no_checkout() -> None:
    checkout_status.read(folder(word()), Asks().status)
    assert checkout_status.read_checkouts() == []


def test_must_read_a_checkout_read_ahead_afresh() -> None:
    asks, checkout = Asks(), folder(word())
    begun_ahead(asks, checkout, word())
    held = checkout_status.read(checkout, asks.status)
    fresh = checkout_status.read_afresh(checkout, asks.status)
    assert (fresh is held, asks.checkouts) == (False, [checkout, checkout])


@pytest.mark.parametrize("closing", [checkout_status.begin_decision, checkout_status.end_decision])
def test_control_the_next_decision_or_none_holds_nothing_read_ahead(closing: Callable[[], None]) -> None:
    checkout = folder(word())
    begun_ahead(Asks(), checkout, word())
    closing()
    assert checkout_status.stamp_ahead(checkout) is None


@pytest.mark.parametrize("closing", [checkout_status.begin_decision, checkout_status.end_decision])
def test_control_the_next_decision_or_none_reads_a_checkout_again(closing: Callable[[], None]) -> None:
    asks, checkout = Asks(), folder(word())
    checkout_status.begin_decision()
    checkout_status.read(checkout, asks.status)
    closing()
    checkout_status.read(checkout, asks.status)
    assert asks.checkouts == [checkout, checkout]
