import json
import os
from collections.abc import Callable, Sequence
from typing import Any

from harness.hooks import turn_origin
from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines
from harness.testing import generated
from tests.fakes import FakeFiles

type Record = dict[str, Any]


class Bench:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.transcript = os.path.join(self.files.temp, generated.file_name(protocol.TRANSCRIPT_SUFFIX))
        self.handed: list[tuple[str, tuple[bytes, ...]]] = []

    def turns(self) -> turn_origin.Turns:
        return turn_origin.Turns(self.files, self.fold)

    def fold(
        self, path: str, kind: str, needles: Sequence[bytes], initial: Callable[[], Record], step: turn_origin.Step
    ) -> Record:
        self.handed.append((kind, tuple(needles)))
        state = initial()
        for raw in self.files.read_lines(path):
            if any(needle.decode() in raw for needle in needles):
                state = step(state, json.loads(raw))
        return state

    def write(self, records: list[Record]) -> None:
        self.files.write_text(
            self.transcript, text_lines.LINE_END.join(json.dumps(record) for record in records) + text_lines.LINE_END
        )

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
    part = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: generated.lowercase_token()}
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: [part]}}


def queued(kind: str, prompt: str) -> Record:
    attachment = {
        protocol.TYPE: protocol.QUEUED_COMMAND,
        protocol.PROMPT: prompt,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: kind},
    }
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


def test_control_no_transcript_path_has_no_turn_origin() -> None:
    assert turn_origin.current_turn_origin(None, turns=Bench().turns()) is None


def test_must_hand_the_fold_its_kind_and_needles() -> None:
    bench = Bench()
    bench.origin([typed()])
    assert bench.handed == [(turn_origin.TURN_KIND, turn_origin.NEEDLES)]


def test_must_read_an_origin_carried_on_the_attachment() -> None:
    assert turn_origin.origin_kind(queued(protocol.PEER, generated.text())) == protocol.PEER


def test_control_a_blank_origin_kind_is_no_origin() -> None:
    assert turn_origin.origin_kind(opening(generated.blank())) is None


def test_control_a_queued_message_holding_no_prompt_is_the_operators() -> None:
    record = {
        protocol.TYPE: protocol.ATTACHMENT,
        protocol.ATTACHMENT: {
            protocol.TYPE: protocol.QUEUED_COMMAND,
            protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        },
    }
    assert turn_origin.queued_operator_message(record) is True


def test_must_read_a_record_with_no_origin_as_typed() -> None:
    assert turn_origin.record_origin(continuation()) == protocol.HUMAN


def test_control_an_attachment_of_another_kind_holds_no_operator_message() -> None:
    assert not turn_origin.queued_operator_message(queued(protocol.PEER, generated.text()))


def test_control_a_typed_record_is_no_queued_operator_message() -> None:
    assert not turn_origin.queued_operator_message(typed())


def test_control_a_record_that_is_no_mapping_opens_no_turn() -> None:
    assert not turn_origin.starts_turn(generated.text())
