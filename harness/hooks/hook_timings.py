import os
import threading
import time
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from typing import Literal

from harness.ports import ErrorRecorder, LogAppends
from harness.shared import hook_errors, text_lines, utc_marks

NO_TIME = 0.0
SPENT_PART = 1

FOLDER = "hook-timings"
HOOK_DAY_JOIN = "-"
LOG_NAME = "{hook}" + HOOK_DAY_JOIN + "{day}.log"
FIELD_MARK = "="
SPAN_FIELD = "{name}" + FIELD_MARK + "{spent:.0f}ms"
NOTE_MARK = ":"
FIELD = "{key}" + FIELD_MARK + "{value}"
TOTAL = "total"
TOTAL_FIELD = TOTAL + FIELD_MARK + "{total:.0f}ms"
FIELD_JOIN = "\t"
ADAPTERS_SPAN = "adapters"
SETUP_SPAN = "setup"
INPUT_SPAN = "reading-input"
STAGE = "stage"
STARTED = "started"


class Clock:
    def __init__(self, now: Callable[[], float] = time.perf_counter) -> None:
        self.now = now
        self.started = now()
        self.spans: dict[str, float] = {}
        self.notes: dict[str, str] = {}
        self.lock = threading.Lock()

    def add(self, name: str, milliseconds: float, note: str | None = None) -> None:
        with self.lock:
            self.spans[name] = self.spans.get(name, NO_TIME) + milliseconds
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

    def timed_adapters[T](self, build: Callable[[], T]) -> T:
        with self.span(ADAPTERS_SPAN):
            return build()

    def slowest(self) -> tuple[str, float] | None:
        with self.lock:
            return max(self.spans.items(), key=lambda entry: entry[SPENT_PART], default=None)


def log_path(hook: str, now: datetime | None, root: str) -> str:
    moment = now or datetime.now(UTC)
    return os.path.join(root, FOLDER, LOG_NAME.format(hook=hook, day=moment.strftime(hook_errors.Y_M_D)))


def span_field(name: str, spent: float, note: str | None) -> str:
    field = SPAN_FIELD.format(name=name, spent=spent)
    return field + NOTE_MARK + note if note is not None else field


def line(clock: Clock, fields: Iterable[tuple[str, object]], now: datetime | None = None) -> str:
    stamp = (now or datetime.now(UTC)).isoformat()
    head = [stamp] + [FIELD.format(key=key, value=value) for key, value in fields]
    head.append(TOTAL_FIELD.format(total=clock.total()))
    ordered = sorted(clock.spans.items(), key=lambda entry: entry[SPENT_PART], reverse=True)
    spans = [span_field(name, spent, clock.notes.get(name)) for name, spent in ordered]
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
