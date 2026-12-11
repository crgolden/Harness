from collections.abc import Iterable, Reversible


def first[T](items: Iterable[T]) -> T:
    return next(iter(items))


def second[T](items: Iterable[T]) -> T:
    _, value, *_ = items
    return value


def last[T](items: Reversible[T]) -> T:
    return next(reversed(items))
