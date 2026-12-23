import json

from harness.shared import audit_catalog, claude_code_protocol, text_lines
from harness.testing import generated
from harness.transcripts import audit_rows
from tests import picks
from tests.skills.session_audit.bench import HUMAN, queued, text_block, uid, user, words

IMAGE_BLOCK = {claude_code_protocol.TYPE: claude_code_protocol.IMAGE}


def record_of(raw: bytes) -> dict[str, object]:
    found: dict[str, object] = json.loads(raw)
    return found


def test_must_name_a_queued_commands_origin_and_pad_the_user_columns() -> None:
    record = record_of(queued(uid(), words(), HUMAN))
    assert audit_rows.shape_of(record) == (
        claude_code_protocol.QUEUED_COMMAND,
        claude_code_protocol.HUMAN,
        audit_catalog.NO_FIELD,
        audit_catalog.NO_FIELD,
        audit_catalog.NO_FIELD,
        audit_catalog.NO_FIELD,
        audit_catalog.NO_FIELD,
    )


def test_control_a_queued_command_with_no_origin_reads_as_no_field() -> None:
    record = record_of(queued(uid(), words(), None))
    assert picks.second(audit_rows.shape_of(record)) == audit_catalog.NO_FIELD


def test_must_read_a_user_record_with_no_content_as_holding_no_text() -> None:
    record = {claude_code_protocol.TYPE: claude_code_protocol.USER}
    assert audit_catalog.TEXT_SHAPE not in audit_rows.shape_of(record)


def test_must_skip_a_block_that_is_not_an_object_and_flag_an_image() -> None:
    said = words()
    assert audit_rows.prose_and_image([words(), text_block(said), IMAGE_BLOCK]) == (said, True)


def test_control_content_that_is_neither_text_nor_blocks_reads_as_no_text() -> None:
    assert audit_rows.prose_and_image(generated.number()) == (None, False)


def test_must_join_the_text_blocks_of_a_tool_result_and_drop_the_rest() -> None:
    first, second = words(), words()
    block = {claude_code_protocol.CONTENT: [text_block(first), IMAGE_BLOCK, second, text_block(second)]}
    assert audit_rows.tool_result_text(block) == first + text_lines.LINE_END + second


def test_control_a_tool_result_with_no_content_reads_as_no_text() -> None:
    assert audit_rows.tool_result_text({claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT}) is None


def test_control_a_user_record_of_only_whitespace_yields_no_row() -> None:
    record = record_of(user(uid(), generated.blank(), HUMAN, generated.lowercase_token()))
    assert audit_rows.classify(record) == []
