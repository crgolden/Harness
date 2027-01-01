import contextlib
import functools
import json
import os
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from typing import Literal

from harness.ports import ErrorRecorder, LogAppends
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    env_names,
    hook_errors,
    json_fields,
    messages,
    safe_names,
    text_lines,
    utc_marks,
)
from harness.shared.adapter_set import Adapters

NO_TIME = 0.0
NO_CALLS = 0
ONE_CALL = 1
NO_BUDGET = 0
SPENT_PART = 1

FOLDER = "hook-timings"
HOOK_DAY_JOIN = "-"
LOG_NAME = "{hook}" + HOOK_DAY_JOIN + "{day}.log"
FIELD_MARK = "="
SPAN_FIELD = "{name}" + FIELD_MARK + "{spent:.0f}ms"
CALLS_FIELD = "/{calls}"
NOTE_MARK = ":"
FIELD = "{key}" + FIELD_MARK + "{value}"
TOTAL = "total"
TOTAL_FIELD = TOTAL + FIELD_MARK + "{total:.0f}ms"
FIELD_JOIN = "\t"
ADAPTERS_SPAN = "adapters"
SETUP_SPAN = "setup"
INPUT_SPAN = "reading-input"
RESPOND_SPAN = "respond"
EVENT_FIELD = "event"
SESSION_FIELD = "session"
REASON_FIELD = "reason"
REASON_WIDTH = 4096
STAGE = "stage"
STARTED = "started"
HOOK_BUDGET_MILLISECONDS = 2000.0
UNTIMED_CHECK = "no timed check"
OVER_BUDGET = messages.Message(
    "hook_timings.OVER_BUDGET",
    "Hook latency: this {event} call took {total:.0f} ms against its {budget:.0f} ms budget; "
    "the slowest check was {check} at {spent:.0f} ms (the hook-timings log holds every check's time).",
)


class Clock:
    def __init__(self, now: Callable[[], float] = time.perf_counter) -> None:
        self.now = now
        self.started = now()
        self.spans: dict[str, float] = {}
        self.notes: dict[str, str] = {}
        self.calls: dict[str, int] = {}
        self.lock = threading.Lock()

    def add(self, name: str, milliseconds: float, note: str | None = None, calls: int = ONE_CALL) -> None:
        with self.lock:
            self.spans[name] = self.spans.get(name, NO_TIME) + milliseconds
            self.calls[name] = self.calls.get(name, NO_CALLS) + calls
            if note is not None:
                self.notes[name] = note

    def span(self, name: str) -> AbstractContextManager[object]:
        clock = self

        class Span:
            def __enter__(self) -> Span:
                self.began = clock.now()
                return self

            def __exit__(self, *raised: object) -> Literal[False]:
                clock.add(name, (clock.now() - self.began) * utc_marks.MILLISECONDS_PER_SECOND)
                return False

        return Span()

    def total(self) -> float:
        return (self.now() - self.started) * utc_marks.MILLISECONDS_PER_SECOND

    @contextlib.contextmanager
    def left_out(self) -> Iterator[None]:
        began = self.now()
        try:
            yield
        finally:
            self.started += self.now() - began

    def loaded_from(self, started: float) -> None:
        self.add(SETUP_SPAN, (self.started - started) * utc_marks.MILLISECONDS_PER_SECOND)
        self.started = started

    def timed_adapters[T](self, build: Callable[[], T]) -> T:
        with self.span(ADAPTERS_SPAN):
            return build()

    def slowest(self) -> tuple[str, float] | None:
        with self.lock:
            return max(self.spans.items(), key=lambda entry: entry[SPENT_PART], default=None)


def log_path(hook: str, now: datetime | None, root: str) -> str:
    moment = now or datetime.now(UTC)
    return os.path.join(root, FOLDER, LOG_NAME.format(hook=hook, day=moment.strftime(hook_errors.Y_M_D)))


def span_field(name: str, spent: float, note: str | None, calls: int = ONE_CALL) -> str:
    field = SPAN_FIELD.format(name=name, spent=spent)
    if calls != ONE_CALL:
        field += CALLS_FIELD.format(calls=calls)
    return field + NOTE_MARK + note if note is not None else field


def line(clock: Clock, fields: Iterable[tuple[str, object]], now: datetime | None = None) -> str:
    stamp = (now or datetime.now(UTC)).isoformat()
    head = [stamp] + [FIELD.format(key=key, value=value) for key, value in fields]
    head.append(TOTAL_FIELD.format(total=clock.total()))
    ordered = sorted(clock.spans.items(), key=lambda entry: entry[SPENT_PART], reverse=True)
    spans = [span_field(name, spent, clock.notes.get(name), clock.calls[name]) for name, spent in ordered]
    return FIELD_JOIN.join(head + spans) + text_lines.LINE_END


def started_line(fields: Iterable[tuple[str, object]], now: datetime | None = None) -> str:
    stamp = (now or datetime.now(UTC)).isoformat()
    head = [stamp] + [FIELD.format(key=key, value=value) for key, value in [*fields, (STAGE, STARTED)]]
    return FIELD_JOIN.join(head) + text_lines.LINE_END


def appended(path: str, text: str, *, files: LogAppends, record: ErrorRecorder) -> bool:
    try:
        files.make_dirs(os.path.dirname(path))
        files.append_text(path, text)
    except OSError as hook_error:
        record(hook_error)
        return False
    return True


def write(
    hook: str,
    clock: Clock,
    fields: Iterable[tuple[str, object]],
    now: datetime | None = None,
    *,
    root: str,
    files: LogAppends,
    record: ErrorRecorder,
) -> bool:
    return appended(log_path(hook, now, root), line(clock, fields, now), files=files, record=record)


def write_started(
    hook: str,
    fields: Iterable[tuple[str, object]],
    now: datetime | None = None,
    *,
    root: str,
    files: LogAppends,
    record: ErrorRecorder,
) -> bool:
    return appended(log_path(hook, now, root), started_line(fields, now), files=files, record=record)


def run_fields(event: object, session: object) -> list[tuple[str, object]]:
    shown = session[: safe_names.SHORT_ID_LENGTH] if isinstance(session, str) and session else None
    return [(EVENT_FIELD, event), (SESSION_FIELD, shown)]


def budget_in(environ: Mapping[str, str]) -> float:
    try:
        value = float(environ.get(env_names.HARNESS_HOOK_BUDGET_MILLISECONDS, HOOK_BUDGET_MILLISECONDS))
    except ValueError:
        return HOOK_BUDGET_MILLISECONDS
    return value if value > NO_BUDGET else HOOK_BUDGET_MILLISECONDS


def alarm(
    clock: Clock, event: object, environ: Mapping[str, str], catalog: Callable[[], Mapping[str, object]]
) -> str | None:
    budget, total = budget_in(environ), clock.total()
    if total <= budget:
        return None
    check, spent = clock.slowest() or (UNTIMED_CHECK, total)
    said = messages.text(OVER_BUDGET, event=event, total=total, budget=budget, check=check, spent=spent)
    return messages.render(said, catalog())


def with_alarm(output: str | None, said: str | None) -> str | None:
    if said is None:
        return output
    shown = {} if output is None else json.loads(output)
    held = shown.get(claude_code_protocol.SYSTEM_MESSAGE)
    shown[claude_code_protocol.SYSTEM_MESSAGE] = said if held is None else held + text_lines.LINE_END + said
    return json.dumps(shown, separators=json_fields.COMPACT_SEPARATORS)


def stop_refusal(specific: Mapping[str, object]) -> object:
    stopping = specific.get(claude_code_protocol.HOOK_EVENT_NAME_OUTPUT) == claude_code_protocol.STOP_EVENT
    return specific.get(claude_code_protocol.ADDITIONAL_CONTEXT) if stopping else None


def given_reason(output: str | None) -> str | None:
    if output is None:
        return None
    printed = json.loads(output)
    specific = printed.get(claude_code_protocol.HOOK_SPECIFIC_OUTPUT, {})
    reason = (
        specific.get(claude_code_protocol.PERMISSION_DECISION_REASON)
        or stop_refusal(specific)
        or printed.get(claude_code_protocol.DECISION_REASON)
        or printed.get(claude_code_protocol.STOP_REASON)
    )
    return reason if isinstance(reason, str) else None


def reason_fields(output: str | None) -> list[tuple[str, object]]:
    reason = given_reason(output)
    return [] if reason is None else [(REASON_FIELD, json.dumps(reason[:REASON_WIDTH]))]


def finish(
    hook: str,
    clock: Clock,
    fields: Iterable[tuple[str, object]],
    output: str | None,
    *,
    adapters: Adapters,
    show: Callable[[str], object],
) -> None:
    ran = list(fields)
    catalog = functools.partial(messages.process_catalog, adapters)
    shown = with_alarm(output, alarm(clock, dict(ran).get(EVENT_FIELD), adapters.environ, catalog))
    if shown is not None:
        show(shown)
    root = claude_temp.account_root_of(adapters)
    logged = [*ran, *reason_fields(output)]
    write(hook, clock, logged, root=root, files=adapters.files, record=adapters.record)
