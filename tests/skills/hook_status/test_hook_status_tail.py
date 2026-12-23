from datetime import datetime

import pytest

from harness.shared import claude_code_protocol as protocol
from harness.skills.hook_status import hook_status as status
from harness.testing import generated
from harness.transcripts import session
from tests import picks
from tests.skills.hook_status.hook_status_bench import (
    Bench,
    Record,
    assistant_text,
    attachment,
    before,
    denied,
    goal_line,
    goal_status,
    hook_cancelled,
    image,
    moment,
    notification,
    operator,
    peer,
    peer_tag,
    queued,
    rejected,
    stop_context,
    stop_feedback_record,
    stop_gate_text,
    stop_summary,
    tool_result,
    tool_use,
    turn_end,
    user_text,
)

NOW = moment()


def at() -> datetime:
    return before(NOW, generated.number())


def scanned(*records: Record, signatures: status.Signatures | None = None) -> Record:
    bench = Bench()
    transcript = bench.transcript(generated.session_id(), list(records))
    return status.scan_tail(session.transcript_tail(transcript, files=bench.files), signatures or [], NOW)


def test_must_count_a_cancelled_hook_that_did_not_time_out_as_a_cancel_only() -> None:
    cancels = [hook_cancelled(at(), generated.text(), timed_out=False)]
    state = scanned(*cancels)
    assert (state[status.HOOK_CANCELS], state[status.HOOK_TIMEOUTS], state[status.LAST_EVENT]) == (
        len(cancels),
        status.NO_COUNT,
        None,
    )


def test_must_count_a_timed_out_hook_and_make_it_the_newest_event() -> None:
    hook, when = generated.text(), at()
    timeouts = [hook_cancelled(when, hook, timed_out=True)]
    state = scanned(*timeouts)
    assert (state[status.HOOK_TIMEOUTS], state[status.LAST_EVENT], state[status.LAST_EVENT_AT]) == (
        len(timeouts),
        status.HOOK_TIMED_OUT.format(hook=hook),
        when,
    )


def test_must_name_the_stop_gate_for_a_context_refusal_it_wrote() -> None:
    text, when = stop_gate_text(), at()
    state = scanned(stop_context(when, text))
    assert (state[status.STOP_FEEDBACK], state[status.LAST_EVENT]) == (
        {status.AT: when, status.REASON: text, status.HOOK: status.STOP_GATE_HOOK},
        status.STOP_BLOCKED,
    )


def test_control_a_context_refusal_without_the_stop_gate_mark_names_goal() -> None:
    state = scanned(stop_context(at(), generated.text()))
    assert state[status.STOP_FEEDBACK][status.HOOK] == protocol.GOAL_COMMAND


def test_must_name_the_stop_gate_for_a_feedback_record_it_wrote() -> None:
    text = stop_gate_text()
    state = scanned(stop_feedback_record(at(), text))
    assert (state[status.STOP_FEEDBACK][status.HOOK], state[status.STOP_FEEDBACK][status.REASON]) == (
        status.STOP_GATE_HOOK,
        text,
    )


def test_control_a_feedback_record_without_the_stop_gate_mark_names_goal() -> None:
    state = scanned(stop_feedback_record(at(), generated.text()))
    assert (state[status.STOP_FEEDBACK][status.HOOK], state[status.LAST_EVENT]) == (
        protocol.GOAL_COMMAND,
        status.STOP_BLOCKED,
    )


@pytest.mark.parametrize("member", [True, False])
def test_must_read_a_goal_record_as_the_goal(member: bool) -> None:
    condition, when, met = generated.text(), at(), member
    state = scanned(goal_status(when, condition, met))
    assert state[status.GOAL] == {
        status.TEXT: condition,
        protocol.GOAL_MET: met,
        status.REASON: None,
        status.SOURCE: protocol.GOAL_COMMAND,
        status.AT: when,
    }


def test_must_read_a_human_queued_command_as_a_mid_turn_message() -> None:
    when = at()
    state = scanned(queued(when, protocol.HUMAN, generated.text()))
    assert (state[status.LAST_EVENT], state[status.LAST_OPERATOR_AT]) == (status.MID_TURN_MESSAGE, when)


def test_must_read_a_peer_queued_command_as_the_newest_peer_with_no_event() -> None:
    name = generated.lowercase_token()
    state = scanned(queued(at(), protocol.PEER, generated.text() + peer_tag(name, generated.text())))
    assert (state[status.LAST_PEER], state[status.LAST_EVENT]) == (name, None)


def test_control_a_queued_command_of_another_origin_changes_nothing() -> None:
    state = scanned(queued(at(), generated.lowercase_token(), generated.text()))
    assert (state[status.LAST_PEER], state[status.LAST_EVENT], state[status.LAST_OPERATOR_AT]) == (None, None, None)


def test_must_read_a_stop_summarys_first_error_and_hook_count() -> None:
    error, count, when = generated.text(), generated.number(), at()
    state = scanned(stop_summary(when, [error, generated.text()], count))
    assert state[status.STOP_SUMMARY] == {status.AT: when, status.REASON: error, status.HOOKS: count}


def test_control_a_stop_summary_with_no_errors_has_no_reason() -> None:
    state = scanned(stop_summary(at(), None, generated.number()))
    assert state[status.STOP_SUMMARY][status.REASON] is None


def test_must_read_a_turn_duration_record_as_the_turn_end() -> None:
    when = at()
    assert scanned(turn_end(when))[status.TURN_ENDED_AT] == when


def test_control_another_system_record_ends_no_turn() -> None:
    record = {protocol.TYPE: protocol.SYSTEM, protocol.SUBTYPE: generated.lowercase_token()}
    state = scanned(record)
    assert (state[status.TURN_ENDED_AT], state[status.STOP_SUMMARY]) == (None, None)


def test_must_keep_the_time_of_a_record_of_no_known_type() -> None:
    when = at()
    state = scanned({protocol.TYPE: generated.lowercase_token(), protocol.TIMESTAMP: when.isoformat()})
    assert (state[status.LAST_RECORD_AT], state[status.LAST_EVENT]) == (when, None)


def test_control_a_record_with_no_time_leaves_the_last_record_time_unset() -> None:
    assert scanned(attachment(None, {protocol.TYPE: generated.lowercase_token()}))[status.LAST_RECORD_AT] is None


def test_must_read_an_operator_rejection_of_a_tool_call() -> None:
    assert scanned(rejected(at(), generated.hex_token()))[status.LAST_EVENT] == status.REJECTED


def test_must_read_a_task_notification() -> None:
    assert scanned(notification(at()))[status.LAST_EVENT] == status.TASK_NOTIFICATION


def test_control_plain_user_text_and_an_image_are_no_event() -> None:
    assert scanned(user_text(at(), generated.text()), image(at()))[status.LAST_EVENT] is None


def test_control_blank_assistant_text_is_no_assistant_record() -> None:
    assert scanned(assistant_text(at(), generated.blank()))[status.LAST_ASSISTANT] is None


def test_must_read_assistant_text_as_the_newest_assistant_record() -> None:
    text, when = generated.text(), at()
    state = scanned(assistant_text(when, text))
    assert (state[status.LAST_ASSISTANT], state[status.LAST_ASSISTANT_TEXT], state[status.LAST_EVENT]) == (
        {status.KIND: protocol.TEXT, status.AT: when},
        text,
        status.ASSISTANT_TEXT_EVENT,
    )


def test_must_hold_a_tool_call_with_no_result_in_flight() -> None:
    tool, when = generated.uppercase_token(), at()
    state = scanned(tool_use(when, generated.hex_token(), tool))
    assert (state[status.IN_FLIGHT], state[status.LAST_EVENT]) == (
        {status.TOOL: tool, status.SINCE: when, status.AGE: status.age_text(when, NOW)},
        status.TOOL_CALL_EVENT,
    )


def test_control_an_answered_tool_call_is_not_in_flight() -> None:
    tool_id = generated.hex_token()
    state = scanned(tool_use(at(), tool_id, generated.uppercase_token()), tool_result(at(), tool_id, generated.text()))
    assert (state[status.IN_FLIGHT], state[status.LAST_EVENT]) == (None, status.TOOL_RESULT_EVENT)


def test_must_name_a_denial_by_the_gate_whose_reason_it_carries() -> None:
    label, literal, tool, when = generated.text(), generated.text(), generated.uppercase_token(), at()
    reason = literal + generated.blank() + generated.text()
    state = scanned(denied(when, generated.hex_token(), tool, reason), signatures=[(label, literal)])
    assert (state[status.DENIES], state[status.LAST_EVENT]) == (
        [{status.TOOL: tool, status.AT: when, status.REASON: reason, status.GATE: label}],
        status.DENIED,
    )


def test_control_a_denial_no_gate_wrote_names_no_gate() -> None:
    state = scanned(denied(at(), generated.hex_token(), generated.uppercase_token(), generated.text()))
    assert picks.first(state[status.DENIES])[status.GATE] is None


def test_control_a_denial_shaped_result_that_is_no_error_is_a_result() -> None:
    reason = generated.text()
    record = denied(at(), generated.hex_token(), generated.uppercase_token(), reason)
    picks.first(record[protocol.MESSAGE][protocol.CONTENT])[protocol.IS_ERROR] = False
    state = scanned(record)
    assert (state[status.DENIES], state[status.LAST_EVENT]) == ([], status.TOOL_RESULT_EVENT)


def test_must_keep_only_the_newest_denials() -> None:
    tool, kept, when = generated.uppercase_token(), generated.text(), at()
    oldest = denied(at(), generated.hex_token(), tool, generated.text())
    newer = denied(when, generated.hex_token(), tool, kept)
    state = scanned(oldest, *[newer] * status.DENIES_KEPT)
    deny = {status.TOOL: tool, status.AT: when, status.REASON: kept, status.GATE: None}
    assert state[status.DENIES] == [deny] * status.DENIES_KEPT


def test_must_read_an_operator_message() -> None:
    when = at()
    state = scanned(operator(when, generated.text()))
    assert (state[status.LAST_EVENT], state[status.LAST_OPERATOR_AT], state[status.GOAL]) == (
        status.OPERATOR_MESSAGE,
        when,
        None,
    )


def test_must_pin_the_goal_an_operators_goal_line_names() -> None:
    goal, when = generated.text(), at()
    state = scanned(operator(when, goal_line(goal)))
    assert state[status.GOAL] == {
        status.TEXT: goal,
        protocol.GOAL_MET: None,
        status.REASON: None,
        status.SOURCE: status.GOAL_LINE,
        status.AT: when,
    }


def test_must_let_a_later_goal_line_replace_an_earlier_one() -> None:
    goal = generated.text()
    state = scanned(operator(at(), goal_line(generated.text())), operator(at(), goal_line(goal)))
    assert state[status.GOAL][status.TEXT] == goal


def test_control_a_goal_line_never_replaces_a_goal_record() -> None:
    condition = generated.text()
    state = scanned(goal_status(at(), condition), operator(at(), goal_line(generated.text())))
    assert (state[status.GOAL][status.TEXT], state[status.GOAL][status.SOURCE]) == (condition, protocol.GOAL_COMMAND)


def test_must_read_a_peer_message_naming_its_sender() -> None:
    name = generated.lowercase_token()
    state = scanned(peer(at(), name, generated.text()))
    assert (state[status.LAST_PEER], state[status.LAST_EVENT]) == (name, status.PEER_MESSAGE)


def test_must_count_the_records_scanned() -> None:
    records = [user_text(at(), generated.text()), image(at())]
    assert scanned(*records)[status.RECORDS] == len(records)
