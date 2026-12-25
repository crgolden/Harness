import json
import os
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from harness.hooks import hook_latency_report as report
from harness.hooks import hook_timings, span_report
from harness.shared import claude_code_protocol, exit_codes, text_lines, utc_marks
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, word

TOOL = generated.uppercase_token()
NAME = claude_code_protocol.PRE_TOOL_USE + report.HOOK_NAME_SEPARATOR + TOOL
SUCCESS = claude_code_protocol.HOOK_ATTACHMENT_PREFIX + generated.lowercase_token()
NOW = float(generated.number() + report.SECONDS_PER_DAY * (report.DEFAULT_DAYS + report.DEFAULT_DAYS))
WINDOW = generated.count()
PRE_TOOL_USE_KEY = (claude_code_protocol.PRE_TOOL_USE, NAME)


def drive_folder() -> str:
    return folder(word())


def day(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).strftime(report.DAY_FORMAT)


def midnight(on: str) -> str:
    return datetime.strptime(on, report.DAY_FORMAT).replace(tzinfo=UTC).isoformat()


def hook(
    kind: str,
    duration: int | None = None,
    timed_out: bool = False,
    budget: int | None = None,
    record_id: str | None = None,
    on: str | None = None,
    name: str = NAME,
) -> dict[str, Any]:
    attachment: dict[str, str | int | bool | None] = {
        claude_code_protocol.TYPE: kind,
        claude_code_protocol.HOOK_EVENT: claude_code_protocol.PRE_TOOL_USE,
        claude_code_protocol.HOOK_NAME: name,
    }
    if duration is not None:
        attachment[claude_code_protocol.DURATION_MS] = duration
    if timed_out:
        attachment[claude_code_protocol.TIMED_OUT] = True
        attachment[claude_code_protocol.TIMEOUT_MS] = budget
    return {
        claude_code_protocol.TYPE: claude_code_protocol.ATTACHMENT,
        claude_code_protocol.UUID: record_id or generated.session_id(),
        claude_code_protocol.TIMESTAMP: midnight(on or day(NOW)),
        claude_code_protocol.ATTACHMENT: attachment,
    }


def tool_call(name: str = TOOL) -> dict[str, Any]:
    block = {claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE, claude_code_protocol.TOOL_NAME_FIELD: name}
    return {
        claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [block]},
    }


def tool_calls(count: int) -> list[dict[str, Any]]:
    return [tool_call() for _ in range(count)]


def transcript(files: FakeFiles, at: str, *records: dict[str, Any], stamp: float = NOW) -> handle.Session:
    text = text_lines.LINE_END.join(json.dumps(record) for record in records) + text_lines.LINE_END
    return transcript_fixtures.stamp(files, transcript_fixtures.written(files, at, text), stamp)


def project(projects: str) -> str:
    return os.path.join(projects, word())


def collected(*records: dict[str, Any]) -> dict[tuple[str, ...], report.HookStats]:
    files = FakeFiles()
    return report.collect([transcript(files, drive_folder(), *records)], files)


def stop_line(check: str, spent: int, calls: int, total: int) -> str:
    when, timed = datetime.fromtimestamp(NOW, UTC), hook_timings.TOTAL_FIELD.format(total=total)
    fields = [when.isoformat(), word(), timed, hook_timings.span_field(check, float(spent), None, calls)]
    return hook_timings.FIELD_JOIN.join(fields) + text_lines.LINE_END


def cadence_line(total_ms: int, span: str, spent: int, at: float = NOW) -> str:
    started = float(generated.number())
    ticks = iter([started, started + total_ms / utc_marks.MILLISECONDS_PER_SECOND])
    clock = hook_timings.Clock(now=lambda: next(ticks))
    clock.add(span, spent)
    return hook_timings.line(clock, [(word(), word())], datetime.fromtimestamp(at, UTC))


def daily_log(account: str, on: str) -> str:
    return os.path.join(account, hook_timings.FOLDER, hook_timings.LOG_NAME.format(hook=word(), day=on))


def totals_of(runs: Iterable[tuple[int, str, str, list[tuple[int, str]]]]) -> list[int]:
    return [total for total, *_ in runs]


def days_of(daily: dict[tuple[str, ...], report.HookStats]) -> list[str]:
    return sorted(picks.first(key) for key in daily)


def label_of(event: str, name: str) -> str:
    return report.HOOK_LABEL.format(event=event, hook=name)


def daily_row(on: str, runs: int, median: str, timeouts: int, blocked_ms: float) -> str:
    label = label_of(claude_code_protocol.PRE_TOOL_USE, NAME)[: report.DAILY_LABEL_WIDTH]
    blocked = report.MINUTES_SHOWN.format(blocked_ms / report.MILLISECONDS_PER_MINUTE)
    return report.DAILY_HEADER.format(on, label, runs, median, timeouts, blocked)


def table_cells(line: str, separator: str) -> dict[str, str]:
    return dict(zip(report.TABLE_TITLES, line.split(separator), strict=True))


def timings_of(cells: dict[str, str]) -> list[str]:
    return [cells[title] for title in report.TIMING_TITLES]


def plain_header(separator: str) -> str:
    return separator.join("{}" for _ in report.TABLE_TITLES)


def budgets_of() -> dict[str, float]:
    return {word(): float(generated.number()) for _ in range(generated.count())}


def event_stats(event: str, durations: list[float]) -> dict[tuple[str, ...], report.HookStats]:
    key = (event, word())
    return {key: report.HookStats(durations=durations, timeouts=report.NO_RUNS, budget=None, runs=len(durations))}


def printed_lines(paragraphs: list[str]) -> list[str]:
    return text_lines.printed(paragraphs).splitlines()


def lines_opening(paragraphs: list[str], opening: str) -> list[str]:
    return [line for line in printed_lines(paragraphs) if line.startswith(opening)]


def test_must_read_a_stop_run_s_total_and_its_slowest_check_with_its_call_count() -> None:
    check, calls, total = word(), generated.number(), generated.number()
    spent = total + generated.number()
    parsed = report.run_spans(stop_line(check, spent, calls, total))
    assert parsed is not None
    _, read_total, spans = parsed
    assert (read_total, picks.first(spans)) == (total, (spent, report.span_label(check, str(calls))))


def test_must_read_a_cadence_run_s_total_and_its_slowest_check() -> None:
    span, spent, total = word(), generated.number(), generated.number()
    parsed = report.run_spans(cadence_line(total, span, spent))
    assert parsed is not None
    _, read_total, spans = parsed
    assert (read_total, picks.first(spans)) == (total, (spent, span))


def test_control_a_line_with_no_total_is_no_run() -> None:
    span = hook_timings.SPAN_FIELD.format(name=word(), spent=generated.number())
    line = hook_timings.FIELD_JOIN.join([day(NOW), word(), span])
    assert report.run_spans(line + text_lines.LINE_END) is None


def test_must_count_a_hook_s_started_line_as_no_run() -> None:
    assert report.run_spans(hook_timings.started_line([(word(), word())])) is None


def test_must_list_the_slowest_runs_first_from_a_given_day_on() -> None:
    files, log, span = FakeFiles(), folder(word(), word()), word()
    faster = generated.number()
    slower = faster + generated.number()
    files.write_text(
        log, cadence_line(slower, span, generated.number()) + cadence_line(faster, span, generated.number())
    )
    slowest = [slower]
    assert totals_of(report.slowest_runs([log], day(NOW), len(slowest), files)) == slowest


def test_control_a_run_before_the_window_is_left_out() -> None:
    files, log = FakeFiles(), folder(word(), word())
    files.write_text(log, cadence_line(generated.number(), word(), generated.number()))
    later = day(NOW + report.SECONDS_PER_DAY)
    assert report.slowest_runs([log], later, generated.number(), files) == []


def test_a_successful_run_is_timed_and_a_timeout_counts_its_budget_not_its_duration() -> None:
    duration, budget = generated.number(), generated.number()
    late = budget + generated.number()
    timeouts = [hook(claude_code_protocol.HOOK_CANCELLED, late, timed_out=True, budget=budget)]
    records = (hook(SUCCESS, duration=duration), *timeouts)
    entry = collected(*records)[PRE_TOOL_USE_KEY]
    read = (entry[report.DURATIONS], entry[report.TIMEOUTS], entry[report.BUDGET], entry[report.RUNS])
    assert read == ([duration], len(timeouts), budget, len(records))


def test_a_record_a_resume_copied_counts_once() -> None:
    copied, duration = generated.session_id(), generated.number()
    stats = collected(hook(SUCCESS, duration, record_id=copied), hook(SUCCESS, duration, record_id=copied))
    assert stats[PRE_TOOL_USE_KEY][report.RUNS] == len({copied})


def test_a_user_cancellation_is_no_timeout() -> None:
    stats = collected(hook(claude_code_protocol.HOOK_CANCELLED, duration=generated.number()))
    assert stats[PRE_TOOL_USE_KEY][report.TIMEOUTS] == report.NO_RUNS


def test_a_pretooluse_hook_unrecorded_on_success_takes_its_runs_from_the_tool_calls() -> None:
    calls, budget = generated.count(), generated.number()
    timeouts = [hook(claude_code_protocol.HOOK_CANCELLED, budget + generated.number(), timed_out=True, budget=budget)]
    entry = collected(*tool_calls(calls), *timeouts)[PRE_TOOL_USE_KEY]
    assert (entry[report.RUNS], entry[report.UNRECORDED_SUCCESSES]) == (calls, calls - len(timeouts))


def test_by_day_keeps_each_days_runs_apart() -> None:
    files, first = FakeFiles(), day(NOW)
    second = day(NOW + report.SECONDS_PER_DAY)
    daily: defaultdict[tuple[str, ...], report.HookStats] = defaultdict(report.new_stats)
    path = transcript(
        files, drive_folder(), hook(SUCCESS, generated.number(), on=first), hook(SUCCESS, generated.number(), on=second)
    )
    report.collect([path], files, daily)
    assert days_of(daily) == [first, second]


def test_transcript_files_skips_a_transcript_older_than_the_window() -> None:
    files, root, project = FakeFiles(), drive_folder(), word()
    fresh = transcript(files, os.path.join(root, project), hook(SUCCESS, generated.number()))
    stale = NOW - (WINDOW + generated.count()) * report.SECONDS_PER_DAY
    transcript(files, os.path.join(root, project), hook(SUCCESS, generated.number()), stamp=stale)
    assert list(report.transcript_files(root, project, WINDOW, files, NOW)) == [fresh]


def test_control_a_file_that_is_no_transcript_is_skipped() -> None:
    files, root = FakeFiles(), drive_folder()
    kept = transcript(files, root, hook(SUCCESS, generated.number()))
    files.write_text(os.path.join(root, generated.file_name(generated.extension())), generated.text())
    assert list(report.transcript_files(root, None, WINDOW, files, NOW)) == [kept]


def test_control_a_transcript_that_cannot_be_read_yields_no_run() -> None:
    missing = transcript_fixtures.placed(drive_folder())
    assert session.hook_activity([missing], files=FakeFiles()) == session.HookActivity([], {})


def test_must_read_the_projects_folder_it_is_given() -> None:
    files, projects = FakeFiles(), drive_folder()
    scanned = [transcript(files, project(projects), hook(SUCCESS, generated.number()))]
    code, paragraphs = report.run([report.DAYS, str(WINDOW)], projects, drive_folder(), drive_folder(), files, NOW)
    scanned_line = report.SCANNED_LINE.format(count=len(scanned), days=WINDOW)
    assert (code, picks.first(paragraphs)) == (exit_codes.SUCCEEDED, scanned_line)
    rows = lines_opening(paragraphs, label_of(claude_code_protocol.PRE_TOOL_USE, NAME))
    assert rows == [picks.first(rows)]


def test_must_print_the_table_apart_from_its_note_and_the_closing_note_last() -> None:
    files, projects = FakeFiles(), drive_folder()
    transcript(files, project(projects), hook(SUCCESS, generated.number()))
    _, paragraphs = report.run([report.DAYS, str(WINDOW)], projects, drive_folder(), drive_folder(), files, NOW)
    assert (picks.second(paragraphs), picks.last(paragraphs)) == (
        report.TABLE_NOTE,
        text_lines.LINE_END.join(report.CLOSING_NOTE),
    )


def test_must_print_each_days_row_with_its_median_and_blocked_minutes_by_day() -> None:
    files, projects, on = FakeFiles(), drive_folder(), day(NOW)
    duration = generated.count() * report.MILLISECONDS_PER_MINUTE
    runs = [hook(SUCCESS, int(duration), on=on)]
    transcript(files, project(projects), *runs)
    argv = [report.DAYS, str(WINDOW), report.BY_DAY]
    _, paragraphs = report.run(argv, projects, drive_folder(), drive_folder(), files, NOW)
    median = report.MILLISECONDS_SHOWN.format(duration)
    assert lines_opening(paragraphs, on) == [daily_row(on, len(runs), median, report.NO_RUNS, duration)]


def test_must_say_so_when_there_are_no_hook_records() -> None:
    _, paragraphs = report.run([], drive_folder(), drive_folder(), drive_folder(), FakeFiles(), NOW)
    assert picks.last(printed_lines(paragraphs)) == report.NO_HOOK_RECORDS_FOUND


def test_must_label_a_span_of_several_calls_with_its_count() -> None:
    name, calls = word(), generated.number()
    assert report.span_label(name, str(calls)) == name + report.CALLS_MARK.format(calls=calls)


def test_control_a_span_of_one_call_carries_no_count() -> None:
    name = word()
    assert report.span_label(name, str(hook_timings.ONE_CALL)) == name


def test_control_a_span_naming_no_calls_carries_no_count() -> None:
    name = word()
    assert report.span_label(name, None) == name


def test_must_list_the_daily_logs_from_a_day_on() -> None:
    files, account = FakeFiles(), drive_folder()
    since = day(NOW + report.SECONDS_PER_DAY)
    before, kept = daily_log(account, day(NOW)), daily_log(account, since)
    other = os.path.join(account, hook_timings.FOLDER, generated.file_name(generated.extension()))
    files.write_text(before, generated.text())
    files.write_text(kept, generated.text())
    files.write_text(other, generated.text())
    assert report.timing_logs(since, account, files) == [kept]


def test_must_list_the_log_of_a_hook_whose_name_holds_the_date_s_own_separator() -> None:
    files, account = FakeFiles(), drive_folder()
    on, hook_name = day(NOW), word() + hook_timings.HOOK_DAY_JOIN + word()
    log = os.path.join(account, hook_timings.FOLDER, hook_timings.LOG_NAME.format(hook=hook_name, day=on))
    files.write_text(log, generated.text())
    assert report.timing_logs(on, account, files) == [log]


def test_control_no_timing_folder_lists_nothing() -> None:
    assert report.timing_logs(day(NOW), drive_folder(), FakeFiles()) == []


def test_must_read_the_time_of_a_span_whose_name_holds_a_space() -> None:
    name, spent = line(word(), word()), generated.number()
    parsed = report.run_spans(stop_line(name, spent, hook_timings.ONE_CALL, generated.number()))
    assert parsed is not None
    _, _, spans = parsed
    assert spans == [(spent, name)]


def test_must_print_each_slow_run_with_its_slowest_checks() -> None:
    files, account = FakeFiles(), drive_folder()
    check, spent, calls, total = word(), generated.number(), generated.number(), generated.number()
    files.write_text(daily_log(account, day(NOW)), stop_line(check, spent, calls, total))
    lines = report.check_lines(day(NOW), generated.number(), account, files)
    assert picks.first(lines) == report.CHECKS_TITLE.format(since=day(NOW))
    assert report.MILLISECONDS_SHOWN.format(total) in picks.last(lines).split()
    assert report.CHECK_ENTRY.format(name=report.span_label(check, str(calls)), ms=spent) in picks.last(lines)


def test_must_print_the_slowest_checks_when_run_is_asked_for_them() -> None:
    argv = [report.CHECKS, str(generated.number())]
    _, lines = report.run(argv, drive_folder(), drive_folder(), drive_folder(), FakeFiles(), NOW)
    since = day(NOW - report.DEFAULT_DAYS * report.SECONDS_PER_DAY)
    assert lines == [report.CHECKS_TITLE.format(since=since)]


def test_must_fail_on_an_event_over_its_budget() -> None:
    files, projects, budgets, budget = FakeFiles(), drive_folder(), drive_folder(), generated.number()
    files.write_text(budgets, json.dumps({report.P95_MS: dict.fromkeys(span_report.registered_events(), budget)}))
    transcript(files, project(projects), hook(SUCCESS, budget + generated.number()))
    code, paragraphs = report.run([report.BUDGETS], projects, drive_folder(), budgets, files, NOW)
    assert (code, picks.last(printed_lines(paragraphs))) == (
        report.OVER,
        report.EVENTS_OVER_LINE.format(count=len([claude_code_protocol.PRE_TOOL_USE])),
    )


def test_control_every_registered_event_within_its_budget_passes() -> None:
    files, projects, budgets, budget = FakeFiles(), drive_folder(), drive_folder(), generated.number()
    files.write_text(budgets, json.dumps({report.P95_MS: dict.fromkeys(span_report.registered_events(), budget)}))
    transcript(files, project(projects), hook(SUCCESS, budget))
    code, _ = report.run([report.BUDGETS], projects, drive_folder(), budgets, files, NOW)
    assert code == exit_codes.SUCCEEDED


def test_must_fail_on_a_registered_event_the_budgets_file_does_not_name() -> None:
    files, budgets = FakeFiles(), drive_folder()
    unbudgeted, *budgeted = span_report.registered_events()
    files.write_text(budgets, json.dumps({report.P95_MS: dict.fromkeys(budgeted, generated.number())}))
    code, paragraphs = report.run([report.BUDGETS], drive_folder(), drive_folder(), budgets, files, NOW)
    assert (code, picks.first(printed_lines(paragraphs))) == (
        report.OVER,
        report.UNBUDGETED_LINE.format(event=unbudgeted),
    )


def test_control_a_hook_attachment_line_that_does_not_parse_yields_no_run() -> None:
    files = FakeFiles()
    path = transcript_fixtures.placed(drive_folder())
    broken = f'{{"{claude_code_protocol.ATTACHMENT}": {word()}' + text_lines.LINE_END
    transcript_fixtures.write_text(files, path, broken)
    assert session.hook_activity([path], files=files).runs == []


def test_control_an_unreadable_tool_use_line_names_no_tool() -> None:
    line = f'{{"{claude_code_protocol.ASSISTANT}" "{claude_code_protocol.TOOL_USE}" {word()}'
    files = FakeFiles()
    path = transcript_fixtures.placed(drive_folder())
    transcript_fixtures.write_text(files, path, line + text_lines.LINE_END)
    assert session.hook_activity([path], files=files).calls == {}


def test_must_name_a_tool_use_block_with_no_name_as_unknown() -> None:
    blocks = [{claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE}, word()]
    message = {claude_code_protocol.CONTENT: blocks}
    record = {claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT, claude_code_protocol.MESSAGE: message}
    files = FakeFiles()
    assert session.hook_activity([transcript(files, drive_folder(), record)], files=files).calls == {
        session.UNKNOWN_LABEL: len([record])
    }


def test_control_a_hook_on_another_event_keeps_its_recorded_runs() -> None:
    event, runs = word(), generated.number()
    key = (event, event + report.HOOK_NAME_SEPARATOR + TOOL)
    stats: dict[tuple[str, ...], report.HookStats] = {
        key: report.HookStats(durations=[], timeouts=report.NO_RUNS, budget=None, runs=runs)
    }
    report.credit_unrecorded_successes(stats, {TOOL: runs + generated.number()})
    assert stats[key][report.RUNS] == runs


def test_control_a_pretooluse_hook_recorded_on_every_call_credits_no_unrecorded_run() -> None:
    runs = generated.number()
    stats: dict[tuple[str, ...], report.HookStats] = {
        PRE_TOOL_USE_KEY: report.HookStats(durations=[], timeouts=report.NO_RUNS, budget=None, runs=runs)
    }
    report.credit_unrecorded_successes(stats, {TOOL: runs})
    assert report.UNRECORDED_SUCCESSES not in stats[PRE_TOOL_USE_KEY]


def test_must_keep_no_budget_from_a_timeout_naming_none() -> None:
    entry = report.new_stats()
    run = session.HookRun(
        uuid=None, at=None, event=None, hook=None, cancelled=True, timed_out=True, budget_ms=None, duration_ms=None
    )
    report.add_hook_run(entry, run)
    assert (entry[report.TIMEOUTS], entry[report.BUDGET]) == (len([run]), None)


def test_must_block_a_hook_that_only_timed_out_at_the_default_budget_with_no_timings() -> None:
    separator, timed_out = word(), generated.number()
    entry = report.HookStats(durations=[], timeouts=timed_out, budget=None, runs=timed_out)
    line, blocked = report.hook_row(plain_header(separator), PRE_TOOL_USE_KEY, entry)
    expected = [report.NO_TIMING for _ in report.TIMING_TITLES]
    assert (timings_of(table_cells(line, separator)), blocked) == (
        expected,
        timed_out * report.DEFAULT_BUDGET_MS / utc_marks.MILLISECONDS_PER_SECOND,
    )


def test_control_a_day_with_no_successful_run_prints_no_median() -> None:
    on, timed_out = day(NOW), generated.number()
    entry = report.HookStats(durations=[], timeouts=timed_out, budget=None, runs=timed_out)
    lines = report.daily_lines({(on, *PRE_TOOL_USE_KEY): entry})
    blocked = timed_out * report.DEFAULT_BUDGET_MS
    assert picks.last(lines) == daily_row(on, timed_out, report.NO_TIMING, timed_out, blocked)


def test_must_report_an_event_whose_tail_is_over_its_budget() -> None:
    event, budget = word(), float(generated.number())
    durations = [budget, budget + generated.number()]
    stats = event_stats(event, durations)
    assert report.over_budget(stats, {event: budget}) == [(event, picks.last(durations), budget, len(durations))]


def test_control_an_event_whose_tail_is_within_its_budget_is_not_reported() -> None:
    event, budget = word(), float(generated.number())
    assert report.over_budget(event_stats(event, [budget]), {event: budget}) == []


def test_must_read_each_event_s_budget_from_the_budgets_file() -> None:
    files, path, budgets = FakeFiles(), folder(word(), word()), budgets_of()
    files.write_text(path, json.dumps({report.P95_MS: budgets}))
    assert report.load_budgets(path, files) == budgets
