import os
import statistics
from datetime import UTC, datetime, timedelta

import pytest

from harness.hooks import hook_timings, span_report
from harness.shared import exit_codes, plugin_hooks, text_lines, workspace_names
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, FakeGit
from tests.words import drive


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def start() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def threshold() -> float:
    return float(generated.number())


def scripted_log(commits: list[tuple[datetime, list[str]]], code: int = exit_codes.SUCCEEDED) -> FakeGit:
    text = "".join(
        span_report.COMMIT_MARK
        + at.isoformat()
        + text_lines.LINE_END
        + text_lines.LINE_END
        + "".join(name + text_lines.LINE_END for name in names)
        + text_lines.LINE_END
        for at, names in commits
    )
    return FakeGit(lambda checkout, arguments: (code, text))


def log_line(at: datetime, spans: dict[str, float]) -> str:
    total = hook_timings.TOTAL_FIELD.format(total=generated.number())
    checks = [hook_timings.span_field(name, spent, None, generated.number()) for name, spent in spans.items()]
    return hook_timings.FIELD_JOIN.join([at.isoformat(), total, *checks]) + text_lines.LINE_END


def test_must_take_the_newest_commit_that_added_the_file() -> None:
    wanted, other = (
        generated.file_name(workspace_names.PYTHON_SUFFIX),
        generated.file_name(workspace_names.PYTHON_SUFFIX),
    )
    older = start()
    newest = older + timedelta(seconds=generated.number())
    git = scripted_log([(newest, [other, wanted]), (older, [wanted])])
    assert span_report.landed_at(wanted, drive_folder(), git.git) == newest


def test_control_a_file_no_commit_added_has_not_landed() -> None:
    git = scripted_log([(start(), [generated.file_name(workspace_names.PYTHON_SUFFIX)])])
    assert span_report.landed_at(generated.file_name(workspace_names.PYTHON_SUFFIX), drive_folder(), git.git) is None


def test_control_a_failed_log_has_not_landed() -> None:
    wanted = generated.file_name(workspace_names.PYTHON_SUFFIX)
    git = scripted_log([(start(), [wanted])], code=generated.number())
    assert span_report.landed_at(wanted, drive_folder(), git.git) is None


def test_must_read_a_line_s_spans_but_not_its_total() -> None:
    at, name, spent = start(), generated.lowercase_token(), float(generated.number())
    assert span_report.line_spans(log_line(at, {name: spent})) == (at, {name: spent})


def test_must_read_no_spans_from_a_hook_s_started_line() -> None:
    at, field = start(), (generated.lowercase_token(), generated.lowercase_token())
    assert span_report.line_spans(hook_timings.started_line([field], at)) == (at, {})


def test_control_a_line_with_no_stamp_has_no_spans() -> None:
    assert span_report.line_spans(generated.text() + text_lines.LINE_END) == (None, {})


def test_must_report_a_span_whose_median_is_over_the_threshold() -> None:
    at, hook, name, limit = start(), generated.lowercase_token(), generated.lowercase_token(), threshold()
    slow = limit + generated.number()
    calls = generated.count()
    lines = [log_line(at + timedelta(seconds=second), {name: slow}) for second in range(calls)]
    assert span_report.slow_spans([(hook, lines)], at, limit) == [(f"{hook}:{name}", slow, slow, slow, calls)]


def test_must_report_a_span_quick_at_its_median_whose_tail_is_over_the_threshold() -> None:
    at, hook, name, limit = start(), generated.lowercase_token(), generated.lowercase_token(), threshold()
    quick, stall = float(generated.natural_below(int(limit))), limit + generated.number()
    lines = [log_line(at, {name: stall}), log_line(at, {name: quick}), log_line(at, {name: quick})]
    assert span_report.slow_spans([(hook, lines)], at, limit) == [(f"{hook}:{name}", quick, stall, stall, len(lines))]


def test_control_a_span_whose_tail_is_under_the_threshold_is_not_reported() -> None:
    at, name, limit = start(), generated.lowercase_token(), threshold()
    lines = [log_line(at, {name: limit}) for _ in range(generated.count())]
    assert span_report.slow_spans([(generated.lowercase_token(), lines)], at, limit) == []


def test_control_a_line_before_the_window_counts_for_nothing() -> None:
    at, limit = start(), threshold()
    lines = [
        log_line(at - timedelta(seconds=generated.number()), {generated.lowercase_token(): limit + generated.number()})
    ]
    assert span_report.slow_spans([(generated.lowercase_token(), lines)], at, limit) == []


def test_must_end_the_report_with_the_count_of_slow_spans() -> None:
    spent = float(generated.number())
    stats = [(generated.lowercase_token(), spent, spent, spent, generated.count())]
    assert picks.last(span_report.report_lines(stats)) == span_report.SLOW_SPANS_LINE.format(len(stats))


def test_must_read_every_day_log_by_hook() -> None:
    files, account = FakeFiles(), drive_folder()
    hook, day_line = generated.lowercase_token(), generated.text() + text_lines.LINE_END
    files.write_text(hook_timings.log_path(hook, start(), account), day_line)
    files.write_text(
        os.path.join(account, hook_timings.FOLDER, generated.file_name(generated.extension())), generated.text()
    )
    assert span_report.hook_logs(account, files) == [(hook, [day_line])]


def test_control_no_timing_folder_reads_as_no_logs() -> None:
    assert span_report.hook_logs(drive_folder(), FakeFiles()) == []


def run_line(at: datetime, event: str, total: float) -> str:
    named = hook_timings.FIELD.format(key=hook_timings.EVENT_FIELD, value=event)
    fields = [at.isoformat(), named, hook_timings.TOTAL_FIELD.format(total=total)]
    return hook_timings.FIELD_JOIN.join(fields) + text_lines.LINE_END


def run_log(at: datetime, events: list[str], total: float) -> tuple[FakeFiles, str]:
    files, account = FakeFiles(), drive_folder()
    lines = "".join(run_line(at, event, total) for event in events)
    files.write_text(hook_timings.log_path(generated.lowercase_token(), at, account), lines)
    return files, account


def report_since(at: datetime, files: FakeFiles, account: str, budget: float) -> tuple[int, list[str]]:
    arguments = [span_report.SINCE, at.isoformat()]
    return span_report.run(arguments, drive_folder(), account, budget, files, scripted_log([]).git)


def test_must_report_every_registered_event_s_times_and_its_runs_over_budget() -> None:
    at, budget = start(), threshold()
    total, events = budget + generated.number(), span_report.registered_events()
    files, account = run_log(at, events, total)
    code, lines = report_since(at, files, account, budget)
    expected = [span_report.event_line(event, [total], budget) for event in events]
    assert (code, [line for line in expected if line not in lines]) == (exit_codes.SUCCEEDED, [])


def test_must_count_only_the_runs_over_the_budget() -> None:
    event, budget = generated.lowercase_token(), threshold()
    slow = budget + generated.number()
    totals, over = [budget, slow], [slow]
    assert span_report.event_line(event, totals, budget) == span_report.EVENT_LINE.format(
        event=event,
        tail=slow,
        median=statistics.median(totals),
        peak=slow,
        runs=len(totals),
        over=len(over),
        budget=budget,
    )


@pytest.mark.parametrize("event", plugin_hooks.WAITS_FOR_THE_OPERATOR)
def test_control_a_hook_that_waits_for_the_operator_owes_no_time(event: str) -> None:
    assert event not in span_report.registered_events()


def test_must_fail_naming_a_registered_event_with_no_timed_run() -> None:
    at, budget = start(), threshold()
    untimed, *timed = span_report.registered_events()
    files, account = run_log(at, timed, budget)
    code, lines = report_since(at, files, account, budget)
    assert (code, span_report.NO_TIMINGS_LINE.format(event=untimed) in lines) == (span_report.UNTIMED_EVENT, True)


def test_control_a_run_before_the_window_does_not_time_its_event() -> None:
    at, event = start(), generated.lowercase_token()
    early = run_line(at - timedelta(seconds=generated.number()), event, threshold())
    assert span_report.event_runs([(generated.lowercase_token(), [early])], at) == {}


def test_control_a_started_line_is_no_timed_run() -> None:
    event = (hook_timings.EVENT_FIELD, generated.lowercase_token())
    assert span_report.line_run(hook_timings.started_line([event], start())) is None


def test_must_report_the_slow_spans_since_a_given_moment() -> None:
    files, account, at, limit = FakeFiles(), drive_folder(), start(), threshold()
    slow = [generated.lowercase_token()]
    line = log_line(at, {picks.first(slow): limit + generated.number()})
    files.write_text(hook_timings.log_path(generated.lowercase_token(), at, account), line)
    arguments = [span_report.SINCE, at.isoformat(), span_report.THRESHOLD_MS, str(limit)]
    _, lines = span_report.run(arguments, drive_folder(), account, threshold(), files, scripted_log([]).git)
    assert picks.last(lines) == span_report.SLOW_SPANS_LINE.format(len(slow))


def test_must_report_a_file_no_commit_added_as_not_landed() -> None:
    checkout, wanted = drive_folder(), generated.file_name(workspace_names.PYTHON_SUFFIX)
    git = scripted_log([(start(), [generated.file_name(workspace_names.PYTHON_SUFFIX)])])
    account, budget = drive_folder(), threshold()
    assert span_report.run([span_report.SINCE_LANDED, wanted], checkout, account, budget, FakeFiles(), git.git) == (
        span_report.NOT_LANDED,
        [span_report.NOT_LANDED_LINE.format(checkout=checkout, path=wanted)],
    )
