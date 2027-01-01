import json

import pytest

from harness.hooks import (
    hook_timings,
    invoke_session_activity,
    permission_requests,
    recorded_questions,
    redaction,
    signed_words,
)
from harness.shared import claude_code_protocol as protocol
from harness.shared import env_names, permission_host
from harness.testing import generated
from tests import picks
from tests.hooks.record_post import Post, Row, Step, in_turn, started
from tests.words import line, word


def asked(post: Post, call: Row, *steps: Step) -> str | None:
    return permission_requests.respond(call, post.adapters, in_turn(*steps), {}, hook_timings.Clock())


def finished(post: Post, call: Row) -> None:
    invoke_session_activity.after_tool(call, adapters=post.adapters)


def printed(behavior: str, **more: str) -> Row:
    return {
        protocol.HOOK_SPECIFIC_OUTPUT: {
            protocol.HOOK_EVENT_NAME_OUTPUT: protocol.PERMISSION_REQUEST,
            protocol.DECISION: {protocol.PERMISSION_BEHAVIOR: behavior, **more},
        }
    }


def detail(text: str) -> str:
    return redaction.input_text({protocol.COMMAND: text})


def test_must_allow_a_call_the_operator_signed_an_allow_for() -> None:
    post = started()
    found = asked(post, post.call(word(), word()), lambda: post.decide(protocol.ALLOW))
    assert json.loads(str(found)) == printed(protocol.ALLOW)


def test_must_deny_a_call_the_operator_signed_a_deny_for_and_say_not_to_retry() -> None:
    post = started()
    found = asked(post, post.call(word(), word()), lambda: post.decide(protocol.DENY))
    assert json.loads(str(found)) == printed(protocol.DENY, **{protocol.MESSAGE: permission_requests.DENIED})


def test_must_leave_the_operators_time_out_of_the_hooks_own() -> None:
    post, readings = started(), [float(generated.number())]
    clock = hook_timings.Clock(now=lambda: picks.last(readings))

    def decide_later() -> None:
        readings.append(picks.last(readings) + generated.number())
        post.decide(protocol.ALLOW)

    permission_requests.respond(post.call(word(), word()), post.adapters, in_turn(decide_later), {}, clock)
    assert clock.total() == hook_timings.NO_TIME


def test_must_show_the_whole_call_as_open_while_it_waits() -> None:
    post, tool, text = started(), word(), line(word(), word())
    shown: list[Row] = []
    asked(post, post.call(tool, text), lambda: shown.append(post.request()), lambda: post.decide(protocol.ALLOW))
    row = picks.first(shown)
    assert (row[signed_words.TOOL], row[signed_words.DETAIL], row[permission_requests.CLOSED_AT]) == (
        tool,
        detail(text),
        None,
    )


def test_must_close_the_request_and_forget_its_waiter_once_decided() -> None:
    post = started()
    asked(post, post.call(word(), word()), lambda: post.decide(protocol.ALLOW))
    waiting = recorded_questions.waiting_path(post.folder, post.session)
    assert (post.request()[permission_requests.CLOSED_AT] is None, post.files.is_file(waiting)) == (False, False)


def test_must_remove_a_known_credential_from_what_the_operator_is_shown() -> None:
    post = started()
    asked(post, post.call(word(), line(word(), post.credential)), lambda: post.decide(protocol.ALLOW))
    shown = post.request()[signed_words.DETAIL]
    assert (post.credential in shown, redaction.REDACTED in shown) == (False, True)


def test_control_a_decision_a_script_wrote_decides_nothing() -> None:
    post = started()
    call = post.call(word(), word())
    forged = {signed_words.TEXT: protocol.ALLOW}
    found = asked(post, call, lambda: post.operator_wrote({**post.request(), **forged}), lambda: finished(post, call))
    assert found is None


def test_control_a_decision_signed_for_another_call_decides_nothing() -> None:
    post = started()
    call = post.call(word(), word())

    def decide_another() -> None:
        path = recorded_questions.record_path(post.folder, post.session)
        kept = post.files.read_text(path)
        changed = {**post.request(), signed_words.DETAIL: detail(word())}
        post.files.write_text(path, json.dumps({**post.record(), permission_requests.PERMISSIONS: [changed]}))
        post.decide(protocol.ALLOW)
        post.files.write_text(path, kept)

    assert asked(post, call, decide_another, lambda: finished(post, call)) is None


def test_must_stop_waiting_once_the_call_ran_from_the_terminals_answer() -> None:
    post = started()
    call = post.call(word(), word())
    assert asked(post, call, lambda: finished(post, call)) is None


def test_must_close_a_subagents_request_once_its_call_ran() -> None:
    post = started()
    call = {**post.call(word(), word()), protocol.AGENT_ID: word()}
    assert asked(post, call, lambda: finished(post, call)) is None


def test_control_another_calls_result_leaves_the_request_open() -> None:
    post, tool = started(), word()
    shown: list[Row] = []

    def another_ran() -> None:
        finished(post, post.call(tool, word()))
        shown.append(post.request())

    asked(post, post.call(tool, word()), another_ran, lambda: post.decide(protocol.ALLOW))
    assert picks.first(shown)[permission_requests.CLOSED_AT] is None


def test_control_a_session_with_no_record_is_left_to_the_terminal() -> None:
    post = Post()
    assert asked(post, post.call(word(), word())) is None


def test_control_a_payload_naming_no_session_is_left_to_the_terminal() -> None:
    assert asked(started(), {}) is None


@pytest.mark.parametrize("tool", permission_host.UNOFFERED_TOOLS)
def test_control_a_call_that_needs_more_than_an_allow_is_left_to_the_terminal(tool: str) -> None:
    post = started()
    assert (asked(post, post.call(tool, word())), post.requests()) == (None, [])


def test_control_a_call_too_long_to_show_whole_is_left_to_the_terminal() -> None:
    post = started()
    call = post.call(word(), generated.lowercase_token(permission_requests.LARGEST_DETAIL))
    assert (asked(post, call), post.requests()) == (None, [])


def test_control_a_call_with_no_input_is_left_to_the_terminal() -> None:
    post = started()
    call = {**post.call(word(), word()), protocol.TOOL_INPUT: {}}
    assert (asked(post, call), post.requests()) == (None, [])


def test_control_a_machine_with_no_operator_key_is_left_to_the_terminal() -> None:
    post = started()
    named = {
        name: value for name, value in post.adapters.environ.items() if name != env_names.HARNESS_OPERATOR_PUBLIC_KEY
    }
    post.adapters = post.adapters._replace(environ=named)
    assert (asked(post, post.call(word(), word())), post.requests()) == (None, [])


def left_open(post: Post) -> permission_requests.Desk:
    desk = permission_requests.Desk(post.session, post.folder, post.adapters)
    permission_requests.opened(desk, word(), word())
    return desk


def test_must_close_a_request_whose_waiting_process_is_gone() -> None:
    post = started()
    desk = left_open(post)
    post.processes.clear()
    permission_requests.close_abandoned(desk)
    assert post.request()[permission_requests.CLOSED_AT] is not None


def test_control_a_request_whose_process_still_waits_stays_open() -> None:
    post = started()
    permission_requests.close_abandoned(left_open(post))
    assert post.request()[permission_requests.CLOSED_AT] is None


def test_must_keep_the_other_waiters_when_one_request_closes() -> None:
    post = started()
    desk, first = left_open(post), post.request()
    second = permission_requests.opened(desk, word(), word())
    permission_requests.close(desk, lambda row, _: bool(row == first))
    permission_requests.close_abandoned(desk)
    assert (picks.first(post.requests())[permission_requests.CLOSED_AT] is None, post.request()) == (False, second)
