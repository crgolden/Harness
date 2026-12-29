import functools
import time
import types
from collections.abc import Callable, Iterable
from typing import Any

from harness.hooks import hook_timings
from harness.shared import claude_code_protocol, utc_marks

INNERMOST = -1

HOOK = "stop"
SIGNAL_FIELD = "signal"
UNTIMED_SPAN = "untimed"
TIMINGS: dict[Any, Any] = {}
CHILD_TIME: list[Any] = []
SETTLED: dict[str, str] = {}
GENERATOR = 0x20
ITERABLE_COROUTINE = 0x100
ASYNC_GENERATOR = 0x200
GENERATOR_FLAGS = GENERATOR | ITERABLE_COROUTINE | ASYNC_GENERATOR


def reset() -> None:
    TIMINGS.clear()
    del CHILD_TIME[:]
    SETTLED.clear()


def timed(
    name: str, function: Callable[..., Any], clock: Callable[[], float] = time.perf_counter
) -> Callable[..., Any]:
    @functools.wraps(function)
    def run(*args: Any, **kwargs: Any) -> Any:
        started = clock()
        CHILD_TIME.append(hook_timings.NO_TIME)
        try:
            return function(*args, **kwargs)
        finally:
            elapsed = clock() - started
            inside = CHILD_TIME.pop()
            if CHILD_TIME:
                CHILD_TIME[INNERMOST] += elapsed
            spent, calls = TIMINGS.get(name, (hook_timings.NO_TIME, hook_timings.NO_CALLS))
            own = (elapsed - inside) * utc_marks.MILLISECONDS_PER_SECOND
            TIMINGS[name] = (spent + own, calls + hook_timings.ONE_CALL)

    return run


def spanned[T](name: str, work: Callable[[], T], clock: Callable[[], float] = time.perf_counter) -> T:
    result: T = timed(name, work, clock)()
    return result


def code_names(code: types.CodeType) -> set[str]:
    names = set(code.co_names)
    for constant in code.co_consts:
        if isinstance(constant, types.CodeType):
            names |= code_names(constant)
    return names


def callees(codes: Iterable[types.CodeType], namespace: dict[str, Any], skip: Iterable[str] = ()) -> list[str]:
    found = set()
    for code in codes:
        found |= code_names(code)
    return sorted(
        name
        for name in found - set(skip)
        if isinstance(namespace.get(name), types.FunctionType)
        and not namespace[name].__code__.co_flags & GENERATOR_FLAGS
    )


def wrap(namespace: dict[str, Any], names: Iterable[str], prefix: str | None = None) -> None:
    for name in names:
        function = namespace.get(name)
        if callable(function):
            namespace[name] = timed(name if prefix is None else prefix + name, function)


def two_levels(
    roots: Iterable[Callable[..., object]], namespace: dict[str, Any], skip: Iterable[str] = ()
) -> list[str]:
    first = callees([root.__code__ for root in roots], namespace, skip)
    second = callees([namespace[name].__code__ for name in first], namespace, skip)
    return sorted(set(first) | set(second))


def settled(session_id: str, signal: str) -> None:
    SETTLED[hook_timings.SESSION_FIELD], SETTLED[SIGNAL_FIELD] = session_id, signal


def run_fields() -> list[tuple[str, object]]:
    ran = hook_timings.run_fields(claude_code_protocol.STOP_EVENT, SETTLED.get(hook_timings.SESSION_FIELD))
    return [*ran, (SIGNAL_FIELD, SETTLED.get(SIGNAL_FIELD))]


def fold(clock: hook_timings.Clock) -> None:
    for name, (spent, calls) in TIMINGS.items():
        clock.add(name, spent, calls=calls)
    clock.add(UNTIMED_SPAN, clock.total() - sum(clock.spans.values()))
