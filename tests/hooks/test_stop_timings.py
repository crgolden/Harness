import inspect
import json
import os
import types
from collections.abc import Callable, Iterable, Iterator
from datetime import UTC, datetime
from typing import Any, NoReturn

import pytest

from harness.hooks import hook_timings, stop_timings, work_product_closure
from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol, code_digest, env_names, text_lines, utc_marks
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, RefusingAppends, dropped
from tests.hooks.stop_bench import written
from tests.words import folder, word

SKIPPED = {gate.DECIDE, gate.DECIDED}


@pytest.fixture(autouse=True)
def fresh_timings() -> Iterator[None]:
    stop_timings.reset()
    yield
    stop_timings.reset()


def readings(*moments: float) -> Callable[[], float]:
    return iter(moments).__next__


def nested_moments() -> tuple[float, float, float, float]:
    start = float(generated.number())
    inner_start = start + generated.number()
    inner_end = inner_start + generated.number()
    return start, inner_start, inner_end, inner_end + generated.number()


def own_and_inner(moments: tuple[float, float, float, float]) -> tuple[float, float]:
    start, inner_start, inner_end, end = moments
    inner = inner_end - inner_start
    return (end - start - inner) * utc_marks.MILLISECONDS_PER_SECOND, inner * utc_marks.MILLISECONDS_PER_SECOND


def test_must_digest_a_timed_check_as_the_check_it_times() -> None:
    def check() -> None:
        return None

    assert code_digest.measured_function(stop_timings.timed(word(), check)) is check


def test_must_record_a_spanned_step_under_its_name_and_return_its_result() -> None:
    name, result = word(), word()
    assert stop_timings.spanned(name, lambda: result) == result
    assert picks.second(stop_timings.TIMINGS[name]) == stop_timings.ONE_CALL


def test_control_a_spanned_step_inside_a_timed_check_leaves_the_check_s_own_time() -> None:
    outer, inner, moments = word(), word(), nested_moments()
    clock = readings(*moments)
    stop_timings.timed(outer, lambda: stop_timings.spanned(inner, lambda: None, clock), clock)()
    actual = (picks.first(stop_timings.TIMINGS[outer]), picks.first(stop_timings.TIMINGS[inner]))
    assert actual == own_and_inner(moments)


def test_a_checks_time_leaves_out_the_timed_checks_it_calls() -> None:
    outer, inner, moments = word(), word(), nested_moments()
    clock = readings(*moments)
    nested = stop_timings.timed(inner, lambda: None, clock)
    stop_timings.timed(outer, lambda: nested(), clock)()
    own, spent = own_and_inner(moments)
    timings = stop_timings.TIMINGS
    assert timings == {inner: (spent, stop_timings.ONE_CALL), outer: (own, stop_timings.ONE_CALL)}


def unwrapped(name: str) -> types.FunctionType:
    function = getattr(gate, name)
    original = inspect.unwrap(function)
    assert isinstance(original, types.FunctionType)
    return original


def plain_callees(codes: Iterable[types.CodeType]) -> list[str]:
    names = set().union(*(stop_timings.code_names(code) for code in codes)) - SKIPPED
    return [
        name
        for name in sorted(names)
        if isinstance(getattr(gate, name, None), types.FunctionType)
        and not unwrapped(name).__code__.co_flags & stop_timings.GENERATOR_FLAGS
    ]


def untimed(names: Iterable[str], module: types.ModuleType = gate) -> list[str]:
    return [name for name in names if inspect.unwrap(getattr(module, name)) is getattr(module, name)]


def decision_codes() -> list[types.CodeType]:
    return [gate.decided.__code__, *(phase.__code__ for phase in gate.DECIDE_PHASES)]


def test_every_function_the_decision_calls_directly_is_timed() -> None:
    assert untimed(plain_callees(decision_codes())) == []


def test_every_function_two_calls_below_a_decide_phase_is_timed() -> None:
    second = plain_callees([unwrapped(name).__code__ for name in plain_callees(decision_codes())])
    assert second
    assert untimed(second) == []


def test_control_a_function_only_the_entry_reaches_is_not_timed() -> None:
    assert inspect.unwrap(gate.envelope) is gate.envelope


def closure_callees() -> list[str]:
    direct = stop_timings.code_names(work_product_closure.closure_problem.__code__) - {
        work_product_closure.CLOSURE_PROBLEM
    }
    return [
        name
        for name in sorted(direct)
        if isinstance(getattr(work_product_closure, name, None), types.FunctionType)
        and not getattr(work_product_closure, name).__code__.co_flags & stop_timings.GENERATOR_FLAGS
    ]


def test_every_function_the_closure_check_calls_directly_is_timed_under_its_prefix() -> None:
    assert untimed(closure_callees(), work_product_closure) == []


def test_a_prefixed_copy_records_under_the_prefixed_name() -> None:
    name = word()
    namespace: dict[str, Any] = {name: lambda: None}
    stop_timings.wrap(namespace, [name], work_product_closure.TIMING_PREFIX)
    namespace[name]()
    assert list(stop_timings.TIMINGS) == [work_product_closure.TIMING_PREFIX + name]


def leaf() -> None:
    return None


def middle() -> None:
    return leaf()


def root() -> None:
    return middle()


def rows() -> Iterator[None]:
    yield None


def generator_caller() -> list[None]:
    return list(rows())


def namespace_of(*functions: Callable[..., object]) -> dict[str, Any]:
    return {function.__name__: function for function in functions}


def test_two_levels_reaches_a_callee_of_a_callee() -> None:
    found = stop_timings.two_levels([root], namespace_of(leaf, middle, root))
    assert found == sorted([leaf.__name__, middle.__name__])


def test_the_derivation_finds_a_function_the_code_calls_by_name() -> None:
    assert stop_timings.callees([middle.__code__], namespace_of(leaf, middle)) == [leaf.__name__]


def test_control_the_derivation_skips_a_generator_function() -> None:
    assert stop_timings.callees([generator_caller.__code__], namespace_of(rows, generator_caller)) == []


def two_spans() -> tuple[str, float, str, float]:
    fast = float(generated.number())
    return word(), fast, word(), fast + generated.number()


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def fields(line: str) -> list[str]:
    return line.removesuffix(text_lines.LINE_END).split(hook_timings.FIELD_JOIN)


def check_field(name: str, spent: float, calls: int) -> str:
    return stop_timings.CHECK_FIELD.format(name=name, spent=spent, calls=calls)


def timing(spent: float) -> tuple[float, int]:
    return spent, generated.number()


def own_field(total: float, *spent: float) -> str:
    return stop_timings.OWN_FIELD.format(own=total - sum(spent))


def test_the_checks_and_decides_own_body_add_up_to_the_whole() -> None:
    fast_name, fast, slow_name, slow = two_spans()
    total, setup = fast + slow + generated.number(), float(generated.number())
    stop_timings.TIMINGS.update({fast_name: timing(fast), slow_name: timing(slow)})
    shown = fields(stop_timings.timings_line(gate.SESSION, word(), total, setup, moment()))
    expected = [
        stop_timings.SETUP_FIELD.format(setup=setup),
        hook_timings.TOTAL_FIELD.format(total=total),
        own_field(total, fast, slow),
    ]
    assert [field for field in expected if field not in shown] == []


def test_the_line_lists_each_check_slowest_first() -> None:
    fast_name, fast, slow_name, slow = two_spans()
    fast_calls, slow_calls = generated.number(), generated.number()
    stop_timings.TIMINGS.update({fast_name: (fast, fast_calls), slow_name: (slow, slow_calls)})
    total, signal, when = fast + slow + generated.number(), word(), moment()
    shown = fields(stop_timings.timings_line(gate.SESSION, signal, total, None, when))
    assert shown == [
        when.isoformat(),
        gate.SESSION,
        signal,
        stop_timings.UNKNOWN_SETUP,
        hook_timings.TOTAL_FIELD.format(total=total),
        own_field(total, fast, slow),
        check_field(slow_name, slow, slow_calls),
        check_field(fast_name, fast, fast_calls),
    ]


def test_a_timed_copy_returns_what_the_check_returned_and_counts_the_call() -> None:
    name, answer = word(), word()
    copy = stop_timings.timed(name, lambda value: value)
    assert copy(answer) == answer
    assert picks.second(stop_timings.TIMINGS[name]) == stop_timings.ONE_CALL


class Planted(LookupError):
    pass


def failing() -> NoReturn:
    raise Planted


def test_a_timed_copy_raises_what_the_check_raised_and_still_counts_the_call() -> None:
    name = word()
    check = stop_timings.timed(name, failing)
    with pytest.raises(Planted):
        check()
    assert picks.second(stop_timings.TIMINGS[name]) == stop_timings.ONE_CALL


def test_wrap_leaves_a_name_the_namespace_lacks_alone() -> None:
    namespace: dict[Any, Any] = {}
    stop_timings.wrap(namespace, [word()])
    assert namespace == {}


def test_write_appends_the_line_to_timings_log() -> None:
    files, root_folder = FakeFiles(), folder(word())
    session, signal, total = generated.session_id(), word(), float(generated.number())
    when = moment()
    stop_timings.write(root_folder, session, signal, total, files=files, record=dropped, now=when)
    expected = stop_timings.timings_line(session, signal, total, None, when)
    assert files.read_text(os.path.join(root_folder, stop_timings.TIMINGS_FILE)) == expected


def test_write_to_a_missing_folder_writes_nothing_and_records_why() -> None:
    files, root_folder, errors = RefusingAppends(), folder(word()), list[BaseException]()
    stop_timings.write(
        root_folder, generated.session_id(), word(), float(generated.number()), files=files, record=errors.append
    )
    assert (files.exists(root_folder), [type(error) for error in errors]) == (False, [FileNotFoundError])


def over_budget() -> tuple[float, float, str, float]:
    budget = float(generated.number())
    return budget, budget + generated.number(), word(), float(generated.number())


def test_must_name_the_slowest_check_when_a_stop_runs_over_its_budget() -> None:
    budget, total, _, _ = over_budget()
    fast_name, fast, slow_name, slow = two_spans()
    expected = stop_timings.LATENCY_ALARM.format(
        total=total, budget=budget, check=stop_timings.SLOWEST_CHECK.format(name=slow_name, spent=slow)
    )
    timings = {fast_name: timing(fast), slow_name: timing(slow)}
    assert stop_timings.latency_alarm(total, budget, timings) == expected


def test_control_a_stop_exactly_at_its_budget_raises_no_alarm() -> None:
    budget, _, slow, spent = over_budget()
    assert stop_timings.latency_alarm(budget, budget, {slow: timing(spent)}) is None


def test_control_no_budget_raises_no_alarm() -> None:
    _, total, slow, spent = over_budget()
    assert stop_timings.latency_alarm(total, None, {slow: timing(spent)}) is None


def test_must_say_no_check_was_timed_when_an_over_budget_stop_timed_none() -> None:
    budget, total, _, _ = over_budget()
    expected = stop_timings.LATENCY_ALARM.format(total=total, budget=budget, check=stop_timings.NO_CHECK)
    assert stop_timings.latency_alarm(total, budget, {}) == expected


def test_must_read_the_budget_from_its_setting() -> None:
    budget = float(generated.number())
    assert stop_timings.budget_in({env_names.HARNESS_STOP_BUDGET_MILLISECONDS: str(budget)}) == budget


def test_control_an_unset_budget_is_none() -> None:
    assert stop_timings.budget_in({}) is None


def test_control_an_unparsable_budget_is_none() -> None:
    assert stop_timings.budget_in({env_names.HARNESS_STOP_BUDGET_MILLISECONDS: word()}) is None


def test_control_a_non_positive_budget_is_none() -> None:
    setting = {env_names.HARNESS_STOP_BUDGET_MILLISECONDS: str(-generated.number())}
    assert stop_timings.budget_in(setting) is None


def test_must_show_the_alarm_as_the_only_message_of_no_output() -> None:
    alarm = generated.text()
    assert written(stop_timings.with_alarm(None, alarm)) == {claude_code_protocol.SYSTEM_MESSAGE: alarm}


def test_must_keep_every_field_of_an_output_beside_the_alarm() -> None:
    alarm, key, value = generated.text(), word(), generated.text()
    shown = written(stop_timings.with_alarm(json.dumps({key: value}), alarm))
    assert shown == {key: value, claude_code_protocol.SYSTEM_MESSAGE: alarm}


def test_must_append_the_alarm_to_a_message_the_output_already_shows() -> None:
    alarm, held = generated.text(), generated.text()
    shown = written(stop_timings.with_alarm(json.dumps({claude_code_protocol.SYSTEM_MESSAGE: held}), alarm))
    assert shown[claude_code_protocol.SYSTEM_MESSAGE] == held + text_lines.LINE_END + alarm


def test_must_alarm_an_output_from_the_budget_its_settings_name() -> None:
    budget, total, slow, spent = over_budget()
    stop_timings.TIMINGS[slow] = timing(spent)
    budgeted = {env_names.HARNESS_STOP_BUDGET_MILLISECONDS: str(budget)}
    shown = written(stop_timings.alarmed(None, total, budgeted, dict))
    assert shown == {
        claude_code_protocol.SYSTEM_MESSAGE: stop_timings.latency_alarm(total, budget, stop_timings.TIMINGS)
    }


def test_must_render_the_alarm_through_the_messages_override() -> None:
    budget, total, slow, spent = over_budget()
    stop_timings.TIMINGS[slow] = timing(spent)
    override = word() + stop_timings.LATENCY_ALARM
    budgeted = {env_names.HARNESS_STOP_BUDGET_MILLISECONDS: str(budget)}
    shown = written(stop_timings.alarmed(None, total, budgeted, lambda: {stop_timings.LATENCY_ALARM.key: override}))
    check = stop_timings.SLOWEST_CHECK.format(name=slow, spent=spent)
    assert shown == {claude_code_protocol.SYSTEM_MESSAGE: override.format(total=total, budget=budget, check=check)}


def test_control_no_alarm_leaves_the_output_unchanged() -> None:
    output = json.dumps({word(): generated.text()})
    assert stop_timings.with_alarm(output, None) is output
