from harness.hooks import peer_message_check
from harness.shared import claude_code_protocol
from harness.skills.hook_status import hook_status as status
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.skills.hook_status.hook_status_bench import Bench, Record, after, before, place

LIVE: Record = {status.LOCAL: True, status.ALIVE: True}


def owing(reason: str) -> Bench:
    bench = Bench()
    bench.decision = (peer_message_check.DENY, reason)
    return bench


def in_flight(bench: Bench, seconds: int) -> Record:
    since = before(bench.now, seconds)
    return {status.TOOL: generated.uppercase_token(), status.SINCE: since, status.AGE: generated.text()}


def stopped(signal: str) -> Record:
    return {**LIVE, status.LAST_STOP: {status.SIGNAL: signal}}


def test_must_report_a_quarantined_session_ejected() -> None:
    why = generated.text()
    assert status.process_verdict({**LIVE, status.QUARANTINED: why}) == (status.CRITICAL, status.EJECTED_LABEL, why)


def test_must_report_a_local_session_whose_process_is_gone() -> None:
    assert status.process_verdict({status.LOCAL: True, status.ALIVE: False}) == (
        status.UNKNOWN,
        status.PROCESS_GONE_LABEL,
        status.PROCESS_GONE_DETAIL,
    )


def test_control_another_machines_session_makes_no_liveness_claim() -> None:
    assert status.process_verdict({status.LOCAL: False, status.ALIVE: None}) is None


def test_control_a_live_local_session_has_no_process_verdict() -> None:
    assert status.process_verdict(LIVE) is None


def test_must_say_what_open_call_a_registry_wait_holds() -> None:
    bench, waiting = Bench(), generated.text()
    call = in_flight(bench, generated.number())
    assert status.registry_wait_verdict({status.WAITING_FOR: waiting}, {status.IN_FLIGHT: call}) == (
        status.WARNING,
        status.WAITING_LABEL,
        status.WAITS_FOR.format(waiting=waiting)
        + status.OPEN_CALL.format(tool=call[status.TOOL], age=call[status.AGE]),
    )


def test_must_say_a_registry_wait_with_no_open_call_alone() -> None:
    waiting = generated.text()
    assert status.registry_wait_verdict({status.WAITING_FOR: waiting}, {}) == (
        status.WARNING,
        status.WAITING_LABEL,
        status.WAITS_FOR.format(waiting=waiting),
    )


def test_control_no_registry_wait_has_no_wait_verdict() -> None:
    assert status.registry_wait_verdict(LIVE, {}) is None


def test_must_owe_a_reply_to_a_peer_message_an_ended_turn_left() -> None:
    reason, name, transcript = generated.text(), generated.lowercase_token(), handle.named(place())
    bench = owing(reason)
    tail = {status.LAST_EVENT: status.PEER_MESSAGE, status.LAST_PEER: name}
    verdict = status.idle_verdict(LIVE, tail, bench.status(), transcript)
    assert (verdict, bench.peer_transcripts) == (
        (status.WARNING, status.PEER_OWED_LABEL.format(peer=name), reason),
        [transcript],
    )


def test_must_idle_on_a_peer_message_that_owes_no_reply() -> None:
    name = generated.lowercase_token()
    tail = {status.LAST_EVENT: status.PEER_MESSAGE, status.LAST_PEER: name}
    assert status.idle_verdict(LIVE, tail, Bench().status(), handle.EMPTY) == (
        status.INFO,
        status.PEER_IDLE_LABEL.format(peer=name),
        status.PEER_QUIET_DETAIL,
    )


def test_must_idle_on_an_operator_message_waiting_for_its_turn() -> None:
    tail = {status.LAST_EVENT: status.OPERATOR_MESSAGE}
    assert status.idle_verdict(LIVE, tail, Bench().status(), handle.EMPTY) == (
        status.INFO,
        status.MESSAGE_IDLE_LABEL.format(event=status.OPERATOR_MESSAGE),
        None,
    )


def test_must_idle_on_a_mid_turn_message_waiting_for_its_turn() -> None:
    tail = {status.LAST_EVENT: status.MID_TURN_MESSAGE}
    verdict = status.idle_verdict(LIVE, tail, Bench().status(), handle.EMPTY)
    assert picks.second(verdict) == status.MESSAGE_IDLE_LABEL.format(event=status.MID_TURN_MESSAGE)


def test_must_idle_on_a_task_notification_waiting_for_its_turn() -> None:
    tail = {status.LAST_EVENT: status.TASK_NOTIFICATION}
    verdict = status.idle_verdict(LIVE, tail, Bench().status(), handle.EMPTY)
    assert picks.second(verdict) == status.MESSAGE_IDLE_LABEL.format(event=status.TASK_NOTIFICATION)


def test_must_read_a_goal_hold_the_turn_ended_over_as_ended_over_goal() -> None:
    bench, signal = Bench(), generated.lowercase_token()
    held = before(bench.now, generated.number())
    tail = {
        status.STOP_FEEDBACK: {status.HOOK: claude_code_protocol.GOAL_COMMAND, status.AT: held},
        status.TURN_ENDED_AT: after(held, generated.number()),
    }
    assert status.idle_verdict(stopped(signal), tail, bench.status(), handle.EMPTY) == (
        status.GOOD,
        status.GOAL_ENDED_LABEL.format(signal=signal),
        status.GOAL_ENDED_DETAIL,
    )


def test_must_name_an_earned_stop_when_a_goal_hold_ended_with_no_decision_logged() -> None:
    bench = Bench()
    held = before(bench.now, generated.number())
    tail = {
        status.STOP_FEEDBACK: {status.HOOK: claude_code_protocol.GOAL_COMMAND, status.AT: held},
        status.TURN_ENDED_AT: held,
    }
    verdict = status.idle_verdict(LIVE, tail, bench.status(), handle.EMPTY)
    assert picks.second(verdict) == status.GOAL_ENDED_LABEL.format(signal=status.EARNED_STOP)


def test_control_a_goal_hold_after_the_turn_end_is_no_ended_goal() -> None:
    bench, text = Bench(), generated.text()
    ended = before(bench.now, generated.number())
    tail = {
        status.STOP_FEEDBACK: {
            status.HOOK: claude_code_protocol.GOAL_COMMAND,
            status.AT: after(ended, generated.number()),
        },
        status.TURN_ENDED_AT: ended,
        status.LAST_ASSISTANT_TEXT: text,
    }
    assert status.idle_verdict(LIVE, tail, bench.status(), handle.EMPTY) == (
        status.GOOD,
        status.IDLE_LABEL.format(signal=status.NO_DECISION),
        text,
    )


def test_must_idle_after_an_earned_stop_naming_its_signal() -> None:
    signal, text = generated.lowercase_token(), generated.text()
    tail = {status.LAST_ASSISTANT_TEXT: text}
    assert status.idle_verdict(stopped(signal), tail, Bench().status(), handle.EMPTY) == (
        status.GOOD,
        status.IDLE_LABEL.format(signal=signal),
        text,
    )


def test_must_name_the_check_that_denied_the_newest_call() -> None:
    check, tool, reason = generated.text(), generated.uppercase_token(), generated.text()
    deny = {status.CHECK: check, status.TOOL: tool, status.REASON: reason}
    tail = {status.LAST_EVENT: status.DENIED, status.DENIES: [{}, deny]}
    assert status.refusal_verdict(LIVE, tail) == (
        status.SERIOUS,
        status.DENIED_LABEL.format(check=check),
        status.DENIED_DETAIL.format(tool=tool, reason=reason),
    )


def test_must_name_a_pretooluse_hook_for_a_denial_no_check_signs() -> None:
    deny = {status.CHECK: None, status.TOOL: generated.uppercase_token(), status.REASON: generated.text()}
    verdict = status.refusal_verdict(LIVE, {status.LAST_EVENT: status.DENIED, status.DENIES: [deny]})
    assert verdict is not None
    assert picks.second(verdict) == status.DENIED_LABEL.format(check=status.A_PRETOOLUSE_HOOK)


def test_control_an_older_denial_is_no_refusal() -> None:
    deny = {status.CHECK: generated.text(), status.TOOL: generated.uppercase_token(), status.REASON: generated.text()}
    assert status.refusal_verdict(LIVE, {status.LAST_EVENT: status.TOOL_RESULT_EVENT, status.DENIES: [deny]}) is None


def test_must_read_a_stop_the_goal_refused_as_held_by_goal() -> None:
    reason = generated.text()
    feedback = {status.HOOK: claude_code_protocol.GOAL_COMMAND, status.REASON: reason}
    tail = {status.LAST_EVENT: status.STOP_BLOCKED, status.STOP_FEEDBACK: feedback}
    assert status.refusal_verdict(LIVE, tail) == (status.WARNING, status.GOAL_HELD_LABEL, reason)


def test_must_read_a_stop_the_stop_hook_refused_as_blocked_with_its_signal() -> None:
    reason, signal = generated.text(), generated.lowercase_token()
    feedback = {status.HOOK: status.STOP_HOOK, status.REASON: reason}
    tail = {status.LAST_EVENT: status.STOP_BLOCKED, status.STOP_FEEDBACK: feedback}
    assert status.refusal_verdict(stopped(signal), tail) == (
        status.SERIOUS,
        status.BLOCKED_LABEL.format(signal=signal),
        reason,
    )


def test_must_name_a_block_signal_when_no_decision_was_logged() -> None:
    feedback = {status.HOOK: status.STOP_HOOK, status.REASON: generated.text()}
    verdict = status.refusal_verdict(LIVE, {status.LAST_EVENT: status.STOP_BLOCKED, status.STOP_FEEDBACK: feedback})
    assert verdict is not None
    assert picks.second(verdict) == status.BLOCKED_LABEL.format(signal=status.BLOCK_SIGNAL)


def test_control_a_stop_block_with_no_feedback_is_no_refusal() -> None:
    assert status.refusal_verdict(LIVE, {status.LAST_EVENT: status.STOP_BLOCKED}) is None


def test_control_no_open_call_has_no_call_verdict() -> None:
    bench = Bench()
    assert status.open_call_verdict(LIVE, {}, bench.now) is None


def test_must_read_an_open_call_during_the_sessions_own_gate_as_gating() -> None:
    bench, repo, step, age = Bench(), generated.repo_name(), generated.text(), generated.text()
    gate = {status.VERDICT: status.RUNNING, status.REPO: repo, status.PROGRESS: {status.CURRENT: step}, status.AGE: age}
    tail = {status.IN_FLIGHT: in_flight(bench, generated.number())}
    assert status.open_call_verdict({**LIVE, status.GATE_RUNNING: gate}, tail, bench.now) == (
        status.INFO,
        status.GATING_LABEL.format(repo=repo),
        status.GATING_DETAIL.format(step=step, age=age),
    )


def test_must_read_a_gate_between_steps_as_between_steps() -> None:
    bench, repo = Bench(), generated.repo_name()
    gate = {status.VERDICT: status.RUNNING, status.REPO: repo, status.AGE: generated.text()}
    tail = {status.IN_FLIGHT: in_flight(bench, generated.number())}
    verdict = status.open_call_verdict({**LIVE, status.GATE_RUNNING: gate}, tail, bench.now)
    assert verdict == (
        status.INFO,
        status.GATING_LABEL.format(repo=repo),
        status.GATING_DETAIL.format(step=status.BETWEEN_STEPS, age=gate[status.AGE]),
    )


def test_must_flag_a_call_open_past_the_hook_budget() -> None:
    bench = Bench()
    call = in_flight(bench, status.HOOK_TIMEOUT_SECONDS + generated.count())
    assert status.open_call_verdict(LIVE, {status.IN_FLIGHT: call}, bench.now) == (
        status.WARNING,
        status.SLOW_CALL_LABEL.format(tool=call[status.TOOL], age=call[status.AGE]),
        status.SLOW_CALL_DETAIL,
    )


def test_control_a_call_open_exactly_the_hook_budget_is_in_flight() -> None:
    bench = Bench()
    call = in_flight(bench, status.HOOK_TIMEOUT_SECONDS)
    assert status.open_call_verdict(LIVE, {status.IN_FLIGHT: call}, bench.now) == (
        status.INFO,
        status.CALL_LABEL.format(tool=call[status.TOOL]),
        status.CALL_DETAIL.format(age=call[status.AGE]),
    )


def test_control_a_call_with_no_start_is_in_flight() -> None:
    bench = Bench()
    call = {**in_flight(bench, generated.number()), status.SINCE: None}
    verdict = status.open_call_verdict(LIVE, {status.IN_FLIGHT: call}, bench.now)
    assert verdict is not None
    assert picks.second(verdict) == status.CALL_LABEL.format(tool=call[status.TOOL])


def test_control_a_finished_gate_is_no_gating() -> None:
    bench = Bench()
    gate = {status.VERDICT: generated.uppercase_token(), status.REPO: generated.repo_name()}
    call = in_flight(bench, generated.number(largest=status.HOOK_TIMEOUT_SECONDS))
    verdict = status.open_call_verdict({**LIVE, status.GATE_RUNNING: gate}, {status.IN_FLIGHT: call}, bench.now)
    assert verdict is not None
    assert picks.second(verdict) == status.CALL_LABEL.format(tool=call[status.TOOL])


def test_must_owe_a_reply_to_the_newest_peer_message() -> None:
    reason, name = generated.text(), generated.lowercase_token()
    tail = {status.LAST_EVENT: status.PEER_MESSAGE, status.LAST_PEER: name}
    assert status.newest_message_verdict(tail, owing(reason).status(), handle.EMPTY) == (
        status.WARNING,
        status.PEER_OWED_LABEL.format(peer=name),
        reason,
    )


def test_must_say_a_peer_message_is_newest_when_no_reply_is_owed() -> None:
    name = generated.lowercase_token()
    tail = {status.LAST_EVENT: status.PEER_MESSAGE, status.LAST_PEER: name}
    assert status.newest_message_verdict(tail, Bench().status(), handle.EMPTY) == (
        status.INFO,
        status.PEER_NEWEST_LABEL.format(peer=name),
        status.PEER_QUIET_DETAIL,
    )


def test_control_a_peer_message_naming_no_peer_reads_as_working() -> None:
    verdict = status.newest_message_verdict({status.LAST_EVENT: status.PEER_MESSAGE}, Bench().status(), handle.EMPTY)
    assert verdict is not None
    assert picks.second(verdict) == status.WORKING_LABEL.format(event=status.PEER_MESSAGE)


def test_must_say_an_operator_message_is_newest() -> None:
    tail = {status.LAST_EVENT: status.OPERATOR_MESSAGE}
    assert status.newest_message_verdict(tail, Bench().status(), handle.EMPTY) == (
        status.INFO,
        status.OPERATOR_NEWEST_LABEL,
        status.OPERATOR_NEWEST_DETAIL,
    )


def test_must_say_a_mid_turn_message_is_newest() -> None:
    tail = {status.LAST_EVENT: status.MID_TURN_MESSAGE}
    verdict = status.newest_message_verdict(tail, Bench().status(), handle.EMPTY)
    assert verdict is not None
    assert picks.second(verdict) == status.OPERATOR_NEWEST_LABEL


def test_must_read_any_other_newest_event_as_working() -> None:
    event, text = generated.text(), generated.text()
    tail = {status.LAST_EVENT: event, status.LAST_ASSISTANT_TEXT: text}
    assert status.newest_message_verdict(tail, Bench().status(), handle.EMPTY) == (
        status.INFO,
        status.WORKING_LABEL.format(event=event),
        text,
    )


def test_control_a_tail_with_no_event_has_no_newest_message() -> None:
    assert status.newest_message_verdict({}, Bench().status(), handle.EMPTY) is None


def test_must_put_the_quarantine_before_a_registry_wait() -> None:
    why = generated.text()
    session = {**LIVE, status.QUARANTINED: why, status.WAITING_FOR: generated.text(), status.TAIL: {}}
    assert status.stuck_on(session, Bench().status(), handle.EMPTY) == (status.CRITICAL, status.EJECTED_LABEL, why)


def test_must_put_a_registry_wait_before_an_ended_turn() -> None:
    bench, waiting = Bench(), generated.text()
    tail = {status.TURN_ENDED_AT: bench.now, status.LAST_ASSISTANT: None}
    session = {**LIVE, status.WAITING_FOR: waiting, status.TAIL: tail}
    assert picks.second(status.stuck_on(session, bench.status(), handle.EMPTY)) == status.WAITING_LABEL


def test_must_read_an_ended_turn_as_idle_though_its_newest_event_is_a_denial() -> None:
    bench = Bench()
    deny = {status.CHECK: generated.text(), status.TOOL: generated.uppercase_token(), status.REASON: generated.text()}
    tail = {status.TURN_ENDED_AT: bench.now, status.LAST_EVENT: status.DENIED, status.DENIES: [deny]}
    found = status.stuck_on({**LIVE, status.TAIL: tail}, bench.status(), handle.EMPTY)
    assert picks.second(found) == status.IDLE_LABEL.format(signal=status.NO_DECISION)


def test_must_put_a_refusal_before_an_open_call() -> None:
    bench, check = Bench(), generated.text()
    deny = {status.CHECK: check, status.TOOL: generated.uppercase_token(), status.REASON: generated.text()}
    tail = {
        status.LAST_EVENT: status.DENIED,
        status.DENIES: [deny],
        status.IN_FLIGHT: in_flight(bench, generated.natural_below(status.HOOK_TIMEOUT_SECONDS)),
    }
    found = status.stuck_on({**LIVE, status.TAIL: tail}, bench.status(), handle.EMPTY)
    assert picks.second(found) == status.DENIED_LABEL.format(check=check)


def test_must_put_an_open_call_before_the_newest_message() -> None:
    bench = Bench()
    call = in_flight(bench, generated.natural_below(status.HOOK_TIMEOUT_SECONDS))
    tail = {status.LAST_EVENT: status.OPERATOR_MESSAGE, status.IN_FLIGHT: call}
    found = status.stuck_on({**LIVE, status.TAIL: tail}, bench.status(), handle.EMPTY)
    assert picks.second(found) == status.CALL_LABEL.format(tool=call[status.TOOL])


def test_must_report_no_records_when_nothing_was_read() -> None:
    assert status.stuck_on({**LIVE, status.TAIL: {}}, Bench().status(), handle.EMPTY) == status.NO_RECORDS
