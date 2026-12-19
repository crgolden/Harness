import json
from datetime import UTC, datetime, time, timedelta, timezone

from harness.shared import claude_code_protocol as protocol
from harness.shared import utc_marks
from harness.testing import generated
from harness.transcripts import columns
from tests import picks
from tests.transcript_records import Record, assistant, compact_line, tool_result, tool_use, user
from tests.words import word

SECONDS_PER_DAY = int(timedelta(days=1).total_seconds())
OFFSET_HOURS = 1


def moment() -> datetime:
    midnight = datetime.combine(generated.calendar_day(), time.min, UTC)
    return midnight + timedelta(seconds=generated.natural_below(SECONDS_PER_DAY))


def row(record: Record, start: int | None = None) -> columns.Row:
    return columns.row_of(compact_line(record), generated.count() if start is None else start)


def test_must_name_a_tool_use_by_its_id_role_and_tool() -> None:
    tool_id, name = generated.lowercase_token(), word()
    assert row(tool_use(name, tool_id=tool_id)).calls == (columns.Call(tool_id, columns.CallRole.USE, name),)


def test_must_find_every_result_a_user_line_carries() -> None:
    first, second = generated.lowercase_token(), generated.lowercase_token()
    record = tool_result(tool_id=first)
    record[protocol.MESSAGE][protocol.CONTENT].append(
        {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: second, protocol.CONTENT: word()}
    )
    assert row(record).calls == (
        columns.Call(first, columns.CallRole.RESULT),
        columns.Call(second, columns.CallRole.RESULT),
    )


def test_must_keep_the_type_origin_uuid_and_start_of_an_operator_line() -> None:
    record, start = user(word()), generated.count()
    found = row(record, start)
    expected = (start, protocol.USER, protocol.HUMAN, record[protocol.UUID])
    assert (found.start, found.type, found.origin_kind, found.uuid) == expected


def test_must_take_the_origin_from_a_queued_attachment() -> None:
    record = {
        protocol.TYPE: protocol.ATTACHMENT,
        protocol.ATTACHMENT: {
            protocol.TYPE: protocol.QUEUED_COMMAND,
            protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        },
    }
    found = row(record)
    assert (found.attachment_type, found.origin_kind) == (protocol.QUEUED_COMMAND, protocol.HUMAN)


def test_must_mark_a_meta_line() -> None:
    assert row({**user(word()), protocol.IS_META: True}).is_meta is True


def test_control_a_line_without_the_meta_mark_is_not_meta() -> None:
    assert row(user(word())).is_meta is False


def test_must_mark_a_compaction_summary() -> None:
    assert row({**user(word()), protocol.IS_COMPACT_SUMMARY: True}).is_compact_summary is True


def test_control_a_line_without_the_summary_mark_is_no_summary() -> None:
    assert row(user(word())).is_compact_summary is False


def test_must_keep_a_queue_operation_and_its_reason() -> None:
    operation, reason = word(), word()
    record = {
        protocol.TYPE: protocol.QUEUE_OPERATION,
        protocol.OPERATION: operation,
        protocol.OPERATION_REASON: reason,
    }
    found = row(record)
    assert (found.operation, found.operation_reason) == (operation, reason)


def test_must_mark_a_line_carrying_a_tool_use_result() -> None:
    assert row({**tool_result(), protocol.TOOL_USE_RESULT: {}}).has_tool_use_result is True


def test_control_a_result_without_a_tool_use_result_is_unmarked() -> None:
    assert row(tool_result()).has_tool_use_result is False


def test_must_mark_a_result_line_carrying_a_text_block() -> None:
    record = tool_result()
    record[protocol.MESSAGE][protocol.CONTENT].append({protocol.TYPE: protocol.TEXT, protocol.TEXT: word()})
    assert row(record).has_text is True


def test_control_a_bare_result_line_carries_no_text() -> None:
    assert row(tool_result()).has_text is False


def test_must_mark_a_failed_result() -> None:
    tool_id = generated.lowercase_token()
    record = tool_result(tool_id=tool_id)
    picks.first(record[protocol.MESSAGE][protocol.CONTENT])[protocol.IS_ERROR] = True
    assert row(record).calls == (columns.Call(tool_id, columns.CallRole.RESULT, is_error=True),)


def test_control_a_result_without_the_error_mark_is_no_failure() -> None:
    tool_id = generated.lowercase_token()
    assert row(tool_result(tool_id=tool_id)).calls == (columns.Call(tool_id, columns.CallRole.RESULT),)


def test_must_read_a_zulu_timestamp_as_a_utc_instant() -> None:
    at = moment()
    stamp = at.isoformat().replace(utc_marks.UTC_OFFSET, utc_marks.ZULU)
    assert row({**assistant(word()), protocol.TIMESTAMP: stamp}).timestamp == at


def test_must_read_an_offset_timestamp_as_the_same_utc_instant() -> None:
    at = moment()
    shifted = at.astimezone(timezone(timedelta(hours=OFFSET_HOURS)))
    found = row({**assistant(word()), protocol.TIMESTAMP: shifted.isoformat()}).timestamp
    assert str(found) == str(at)


def test_control_a_timestamp_that_is_no_instant_is_none() -> None:
    assert row({**assistant(word()), protocol.TIMESTAMP: word()}).timestamp is None


def test_must_keep_a_line_that_is_no_json_object_as_a_typeless_row() -> None:
    line = json.dumps([word()]).encode()
    assert columns.row_of(line, generated.count()).type is None


def test_must_keep_a_line_that_is_no_utf8_as_a_typeless_row() -> None:
    line = bytes([generated.non_ascii_byte()])
    found = columns.row_of(line, generated.count())
    assert (found.type, found.length) == (None, len(line))


def test_control_a_record_line_is_never_typeless() -> None:
    assert row(assistant(word())).type == protocol.ASSISTANT

