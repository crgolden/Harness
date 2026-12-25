from typing import Any

from harness.hooks import declaration_fields, parking_lot_fields
from harness.hooks import gate_cadence_check as check
from harness.shared import plain_words
from harness.testing import generated
from tests.hooks.cadence_bench import Bench
from tests.words import line, word


def parked_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number()) + check.QUESTION_SLUG_SEPARATOR + word()


def awaiting(entry: dict[str, Any]) -> dict[str, set[str]]:
    bench = Bench()
    path = bench.declaration_path(generated.session_id())
    bench.views[path] = {declaration_fields.REPOS: {generated.repo_name(): [entry]}}
    return check.pending_approvals(path, cadence=bench.cadence)


def entry(item: str, done: bool, pending: object) -> dict[str, Any]:
    return {declaration_fields.ITEM: item, declaration_fields.DONE: done, declaration_fields.PENDING: pending}


def test_must_await_the_approval_of_a_done_item_pending_on_a_parked_question() -> None:
    item = line(word(), word())
    assert list(awaiting(entry(plain_words.SPACE + item, True, parked_id())).values()) == [{item}]


def test_must_not_await_an_open_item_pending_on_a_question() -> None:
    assert list(awaiting(entry(word(), False, parked_id())).values()) == [set()]


def test_must_not_await_a_pending_that_names_no_parked_question() -> None:
    assert list(awaiting(entry(word(), True, line(word(), word()))).values()) == [set()]


def test_must_not_await_a_pending_that_is_no_text() -> None:
    assert list(awaiting(entry(word(), True, generated.number())).values()) == [set()]


def test_must_not_await_a_question_number_with_no_slug() -> None:
    pending = parking_lot_fields.QUESTION_LETTER + str(generated.number())
    assert list(awaiting(entry(word(), True, pending)).values()) == [set()]
