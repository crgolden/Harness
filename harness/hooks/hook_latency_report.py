import argparse
import json
import os
import re
import statistics
import time
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from typing import Any, Final, NotRequired, Protocol, TypedDict

from harness.hooks import hook_timings, stop_timings
from harness.shared import claude_code_protocol, claude_temp, exit_codes, json_fields, text_lines, utc_marks

CHECKS = "--checks"
BUDGETS = "--budgets"
PROJECT = "--project"
TIMEOUTMS = "timeoutMs"
TIMEDOUT = "timedOut"
DURATION_MS = "durationMs"
UNRECORDED_SUCCESSES: Final = "unrecorded_successes"
DURATIONS: Final = "durations"
TIMEOUTS: Final = "timeouts"
BUDGET: Final = "budget"
RUNS: Final = "runs"
TIMINGS_LOG = "timings.log"
NO_HOOK_RECORDS_FOUND = "no hook records found"
BY_DAY = "--by-day"
DAYS = "--days"
DEFAULT_DAYS = 7
HOOK_CANCELLED = "hook_cancelled"
HOOK_PREFIX = "hook_"
HOOKEVENT = "hookEvent"
UNKNOWN = "?"
SECONDS_PER_DAY = 86400
DAY_LENGTH = len("YYYY-MM-DD")
DAY_FORMAT = "%Y-%m-%d"
CHECKS_SHOWN = 4
NO_TIMING = "-"
P95_MS = "p95Ms"

DEFAULT_BUDGET_MS = 30000

SCANNED_LINE = "transcripts scanned: {count}  window: {days}d"
TABLE_HEADER = "{:<50} {:>7} {:>9} {:>9} {:>9} {:>8} {:>11}"
TIMING_TITLES = ("median", "p90", "max")
TABLE_TITLES = ("event / hook", "runs", *TIMING_TITLES, "timeout", "blocked")
TABLE_LABEL_WIDTH = 50
DAILY_LABEL_WIDTH = 46
TABLE_NOTE = "timings are over SUCCESSFUL runs; a timeout contributes its budget, not its logged duration"
TABLE_RULE = "-" * 108
TOTAL_BLOCKED_LINE = "total time blocked in hooks across the window: {hours:.2f} hours"
CLOSING_NOTE = (
    "A timed-out hook emits nothing, so the action proceeds -- protections silently do not apply",
    "on those calls. Compare a nonzero timeout rate against the hook's configured timeout in",
    "~/.claude/settings.json before assuming any hook is enforcing anything under load.",
    "'(N unrecorded)' means the platform logs that hook only when it is cancelled or errors: its",
    "runs are the tool calls, N successes left no record, and its latency cannot be read here.",
)
UNRECORDED_LABEL = " ({count} unrecorded)"
CALLS_MARK = " x{calls}"
DAILY_NOTE = "by day: recorded runs only (see the note below); blocked counts a timeout at its budget"
DAILY_HEADER = "{:<11} {:<46} {:>6} {:>9} {:>6} {:>9}"
DAILY_TITLES = ("day", "event / hook", "runs", "median", "t/o", "blocked")
MINUTES_SHOWN = "{:.1f}m"
CHECKS_TITLE = "slowest hook runs since {since}, each with its slowest checks (ms, x calls when more than one)"
CHECK_ROW = "{total:>8}ms  {log:<28} {leading:<60}  {checks}"
CHECK_ENTRY = "{name} {ms}"
CHECKS_JOIN = ", "
OVER_BUDGET_LINE = "OVER BUDGET {event}: p95 {tail:.0f} ms over {runs} run(s), budget {budget:.0f} ms"
EVENTS_OVER_LINE = "EVENTS OVER BUDGET: {count}"
OVER = 1
MILLISECONDS_SHOWN = "{:.0f}ms"
HOOK_NAME_SEPARATOR = ":"
HOOK_LABEL = "{event} / {hook}"
SECONDS_PER_MINUTE = 60
SECONDS_PER_HOUR = 3600
MILLISECONDS_PER_MINUTE = utc_marks.MILLISECONDS_PER_SECOND * SECONDS_PER_MINUTE
STRICT_DECODING = "strict"
REPLACING_DECODING = "replace"
ONE_RUN = 1
NO_DURATION = 0
SPLIT_AT_FIRST = 1
WHOLE_PERCENT = 100.0
NO_TIMEOUT_RATE = 0.0
P90_SHARE = 0.9
LAST_RANK_OFFSET = 1
RATE_SHOWN = "{:.1f}%"
BLOCKED_MINUTES_SHOWN = "{:.1f}min"
DATE_GROUP = "date"
SPAN_NAME_GROUP = "name"
SPAN_MS_GROUP = "ms"
SPAN_CALLS_GROUP = "calls"
LINE_END = "\n"
FIELD_SEPARATOR = "\t"
LEADING_JOIN = "  "
LEADING_WIDTH = 60
P95_PERCENT = 95
WHOLE_PERCENT_COUNT = 100
FIRST_INDEX = 0
NO_CHECKS = 0
NO_BLOCKED_SECONDS = 0.0
STORE_TRUE = "store_true"
PROJECT_HELP = "project slug under ~/.claude/projects (default: all)"
BY_DAY_HELP = "also print each day's recorded runs, timeouts and blocked minutes per hook"
CHECKS_HELP = "print the N slowest hook runs from the hooks' own timing logs, each with its slowest checks"
BUDGETS_HELP = "print each budgeted event's p95 against hook-budgets.json and exit 1 when any is over"


class LatencyFiles(Protocol):
    def walk(self, root: str) -> Iterator[tuple[str, list[str], list[str]]]: ...

    def modified(self, path: str) -> float: ...

    def stream_lines(self, path: str, errors: str = STRICT_DECODING) -> Iterator[str]: ...

    def is_dir(self, path: str) -> bool: ...

    def is_file(self, path: str) -> bool: ...

    def list_dir(self, path: str) -> list[str]: ...

    def read_text(self, path: str, *, errors: str = STRICT_DECODING) -> str: ...


class HookStats(TypedDict):
    durations: list[float]
    timeouts: int
    budget: float | None
    runs: int
    unrecorded_successes: NotRequired[int]


NO_RUNS = 0


def new_stats() -> HookStats:
    return {DURATIONS: [], TIMEOUTS: NO_RUNS, BUDGET: None, RUNS: NO_RUNS}


def transcript_files(root: str, project: str | None, days: int, files: LatencyFiles, now: float) -> Iterator[str]:
    cutoff = now - days * SECONDS_PER_DAY
    top = os.path.join(root, project) if project else root
    for folder, _, names in files.walk(top):
        for name in names:
            if not name.endswith(claude_code_protocol.TRANSCRIPT_SUFFIX):
                continue
            path = os.path.join(folder, name)
            try:
                if files.modified(path) >= cutoff:
                    yield path
            except OSError:
                continue


def tool_use_names(line: str) -> list[str] | None:
    if f'"{claude_code_protocol.TOOL_USE}"' not in line or f'"{claude_code_protocol.ASSISTANT}"' not in line:
        return None
    try:
        record = json.loads(line)
    except ValueError:
        return []
    return [
        block.get(claude_code_protocol.TOOL_NAME_FIELD) or UNKNOWN
        for block in (record.get(claude_code_protocol.MESSAGE) or {}).get(claude_code_protocol.CONTENT) or []
        if isinstance(block, dict) and block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_USE
    ]


def hook_record(line: str) -> dict[str, Any] | None:
    if f'"{claude_code_protocol.ATTACHMENT}"' not in line:
        return None
    try:
        record = json.loads(line)
    except ValueError:
        return None
    if record.get(claude_code_protocol.TYPE) != claude_code_protocol.ATTACHMENT:
        return None
    kind = json_fields.text(record.get(claude_code_protocol.ATTACHMENT), claude_code_protocol.TYPE)
    return record if kind is not None and kind.startswith(HOOK_PREFIX) else None


def add_hook_run(entry: HookStats, attachment: dict[str, Any]) -> None:
    entry[RUNS] += ONE_RUN
    if attachment.get(claude_code_protocol.TYPE) == HOOK_CANCELLED and bool(attachment.get(TIMEDOUT)):
        entry[TIMEOUTS] += ONE_RUN
        budget = attachment.get(TIMEOUTMS)
        if isinstance(budget, (int, float)):
            entry[BUDGET] = budget
        return
    duration = attachment.get(DURATION_MS)
    if isinstance(duration, (int, float)) and duration > NO_DURATION:
        entry[DURATIONS].append(duration)


def credit_unrecorded_successes(stats: dict[tuple[str, ...], HookStats], tool_calls: dict[str, int]) -> None:
    for (event, name), entry in stats.items():
        if event != claude_code_protocol.PRE_TOOL_USE or not name.startswith(
            claude_code_protocol.PRE_TOOL_USE + HOOK_NAME_SEPARATOR
        ):
            continue
        _, tool = name.split(HOOK_NAME_SEPARATOR, SPLIT_AT_FIRST)
        calls = tool_calls.get(tool, NO_RUNS)
        if calls > entry[RUNS]:
            entry[RUNS] = calls
            entry[UNRECORDED_SUCCESSES] = calls - entry[TIMEOUTS] - len(entry[DURATIONS])


def collect(
    paths: Iterable[str], files: LatencyFiles, daily: defaultdict[tuple[str, ...], HookStats] | None = None
) -> defaultdict[tuple[str, ...], HookStats]:
    stats: defaultdict[tuple[str, ...], HookStats] = defaultdict(new_stats)
    tool_calls: defaultdict[str, int] = defaultdict(int)
    seen: set[object] = set()
    for line in transcript_lines(paths, files):
        names = tool_use_names(line)
        if names is not None:
            for name in names:
                tool_calls[name] += ONE_RUN
            continue
        record = hook_record(line)
        if record is None or record.get(claude_code_protocol.UUID) in seen:
            continue
        seen.add(record.get(claude_code_protocol.UUID))
        attachment = record.get(claude_code_protocol.ATTACHMENT) or {}
        key = (attachment.get(HOOKEVENT) or UNKNOWN, attachment.get(claude_code_protocol.HOOK_NAME) or UNKNOWN)
        add_hook_run(stats[key], attachment)
        if daily is not None:
            add_hook_run(
                daily[((record.get(claude_code_protocol.TIMESTAMP) or UNKNOWN)[:DAY_LENGTH], *key)], attachment
            )
    credit_unrecorded_successes(stats, tool_calls)
    return stats


def transcript_lines(paths: Iterable[str], files: LatencyFiles) -> Iterator[str]:
    for path in paths:
        try:
            yield from files.stream_lines(path, errors=REPLACING_DECODING)
        except OSError:
            continue


def blocked_ms(entry: HookStats, durations: list[float]) -> float:
    budget = entry[BUDGET] if entry[BUDGET] is not None else DEFAULT_BUDGET_MS
    return sum(durations) + entry[TIMEOUTS] * budget


def hook_row(header: str, key: tuple[str, ...], entry: HookStats) -> tuple[str, float]:
    durations = sorted(entry[DURATIONS])
    runs = entry[RUNS]
    blocked = blocked_ms(entry, durations) / utc_marks.MILLISECONDS_PER_SECOND
    rate = (entry[TIMEOUTS] / runs * WHOLE_PERCENT) if runs else NO_TIMEOUT_RATE
    event, hook = key
    label = HOOK_LABEL.format(event=event, hook=hook)
    unrecorded = entry.get(UNRECORDED_SUCCESSES)
    if unrecorded:
        label += UNRECORDED_LABEL.format(count=unrecorded)
    if durations:
        p90 = durations[min(len(durations) - LAST_RANK_OFFSET, int(len(durations) * P90_SHARE))]
        timings = tuple(
            MILLISECONDS_SHOWN.format(value) for value in (statistics.median(durations), p90, max(durations))
        )
    else:
        timings = (NO_TIMING, NO_TIMING, NO_TIMING)
    return header.format(
        label[:TABLE_LABEL_WIDTH],
        runs,
        *timings,
        RATE_SHOWN.format(rate),
        BLOCKED_MINUTES_SHOWN.format(blocked / SECONDS_PER_MINUTE),
    ), blocked


def daily_lines(daily: dict[tuple[str, ...], HookStats]) -> list[str]:
    lines = [DAILY_NOTE, DAILY_HEADER.format(*DAILY_TITLES)]
    for key in sorted(daily):
        entry = daily[key]
        durations = sorted(entry[DURATIONS])
        median = MILLISECONDS_SHOWN.format(statistics.median(durations)) if durations else NO_TIMING
        day, event, hook = key
        label = HOOK_LABEL.format(event=event, hook=hook)[:DAILY_LABEL_WIDTH]
        blocked = MINUTES_SHOWN.format(blocked_ms(entry, durations) / MILLISECONDS_PER_MINUTE)
        lines.append(DAILY_HEADER.format(day, label, entry[RUNS], median, entry[TIMEOUTS], blocked))
    return lines


RE_SPAN = re.compile(r"^(?P<name>[^=\s]+)=(?P<ms>\d+)ms(?:/(?P<calls>\d+))?(?::\w+)?$")
RE_DAILY_LOG = re.compile(r"[\w.]+-(?P<date>\d{4}-\d{2}-\d{2})\.log")


def timing_logs(since: str, roots: tuple[str, str], files: LatencyFiles) -> list[str]:
    account, stop_root = roots
    folder = os.path.join(account, hook_timings.FOLDER)
    daily = [
        os.path.join(folder, name)
        for name in sorted(files.list_dir(folder) if files.is_dir(folder) else [])
        if (match := RE_DAILY_LOG.fullmatch(name)) and match.group(DATE_GROUP) >= since
    ]
    stop = os.path.join(stop_root, TIMINGS_LOG)
    return [*daily, *([stop] if files.is_file(stop) else [])]


def span_label(name: str, calls: str | None) -> str:
    return name + CALLS_MARK.format(calls=calls) if calls and int(calls) != stop_timings.ONE_CALL else name


def run_spans(line: str) -> tuple[str, int, list[tuple[int, str]]] | None:
    fields = line.rstrip(LINE_END).split(FIELD_SEPARATOR)
    spans: list[tuple[int, str]] = []
    total = None
    for field in fields:
        found = RE_SPAN.match(field)
        if not found:
            continue
        if found.group(SPAN_NAME_GROUP) == hook_timings.TOTAL:
            total = int(found.group(SPAN_MS_GROUP))
        else:
            label = span_label(found.group(SPAN_NAME_GROUP), found.group(SPAN_CALLS_GROUP))
            spans.append((int(found.group(SPAN_MS_GROUP)), label))
    if total is None:
        return None
    leading = LEADING_JOIN.join(field for field in fields if not RE_SPAN.match(field))
    return leading, total, sorted(spans, reverse=True)


def slowest_runs(
    paths: Iterable[str], since: str, limit: int, files: LatencyFiles
) -> list[tuple[int, str, str, list[tuple[int, str]]]]:
    found: list[tuple[int, str, str, list[tuple[int, str]]]] = []
    for path in paths:
        for line in files.stream_lines(path, errors=REPLACING_DECODING):
            if line[:DAY_LENGTH] < since:
                continue
            parsed = run_spans(line)
            if parsed:
                leading, total, spans = parsed
                found.append((total, os.path.basename(path), leading, spans))
    return sorted(found, reverse=True)[:limit]


def check_lines(since: str, limit: int, roots: tuple[str, str], files: LatencyFiles) -> list[str]:
    lines = [CHECKS_TITLE.format(since=since)]
    for total, log, leading, spans in slowest_runs(timing_logs(since, roots, files), since, limit, files):
        checks = CHECKS_JOIN.join(CHECK_ENTRY.format(name=name, ms=ms) for ms, name in spans[:CHECKS_SHOWN])
        lines.append(CHECK_ROW.format(total=total, log=log, leading=leading[:LEADING_WIDTH], checks=checks))
    return lines


BUDGETS_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "hook-budgets.json")


def load_budgets(path: str, files: LatencyFiles) -> dict[str, float]:
    return {str(event): float(ms) for event, ms in json.loads(files.read_text(path))[P95_MS].items()}


def p95(values: list[float]) -> float:
    ordered = sorted(values)
    rank = -(-len(ordered) * P95_PERCENT // WHOLE_PERCENT_COUNT)
    return ordered[max(FIRST_INDEX, rank - LAST_RANK_OFFSET)]


def over_budget(
    stats: dict[tuple[str, ...], HookStats], budgets: dict[str, float]
) -> list[tuple[str, float, float, int]]:
    by_event: dict[str, list[float]] = {}
    for (event, *_), entry in stats.items():
        by_event.setdefault(event, []).extend(entry[DURATIONS])
    return [
        (event, p95(by_event[event]), budget, len(by_event[event]))
        for event, budget in sorted(budgets.items())
        if by_event.get(event) and p95(by_event[event]) > budget
    ]


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser()
    top.add_argument(DAYS, type=int, default=DEFAULT_DAYS)
    top.add_argument(PROJECT, default=None, help=PROJECT_HELP)
    top.add_argument(BY_DAY, action=STORE_TRUE, help=BY_DAY_HELP)
    top.add_argument(CHECKS, type=int, default=NO_CHECKS, help=CHECKS_HELP)
    top.add_argument(BUDGETS, action=STORE_TRUE, help=BUDGETS_HELP)
    return top


def table_lines(stats: dict[tuple[str, ...], HookStats]) -> list[list[str]]:
    lines = [TABLE_HEADER.format(*TABLE_TITLES), TABLE_RULE]
    total_blocked = NO_BLOCKED_SECONDS
    for key in sorted(stats, key=lambda k: -stats[k][RUNS]):
        line, blocked = hook_row(TABLE_HEADER, key, stats[key])
        total_blocked += blocked
        lines.append(line)
    return [[TABLE_NOTE], [*lines, TABLE_RULE, TOTAL_BLOCKED_LINE.format(hours=total_blocked / SECONDS_PER_HOUR)]]


def run(
    argv: Sequence[str], home: str, roots: tuple[str, str], budgets_path: str, files: LatencyFiles, now: float
) -> tuple[int, list[str]]:
    args = parser().parse_args(argv)
    if args.checks:
        since = time.strftime(DAY_FORMAT, time.gmtime(now - args.days * SECONDS_PER_DAY))
        return exit_codes.SUCCEEDED, text_lines.paragraphs(check_lines(since, args.checks, roots, files))
    projects = os.path.join(home, claude_temp.CLAUDE_FOLDER, claude_code_protocol.PROJECTS_FOLDER)
    paths = list(transcript_files(projects, args.project, args.days, files, now))
    daily: defaultdict[tuple[str, ...], HookStats] | None = defaultdict(new_stats) if args.by_day else None
    stats = collect(paths, files, daily)
    if args.budgets:
        over = over_budget(stats, load_budgets(budgets_path, files))
        lines = [OVER_BUDGET_LINE.format(event=e, tail=t, runs=r, budget=b) for e, t, b, r in over]
        return (OVER if over else exit_codes.SUCCEEDED), text_lines.paragraphs(
            [*lines, EVENTS_OVER_LINE.format(count=len(over))]
        )
    scanned = [SCANNED_LINE.format(count=len(paths), days=args.days)]
    if not stats:
        return exit_codes.SUCCEEDED, text_lines.paragraphs([*scanned, NO_HOOK_RECORDS_FOUND])
    by_day = daily_lines(daily) if daily is not None else []
    return exit_codes.SUCCEEDED, text_lines.paragraphs(scanned, *table_lines(stats), by_day, CLOSING_NOTE)
