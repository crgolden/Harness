from typing import Any

from harness.hooks import mid_turn
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated

type Record = dict[str, Any]


def absorbed(content: object, reason: str = mid_turn.ABSORBED_MID_TURN, operation: str = protocol.REMOVE) -> Record:
    return {
        protocol.TYPE: protocol.QUEUE_OPERATION,
        protocol.OPERATION: operation,
        protocol.CONTENT: content,
        mid_turn.REASON: reason,
    }


def wrapped(text: str) -> str:
    return mid_turn.MID_TURN_PREFIX + text + mid_turn.MID_TURN_SUFFIX + generated.text()


def surfaced(*blocks: object, role: str = protocol.USER) -> Record:
    message = {protocol.ROLE: role, protocol.CONTENT: list(blocks)}
    return {protocol.TYPE: protocol.API_REQUEST_BLOB, protocol.MESSAGE: message}


def text_block(text: str) -> Record:
    return {protocol.TYPE: protocol.TEXT, protocol.TEXT: text}


def test_must_read_the_text_a_queue_operation_absorbed_mid_turn() -> None:
    text = generated.text()
    assert mid_turn.absorbed_text(absorbed(text)) == text


def test_control_a_peer_message_absorbed_mid_turn_is_none() -> None:
    assert mid_turn.absorbed_text(absorbed(mid_turn.HARNESS_TAG + generated.text())) is None


def test_control_a_text_delivered_for_another_reason_is_none() -> None:
    assert mid_turn.absorbed_text(absorbed(generated.text(), reason=generated.lowercase_token())) is None


def test_control_a_queue_operation_that_removes_nothing_is_none() -> None:
    assert mid_turn.absorbed_text(absorbed(generated.text(), operation=protocol.ENQUEUE)) is None


def test_control_a_record_that_is_no_queue_operation_is_none() -> None:
    record = absorbed(generated.text())
    record[protocol.TYPE] = protocol.USER
    assert mid_turn.absorbed_text(record) is None


def test_control_an_absorbed_content_that_is_no_text_is_none() -> None:
    assert mid_turn.absorbed_text(absorbed([generated.text()])) is None


def test_must_read_each_message_the_harness_surfaced_as_the_users() -> None:
    first, second = generated.text(), generated.text()
    record = surfaced(text_block(wrapped(first)), text_block(generated.text()), text_block(wrapped(second)))
    assert mid_turn.surfaced_texts(record) == [first, second]


def test_must_strip_the_whitespace_around_a_surfaced_message() -> None:
    text = generated.text()
    assert mid_turn.surfaced_texts(surfaced(text_block(wrapped(generated.blank() + text + generated.blank())))) == [
        text
    ]


def test_control_the_agent_quoting_the_wrapper_surfaces_nothing() -> None:
    record = surfaced(text_block(wrapped(generated.text())), role=protocol.ASSISTANT)
    assert mid_turn.surfaced_texts(record) == []


def test_control_a_tool_result_holding_the_wrapper_surfaces_nothing() -> None:
    block = {protocol.TYPE: protocol.TOOL_RESULT, protocol.CONTENT: wrapped(generated.text())}
    assert mid_turn.surfaced_texts(surfaced(block)) == []


def test_control_a_wrapped_harness_tag_surfaces_nothing() -> None:
    record = surfaced(text_block(wrapped(mid_turn.HARNESS_TAG + generated.text())))
    assert mid_turn.surfaced_texts(record) == []


def test_control_an_empty_wrapper_surfaces_nothing() -> None:
    assert mid_turn.surfaced_texts(surfaced(text_block(wrapped(generated.blank())))) == []


def test_control_a_text_that_only_names_the_wrapper_later_surfaces_nothing() -> None:
    record = surfaced(text_block(generated.text() + wrapped(generated.text())))
    assert mid_turn.surfaced_texts(record) == []


def test_control_a_message_whose_content_is_text_surfaces_nothing() -> None:
    record = surfaced()
    record[protocol.MESSAGE][protocol.CONTENT] = wrapped(generated.text())
    assert mid_turn.surfaced_texts(record) == []


def test_control_a_block_that_is_no_mapping_surfaces_nothing() -> None:
    assert mid_turn.surfaced_texts(surfaced(wrapped(generated.text()))) == []
