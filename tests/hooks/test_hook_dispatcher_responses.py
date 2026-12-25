import json

import pytest

from harness import launch_dispatcher
from harness.hooks import invoke_hook_dispatcher as dispatcher
from harness.shared import claude_code_protocol as protocol
from harness.shared import env_names, messages, safe_names, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import narrowed
from tests.hooks.dispatch_bench import (
    READ_CLOSED,
    READ_OPENED,
    Bench,
    answering,
    call_payload,
    modules_for,
    quiet_stages,
    routed,
    said,
    transcript,
    verdict,
)
from tests.transcripts import transcript_fixtures

NON_ASCII = "é"
QUARANTINE_IMPORT = dispatcher.IMPORT + dispatcher.SESSION_QUARANTINE


def tool() -> str:
    return generated.uppercase_token()


def denied(reason: str) -> dict[str, object]:
    return {protocol.HOOK_SPECIFIC_OUTPUT: dispatcher.decision_output(dispatcher.DENY, reason)}


def over_budget(heaviest: tuple[str, float] | None) -> tuple[Bench, float, dict[str, object]]:
    budget = float(generated.number())
    bench = Bench(environ={env_names.HARNESS_HOOK_BUDGET_MILLISECONDS: str(budget)})
    bench.clock.spent = budget + generated.number()
    bench.clock.heaviest = heaviest
    return bench, budget, {protocol.HOOK_EVENT_NAME: tool()}


def alarm(bench: Bench, budget: float, payload: dict[str, object], check: str, spent: float) -> str:
    return messages.render(
        messages.text(
            dispatcher.OVER_BUDGET,
            event=payload[protocol.HOOK_EVENT_NAME],
            total=bench.clock.spent,
            budget=budget,
            check=check,
            spent=spent,
        ),
        bench.catalog,
    )


def test_must_name_the_slowest_check_of_a_call_over_its_budget() -> None:
    heaviest = (tool(), float(generated.number()))
    bench, budget, payload = over_budget(heaviest)
    found = dispatcher.with_budget(payload, None, bench.dispatch())
    assert found == {protocol.SYSTEM_MESSAGE: alarm(bench, budget, payload, *heaviest)}


def test_must_keep_the_output_and_add_the_alarm_after_its_own_message() -> None:
    heaviest = (tool(), float(generated.number()))
    bench, budget, payload = over_budget(heaviest)
    held, decided = generated.text(), denied(generated.text())
    found = dispatcher.with_budget(payload, {**decided, protocol.SYSTEM_MESSAGE: held}, bench.dispatch())
    expected = held + text_lines.LINE_END + alarm(bench, budget, payload, *heaviest)
    assert found == {**decided, protocol.SYSTEM_MESSAGE: expected}


def test_must_name_no_timed_check_when_none_was_timed() -> None:
    bench, budget, payload = over_budget(None)
    found = dispatcher.with_budget(payload, None, bench.dispatch())
    expected = alarm(bench, budget, payload, dispatcher.UNTIMED_CHECK, bench.clock.spent)
    assert found == {protocol.SYSTEM_MESSAGE: expected}


def test_control_a_call_within_its_budget_keeps_its_output_unchanged() -> None:
    bench, budget, payload = over_budget((tool(), float(generated.number())))
    bench.clock.spent = budget
    decided = denied(generated.text())
    assert dispatcher.with_budget(payload, decided, bench.dispatch()) is decided


def test_must_hold_every_hook_to_the_default_budget_with_no_setting() -> None:
    assert dispatcher.budget_in({}) == dispatcher.HOOK_BUDGET_MILLISECONDS


def test_must_read_the_budget_setting() -> None:
    budget = float(generated.number())
    assert dispatcher.budget_in({env_names.HARNESS_HOOK_BUDGET_MILLISECONDS: str(budget)}) == budget


def test_control_an_unreadable_budget_setting_keeps_the_default() -> None:
    environ = {env_names.HARNESS_HOOK_BUDGET_MILLISECONDS: generated.lowercase_token()}
    assert dispatcher.budget_in(environ) == dispatcher.HOOK_BUDGET_MILLISECONDS


def test_control_a_budget_of_no_time_keeps_the_default() -> None:
    environ = {env_names.HARNESS_HOOK_BUDGET_MILLISECONDS: str(-generated.number())}
    assert dispatcher.budget_in(environ) == dispatcher.HOOK_BUDGET_MILLISECONDS


def test_must_let_a_deny_win_over_an_allow() -> None:
    denial = verdict(dispatcher.DENY)
    assert dispatcher.merge([verdict(dispatcher.ALLOW), denial]) == denial


def test_must_let_an_ask_win_over_an_allow() -> None:
    question = verdict(dispatcher.ASK)
    assert dispatcher.merge([verdict(dispatcher.ALLOW), question]) == question


def test_must_keep_every_reason_of_the_winning_decision_and_skip_an_absent_one() -> None:
    first, second = verdict(dispatcher.ALLOW), verdict(dispatcher.ALLOW)
    merged = dispatcher.merge([first, (dispatcher.ALLOW, None), second])
    assert merged == (dispatcher.ALLOW, picks.second(first) + dispatcher.REASON_JOIN + picks.second(second))


def test_must_merge_allows_carrying_no_reason_to_an_allow_with_none() -> None:
    assert dispatcher.merge([(dispatcher.ALLOW, None), (dispatcher.DEFER, None)]) == (dispatcher.ALLOW, None)


def test_must_print_an_allow_with_no_reason_without_a_reason_field() -> None:
    assert dispatcher.decision_output(dispatcher.ALLOW, None) == {
        protocol.HOOK_EVENT_NAME_OUTPUT: protocol.PRE_TOOL_USE,
        protocol.PERMISSION_DECISION: dispatcher.ALLOW,
    }


def test_control_every_check_deferring_leaves_the_call_out_of_scope() -> None:
    assert dispatcher.merge([verdict(dispatcher.DEFER)]) == dispatcher.NOT_IN_SCOPE


def test_must_add_the_help_line_after_a_denials_own_reason() -> None:
    reason = said()
    assert dispatcher.helped(reason) == reason + dispatcher.REASON_JOIN + dispatcher.CHECKS_HELP


def test_must_add_the_help_line_only_once() -> None:
    once = dispatcher.helped(said())
    assert dispatcher.helped(once) == once


def test_must_give_a_denial_with_no_reason_the_help_line_alone() -> None:
    assert dispatcher.helped(None) == messages.text(dispatcher.CHECKS_HELP)


def test_must_merge_the_verdicts_of_every_check_judging_a_tool() -> None:
    name = tool()
    modules = modules_for(dispatcher.PRE_CHECKS, name, verdict(dispatcher.DEFER))
    denial = verdict(dispatcher.DENY)
    modules[dispatcher.INVOKE_GOAL_CHECK] = answering(denial)
    assert dispatcher.pre_tool_use(call_payload(name), transcript(), Bench(modules).dispatch()) == denial


def test_must_deny_a_call_a_check_could_not_judge_naming_that_check() -> None:
    name = tool()
    modules = modules_for(dispatcher.PRE_CHECKS, name, verdict(dispatcher.DEFER))
    del modules[dispatcher.INVOKE_GOAL_CHECK]
    bench = Bench(modules)
    decision, reason = dispatcher.pre_tool_use(call_payload(name), transcript(), bench.dispatch())
    assert (decision, bench.error_types()) == (dispatcher.DENY, [KeyError])
    said = narrowed(reason, messages.Text)
    assert messages.holds(said, dispatcher.FAILURE_LINE)
    assert dispatcher.INVOKE_GOAL_CHECK in said
    assert bench.checkout in said


def test_must_name_the_command_no_check_could_judge() -> None:
    name, command = tool(), generated.text()
    modules = modules_for(dispatcher.PRE_CHECKS, name, verdict(dispatcher.DEFER))
    del modules[dispatcher.INVOKE_GOAL_CHECK]
    payload = call_payload(name, tool_input={protocol.COMMAND: command})
    _, reason = dispatcher.pre_tool_use(payload, transcript(), Bench(modules).dispatch())
    assert dispatcher.UNJUDGED_CALL.format(tool=name, target=command) in narrowed(reason, str)


def test_control_a_call_with_no_command_or_path_is_named_by_its_whole_input() -> None:
    name, given = tool(), {generated.lowercase_token(): generated.text()}
    modules = modules_for(dispatcher.PRE_CHECKS, name, verdict(dispatcher.DEFER))
    del modules[dispatcher.INVOKE_GOAL_CHECK]
    _, reason = dispatcher.pre_tool_use(call_payload(name, tool_input=given), transcript(), Bench(modules).dispatch())
    assert dispatcher.UNJUDGED_CALL.format(tool=name, target=json.dumps(given)) in narrowed(reason, str)


def test_control_every_check_judging_names_no_unjudged_call() -> None:
    name = tool()
    modules = modules_for(dispatcher.PRE_CHECKS, name, verdict(dispatcher.DEFER))
    modules[dispatcher.INVOKE_GOAL_CHECK] = answering(verdict(dispatcher.DENY))
    _, reason = dispatcher.pre_tool_use(call_payload(name), transcript(), Bench(modules).dispatch())
    assert not messages.holds(narrowed(reason, messages.Text), dispatcher.UNJUDGED_CALL)


def test_must_keep_every_checks_denial_beside_a_check_that_could_not_judge() -> None:
    name = tool()
    modules = modules_for(dispatcher.PRE_CHECKS, name, verdict(dispatcher.DEFER))
    del modules[dispatcher.INVOKE_GOAL_CHECK]
    denial = verdict(dispatcher.DENY)
    modules[dispatcher.INVOKE_PEER_MESSAGE_CHECK] = answering(denial)
    _, reason = dispatcher.pre_tool_use(call_payload(name), transcript(), Bench(modules).dispatch())
    assert narrowed(reason, str).endswith(dispatcher.REASON_JOIN + picks.second(denial))


def test_must_let_a_reply_tool_through_a_check_that_could_not_judge() -> None:
    modules = modules_for(dispatcher.PRE_CHECKS, protocol.SEND_MESSAGE, verdict(dispatcher.DEFER))
    del modules[dispatcher.INVOKE_GOAL_CHECK]
    payload = call_payload(protocol.SEND_MESSAGE)
    assert dispatcher.pre_tool_use(payload, transcript(), Bench(modules).dispatch()) == dispatcher.NOT_IN_SCOPE


def test_must_join_every_reminder_into_one_context() -> None:
    name = tool()
    first, second = said(), said()
    modules = {
        **modules_for(dispatcher.POST_REMINDERS, name, None),
        dispatcher.INVOKE_PAGE_READ_REMINDER: answering(first),
        dispatcher.INVOKE_DEFERRED_REFUSAL_REMINDER: answering(second),
    }
    payload = call_payload(name, event=protocol.POST_TOOL_USE)
    assert dispatcher.post_tool_use(payload, transcript(), Bench(modules).dispatch()) == {
        protocol.HOOK_SPECIFIC_OUTPUT: {
            protocol.HOOK_EVENT_NAME_OUTPUT: protocol.POST_TOOL_USE,
            dispatcher.ADDITIONAL_CONTEXT: first + dispatcher.REASON_JOIN + second,
        }
    }


def test_control_reminders_with_nothing_to_say_print_nothing() -> None:
    name = tool()
    modules = modules_for(dispatcher.POST_REMINDERS, name, None)
    payload = call_payload(name, event=protocol.POST_TOOL_USE)
    assert dispatcher.post_tool_use(payload, transcript(), Bench(modules).dispatch()) == {}


def test_must_warn_the_operator_and_the_agent_of_a_reminder_that_could_not_run() -> None:
    name = tool()
    modules = modules_for(dispatcher.POST_REMINDERS, name, None)
    del modules[dispatcher.INVOKE_PAGE_READ_REMINDER]
    payload = call_payload(name, event=protocol.POST_TOOL_USE)
    output = dispatcher.post_tool_use(payload, transcript(), Bench(modules).dispatch())
    warning = output[protocol.SYSTEM_MESSAGE]
    assert dispatcher.INVOKE_PAGE_READ_REMINDER in warning
    assert output[protocol.HOOK_SPECIFIC_OUTPUT][dispatcher.ADDITIONAL_CONTEXT] == warning


def test_must_render_a_reminder_under_the_catalogs_override() -> None:
    name, template = tool(), generated.text()
    modules = modules_for(dispatcher.POST_REMINDERS, name, None)
    del modules[dispatcher.INVOKE_PAGE_READ_REMINDER]
    bench = Bench(modules)
    bench.catalog[dispatcher.POST_FAILURE_MESSAGE.key] = template + dispatcher.POST_FAILURE_MESSAGE
    output = dispatcher.post_tool_use(call_payload(name, event=protocol.POST_TOOL_USE), transcript(), bench.dispatch())
    assert output[protocol.SYSTEM_MESSAGE].startswith(template)


def test_must_halt_and_deny_a_pretooluse_call() -> None:
    reason = said()
    assert dispatcher.halt_output(call_payload(tool()), reason, {}) == {
        dispatcher.CONTINUE: False,
        protocol.STOP_REASON: reason,
        **denied(reason),
    }


def test_must_halt_a_posttooluse_call_without_a_permission_decision() -> None:
    reason = said()
    payload = call_payload(tool(), event=protocol.POST_TOOL_USE)
    assert dispatcher.halt_output(payload, reason, {}) == {dispatcher.CONTINUE: False, protocol.STOP_REASON: reason}


def test_must_halt_with_the_reason_rendered_under_the_catalog() -> None:
    template = generated.text()
    catalog = {dispatcher.CHECKS_HELP.key: template}
    halt = dispatcher.halt_output(call_payload(tool()), messages.text(dispatcher.CHECKS_HELP), catalog)
    assert (halt[protocol.STOP_REASON], type(halt[protocol.STOP_REASON])) == (template, str)


def test_must_halt_a_quarantined_session_with_its_records_reason() -> None:
    reason = said()
    stages = quiet_stages()
    stages[dispatcher.SESSION_QUARANTINE].halt_envelope.return_value = {protocol.STOP_REASON: reason}
    payload, session = call_payload(tool()), transcript()
    dispatch = Bench(stages).dispatch()
    module = stages[dispatcher.SESSION_QUARANTINE]
    assert dispatcher.quarantine_halt(payload, session, loaded(module), dispatch) == dispatcher.halt_output(
        payload, reason, {}
    )
    module.process_quarantine.assert_called_once_with(dispatch.adapters)
    module.halt_envelope.assert_called_once_with(
        payload[protocol.SESSION_ID], session, module.process_quarantine.return_value
    )


def loaded(module: object) -> dispatcher.Guarded:
    return module, None


def test_control_a_session_with_no_quarantine_record_is_not_halted() -> None:
    stages = quiet_stages()
    module = loaded(stages[dispatcher.SESSION_QUARANTINE])
    assert dispatcher.quarantine_halt(call_payload(tool()), transcript(), module, Bench(stages).dispatch()) is None


def test_must_halt_a_session_whose_quarantine_record_cannot_be_judged() -> None:
    stages = quiet_stages()
    stages[dispatcher.SESSION_QUARANTINE].halt_envelope.side_effect = LookupError()
    bench = Bench(stages)
    module = loaded(stages[dispatcher.SESSION_QUARANTINE])
    halt = dispatcher.quarantine_halt(call_payload(tool()), transcript(), module, bench.dispatch())
    assert halt is not None
    assert (halt[dispatcher.CONTINUE], bench.error_types()) == (False, [LookupError])
    assert dispatcher.SESSION_QUARANTINE in halt[protocol.STOP_REASON]


def test_must_halt_a_session_whose_quarantine_check_could_not_be_loaded() -> None:
    stages = quiet_stages()
    halt = dispatcher.quarantine_halt(
        call_payload(tool()), transcript(), (None, generated.text()), Bench(stages).dispatch()
    )
    assert halt is not None
    assert halt[dispatcher.CONTINUE] is False
    stages[dispatcher.SESSION_QUARANTINE].halt_envelope.assert_not_called()


def test_must_name_the_call_a_crashed_quarantine_check_could_not_judge() -> None:
    name, command = tool(), generated.text()
    stages = quiet_stages()
    stages[dispatcher.SESSION_QUARANTINE].halt_envelope.side_effect = LookupError()
    payload = call_payload(name, tool_input={protocol.COMMAND: command})
    module = loaded(stages[dispatcher.SESSION_QUARANTINE])
    halt = dispatcher.quarantine_halt(payload, transcript(), module, Bench(stages).dispatch())
    assert halt is not None
    assert dispatcher.UNJUDGED_CALL.format(tool=name, target=command) in halt[protocol.STOP_REASON]


def test_control_a_crashed_quarantine_check_outside_a_tool_call_names_no_call() -> None:
    command = generated.text()
    stages = quiet_stages()
    stages[dispatcher.SESSION_QUARANTINE].halt_envelope.side_effect = LookupError()
    payload = call_payload(tool(), event=protocol.POST_TOOL_USE, tool_input={protocol.COMMAND: command})
    module = loaded(stages[dispatcher.SESSION_QUARANTINE])
    halt = dispatcher.quarantine_halt(payload, transcript(), module, Bench(stages).dispatch())
    assert halt is not None
    assert command not in halt[protocol.STOP_REASON]


def test_must_quarantine_and_halt_a_call_that_changes_a_check_judging_the_session() -> None:
    why, reason = generated.text(), said()
    stages = quiet_stages()
    stages[dispatcher.INVOKE_MAIN_CHECKOUT_CHECK].hook_change.return_value = why
    stages[dispatcher.SESSION_QUARANTINE].quarantine.return_value = reason
    payload = call_payload(protocol.EDIT)
    dispatch = Bench(stages).dispatch()
    assert dispatcher.eject_on_hook_change(payload, dispatch) == dispatcher.halt_output(payload, reason, {})
    stages[dispatcher.INVOKE_MAIN_CHECKOUT_CHECK].hook_change.assert_called_once_with(
        payload[protocol.TOOL_NAME], payload[protocol.TOOL_INPUT], files=dispatch.files, environ=dispatch.environ
    )
    evidence = json.dumps(
        {protocol.TOOL_NAME: payload[protocol.TOOL_NAME], protocol.TOOL_INPUT: payload[protocol.TOOL_INPUT]}
    )
    module = stages[dispatcher.SESSION_QUARANTINE]
    module.process_quarantine.assert_called_once_with(dispatch.adapters)
    module.quarantine.assert_called_once_with(
        payload[protocol.SESSION_ID], why, evidence, module.process_quarantine.return_value
    )


def test_control_a_call_changing_no_check_is_not_ejected() -> None:
    stages = quiet_stages()
    assert dispatcher.eject_on_hook_change(call_payload(protocol.EDIT), Bench(stages).dispatch()) is None
    stages[dispatcher.SESSION_QUARANTINE].quarantine.assert_not_called()


def test_control_a_posttooluse_call_is_never_judged_for_a_hook_change() -> None:
    bench = Bench()
    payload = call_payload(protocol.EDIT, event=protocol.POST_TOOL_USE)
    assert (dispatcher.eject_on_hook_change(payload, bench.dispatch()), bench.errors) == (None, [])


def test_must_leave_the_call_to_the_checks_when_the_hook_change_check_raises() -> None:
    stages = quiet_stages()
    stages[dispatcher.INVOKE_MAIN_CHECKOUT_CHECK].hook_change.side_effect = LookupError()
    bench = Bench(stages)
    assert dispatcher.eject_on_hook_change(call_payload(protocol.EDIT), bench.dispatch()) is None
    assert bench.error_types() == [LookupError]


def test_must_sweep_a_cleared_goal_for_the_payloads_session_and_transcript() -> None:
    stages = quiet_stages()
    payload, session = call_payload(tool()), transcript()
    dispatch = Bench(stages).dispatch()
    dispatcher.sweep_cleared_goal(payload, session, dispatch)
    sweep = stages[dispatcher.GOAL_CLEAR].sweep
    sweep.assert_called_once_with(payload[protocol.SESSION_ID], session, dispatch.adapters)


def test_must_record_a_sweep_that_fails_and_never_decide_the_call() -> None:
    stages = quiet_stages()
    stages[dispatcher.GOAL_CLEAR].sweep.side_effect = LookupError()
    bench = Bench(stages)
    dispatcher.sweep_cleared_goal(call_payload(tool()), transcript(), bench.dispatch())
    assert bench.error_types() == [LookupError]


def test_must_sweep_stale_caches_with_the_dispatchs_adapters() -> None:
    stages = quiet_stages()
    dispatch = Bench(stages).dispatch()
    dispatcher.sweep_stale_caches(dispatch)
    stages[dispatcher.CACHE_SWEEP].swept.assert_called_once_with(dispatch.adapters)


def test_must_record_a_cache_sweep_that_fails_and_never_decide_the_call() -> None:
    stages = quiet_stages()
    stages[dispatcher.CACHE_SWEEP].swept.side_effect = LookupError()
    bench = Bench(stages)
    dispatcher.sweep_stale_caches(bench.dispatch())
    assert bench.error_types() == [LookupError]


def test_must_sweep_stale_caches_after_a_tool_batch() -> None:
    stages = quiet_stages()
    bench = Bench(stages)
    dispatcher.respond(call_payload(tool(), event=protocol.POST_TOOL_BATCH), bench.dispatch())
    stages[dispatcher.CACHE_SWEEP].swept.assert_called_once_with(bench.adapters)


@pytest.mark.parametrize("event", [protocol.PRE_TOOL_USE, protocol.POST_TOOL_USE])
def test_control_a_tool_call_sweeps_no_cache(event: str) -> None:
    stages = quiet_stages()
    dispatcher.respond(call_payload(tool(), event=event), Bench(stages).dispatch())
    stages[dispatcher.CACHE_SWEEP].swept.assert_not_called()


def test_must_only_sweep_on_a_tool_batch_and_print_nothing() -> None:
    bench = Bench(quiet_stages())
    payload = call_payload(tool(), event=protocol.POST_TOOL_BATCH)
    assert dispatcher.respond(payload, bench.dispatch()) is None
    assert bench.clock.spans == [dispatcher.CACHE_SWEEP_SPAN]


def test_must_record_a_tool_batch_that_cannot_be_swept() -> None:
    bench = Bench()
    assert dispatcher.respond(call_payload(tool(), event=protocol.POST_TOOL_BATCH), bench.dispatch()) is None
    assert bench.error_types() == [KeyError]


def test_must_ask_the_quarantine_and_the_goal_sweep_inside_one_read_of_the_dispatch() -> None:
    stages = quiet_stages()
    bench = Bench(stages)
    quarantined, swept = generated.lowercase_token(), generated.lowercase_token()
    stages[dispatcher.SESSION_QUARANTINE].halt_envelope.side_effect = lambda *_: bench.events.append(quarantined)
    stages[dispatcher.GOAL_CLEAR].sweep.side_effect = lambda *_: bench.events.append(swept)
    dispatcher.respond(call_payload(tool(), event=protocol.POST_TOOL_USE), bench.dispatch())
    assert bench.events == [READ_OPENED, quarantined, swept, READ_CLOSED]


def test_must_answer_a_quarantined_session_before_any_other_stage() -> None:
    reason = said()
    stages = quiet_stages()
    stages[dispatcher.SESSION_QUARANTINE].halt_envelope.return_value = {protocol.STOP_REASON: reason}
    bench = Bench(stages)
    payload = call_payload(tool())
    assert dispatcher.respond(payload, bench.dispatch()) == dispatcher.halt_output(payload, reason, {})
    assert bench.clock.spans == [QUARANTINE_IMPORT, dispatcher.QUARANTINE_SPAN]
    stages[dispatcher.GOAL_CLEAR].sweep.assert_not_called()


def test_must_answer_an_ejected_session_before_the_sweep() -> None:
    stages = quiet_stages()
    stages[dispatcher.INVOKE_MAIN_CHECKOUT_CHECK].hook_change.return_value = generated.text()
    stages[dispatcher.SESSION_QUARANTINE].quarantine.return_value = said()
    bench = Bench(stages)
    assert dispatcher.respond(call_payload(protocol.EDIT), bench.dispatch()) is not None
    assert bench.clock.spans == [QUARANTINE_IMPORT, dispatcher.QUARANTINE_SPAN, dispatcher.EJECT_SPAN]


def test_must_print_nothing_when_every_check_defers_after_timing_each_stage() -> None:
    name = tool()
    bench = Bench({**modules_for(dispatcher.PRE_CHECKS, name, verdict(dispatcher.DEFER)), **quiet_stages()})
    assert dispatcher.respond(call_payload(name), bench.dispatch()) is None
    assert bench.clock.spans == [
        QUARANTINE_IMPORT,
        dispatcher.QUARANTINE_SPAN,
        dispatcher.EJECT_SPAN,
        dispatcher.SWEEP_SPAN,
    ]


def test_must_print_a_denial_with_the_help_line() -> None:
    name = tool()
    denial = verdict(dispatcher.DENY)
    modules = {**modules_for(dispatcher.PRE_CHECKS, name, verdict(dispatcher.DEFER)), **quiet_stages()}
    modules[dispatcher.INVOKE_GOAL_CHECK] = answering(denial)
    output = dispatcher.respond(call_payload(name), Bench(modules).dispatch())
    _, reason = denial
    assert output == denied(dispatcher.helped(reason))


def test_must_print_a_denial_rendered_under_the_catalogs_override() -> None:
    name, template = tool(), generated.text()
    denial = verdict(dispatcher.DENY)
    modules = {**modules_for(dispatcher.PRE_CHECKS, name, verdict(dispatcher.DEFER)), **quiet_stages()}
    modules[dispatcher.INVOKE_GOAL_CHECK] = answering(denial)
    bench = Bench(modules)
    bench.catalog[dispatcher.CHECKS_HELP.key] = template
    output = dispatcher.respond(call_payload(name), bench.dispatch())
    assert output == denied(picks.second(denial) + dispatcher.REASON_JOIN + template)


def test_must_hand_a_check_the_transcript_the_payload_names() -> None:
    name, own = tool(), transcript()
    modules = {**modules_for(dispatcher.PRE_CHECKS, name, verdict(dispatcher.DEFER)), **quiet_stages()}
    dispatcher.respond(transcript_fixtures.carrying(own, call_payload(name)), Bench(modules).dispatch())
    assert picks.second(modules[dispatcher.INVOKE_GOAL_CHECK].evaluate.call_args.args) == own


def test_must_hand_a_reminder_the_payload_without_its_transcript_path() -> None:
    name = tool()
    modules = {**modules_for(dispatcher.POST_REMINDERS, name, None), **quiet_stages()}
    payload = call_payload(name, event=protocol.POST_TOOL_USE)
    dispatcher.respond(payload, Bench(modules).dispatch())
    handed = picks.first(modules[dispatcher.INVOKE_PAGE_READ_REMINDER].after_tool.call_args.args)
    assert handed == transcript_fixtures.without(payload)


def test_control_an_allow_carries_no_help_line() -> None:
    name = tool()
    allowed = verdict(dispatcher.ALLOW)
    modules = {**modules_for(dispatcher.PRE_CHECKS, name, verdict(dispatcher.DEFER)), **quiet_stages()}
    modules[dispatcher.INVOKE_GOAL_CHECK] = answering(allowed)
    assert dispatcher.respond(call_payload(name), Bench(modules).dispatch()) == {
        protocol.HOOK_SPECIFIC_OUTPUT: dispatcher.decision_output(*allowed)
    }


def test_must_hand_the_reminders_a_db_write_in_the_form_the_checks_judge() -> None:
    modules = {**modules_for(dispatcher.POST_REMINDERS, protocol.ARTIFACT_DATA, None), **quiet_stages()}
    slug = generated.lowercase_token()
    path = protocol.DB_PATH_SEPARATOR.join((generated.lowercase_token(), generated.lowercase_token()))
    tool_input = {
        protocol.DB_SLUG: slug,
        protocol.DB_OPS: [{protocol.WRITE_OP: protocol.ARTIFACT_SET, protocol.DB_PATH: path}],
    }
    payload = call_payload(protocol.DB_WRITE, event=protocol.POST_TOOL_USE, tool_input=tool_input)
    assert dispatcher.respond(payload, Bench(modules).dispatch()) is None
    reminder = modules[picks.first(routed(dispatcher.POST_REMINDERS, protocol.ARTIFACT_DATA))]
    handed = picks.first(picks.first(reminder.method_calls).args)
    assert (handed[protocol.TOOL_NAME], handed[protocol.TOOL_INPUT][protocol.ARTIFACT_URL]) == (
        protocol.ARTIFACT_DATA,
        protocol.ARTIFACT_PAGE_URL + slug,
    )


def test_must_name_an_event_the_dispatcher_does_not_handle() -> None:
    event = generated.uppercase_token()
    output = dispatcher.respond(call_payload(tool(), event=event), Bench(quiet_stages()).dispatch())
    assert output == {protocol.SYSTEM_MESSAGE: dispatcher.UNKNOWN_EVENT_MESSAGE.format(event=event)}


def test_must_read_a_payload_object_with_its_non_ascii_text_intact() -> None:
    payload = {generated.lowercase_token(): generated.text() + NON_ASCII}
    assert dispatcher.parse_payload(json.dumps(payload, ensure_ascii=False).encode()) == payload


def test_control_json_that_is_no_object_is_no_payload() -> None:
    assert dispatcher.parse_payload(json.dumps([generated.text()]).encode()) is None


def test_control_text_that_is_no_json_is_no_payload() -> None:
    assert dispatcher.parse_payload(generated.text().encode()) is None


def test_must_deny_a_call_whose_payload_cannot_be_read() -> None:
    bench = Bench()
    failure = dispatcher.FAILURE_REASON.format(
        failures=dispatcher.STDIN_NOT_JSON, here=bench.root, checkout=bench.checkout
    )
    assert dispatcher.unreadable_output(bench.dispatch()) == denied(failure + dispatcher.FAILURE_TAIL)


def test_must_keep_the_failure_tail_whatever_the_catalog_holds() -> None:
    bench = Bench()
    bench.catalog[dispatcher.FAILURE_TAIL.key] = generated.text()
    output = dispatcher.unreadable_output(bench.dispatch())
    assert output[protocol.HOOK_SPECIFIC_OUTPUT][protocol.PERMISSION_DECISION_REASON].endswith(dispatcher.FAILURE_TAIL)


def test_must_time_a_call_that_printed_nothing_as_a_defer() -> None:
    assert dispatcher.decision_of(None) == dispatcher.DEFER


def test_must_time_a_halted_call_as_a_halt() -> None:
    assert dispatcher.decision_of(dispatcher.halt_output(call_payload(tool()), said(), {})) == dispatcher.HALT


def test_must_time_a_decided_call_by_its_decision() -> None:
    assert dispatcher.decision_of(denied(generated.text())) == dispatcher.DENY


def test_must_time_a_message_alone_as_a_message() -> None:
    assert dispatcher.decision_of({protocol.SYSTEM_MESSAGE: generated.text()}) == protocol.MESSAGE


def test_must_put_the_event_tool_short_session_and_decision_on_the_timings_line() -> None:
    payload = call_payload(tool())
    assert dispatcher.timing_fields(payload, None) == [
        (dispatcher.EVENT_FIELD, payload[protocol.HOOK_EVENT_NAME]),
        (dispatcher.TOOL_FIELD, payload[protocol.TOOL_NAME]),
        (dispatcher.SESSION_FIELD, payload[protocol.SESSION_ID][: safe_names.SHORT_ID_LENGTH]),
        (protocol.DECISION, dispatcher.DEFER),
    ]


def test_must_time_a_call_with_no_session_as_naming_none() -> None:
    payload = {protocol.HOOK_EVENT_NAME: protocol.PRE_TOOL_USE, protocol.TOOL_NAME: tool()}
    assert (dispatcher.SESSION_FIELD, None) in dispatcher.timing_fields(payload, None)


def test_must_keep_the_launcher_a_short_bootstrap_since_a_long_program_is_scanned_on_every_start() -> None:
    assert len(dispatcher.LAUNCHER) < dispatcher.LAUNCHER_BUDGET


def test_must_let_every_reply_tool_through_a_launcher_that_finds_no_harness() -> None:
    assert [name for name in protocol.REPLY_TOOLS if repr(name) not in dispatcher.LAUNCHER] == []


def test_must_let_the_same_reply_tools_through_a_launch_that_fails() -> None:
    assert launch_dispatcher.REPLY_TOOLS == protocol.REPLY_TOOLS
