import json
from typing import Any

import pytest

from harness.shared import claude_code_protocol, permission_host
from harness.testing import generated
from tests import picks


def result(method: str, **params: object) -> Any:
    request = {
        permission_host.ID: generated.number(),
        permission_host.METHOD: method,
        permission_host.PARAMS: params,
    }
    return json.loads(str(permission_host.answer(json.dumps(request).encode())))[permission_host.RESULT]


def test_must_agree_to_the_protocol_version_it_is_offered() -> None:
    version = generated.text()
    found = result(permission_host.INITIALIZE, **{permission_host.PROTOCOL_VERSION: version})
    assert found[permission_host.PROTOCOL_VERSION] == version


def test_must_offer_the_one_tool_the_run_names() -> None:
    (tool,) = result(permission_host.LIST_TOOLS)[permission_host.TOOLS]
    name = tool[claude_code_protocol.TOOL_NAME_FIELD]
    assert permission_host.PROMPT_TOOL.endswith(claude_code_protocol.MCP_SEPARATOR + name)


def test_must_deny_every_permission_request() -> None:
    block = picks.first(result(permission_host.CALL_TOOL)[claude_code_protocol.CONTENT])
    verdict = json.loads(block[claude_code_protocol.TEXT])
    assert verdict[claude_code_protocol.PERMISSION_BEHAVIOR] == claude_code_protocol.DENY


def asked(method: str, tool: str) -> bytes:
    params = {permission_host.ARGUMENTS: {claude_code_protocol.TOOL_NAME: tool}}
    return json.dumps({permission_host.METHOD: method, permission_host.PARAMS: params}).encode()


def test_must_leave_a_call_to_the_operator_first() -> None:
    assert permission_host.operator_may_answer(asked(permission_host.CALL_TOOL, generated.lowercase_token()))


@pytest.mark.parametrize("tool", permission_host.UNOFFERED_TOOLS)
def test_control_a_call_the_operator_is_never_offered_is_not_left_to_them(tool: str) -> None:
    assert not permission_host.operator_may_answer(asked(permission_host.CALL_TOOL, tool))


def test_control_a_request_that_is_no_call_is_answered_at_once() -> None:
    line = asked(permission_host.LIST_TOOLS, generated.lowercase_token())
    assert not permission_host.operator_may_answer(line)


def test_control_a_notification_gets_no_answer() -> None:
    line = json.dumps({permission_host.METHOD: generated.lowercase_token()}).encode()
    assert permission_host.answer(line) is None
