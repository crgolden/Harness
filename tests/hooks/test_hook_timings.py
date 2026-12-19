import os
import threading
from collections.abc import Callable
from datetime import UTC, datetime

from harness.hooks import gate_cadence_check, hook_timings
from harness.shared import claude_code_protocol, git_args, hook_errors, text_lines, utc_marks
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, RefusingAppends, RefusingFolders
from tests.hooks.cadence_bench import Bench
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
