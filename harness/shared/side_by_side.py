import contextlib
import threading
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


def answers[A, R](ask: Callable[[A], R], asked: Sequence[A]) -> list[R]:
    if len(asked) <= ONE_ASK:
        return [ask(each) for each in asked]
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=min(MOST_AT_ONCE, len(asked))) as pool:
        return list(pool.map(ask, asked))
