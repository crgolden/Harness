from collections.abc import Callable, Sequence

MOST_AT_ONCE = 8
ONE_ASK = 1


def answers[A, R](ask: Callable[[A], R], asked: Sequence[A]) -> list[R]:
    if len(asked) <= ONE_ASK:
        return [ask(each) for each in asked]
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=min(MOST_AT_ONCE, len(asked))) as pool:
        return list(pool.map(ask, asked))
