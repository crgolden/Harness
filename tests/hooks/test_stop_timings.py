import inspect
import types
from collections.abc import Callable, Iterable, Iterator
from typing import Any, NoReturn

import pytest

from harness.hooks import hook_timings, stop_timings, work_product_closure
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol, utc_marks
from harness.testing import generated
from tests import picks
from tests.words import word

SKIPPED = {check.DECIDE, check.DECIDED}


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


def test_must_record_a_spanned_step_under_its_name_and_return_its_result() -> None:
    name, result = word(), word()
    assert stop_timings.spanned(name, lambda: result) == result
    assert picks.second(stop_timings.TIMINGS[name]) == hook_timings.ONE_CALL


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
    assert timings == {inner: (spent, hook_timings.ONE_CALL), outer: (own, hook_timings.ONE_CALL)}


def unwrapped(name: str) -> types.FunctionType:
    function = getattr(check, name)
    original = inspect.unwrap(function)
    assert isinstance(original, types.FunctionType)
    return original


def plain_callees(codes: Iterable[types.CodeType]) -> list[str]:
    names = set().union(*(stop_timings.code_names(code) for code in codes)) - SKIPPED
    return [
        name
        for name in sorted(names)
        if isinstance(getattr(check, name, None), types.FunctionType)
        and not unwrapped(name).__code__.co_flags & stop_timings.GENERATOR_FLAGS
    ]


def untimed(names: Iterable[str], module: types.ModuleType = check) -> list[str]:
    return [name for name in names if inspect.unwrap(getattr(module, name)) is getattr(module, name)]


def decision_codes() -> list[types.CodeType]:
    return [check.decided.__code__, *(phase.__code__ for phase in check.DECIDE_PHASES)]


def test_every_function_the_decision_calls_directly_is_timed() -> None:
    assert untimed(plain_callees(decision_codes())) == []


def test_every_function_two_calls_below_a_decide_phase_is_timed() -> None:
    second = plain_callees([unwrapped(name).__code__ for name in plain_callees(decision_codes())])
    assert second
    assert untimed(second) == []


def test_control_a_function_only_the_entry_reaches_is_not_timed() -> None:
    assert inspect.unwrap(check.envelope) is check.envelope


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


def test_must_name_every_generator_kind_as_the_interpreter_does() -> None:
    named = inspect.CO_GENERATOR | inspect.CO_ITERABLE_COROUTINE | inspect.CO_ASYNC_GENERATOR
    assert named == stop_timings.GENERATOR_FLAGS


def test_a_timed_copy_returns_what_the_check_returned_and_counts_the_call() -> None:
    name, answer = word(), word()
    copy = stop_timings.timed(name, lambda value: value)
    assert copy(answer) == answer
    assert picks.second(stop_timings.TIMINGS[name]) == hook_timings.ONE_CALL


class Planted(LookupError):
    pass


def failing() -> NoReturn:
    raise Planted


def test_a_timed_copy_raises_what_the_check_raised_and_still_counts_the_call() -> None:
    name = word()
    timed = stop_timings.timed(name, failing)
    with pytest.raises(Planted):
        timed()
    assert picks.second(stop_timings.TIMINGS[name]) == hook_timings.ONE_CALL


def test_must_fold_each_timed_check_and_the_time_none_covers_into_the_run_s_clock() -> None:
    name, spent, calls = word(), float(generated.number()), generated.number()
    elapsed = float(generated.number())
    clock = hook_timings.Clock(now=readings(hook_timings.NO_TIME, elapsed))
    stop_timings.TIMINGS[name] = (spent, calls)
    stop_timings.fold(clock)
    untimed_spent = elapsed * utc_marks.MILLISECONDS_PER_SECOND - spent
    assert (clock.spans, clock.calls) == (
        {name: spent, stop_timings.UNTIMED_SPAN: untimed_spent},
        {name: calls, stop_timings.UNTIMED_SPAN: hook_timings.ONE_CALL},
    )


def test_must_name_the_stop_s_event_session_and_settled_signal() -> None:
    session, signal = generated.session_id(), word()
    stop_timings.settled(session, signal)
    named = hook_timings.run_fields(claude_code_protocol.STOP_EVENT, session)
    assert stop_timings.run_fields() == [*named, (stop_timings.SIGNAL_FIELD, signal)]


def test_control_a_reset_forgets_the_last_stop_s_session_and_signal() -> None:
    stop_timings.settled(generated.session_id(), word())
    stop_timings.reset()
    named = hook_timings.run_fields(claude_code_protocol.STOP_EVENT, None)
    assert stop_timings.run_fields() == [*named, (stop_timings.SIGNAL_FIELD, None)]


def test_wrap_leaves_a_name_the_namespace_lacks_alone() -> None:
    namespace: dict[Any, Any] = {}
    stop_timings.wrap(namespace, [word()])
    assert namespace == {}
