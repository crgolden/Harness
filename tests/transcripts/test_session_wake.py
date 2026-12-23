from typing import Any

from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from harness.transcripts import session

type Record = dict[str, Any]


def user(content: Any, **marks: Any) -> Record:
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: content}, **marks}


def from_origin(kind: str) -> Record:
    return user(generated.text(), **{protocol.ORIGIN: {protocol.ORIGIN_KIND: kind}})


def result(text: str) -> Record:
    identifier = generated.lowercase_token()
    return user([{protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: identifier, protocol.CONTENT: text}])


def test_must_read_a_peer_origin_as_a_machine_wake() -> None:
    assert session._machine_wake(from_origin(protocol.PEER), generated.text())


def test_control_an_operator_record_is_no_machine_wake() -> None:
    assert not session._machine_wake(from_origin(protocol.HUMAN), generated.text())


def test_must_read_an_idle_notice_with_no_origin_as_a_machine_wake() -> None:
    text = protocol.IDLE_NOTICE + generated.blank() + generated.text()
    assert session._machine_wake(user(text, **{protocol.IS_META: True}), text)


def test_control_an_idle_notice_outside_a_meta_record_is_no_machine_wake() -> None:
    text = protocol.IDLE_NOTICE + generated.blank() + generated.text()
    assert not session._machine_wake(user(text), text)


def test_must_read_a_peer_message_tag_as_a_machine_wake() -> None:
    text = protocol.PEER_MESSAGE_OPEN + generated.blank() + generated.text()
    assert session._machine_wake(user(text), text)


def test_must_read_a_task_notification_as_a_machine_wake() -> None:
    text = protocol.NOTIFICATION_OPEN + generated.text()
    assert session._machine_wake(user(text), text)


def test_must_read_a_peer_message_record_as_a_woken_turn() -> None:
    assert session._starts_woken_turn(user(protocol.PEER_MESSAGE_OPEN + generated.blank() + generated.text()))


def test_control_a_tool_result_record_starts_no_woken_turn() -> None:
    assert not session._starts_woken_turn(result(generated.text()))
