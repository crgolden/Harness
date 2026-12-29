import sys
import threading
from collections import deque

import pytest

from harness.shared import side_by_side
from harness.testing import generated


def asking_thread(_: str) -> threading.Thread:
    return threading.current_thread()


def test_must_answer_every_ask_in_the_order_asked() -> None:
    asked = [generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()]
    assert side_by_side.answers(str.upper, asked) == [each.upper() for each in asked]


def test_must_answer_two_asks_away_from_the_asking_thread() -> None:
    answering = side_by_side.answers(asking_thread, [generated.lowercase_token(), generated.lowercase_token()])
    assert threading.current_thread() not in answering


def test_must_answer_one_ask_in_the_asking_thread() -> None:
    assert side_by_side.answers(asking_thread, [generated.lowercase_token()]) == [threading.current_thread()]


def test_control_no_ask_has_no_answer() -> None:
    assert side_by_side.answers(asking_thread, []) == []


def test_must_hand_back_each_started_ask_s_answer_in_the_order_asked() -> None:
    asked = [generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()]
    assert [answer() for answer in side_by_side.started(str.upper, asked)] == [each.upper() for each in asked]


def test_must_start_even_one_ask_away_from_the_asking_thread() -> None:
    [answer] = side_by_side.started(asking_thread, [generated.lowercase_token()])
    assert answer() is not threading.current_thread()


def test_must_answer_more_asks_than_run_at_once() -> None:
    asked = [generated.lowercase_token() for _ in range(side_by_side.MOST_AT_ONCE + side_by_side.ONE_ASK)]
    assert side_by_side.answers(str.upper, asked) == [each.upper() for each in asked]


def test_must_raise_a_started_ask_s_failure_where_its_answer_is_read_and_still_answer_the_next() -> None:
    missing, held, answer = generated.lowercase_token(), generated.uppercase_token(), generated.lowercase_token()
    first, second = side_by_side.started({held: answer}.__getitem__, [missing, held])
    with pytest.raises(KeyError) as raised:
        first()
    assert (raised.value.args, second()) == ((missing,), answer)


def test_must_answer_the_next_waiting_ask_when_one_exits() -> None:
    held = generated.lowercase_token()
    leaving, answered = side_by_side.Answer[str](sys.exit), side_by_side.Answer(held.upper)
    side_by_side.find_waiting(deque([leaving, answered]))
    assert (leaving.given.is_set(), answered.result()) == (True, held.upper())


def test_control_starting_no_ask_starts_nothing() -> None:
    assert side_by_side.started(asking_thread, []) == []


def test_must_return_only_once_every_work_has_run_on_a_thread_of_its_own() -> None:
    ran: list[threading.Thread] = []
    works = [lambda: ran.append(threading.current_thread()), lambda: ran.append(threading.current_thread())]
    side_by_side.finished(works)
    assert len(set(ran) - {threading.current_thread()}) == len(works)


def test_must_finish_the_other_work_when_one_exits() -> None:
    ran: list[threading.Thread] = []
    side_by_side.finished([sys.exit, lambda: ran.append(threading.current_thread())])
    assert ran
