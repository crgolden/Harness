from unittest import mock

from harness.hooks import invoke_hook_dispatcher as dispatcher
from harness.hooks import transcript_index
from harness.shared import claude_code_protocol, messages
from harness.testing import generated
from tests import picks
from tests.hooks.dispatch_bench import Bench, call_payload, gates, judged, judging, routed, said, verdict


def name() -> str:
    return generated.lowercase_token()


def test_must_route_a_gate_for_every_tool_to_any_tool() -> None:
    gate = name()
    assert dispatcher.applicable(((gate, dispatcher.ALL_TOOLS, judged),), generated.uppercase_token()) == [
        (gate, judged)
    ]


def test_must_route_a_listed_gate_to_its_tool() -> None:
    gate, tool = name(), generated.uppercase_token()
    assert dispatcher.applicable(((gate, (tool,), judged),), tool) == [(gate, judged)]


def test_control_a_listed_gate_never_judges_another_tool() -> None:
    gate = name()
    assert dispatcher.applicable(((gate, (generated.uppercase_token(),), judged),), name()) == []


def test_must_run_the_page_read_reminder_after_every_tool() -> None:
    assert dispatcher.INVOKE_PAGE_READ_REMINDER in routed(dispatcher.POST_REMINDERS, generated.uppercase_token())


def test_must_run_the_deferred_refusal_reminder_after_every_tool() -> None:
    reminders = routed(dispatcher.POST_REMINDERS, generated.uppercase_token())
    assert dispatcher.INVOKE_DEFERRED_REFUSAL_REMINDER in reminders


def test_must_route_a_monitor_call_to_the_main_checkout_gate() -> None:
    assert dispatcher.INVOKE_MAIN_CHECKOUT_GATE in routed(dispatcher.PRE_GATES, dispatcher.MONITOR)


def test_must_route_a_glob_to_the_cadence_gate() -> None:
    assert dispatcher.INVOKE_GATE_CADENCE_GATE in routed(dispatcher.PRE_GATES, claude_code_protocol.GLOB)


def test_must_take_a_decision_and_a_reason_as_a_verdict() -> None:
    assert dispatcher.is_verdict(verdict(dispatcher.ASK))


def test_control_a_third_element_makes_no_verdict() -> None:
    assert not dispatcher.is_verdict((dispatcher.DENY, generated.text(), generated.number()))


def test_control_a_decision_the_host_does_not_know_makes_no_verdict() -> None:
    assert not dispatcher.is_verdict(verdict(name()))


def test_control_a_reason_that_is_no_text_makes_no_verdict() -> None:
    assert not dispatcher.is_verdict((dispatcher.ALLOW, generated.number()))


def test_control_a_reason_that_is_a_plain_string_makes_no_verdict() -> None:
    assert not dispatcher.is_verdict((dispatcher.DENY, generated.text()))


def test_must_take_a_defer_with_no_reason_as_a_verdict() -> None:
    assert dispatcher.is_verdict((dispatcher.DEFER, None))


def test_must_take_an_allow_with_no_reason_as_a_verdict() -> None:
    assert dispatcher.is_verdict((dispatcher.ALLOW, None))


def test_control_a_deny_with_no_reason_makes_no_verdict() -> None:
    assert not dispatcher.is_verdict((dispatcher.DENY, None))


def test_control_an_ask_with_no_reason_makes_no_verdict() -> None:
    assert not dispatcher.is_verdict((dispatcher.ASK, None))


def test_control_a_blank_reason_makes_no_verdict() -> None:
    assert not dispatcher.is_verdict((dispatcher.DENY, messages.Text(generated.blank())))


def test_must_take_nothing_or_text_as_a_reminder() -> None:
    assert [dispatcher.is_reminder(None), dispatcher.is_reminder(said())] == [True, True]


def test_control_a_plain_string_is_no_reminder() -> None:
    assert not dispatcher.is_reminder(generated.text())


def test_control_a_verdict_is_no_reminder() -> None:
    assert not dispatcher.is_reminder(verdict(dispatcher.DENY))


def test_must_judge_every_applicable_gate_and_keep_each_outcome_in_order() -> None:
    first, second = name(), name()
    ruled, kept = verdict(dispatcher.DENY), verdict(dispatcher.ALLOW)
    bench = Bench({first: judging(ruled), second: judging(kept)})
    results = dispatcher.run(gates(first, second), call_payload(name()), dispatcher.is_verdict, bench.dispatch())
    assert results == [(first, ruled, None), (second, kept, None)]


def test_must_hand_every_gate_the_payload_and_the_dispatchs_environment_files_and_adapters() -> None:
    gate = name()
    module = judging(verdict(dispatcher.DEFER))
    bench = Bench({gate: module}, {name(): name()})
    payload = call_payload(name())
    dispatcher.run(gates(gate), payload, dispatcher.is_verdict, bench.dispatch())
    module.judge.assert_called_once_with(dispatcher.Call(payload, bench.environ, bench.files, bench.adapters))


def test_must_record_a_gate_that_cannot_be_imported_and_never_judge_it() -> None:
    gate = name()
    bench = Bench()
    [(found, outcome, failure)] = dispatcher.run(
        gates(gate), call_payload(name()), dispatcher.is_verdict, bench.dispatch()
    )
    assert (found, outcome, bench.error_types()) == (gate, None, [KeyError])
    assert KeyError.__name__ in str(failure)


def test_must_record_a_gate_whose_judgment_raises_and_name_its_error() -> None:
    gate = name()
    bench = Bench({gate: judging(LookupError(generated.text()))})
    [(_, outcome, failure)] = dispatcher.run(gates(gate), call_payload(name()), dispatcher.is_verdict, bench.dispatch())
    assert (outcome, bench.error_types()) == (None, [LookupError])
    assert LookupError.__name__ in str(failure)


def test_must_fail_a_gate_that_returns_no_verdict_naming_what_it_returned() -> None:
    gate, returned = name(), generated.text()
    bench = Bench({gate: judging(returned)})
    results = dispatcher.run(gates(gate), call_payload(name()), dispatcher.is_verdict, bench.dispatch())
    assert results == [(gate, None, dispatcher.NOT_A_VERDICT.format(outcome=repr(returned)))]


def test_must_fail_a_gate_that_exits_instead_of_returning_a_verdict() -> None:
    gate = name()
    bench = Bench({gate: judging(SystemExit())})
    results = dispatcher.run(gates(gate), call_payload(name()), dispatcher.is_verdict, bench.dispatch())
    assert (results, bench.error_types()) == ([(gate, None, dispatcher.ENDED_WITHOUT_A_VERDICT)], [RuntimeError])


def test_must_fail_a_gate_whose_import_exits_and_every_gate_after_it() -> None:
    first, second = name(), name()
    bench = Bench({first: SystemExit(), second: judging(verdict(dispatcher.ALLOW))})
    results = dispatcher.run(gates(first, second), call_payload(name()), dispatcher.is_verdict, bench.dispatch())
    assert results == [
        (first, None, dispatcher.ENDED_WITHOUT_BEING_IMPORTED),
        (second, None, dispatcher.NOT_ATTEMPTED),
    ]


def test_must_time_each_gates_import_and_note_its_judgment_with_its_decision() -> None:
    gate = name()
    bench = Bench({gate: judging(verdict(dispatcher.ASK))})
    dispatcher.run(gates(gate), call_payload(name()), dispatcher.is_verdict, bench.dispatch())
    assert bench.clock.added == [
        (dispatcher.IMPORT + gate, bench.clock.elapsed(), None),
        (dispatcher.GATE + gate, bench.clock.elapsed(), dispatcher.ASK),
    ]


def test_must_note_an_import_that_failed_on_the_clock() -> None:
    gate = name()
    bench = Bench()
    dispatcher.run(gates(gate), call_payload(name()), dispatcher.is_verdict, bench.dispatch())
    assert bench.clock.added == [(dispatcher.IMPORT + gate, bench.clock.elapsed(), dispatcher.FAILED)]


def test_must_note_a_judgment_that_raised_failed_on_the_clock() -> None:
    gate = name()
    bench = Bench({gate: judging(LookupError())})
    dispatcher.run(gates(gate), call_payload(name()), dispatcher.is_verdict, bench.dispatch())
    assert picks.last(bench.clock.added) == (dispatcher.GATE + gate, bench.clock.elapsed(), dispatcher.FAILED)


def test_must_note_an_outcome_that_is_no_verdict_failed_on_the_clock() -> None:
    gate = name()
    bench = Bench({gate: judging(generated.text())})
    dispatcher.run(gates(gate), call_payload(name()), dispatcher.is_verdict, bench.dispatch())
    assert picks.last(bench.clock.added) == (dispatcher.GATE + gate, bench.clock.elapsed(), dispatcher.FAILED)


def test_must_note_a_reminder_that_had_something_to_say_on_the_clock() -> None:
    gate = name()
    bench = Bench({gate: judging(said())})
    dispatcher.run(gates(gate), call_payload(name()), dispatcher.is_reminder, bench.dispatch())
    assert picks.last(bench.clock.added) == (dispatcher.GATE + gate, bench.clock.elapsed(), dispatcher.REMINDER)


def test_must_hand_back_what_a_guarded_check_returned() -> None:
    value = generated.text()
    bench = Bench()
    assert dispatcher.guarded(mock.Mock(return_value=value), bench.dispatch().record) == (value, None)
    assert bench.errors == []


def test_must_run_a_guarded_check_under_the_callers_watch() -> None:
    bench = Bench()
    with transcript_index.watched() as watch:
        seen, _ = dispatcher.guarded(transcript_index.current_watch, bench.dispatch().record)
    assert seen is watch


def test_control_a_guarded_check_outside_any_watch_runs_under_none() -> None:
    bench = Bench()
    assert dispatcher.guarded(transcript_index.current_watch, bench.dispatch().record) == (None, None)


def test_must_record_a_guarded_check_that_raised_and_name_its_error() -> None:
    bench = Bench()
    value, failure = dispatcher.guarded(mock.Mock(side_effect=LookupError()), bench.dispatch().record)
    assert (value, bench.error_types()) == (None, [LookupError])
    assert LookupError.__name__ in str(failure)


def test_must_record_a_guarded_check_that_exited_without_returning() -> None:
    bench = Bench()
    check = mock.Mock(side_effect=SystemExit())
    check.__name__ = name()
    assert dispatcher.guarded(check, bench.dispatch().record) == (None, dispatcher.ENDED_WITHOUT_RETURNING)
    assert bench.error_types() == [RuntimeError]


def test_must_describe_each_failure_under_its_gates_name() -> None:
    first, second, why, other = name(), name(), generated.text(), generated.text()
    assert dispatcher.describe([(first, why), (second, other)]) == (
        dispatcher.FAILURE_LINE.format(name=first, failure=why)
        + dispatcher.REASON_JOIN
        + dispatcher.FAILURE_LINE.format(name=second, failure=other)
    )
