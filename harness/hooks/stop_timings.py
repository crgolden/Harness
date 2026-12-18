import functools
import inspect
import json
import os
import time
import types
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from typing import Any

from harness.hooks import hook_timings
from harness.ports import ErrorRecorder, LogAppends
from harness.shared import claude_code_protocol, code_digest, env_names, json_fields, messages, text_lines, utc_marks

INNERMOST = -1
NO_BUDGET = 0

TIMINGS_FILE = "timings.log"
LATENCY_ALARM = messages.Message(
    "stop_timings.LATENCY_ALARM", "The Stop hook took {total:.0f}ms, over its {budget:.0f}ms budget; {check}."
)
SLOWEST_CHECK = messages.Message("stop_timings.SLOWEST_CHECK", "its slowest check was {name} at {spent:.0f}ms")
NO_CHECK = messages.Message("stop_timings.NO_CHECK", "no check was timed")
TIMINGS: dict[Any, Any] = {}
CHILD_TIME: list[Any] = []
GENERATOR_FLAGS = inspect.CO_GENERATOR | inspect.CO_ASYNC_GENERATOR | inspect.CO_ITERABLE_COROUTINE
CHECK_FIELD = "{name}={spent:.0f}ms/{calls}"
SETUP = "setup"
UNKNOWN_SETUP = SETUP + hook_timings.FIELD_MARK + "?"
SETUP_FIELD = SETUP + hook_timings.FIELD_MARK + "{setup:.0f}ms"
OWN_SPAN = "decide-self"
OWN_FIELD = OWN_SPAN + "={own:.0f}ms"
NO_TIME = 0.0
NO_CALLS = 0
ONE_CALL = 1


def reset() -> None:
    TIMINGS.clear()
    del CHILD_TIME[:]


def timed(
    name: str, function: Callable[..., Any], clock: Callable[[], float] = time.perf_counter
) -> Callable[..., Any]:
    @functools.wraps(function)
    def run(*args: Any, **kwargs: Any) -> Any:
        started = clock()
        CHILD_TIME.append(NO_TIME)
        try:
            return function(*args, **kwargs)
        finally:
            elapsed = clock() - started
            inside = CHILD_TIME.pop()
            if CHILD_TIME:
                CHILD_TIME[INNERMOST] += elapsed
            spent, calls = TIMINGS.get(name, (NO_TIME, NO_CALLS))
            TIMINGS[name] = (spent + (elapsed - inside) * utc_marks.MILLISECONDS_PER_SECOND, calls + ONE_CALL)

    setattr(run, code_digest.INSTRUMENTED, True)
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


def timings_line(
    session_id: str,
    signal: str,
    total_ms: float,
    setup_ms: float | None = None,
    now: datetime | None = None,
    timings: Mapping[Any, tuple[float, int]] | None = None,
) -> str:
    held = TIMINGS if timings is None else timings
    stamp = (now or datetime.now(UTC)).isoformat()
    checked = sum(spent for spent, _ in held.values())
    checks = [
        CHECK_FIELD.format(name=name, spent=spent, calls=calls)
        for name, (spent, calls) in sorted(held.items(), key=spent_of, reverse=True)
    ]
    head = [stamp, str(session_id), str(signal)]
    head += [UNKNOWN_SETUP if setup_ms is None else SETUP_FIELD.format(setup=setup_ms)]
    head += [hook_timings.TOTAL_FIELD.format(total=total_ms), OWN_FIELD.format(own=total_ms - checked)]
    return hook_timings.FIELD_JOIN.join(head + checks) + text_lines.LINE_END


def budget_in(environ: Mapping[str, str]) -> float | None:
    setting = environ.get(env_names.HARNESS_STOP_BUDGET_MILLISECONDS)
    if setting is None:
        return None
    try:
        value = float(setting)
    except ValueError:
        return None
    return value if value > NO_BUDGET else None


def spent_of(entry: tuple[Any, tuple[float, int]]) -> float:
    _, (spent, _) = entry
    return spent


def slowest(timings: Mapping[Any, tuple[float, int]]) -> tuple[str, float] | None:
    if not timings:
        return None
    name, (spent, _) = max(timings.items(), key=spent_of)
    return str(name), spent


def latency_alarm(
    total_ms: float, budget_ms: float | None, timings: Mapping[Any, tuple[float, int]]
) -> messages.Text | None:
    if budget_ms is None or total_ms <= budget_ms:
        return None
    found = slowest(timings)
    if found is None:
        check = messages.text(NO_CHECK)
    else:
        name, spent = found
        check = messages.text(SLOWEST_CHECK, name=name, spent=spent)
    return messages.text(LATENCY_ALARM, total=total_ms, budget=budget_ms, check=check)


def with_alarm(output: str | None, alarm: str | None) -> str | None:
    if alarm is None:
        return output
    shown = json.loads(output) if output else {}
    held = shown.get(claude_code_protocol.SYSTEM_MESSAGE)
    shown[claude_code_protocol.SYSTEM_MESSAGE] = alarm if not held else held + text_lines.LINE_END + alarm
    return json.dumps(shown, separators=json_fields.COMPACT_SEPARATORS)


def alarmed(
    output: str | None, total_ms: float, environ: Mapping[str, str], catalog: Callable[[], Mapping[str, object]]
) -> str | None:
    alarm = latency_alarm(total_ms, budget_in(environ), TIMINGS)
    return with_alarm(output, None if alarm is None else messages.render(alarm, catalog()))


def write(
    root: str,
    session_id: str,
    signal: str,
    total_ms: float,
    setup_ms: float | None = None,
    *,
    files: LogAppends,
    record: ErrorRecorder,
    now: datetime | None = None,
) -> None:
    try:
        files.append_text(os.path.join(root, TIMINGS_FILE), timings_line(session_id, signal, total_ms, setup_ms, now))
    except Exception as hook_error:
        record(hook_error)
