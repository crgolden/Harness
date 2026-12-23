from typing import Any

from harness.hooks import turn_origin
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import FakeFiles, fake_adapters
from tests.transcript_records import compact_lines
from tests.transcripts import transcript_fixtures

type Record = dict[str, Any]


class Bench:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.transcript = transcript_fixtures.placed(self.files.temp)

    def turns(self) -> turn_origin.Turns:
        return turn_origin.process_turns(fake_adapters(self.files))

    def write(self, records: list[Record]) -> None:
        transcript_fixtures.write_bytes(self.files, self.transcript, compact_lines(*records))

    def origin(self, records: list[Record]) -> str | None:
        self.write(records)
        return turn_origin.current_turn_origin(self.transcript, turns=self.turns())

    def holds(self, records: list[Record]) -> bool:
        self.write(records)
        return turn_origin.holds_writes(self.transcript, turns=self.turns())


def opening(kind: str | None, **marks: Any) -> Record:
    record: Record = {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: generated.text()}, **marks}
    if kind is not None:
        record[protocol.ORIGIN] = {protocol.ORIGIN_KIND: kind}
    return record


def typed() -> Record:
    return opening(protocol.HUMAN)


def notification() -> Record:
    return opening(protocol.TASK_NOTIFICATION)


def peer() -> Record:
    return opening(protocol.PEER, **{protocol.IS_META: True})


def continuation() -> Record:
    return opening(None, **{protocol.IS_COMPACT_SUMMARY: True})


def tool_result() -> Record:
    part = {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: generated.lowercase_token(),
        protocol.CONTENT: generated.text(),
    }
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: [part]}}


def queued(kind: str, prompt: str | None) -> Record:
    attachment: Record = {protocol.TYPE: protocol.QUEUED_COMMAND, protocol.ORIGIN: {protocol.ORIGIN_KIND: kind}}
    if prompt is not None:
        attachment[protocol.PROMPT] = prompt
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}


def test_must_read_a_notification_turn_as_its_origin() -> None:
    assert Bench().origin([typed(), notification(), tool_result()]) == protocol.TASK_NOTIFICATION


def test_must_read_a_typed_turn_after_a_notification_as_the_operators() -> None:
    assert Bench().origin([notification(), typed(), tool_result()]) == protocol.HUMAN


def test_must_read_a_first_continuation_with_nothing_before_it_as_typed() -> None:
    assert Bench().origin([continuation()]) == protocol.HUMAN


def test_control_a_tool_result_opens_no_turn() -> None:
    assert Bench().holds([typed(), tool_result(), tool_result()]) is False


def test_must_hold_writes_in_a_turn_a_peer_message_opened() -> None:
    assert Bench().holds([typed(), peer(), tool_result()]) is True


def test_must_hold_writes_in_the_continuation_of_a_peer_turn() -> None:
    assert Bench().holds([typed(), peer(), continuation(), tool_result()]) is True


def test_must_hold_writes_when_only_a_peer_message_was_queued() -> None:
    relayed = queued(protocol.HUMAN, protocol.PEER_MESSAGE_OPEN + generated.blank() + generated.text())
    assert Bench().holds([typed(), notification(), relayed, tool_result()]) is True


def test_control_a_message_the_operator_queued_in_a_peer_turn_releases_it() -> None:
    assert Bench().holds([peer(), tool_result(), queued(protocol.HUMAN, generated.text()), tool_result()]) is False


def test_control_a_message_a_peer_queued_in_a_peer_turn_releases_nothing() -> None:
    assert Bench().holds([peer(), queued(protocol.PEER, generated.text()), tool_result()]) is True


def test_control_the_continuation_of_a_typed_turn_is_the_operators() -> None:
    assert Bench().holds([peer(), typed(), continuation(), tool_result()]) is False


def test_control_a_meta_record_with_no_origin_opens_no_turn() -> None:
    assert Bench().holds([typed(), opening(None, **{protocol.IS_META: True}), tool_result()]) is False


def test_control_a_missing_transcript_holds_no_writes() -> None:
    bench = Bench()
    assert turn_origin.holds_writes(bench.transcript, turns=bench.turns()) is False


def test_control_a_missing_transcript_has_no_turn_state() -> None:
    bench = Bench()
    assert turn_origin.turn_state(bench.transcript, turns=bench.turns()) is None


def test_control_no_transcript_has_no_turn_origin() -> None:
    assert turn_origin.current_turn_origin(handle.EMPTY, turns=Bench().turns()) is None


def test_control_a_queued_message_holding_no_prompt_releases_a_peer_turn() -> None:
    assert Bench().holds([peer(), tool_result(), queued(protocol.HUMAN, None), tool_result()]) is False
