import argparse
import math
import os
import re
import statistics
from collections.abc import Callable, Iterable, Sequence
from datetime import datetime
from typing import Protocol

from harness.hooks import hook_timings, stop_timings
from harness.ports import Ran
from harness.shared import exit_codes, run_output, text_lines

NAME_GROUP = "name"
MS_GROUP = "ms"
FIRST_INDEX = 0
P95_FRACTION = 0.95
ONE_BASED = 1
LOG = "log"
ADDED_ONLY = "--diff-filter=A"
COMMIT_FORMAT = "--format={mark}%cI"
NAME_ONLY = "--name-only"
SLOW_LINE = "SLOW {name} p95 {tail:.0f} ms, median {median:.0f} ms, max {peak:.0f} ms over {calls} call(s)"

PROGRAM = "span_report.py"
SINCE = "--since"
SINCE_LANDED = "--since-landed"
THRESHOLD_MS = "--threshold-ms"
DEFAULT_THRESHOLD_MS = 500.0
LOG_SUFFIX = ".log"
DATE_PARTS = 3
NOT_LANDED_LINE = "NOT LANDED: no commit in {checkout} added {path}"
RE_SPAN = re.compile(r"^(?P<name>[^=\t]+)=(?P<ms>\d+(?:\.\d+)?)ms")
HEAD_KEYS = frozenset({hook_timings.TOTAL, stop_timings.SETUP})
SLOW_SPANS_LINE = "SLOW SPANS: {}"
STOP_HOOK = "stop"
NOT_LANDED = 1
COMMIT_MARK = "COMMIT "


def line_spans(line: str) -> tuple[datetime | None, dict[str, float]]:
    stamp_text, *fields = line.rstrip("\n").split("\t")
    try:
        stamp = datetime.fromisoformat(stamp_text)
    except ValueError:
        return None, {}
    spans = {}
    for field in fields:
        match = RE_SPAN.match(field)
        if match and match[NAME_GROUP] not in HEAD_KEYS:
            spans[match[NAME_GROUP]] = float(match[MS_GROUP])
    return stamp, spans


type SpanStat = tuple[str, float, float, float, int]


def p95(values: Sequence[float]) -> float:
    ordered = sorted(values)
    return ordered[max(FIRST_INDEX, math.ceil(len(ordered) * P95_FRACTION) - ONE_BASED)]


def tail_of(entry: SpanStat) -> float:
    _, _, tail, _, _ = entry
    return tail


def slow_spans(logs: Iterable[tuple[str, Iterable[str]]], since: datetime, threshold_ms: float) -> list[SpanStat]:
    seen: dict[str, list[float]] = {}
    for hook, lines in logs:
        for line in lines:
            stamp, spans = line_spans(line)
            if stamp is None or stamp < since:
                continue
            for name, spent in spans.items():
                seen.setdefault(f"{hook}:{name}", []).append(spent)
    found = [(name, statistics.median(values), p95(values), max(values), len(values)) for name, values in seen.items()]
    return sorted((entry for entry in found if tail_of(entry) > threshold_ms), key=tail_of, reverse=True)


class TimingLogs(Protocol):
    def is_dir(self, path: str) -> bool: ...

    def list_dir(self, path: str) -> list[str]: ...

    def read_text(self, path: str, *, errors: str = text_lines.STRICT) -> str: ...


def hook_logs(account_root: str, stop_root: str, files: TimingLogs) -> list[tuple[str, list[str]]]:
    folder = os.path.join(account_root, hook_timings.FOLDER)
    names = sorted(name for name in files.list_dir(folder) if name.endswith(LOG_SUFFIX)) if files.is_dir(folder) else []
    found = [
        (next(iter(name.rsplit("-", DATE_PARTS))), read_lines(os.path.join(folder, name), files)) for name in names
    ]
    found.append((STOP_HOOK, read_lines(os.path.join(stop_root, stop_timings.TIMINGS_FILE), files)))
    return found


def read_lines(path: str, files: TimingLogs) -> list[str]:
    try:
        return files.read_text(path, errors=text_lines.REPLACE).splitlines(keepends=True)
    except OSError:
        return []


def landed_at(relative: str, checkout: str, git: Callable[..., Ran]) -> datetime | None:
    done = git(checkout, LOG, ADDED_ONLY, COMMIT_FORMAT.format(mark=COMMIT_MARK), NAME_ONLY)
    if done.returncode != exit_codes.SUCCEEDED:
        return None
    wanted = relative.replace(os.sep, "/")
    stamp: str | None = None
    for line in run_output.output_lines(done):
        if line.startswith(COMMIT_MARK):
            stamp = line.removeprefix(COMMIT_MARK)
        elif stamp and line.strip() == wanted:
            return datetime.fromisoformat(stamp)
    return None


def report_lines(slow: Sequence[SpanStat]) -> list[str]:
    lines = [
        SLOW_LINE.format(name=name, tail=tail, median=median, peak=peak, calls=calls)
        for name, median, tail, peak, calls in slow
    ]
    return [*lines, SLOW_SPANS_LINE.format(len(slow))]


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser(prog=PROGRAM)
    start = top.add_mutually_exclusive_group(required=True)
    start.add_argument(SINCE)
    start.add_argument(SINCE_LANDED)
    top.add_argument(THRESHOLD_MS, type=float, default=DEFAULT_THRESHOLD_MS)
    return top


def run(
    argv: Sequence[str],
    checkout: str,
    roots: tuple[str, str],
    files: TimingLogs,
    git: Callable[..., Ran],
) -> tuple[int, list[str]]:
    args = parser().parse_args(argv)
    since = datetime.fromisoformat(args.since) if args.since else landed_at(args.since_landed, checkout, git)
    if since is None:
        return NOT_LANDED, [NOT_LANDED_LINE.format(checkout=checkout, path=args.since_landed)]
    logs = hook_logs(*roots, files)
    return exit_codes.SUCCEEDED, report_lines(slow_spans(logs, since, args.threshold_ms))
