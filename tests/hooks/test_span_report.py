import os
from datetime import UTC, datetime, timedelta

from harness.hooks import hook_timings, span_report, stop_timings
from harness.shared import exit_codes, text_lines, workspace_names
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
    fields = [at.isoformat(), total, stop_timings.SETUP_FIELD.format(setup=generated.number())]
    checks = [
        stop_timings.CHECK_FIELD.format(name=name, spent=spent, calls=generated.number())
        for name, spent in spans.items()
    ]
    return hook_timings.FIELD_JOIN.join(fields + checks) + text_lines.LINE_END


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


def test_must_read_a_line_s_spans_but_not_its_total_or_setup() -> None:
    at, name, spent, own = start(), generated.lowercase_token(), float(generated.number()), float(generated.number())
    assert span_report.line_spans(log_line(at, {name: spent, stop_timings.OWN_SPAN: own})) == (
        at,
        {name: spent, stop_timings.OWN_SPAN: own},
    )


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


def test_must_read_every_day_log_by_hook_and_the_stop_log() -> None:
    files, account, stop = FakeFiles(), drive_folder(), drive_folder()
    hook, day_line, stop_line = (
        generated.lowercase_token(),
        generated.text() + text_lines.LINE_END,
        generated.text() + text_lines.LINE_END,
    )
    files.write_text(hook_timings.log_path(hook, start(), account), day_line)
    files.write_text(
        os.path.join(account, hook_timings.FOLDER, generated.file_name(generated.extension())), generated.text()
    )
    files.write_text(os.path.join(stop, stop_timings.TIMINGS_FILE), stop_line)
    assert span_report.hook_logs(account, stop, files) == [(hook, [day_line]), (span_report.STOP_HOOK, [stop_line])]


def test_control_no_timing_folder_and_no_stop_log_read_as_no_lines() -> None:
    assert span_report.hook_logs(drive_folder(), drive_folder(), FakeFiles()) == [(span_report.STOP_HOOK, [])]


def test_must_report_a_file_no_commit_added_as_not_landed() -> None:
    checkout, wanted = drive_folder(), generated.file_name(workspace_names.PYTHON_SUFFIX)
    git = scripted_log([(start(), [generated.file_name(workspace_names.PYTHON_SUFFIX)])])
    roots = (drive_folder(), drive_folder())
    assert span_report.run([span_report.SINCE_LANDED, wanted], checkout, roots, FakeFiles(), git.git) == (
        span_report.NOT_LANDED,
        [span_report.NOT_LANDED_LINE.format(checkout=checkout, path=wanted)],
    )


def test_must_report_the_slow_spans_since_a_given_moment() -> None:
    files, account, stop, at, limit = FakeFiles(), drive_folder(), drive_folder(), start(), threshold()
    slow = [generated.lowercase_token()]
    files.write_text(
        os.path.join(stop, stop_timings.TIMINGS_FILE), log_line(at, {picks.first(slow): limit + generated.number()})
    )
    arguments = [span_report.SINCE, at.isoformat(), span_report.THRESHOLD_MS, str(limit)]
    code, lines = span_report.run(arguments, drive_folder(), (account, stop), files, scripted_log([]).git)
    assert (code, picks.last(lines)) == (exit_codes.SUCCEEDED, span_report.SLOW_SPANS_LINE.format(len(slow)))
