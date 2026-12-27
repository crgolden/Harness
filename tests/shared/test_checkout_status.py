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


@pytest.mark.parametrize("closing", [checkout_status.begin_decision, checkout_status.end_decision])
def test_control_the_next_decision_or_none_reads_a_checkout_again(closing: Callable[[], None]) -> None:
    asks, checkout = Asks(), folder(word())
    checkout_status.begin_decision()
    checkout_status.read(checkout, asks.status)
    closing()
    checkout_status.read(checkout, asks.status)
    assert asks.checkouts == [checkout, checkout]
