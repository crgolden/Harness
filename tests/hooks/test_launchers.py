import json
from typing import Any

import pytest

from harness import launch_dispatcher, launch_session_start, launch_stop
from harness.hooks import invoke_hook_dispatcher, session_start
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from tests.fakes import narrowed
from tests.words import folder, word


class Planted(LookupError):
    pass


def payload(event: str, tool: str) -> bytes:
    return json.dumps({protocol.HOOK_EVENT_NAME: event, protocol.TOOL_NAME: tool}).encode()


def denied(tool: str, failure: BaseException, tools: str) -> dict[str, Any]:
    text = launch_dispatcher.failure_response(payload(protocol.PRE_TOOL_USE, tool), failure, tools)
    return narrowed(json.loads(text or json.dumps({}))[protocol.HOOK_SPECIFIC_OUTPUT], dict)


def test_must_spell_the_events_and_reply_tools_as_the_protocol_does() -> None:
    spelled = (launch_dispatcher.PRETOOLUSE, launch_dispatcher.POSTTOOLUSE, launch_dispatcher.REPLY_TOOLS)
    assert spelled == (protocol.PRE_TOOL_USE, protocol.POST_TOOL_USE, protocol.REPLY_TOOLS)


def test_must_deny_a_pretooluse_call_when_the_dispatcher_failed() -> None:
    decision = denied(generated.uppercase_token(), Planted(word()), folder(word()))
    assert decision[protocol.PERMISSION_DECISION] == invoke_hook_dispatcher.DENY


def test_must_name_the_failure_in_the_denial() -> None:
    said = word()
    reason = denied(generated.uppercase_token(), Planted(said), folder(word()))[protocol.PERMISSION_DECISION_REASON]
    assert Planted.__name__ + ": " + said in reason


def test_must_name_the_checkout_to_repair_in_the_denial() -> None:
    tools = folder(word())
    reason = denied(generated.uppercase_token(), Planted(), tools)[protocol.PERMISSION_DECISION_REASON]
    repairs = (
        launch_dispatcher.REPAIR_CHECKOUT.format(tools=tools) in reason,
        launch_dispatcher.REPAIR_PULL.format(tools=tools) in reason,
    )
    assert repairs == (True, True)


def test_must_cut_the_failure_named_in_the_denial_at_its_width() -> None:
    said = generated.lowercase_token(launch_dispatcher.ERROR_WIDTH + generated.count())
    reason = denied(generated.uppercase_token(), Planted(said), folder(word()))[protocol.PERMISSION_DECISION_REASON]
    assert (said[: launch_dispatcher.ERROR_WIDTH] in reason, said in reason) == (True, False)


@pytest.mark.parametrize("reply_tool", launch_dispatcher.REPLY_TOOLS)
def test_control_a_reply_tool_is_never_denied(reply_tool: str) -> None:
    tool = reply_tool
    sent = payload(protocol.PRE_TOOL_USE, tool)
    assert launch_dispatcher.failure_response(sent, Planted(), folder(word())) is None


def test_must_tell_a_posttooluse_call_its_edit_was_not_checked_naming_the_failure() -> None:
    sent = payload(protocol.POST_TOOL_USE, generated.uppercase_token())
    text = launch_dispatcher.failure_response(sent, Planted(), folder(word()))
    assert Planted.__name__ in json.loads(text or json.dumps({}))[protocol.SYSTEM_MESSAGE]


def test_control_another_event_gets_no_response() -> None:
    sent = payload(protocol.STOP_EVENT, generated.uppercase_token())
    assert launch_dispatcher.failure_response(sent, Planted(), folder(word())) is None


def test_control_a_payload_that_is_not_json_gets_no_response() -> None:
    assert launch_dispatcher.failure_response(word().encode(), Planted(), folder(word())) is None


def test_control_a_payload_that_is_no_mapping_gets_no_response() -> None:
    sent = json.dumps([protocol.PRE_TOOL_USE]).encode()
    assert launch_dispatcher.failure_response(sent, Planted(), folder(word())) is None


def test_must_block_every_stop_when_the_stop_hook_failed() -> None:
    response = json.loads(launch_stop.failure_response(Planted()))
    assert response[protocol.DECISION] == protocol.DECISION_BLOCK


def test_must_name_the_failure_in_the_stop_block() -> None:
    said = word()
    reason = json.loads(launch_stop.failure_response(Planted(said)))[protocol.DECISION_REASON]
    assert Planted.__name__ + ": " + said in reason


def test_must_cut_the_failure_named_in_the_stop_block_at_its_width() -> None:
    said = generated.lowercase_token(launch_stop.ERROR_WIDTH + generated.count())
    reason = json.loads(launch_stop.failure_response(Planted(said)))[protocol.DECISION_REASON]
    assert (said[: launch_stop.ERROR_WIDTH] in reason, said in reason) == (True, False)


def started(failure: BaseException) -> dict[str, Any]:
    return narrowed(json.loads(launch_session_start.failure_response(failure)), dict)


def test_must_tell_the_operator_why_the_session_start_hook_failed() -> None:
    said = word()
    assert Planted.__name__ + ": " + said in started(Planted(said))[protocol.SYSTEM_MESSAGE]


def test_must_point_the_session_at_the_rules_card_when_the_session_start_hook_failed() -> None:
    context = started(Planted())[protocol.HOOK_SPECIFIC_OUTPUT][protocol.ADDITIONAL_CONTEXT]
    assert launch_session_start.RULES_CARD_LABEL in context


def test_must_cut_the_failure_the_operator_is_told_at_its_width() -> None:
    said = generated.lowercase_token(launch_session_start.ERROR_WIDTH + generated.count())
    message = started(Planted(said))[protocol.SYSTEM_MESSAGE]
    assert (said[: launch_session_start.ERROR_WIDTH] in message, said in message) == (True, False)


def test_must_name_the_rules_card_the_session_start_hook_reads() -> None:
    assert launch_session_start.RULES_CARD_LABEL == session_start.RULES_CARD_LABEL
