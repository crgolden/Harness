import contextlib
import functools
import threading
from collections import deque
from collections.abc import Callable, Sequence

MOST_AT_ONCE = 8
ONE_ASK = 1


def ended_by_its_exit(work: Callable[[], None]) -> None:
    with contextlib.suppress(SystemExit):
        work()


def finished(works: Sequence[Callable[[], None]]) -> None:
    threads = [threading.Thread(target=ended_by_its_exit, args=(work,)) for work in works]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


class Answer[R]:
    def __init__(self, ask: Callable[[], R]) -> None:
        self.ask = ask
        self.given = threading.Event()
        self.answers: list[R] = []
        self.failures: list[Exception] = []

    def find(self) -> None:
        try:
            self.answers.append(self.ask())
        except Exception as failure:
            self.failures.append(failure)
        finally:
            self.given.set()

    def result(self) -> R:
        self.given.wait()
        for failure in self.failures:
            raise failure
        [answer] = self.answers
        return answer


def find_waiting[R](waiting: deque[Answer[R]]) -> None:
    with contextlib.suppress(IndexError):
        while True:
            ended_by_its_exit(waiting.popleft().find)


def started[A, R](ask: Callable[[A], R], asked: Sequence[A]) -> list[Callable[[], R]]:
    asks = [Answer(functools.partial(ask, each)) for each in asked]
    waiting = deque(asks)
    for _ in asks[:MOST_AT_ONCE]:
        threading.Thread(target=find_waiting, args=(waiting,)).start()
    return [each.result for each in asks]


def answers[A, R](ask: Callable[[A], R], asked: Sequence[A]) -> list[R]:
    if len(asked) <= ONE_ASK:
        return [ask(each) for each in asked]
    return [answer() for answer in started(ask, asked)]
