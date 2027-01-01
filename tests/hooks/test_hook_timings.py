import json
import os
import threading
from collections.abc import Callable
from datetime import UTC, datetime

import pytest

from harness.hooks import gate_cadence_check, hook_latency_report, hook_timings, span_report, stop_check
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    env_names,
    git_args,
    hook_errors,
    messages,
    safe_names,
    text_lines,
    utc_marks,
)
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, RefusingAppends, RefusingFolders, fake_adapters, generated_environ
from tests.hooks.cadence_bench import Bench
from tests.hooks.stop_bench import written
from tests.words import folder, line, word


def ticking(*readings: float) -> Callable[[], float]:
    values = iter(readings)
    return lambda: next(values)


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def spent() -> float:
    return float(generated.number())


def milliseconds(seconds: float) -> float:
    return seconds * utc_marks.MILLISECONDS_PER_SECOND


def test_spans_add_up_by_name_and_keep_the_last_note() -> None:
    clock, name, first, second = hook_timings.Clock(now=ticking(spent())), word(), spent(), spent()
    earlier, later = word(), word()
    clock.add(name, first, earlier)
    clock.add(name, second, later)
    assert (clock.spans, clock.notes) == ({name: first + second}, {name: later})


def test_control_a_span_with_no_note_records_none() -> None:
    clock = hook_timings.Clock(now=ticking(spent()))
    clock.add(word(), spent())
    assert clock.notes == {}


def test_a_span_times_its_block_in_milliseconds() -> None:
    started, entered, left, name = spent(), spent(), spent(), word()
    clock = hook_timings.Clock(now=ticking(started, entered, entered + left))
    with clock.span(name):
        pass
    assert clock.spans == {name: milliseconds(left)}


def test_must_time_building_the_adapters_as_their_own_span() -> None:
    started, entered, left, built = spent(), spent(), spent(), word()
    clock = hook_timings.Clock(now=ticking(started, entered, entered + left))
    assert (clock.timed_adapters(lambda: built), clock.spans) == (
        built,
        {hook_timings.ADAPTERS_SPAN: milliseconds(left)},
    )


def test_the_total_is_from_the_clock_start() -> None:
    started, elapsed = spent(), spent()
    assert hook_timings.Clock(now=ticking(started, started + elapsed)).total() == milliseconds(elapsed)


def test_must_leave_time_spent_waiting_out_of_the_total() -> None:
    started, before, waited, after = spent(), spent(), spent(), spent()
    left = started + before + waited
    clock = hook_timings.Clock(now=ticking(started, started + before, left, left + after))
    with clock.left_out():
        pass
    assert clock.total() == milliseconds(before + after)


def add_from_threads(clock: hook_timings.Clock, name: str, each: float, count: int) -> None:
    threads = [threading.Thread(target=clock.add, args=(name, each)) for _ in range(count)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def test_spans_from_many_threads_all_land() -> None:
    clock, name, each, count = hook_timings.Clock(), word(), spent(), generated.number()
    add_from_threads(clock, name, each, count)
    assert clock.spans[name] == each * count


def field(key: str, value: object) -> str:
    return hook_timings.FIELD.format(key=key, value=value)


def test_the_line_holds_the_fields_the_total_and_the_spans_slowest_first() -> None:
    fast, elapsed = spent(), spent()
    slow = fast + spent()
    fast_name, slow_name, fast_note, slow_note, now = word(), word(), word(), word(), moment()
    event, tool = (word(), claude_code_protocol.PRE_TOOL_USE), (word(), word())
    started = spent()
    clock = hook_timings.Clock(now=ticking(started, started + elapsed))
    clock.add(fast_name, fast, fast_note)
    clock.add(slow_name, slow, slow_note)
    expected = hook_timings.FIELD_JOIN.join(
        [
            now.isoformat(),
            field(*event),
            field(*tool),
            hook_timings.TOTAL_FIELD.format(total=milliseconds(elapsed)),
            hook_timings.span_field(slow_name, slow, slow_note),
            hook_timings.span_field(fast_name, fast, fast_note),
        ]
    )
    assert hook_timings.line(clock, [event, tool], now) == expected + text_lines.LINE_END


def test_must_write_a_spans_note_after_its_time() -> None:
    name, time_spent, note = word(), generated.number(), word()
    expected = hook_timings.SPAN_FIELD.format(name=name, spent=time_spent) + hook_timings.NOTE_MARK + note
    assert hook_timings.span_field(name, time_spent, note) == expected


def test_control_a_span_with_no_note_writes_its_time_alone() -> None:
    name, time_spent = word(), generated.number()
    expected = hook_timings.SPAN_FIELD.format(name=name, spent=time_spent)
    assert hook_timings.span_field(name, time_spent, None) == expected


def test_the_log_is_one_file_per_hook_and_utc_day() -> None:
    root, hook, now = folder(word()), word(), moment()
    name = hook_timings.LOG_NAME.format(hook=hook, day=now.strftime(hook_errors.Y_M_D))
    assert hook_timings.log_path(hook, now, root) == os.path.join(root, hook_timings.FOLDER, name)


def test_control_the_log_with_no_moment_is_today_s() -> None:
    root, hook = folder(word()), word()
    assert hook_timings.log_path(hook, None, root) == hook_timings.log_path(hook, datetime.now(UTC), root)


def write_calls(files: FakeFiles, hook: str, root: str, now: datetime, count: int) -> set[bool]:
    fields = [(word(), word())]
    clocks = [hook_timings.Clock(now=ticking(spent(), spent())) for _ in range(count)]
    return {
        hook_timings.write(hook, clock, fields, now, root=root, files=files, record=list[BaseException]().append)
        for clock in clocks
    }


def test_write_appends_one_line_per_call() -> None:
    files, root, hook, now, calls = FakeFiles(), folder(word()), word(), moment(), generated.count()
    written = write_calls(files, hook, root, now, calls)
    lines = files.read_text(hook_timings.log_path(hook, now, root)).splitlines()
    assert (written, len(lines)) == ({True}, calls)


def test_must_record_a_log_it_cannot_write() -> None:
    clock, errors, root = hook_timings.Clock(now=ticking(spent(), spent())), list[BaseException](), folder(word())
    refused = hook_timings.write(word(), clock, [], moment(), root=root, files=RefusingFolders(), record=errors.append)
    assert (refused, [type(error) for error in errors]) == (False, [NotADirectoryError])


def test_the_started_line_holds_the_fields_then_the_started_stage_and_no_total() -> None:
    event, now = (word(), word()), moment()
    expected = hook_timings.FIELD_JOIN.join(
        [now.isoformat(), field(*event), field(hook_timings.STAGE, hook_timings.STARTED)]
    )
    assert hook_timings.started_line([event], now) == expected + text_lines.LINE_END


def test_must_append_the_started_line_to_the_hook_s_own_daily_log() -> None:
    files, root, hook, now, event = FakeFiles(), folder(word()), word(), moment(), (word(), word())
    errors = list[BaseException]()
    written = hook_timings.write_started(hook, [event], now, root=root, files=files, record=errors.append)
    logged = files.read_text(hook_timings.log_path(hook, now, root))
    assert (written, logged) == (True, hook_timings.started_line([event], now))


def test_must_record_a_started_line_it_cannot_write() -> None:
    errors, root, refusing = list[BaseException](), folder(word()), RefusingFolders()
    refused = hook_timings.write_started(word(), [], moment(), root=root, files=refusing, record=errors.append)
    assert (refused, [type(error) for error in errors]) == (False, [NotADirectoryError])


def test_must_count_the_calls_a_span_adds_up() -> None:
    clock, name, calls = hook_timings.Clock(now=ticking(spent())), word(), generated.number()
    clock.add(name, spent())
    clock.add(name, spent(), calls=calls)
    assert clock.calls == {name: hook_timings.ONE_CALL + calls}


def test_must_write_the_calls_of_a_span_that_ran_more_than_once() -> None:
    name, time_spent, calls = word(), generated.number(), hook_timings.ONE_CALL + generated.number()
    expected = hook_timings.SPAN_FIELD.format(name=name, spent=time_spent) + hook_timings.CALLS_FIELD.format(
        calls=calls
    )
    assert hook_timings.span_field(name, time_spent, None, calls) == expected


def test_must_count_the_launcher_s_loading_as_setup_and_as_part_of_the_total() -> None:
    began, loading, elapsed = spent(), spent(), spent()
    entered = began + loading
    clock = hook_timings.Clock(now=ticking(entered, entered + elapsed))
    clock.loaded_from(began)
    assert (clock.spans, clock.total()) == (
        {hook_timings.SETUP_SPAN: milliseconds(loading)},
        milliseconds(loading + elapsed),
    )


def test_must_name_a_run_by_its_event_and_short_session() -> None:
    event, session = word(), generated.session_id()
    assert hook_timings.run_fields(event, session) == [
        (hook_timings.EVENT_FIELD, event),
        (hook_timings.SESSION_FIELD, session[: safe_names.SHORT_ID_LENGTH]),
    ]


def test_control_a_run_with_no_session_names_none() -> None:
    assert (hook_timings.SESSION_FIELD, None) in hook_timings.run_fields(word(), None)


def test_must_hold_every_hook_to_the_default_budget_with_no_setting() -> None:
    assert hook_timings.budget_in({}) == hook_timings.HOOK_BUDGET_MILLISECONDS


def test_must_read_the_budget_setting() -> None:
    budget = spent()
    assert hook_timings.budget_in({env_names.HARNESS_HOOK_BUDGET_MILLISECONDS: str(budget)}) == budget


def test_control_an_unreadable_budget_setting_keeps_the_default() -> None:
    environ = {env_names.HARNESS_HOOK_BUDGET_MILLISECONDS: word()}
    assert hook_timings.budget_in(environ) == hook_timings.HOOK_BUDGET_MILLISECONDS


def test_control_a_budget_of_no_time_keeps_the_default() -> None:
    environ = {env_names.HARNESS_HOOK_BUDGET_MILLISECONDS: str(-generated.number())}
    assert hook_timings.budget_in(environ) == hook_timings.HOOK_BUDGET_MILLISECONDS


def ran_for(elapsed: float) -> hook_timings.Clock:
    return hook_timings.Clock(now=ticking(hook_timings.NO_TIME, elapsed, elapsed))


def budgeted(milliseconds_allowed: float) -> dict[str, str]:
    return {env_names.HARNESS_HOOK_BUDGET_MILLISECONDS: str(milliseconds_allowed)}


def alarm_text(event: str, total: float, budget: float, check: str, slowest: float) -> str:
    said = messages.text(hook_timings.OVER_BUDGET, event=event, total=total, budget=budget, check=check, spent=slowest)
    return messages.render(said, {})


def over_budget() -> tuple[float, float, float]:
    elapsed = spent()
    total = milliseconds(elapsed)
    return elapsed, total, total - generated.count()


def test_must_name_the_slowest_check_of_a_run_over_its_budget() -> None:
    elapsed, total, budget = over_budget()
    clock, event, fast, slow, quick = ran_for(elapsed), word(), word(), word(), spent()
    heavy = quick + spent()
    clock.add(fast, quick)
    clock.add(slow, heavy)
    assert hook_timings.alarm(clock, event, budgeted(budget), dict) == alarm_text(event, total, budget, slow, heavy)


def test_must_name_no_timed_check_when_none_was_timed() -> None:
    elapsed, total, budget = over_budget()
    event = word()
    expected = alarm_text(event, total, budget, hook_timings.UNTIMED_CHECK, total)
    assert hook_timings.alarm(ran_for(elapsed), event, budgeted(budget), dict) == expected


def test_control_a_run_exactly_at_its_budget_raises_no_alarm() -> None:
    elapsed = spent()
    assert hook_timings.alarm(ran_for(elapsed), word(), budgeted(milliseconds(elapsed)), dict) is None


def test_must_show_the_alarm_as_the_only_message_of_no_output() -> None:
    said = generated.text()
    assert written(hook_timings.with_alarm(None, said)) == {claude_code_protocol.SYSTEM_MESSAGE: said}


def test_must_append_the_alarm_to_the_output_s_own_message_and_keep_its_other_fields() -> None:
    said, held, key, value = generated.text(), generated.text(), word(), generated.text()
    shown = written(hook_timings.with_alarm(json.dumps({key: value, claude_code_protocol.SYSTEM_MESSAGE: held}), said))
    assert shown == {key: value, claude_code_protocol.SYSTEM_MESSAGE: held + text_lines.LINE_END + said}


def test_control_no_alarm_leaves_the_output_unchanged() -> None:
    output = json.dumps({word(): generated.text()})
    assert hook_timings.with_alarm(output, None) is output


def finished(clock: hook_timings.Clock, event: str, output: str | None, budget: float) -> tuple[list[str], list[str]]:
    files, hook, shown = FakeFiles(), word(), list[str]()
    adapters = fake_adapters(files, environ={**generated_environ(files), **budgeted(budget)})
    fields = hook_timings.run_fields(event, generated.session_id())
    hook_timings.finish(hook, clock, fields, output, adapters=adapters, show=shown.append)
    log = hook_timings.log_path(hook, None, claude_temp.account_root_of(adapters))
    return shown, files.read_text(log).splitlines()


def test_must_show_the_output_and_log_the_run_with_its_event() -> None:
    elapsed, event, output = spent(), word(), json.dumps({word(): generated.text()})
    shown, logged = finished(ran_for(elapsed), event, output, milliseconds(elapsed))
    assert (shown, [field(hook_timings.EVENT_FIELD, event) in entry for entry in logged]) == ([output], [True])


def test_control_a_run_within_its_budget_with_no_output_shows_nothing_and_is_still_logged() -> None:
    elapsed = spent()
    shown, logged = finished(ran_for(elapsed), word(), None, milliseconds(elapsed))
    assert (shown, len(logged)) == ([], hook_timings.ONE_CALL)


def test_must_show_the_alarm_of_a_run_over_its_budget_that_had_no_output() -> None:
    elapsed, total, budget = over_budget()
    event = word()
    shown, _ = finished(ran_for(elapsed), event, None, budget)
    said = alarm_text(event, total, budget, hook_timings.UNTIMED_CHECK, total)
    assert [written(output) for output in shown] == [{claude_code_protocol.SYSTEM_MESSAGE: said}]


def denied(reason: str) -> dict[str, object]:
    return {claude_code_protocol.HOOK_SPECIFIC_OUTPUT: {claude_code_protocol.PERMISSION_DECISION_REASON: reason}}


def blocked(reason: str) -> dict[str, object]:
    return {claude_code_protocol.DECISION_REASON: reason}


def halted(reason: str) -> dict[str, object]:
    return {claude_code_protocol.STOP_REASON: reason}


def logged_reasons(output: str | None) -> list[str]:
    elapsed = spent()
    _, [entry] = finished(ran_for(elapsed), word(), output, milliseconds(elapsed))
    mark = hook_timings.REASON_FIELD + hook_timings.FIELD_MARK
    return [
        json.loads(part.removeprefix(mark)) for part in entry.split(hook_timings.FIELD_JOIN) if part.startswith(mark)
    ]


@pytest.mark.parametrize("shape", [denied, blocked, halted])
def test_must_log_why_the_hook_refused(shape: Callable[[str], dict[str, object]]) -> None:
    reason = generated.text()
    assert logged_reasons(json.dumps(shape(reason))) == [reason]


def added_context(event: str, context: str) -> str:
    specific = {claude_code_protocol.HOOK_EVENT_NAME_OUTPUT: event, claude_code_protocol.ADDITIONAL_CONTEXT: context}
    return json.dumps({claude_code_protocol.HOOK_SPECIFIC_OUTPUT: specific})


def test_must_log_the_refusal_the_stop_hook_prints() -> None:
    reason = generated.text()
    output = stop_check.envelope(stop_check.block_signal(None, generated.number()), reason)
    specific = written(output)[claude_code_protocol.HOOK_SPECIFIC_OUTPUT]
    [logged] = logged_reasons(output)
    assert (logged, reason in logged) == (specific[claude_code_protocol.ADDITIONAL_CONTEXT], True)


@pytest.mark.parametrize("event", [claude_code_protocol.SESSION_START, claude_code_protocol.USER_PROMPT_SUBMIT])
def test_control_context_another_event_adds_is_no_reason(event: str) -> None:
    assert logged_reasons(added_context(event, generated.text())) == []


def test_must_keep_a_reason_of_several_lines_and_tabs_in_one_field() -> None:
    reason = word() + text_lines.LINE_END + hook_timings.FIELD_JOIN + word()
    assert logged_reasons(json.dumps(denied(reason))) == [reason]


def test_must_cut_a_reason_at_its_width() -> None:
    reason = generated.lowercase_token(hook_timings.REASON_WIDTH + generated.count())
    assert logged_reasons(json.dumps(blocked(reason))) == [reason[: hook_timings.REASON_WIDTH]]


def test_control_a_run_with_no_output_logs_no_reason() -> None:
    assert logged_reasons(None) == []


def test_control_a_run_that_only_says_something_logs_no_reason() -> None:
    assert logged_reasons(json.dumps({claude_code_protocol.SYSTEM_MESSAGE: generated.text()})) == []


def test_control_a_reason_that_reads_like_a_span_adds_none_to_either_report() -> None:
    timed = hook_timings.SPAN_FIELD.format(name=word(), spent=generated.number())
    started, elapsed = spent(), spent()
    clock = hook_timings.Clock(now=ticking(started, started + elapsed))
    entry = hook_timings.line(clock, hook_timings.reason_fields(json.dumps(blocked(timed))), moment())
    _, spans = span_report.line_spans(entry)
    parsed = hook_latency_report.run_spans(entry)
    assert parsed is not None
    _, _, timed_spans = parsed
    assert (spans, timed_spans) == ({}, [])


def bound(bench: Bench) -> gate_cadence_check.BoundCadence:
    return gate_cadence_check.BoundCadence(gate_cadence_check, bench.cadence)


def git_status() -> str:
    return line(git_args.GIT, git_args.STATUS, word())


def timing_folder(bench: Bench) -> str:
    return os.path.join(bench.state_root, hook_timings.FOLDER)


def written_logs(bench: Bench) -> list[str]:
    return bench.files.list_dir(timing_folder(bench))


def written_fields(bench: Bench) -> dict[str, str]:
    [name] = written_logs(bench)
    [logged] = bench.files.read_text(os.path.join(timing_folder(bench), name)).splitlines()
    pairs = [entry.partition(hook_timings.FIELD_MARK) for entry in logged.split(hook_timings.FIELD_JOIN)]
    return {key: value for key, _, value in pairs}


def test_must_write_one_cadence_line_under_the_cadence_s_state_root_naming_each_check_it_timed() -> None:
    bench = Bench()
    decision = bound(bench).timed_decide(git_status(), None)
    fields = written_fields(bench)
    checks = {gate_cadence_check.SCRIPT_ABUSE, gate_cadence_check.IN_TURN_POLL, gate_cadence_check.CLASSIFY}
    assert (fields[gate_cadence_check.TIMING_DECISION], checks <= set(fields)) == (picks.first(decision), True)


def test_must_name_the_cadence_hook_in_the_log_it_writes() -> None:
    bench = Bench()
    bound(bench).timed_decide(git_status(), None)
    [name] = written_logs(bench)
    assert name.startswith(gate_cadence_check.TIMING_HOOK + hook_timings.HOOK_DAY_JOIN)


def test_control_a_plain_decide_writes_no_cadence_line() -> None:
    bench = Bench()
    bound(bench).decide(git_status(), None)
    assert bench.files.is_dir(timing_folder(bench)) is False


def test_control_a_timing_line_it_cannot_write_changes_no_decision() -> None:
    command = git_status()
    expected = bound(Bench()).timed_decide(command, None)
    assert bound(Bench(files=RefusingAppends())).timed_decide(command, None) == expected
