import dataclasses
import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest

from harness.hooks import goal_pin
from harness.shared import claude_code_protocol as protocol
from harness.shared import hook_marks, json_fields, safe_names, stop_tokens, text_lines, utc_marks
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import CRLF, FakeFiles, FakeStores, RefusingFolders, fake_adapters
from tests.transcripts import transcript_fixtures

type Record = dict[str, Any]

PIN_MARK = stop_tokens.GOAL_TOKEN + stop_tokens.TOKEN_COLON


class Bench:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = files or FakeFiles()
        self.root = os.path.join(self.files.temp, generated.lowercase_token())
        self.session = generated.session_id()
        self.transcript = transcript_fixtures.placed(self.files.temp)
        self.unavailable = False

    def pins(self) -> goal_pin.Pins:
        handled = goal_pin.process_pins(fake_adapters(self.files))
        if not self.unavailable:
            return handled
        return dataclasses.replace(handled, set_at=self.unset, pinned=self.unpinned)

    def unset(self, transcript: handle.Session) -> datetime | None:
        return None

    def unpinned(self, transcript: handle.Session) -> session.PinnedGoal | None:
        return None

    def achieved(self, records: list[Record]) -> bool:
        self.write(records)
        pinned = goal_pin.pinned_read(self.transcript, self.pins())
        assert pinned is not None
        return goal_pin.goal_achieved(pinned)

    def write(self, records: list[Record]) -> None:
        transcript_fixtures.write_text(self.files, self.transcript, "".join(line(record) for record in records))

    def append(self, record: Record) -> None:
        transcript_fixtures.append_text(self.files, self.transcript, line(record))

    def goal(self, records: list[Record]) -> str | None:
        self.write(records)
        return goal_pin.goal_in_force(self.transcript, pins=self.pins())

    def latched_goal(self) -> str | None:
        return goal_pin.goal_in_force(self.transcript, self.root, self.session, pins=self.pins())

    def latch(self, state: Record) -> str:
        path = str(goal_pin.latch_path(self.root, self.session, self.transcript))
        self.files.write_text(path, json.dumps(state))
        return path


def line(record: Record) -> str:
    return json.dumps(record, separators=json_fields.COMPACT_SEPARATORS) + text_lines.LINE_END


def pin(goal: str) -> str:
    return PIN_MARK + generated.blank() + goal


def operator(text: str) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.UUID: generated.lowercase_token(),
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: text},
    }


def rider(text: str, kind: str | None = None) -> Record:
    blocks = [
        {
            protocol.TYPE: protocol.TOOL_RESULT,
            protocol.TOOL_USE_ID: generated.lowercase_token(),
            protocol.CONTENT: generated.text(),
        },
        {protocol.TYPE: protocol.TEXT, protocol.TEXT: text},
    ]
    record: Record = {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: blocks}}
    if kind is not None:
        record[protocol.ORIGIN] = {protocol.ORIGIN_KIND: kind}
    return record


def queued(text: str, kind: str) -> Record:
    attachment = {
        protocol.TYPE: protocol.QUEUED_COMMAND,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: kind},
        protocol.PROMPT: text,
    }
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}


def status(condition: str, met: bool, sentinel: bool = False) -> Record:
    attachment = {
        protocol.TYPE: protocol.GOAL_STATUS,
        protocol.GOAL_MET: met,
        protocol.GOAL_CONDITION: condition,
        protocol.GOAL_SENTINEL: sentinel,
    }
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}


def assistant() -> Record:
    return {protocol.TYPE: protocol.ASSISTANT, protocol.UUID: generated.lowercase_token()}


def stamped(record: Record, moment: datetime) -> Record:
    return {**record, protocol.TIMESTAMP: zulu(moment)}


def zulu(moment: datetime) -> str:
    return moment.isoformat().replace(utc_marks.UTC_OFFSET, utc_marks.ZULU)


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def latched(command: str | None) -> Record:
    return {**goal_pin.unpinned(), goal_pin.COMMAND: command}


def test_must_pin_the_goal_a_line_opening_the_operators_message_names() -> None:
    goal = generated.text()
    assert Bench().goal([operator(pin(goal) + text_lines.LINE_END + generated.text())]) == goal


def test_control_a_session_with_no_goal_line_has_no_goal() -> None:
    assert Bench().goal([operator(generated.text())]) is None


def test_must_pin_the_newest_goal_line() -> None:
    goal = generated.text()
    assert Bench().goal([operator(pin(generated.text())), operator(pin(goal))]) == goal


def test_must_retire_the_pin_on_a_goal_line_naming_none() -> None:
    assert Bench().goal([operator(pin(generated.text())), operator(pin(picks.first(goal_pin.RETIRING_WORDS)))]) is None


def test_must_pin_a_goal_line_ending_in_crlf() -> None:
    goal = generated.text()
    assert Bench().goal([operator(pin(goal) + CRLF + generated.text())]) == goal


def test_control_a_goal_mark_mid_sentence_pins_nothing() -> None:
    assert Bench().goal([operator(generated.text() + generated.blank() + pin(generated.text()))]) is None


def test_control_a_lowercase_goal_mark_pins_nothing() -> None:
    assert Bench().goal([operator(pin(generated.text()).lower())]) is None


def test_control_the_stop_hooks_own_feedback_pins_nothing() -> None:
    feedback = protocol.STOP_FEEDBACK_PREFIX + generated.blank() + hook_marks.STOP_HOOK_MARK + generated.blank()
    assert Bench().goal([operator(feedback + generated.text() + text_lines.LINE_END + pin(generated.text()))]) is None


def test_control_a_system_reminder_pins_nothing() -> None:
    assert Bench().goal([operator(protocol.SYSTEM_REMINDER_OPEN + text_lines.LINE_END + pin(generated.text()))]) is None


def test_control_a_peers_message_pins_nothing() -> None:
    assert Bench().goal([operator(protocol.PEER_MESSAGE_OPEN + text_lines.LINE_END + pin(generated.text()))]) is None


def test_control_a_compaction_summary_pins_nothing() -> None:
    assert Bench().goal([{**operator(pin(generated.text())), protocol.IS_COMPACT_SUMMARY: True}]) is None


def test_control_a_skill_injection_pins_nothing() -> None:
    assert Bench().goal([{**operator(pin(generated.text())), protocol.IS_META: True}]) is None


def test_control_a_goal_line_inside_a_quoted_span_pins_nothing() -> None:
    mark = picks.first(stop_tokens.QUOTE_MARKS)
    quoted = (
        mark
        + generated.text()
        + text_lines.LINE_END
        + pin(generated.text())
        + text_lines.LINE_END
        + generated.text()
        + mark
    )
    assert Bench().goal([operator(quoted)]) is None


def test_must_pin_past_a_stray_quote_mark_before_the_line() -> None:
    goal = generated.text()
    stray = generated.text() + picks.first(stop_tokens.QUOTE_MARKS) + text_lines.LINE_END + pin(goal)
    assert Bench().goal([operator(stray)]) == goal


def test_must_pin_a_goal_line_riding_a_tool_result() -> None:
    goal = generated.text()
    assert Bench().goal([operator(generated.text()), rider(pin(goal))]) == goal


def test_control_a_rider_of_another_origin_pins_nothing() -> None:
    assert Bench().goal([rider(pin(generated.text()), protocol.PEER)]) is None


def test_must_pin_a_goal_line_the_operator_queued_mid_turn() -> None:
    goal = generated.text()
    assert Bench().goal([operator(generated.text()), queued(pin(goal), protocol.HUMAN)]) == goal


def test_control_a_queued_command_of_another_origin_pins_nothing() -> None:
    assert Bench().goal([queued(pin(generated.text()), protocol.PEER)]) is None


def test_must_make_an_active_goal_command_the_goal() -> None:
    goal = generated.text()
    assert Bench().goal([operator(generated.text()), status(goal, False)]) == goal


def test_must_rank_an_active_goal_command_over_a_later_goal_line() -> None:
    goal = generated.text()
    assert Bench().goal([status(goal, False), operator(pin(generated.text()))]) == goal


def test_must_hand_a_met_goal_command_back_to_the_goal_line() -> None:
    line_goal, command = generated.text(), generated.text()
    assert Bench().goal([operator(pin(line_goal)), status(command, False), status(command, True)]) == line_goal


def test_control_a_goal_record_typed_as_text_is_no_goal_command() -> None:
    assert Bench().goal([operator(json.dumps(status(generated.text(), False)[protocol.ATTACHMENT]))]) is None


def test_must_read_a_met_goal_record_as_clearing_the_goal() -> None:
    goal = generated.text()
    assert Bench().goal([status(goal, False), status(goal, True)]) is None


def test_control_a_met_goal_record_alone_names_no_goal_command() -> None:
    bench = Bench()
    bench.write([status(generated.text(), True)])
    assert goal_pin.active_goal_command(bench.transcript, pins=bench.pins()) is None


def test_control_a_goal_command_with_a_blank_condition_leaves_the_goal() -> None:
    goal = generated.text()
    assert Bench().goal([operator(pin(goal)), status(generated.blank(), False)]) == goal


def queue_removal(content: str) -> Record:
    return {
        protocol.TYPE: protocol.QUEUE_OPERATION,
        protocol.OPERATION: protocol.REMOVE,
        protocol.CONTENT: content,
        protocol.OPERATION_REASON: protocol.ABSORBED_MID_TURN,
    }


def surfaced_request(text: str) -> Record:
    block = {protocol.TYPE: protocol.TEXT, protocol.TEXT: protocol.MID_TURN_PREFIX + text + protocol.MID_TURN_SUFFIX}
    return {
        protocol.TYPE: protocol.API_REQUEST_BLOB,
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: [block]},
    }


def test_must_pin_a_goal_absorbed_mid_turn_once_the_request_surfaces_it() -> None:
    goal = generated.text()
    pinned = pin(goal)
    assert Bench().goal([queue_removal(pinned), surfaced_request(pinned)]) == goal


def surfaced_together(*texts: str) -> Record:
    blocks = [
        {protocol.TYPE: protocol.TEXT, protocol.TEXT: protocol.MID_TURN_PREFIX + text + protocol.MID_TURN_SUFFIX}
        for text in texts
    ]
    return {
        protocol.TYPE: protocol.API_REQUEST_BLOB,
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: blocks},
    }


type Case = tuple[list[Record], str | None]


def peer_surfaced_first() -> Case:
    goal = generated.text()
    pinned = pin(goal)
    return [queue_removal(pinned), surfaced_request(generated.text()), surfaced_request(pinned)], goal


def typed_between_absorb_and_surface() -> Case:
    goal = generated.text()
    pinned = pin(goal)
    return [queue_removal(pinned), operator(pin(generated.text())), surfaced_request(pinned)], goal


def unsurfaced_absorb_then_its_attachment() -> Case:
    goal = generated.text()
    pinned = pin(goal)
    return [operator(pin(generated.text())), queue_removal(pinned), queued(pinned, protocol.HUMAN)], goal


def pin_then_retired() -> Case:
    return [operator(pin(generated.text())), operator(pin(picks.first(goal_pin.RETIRING_WORDS)))], None


def met_after_unmet() -> Case:
    goal = generated.text()
    return [status(generated.text(), False), status(generated.text(), True), status(goal, False)], goal


def rows_past_a_page() -> Case:
    goal = generated.text()
    pinned = pin(goal)
    filler = [assistant() for _ in range(session.WALK_ROWS + session.WALK_ROWS)]
    pins = [operator(pin(generated.text())) for _ in range(session.WALK_ROWS + session.WALK_ROWS)]
    return [queue_removal(pinned), *pins, *filler, surfaced_request(pinned)], goal


def one_text_absorbed_twice() -> Case:
    goal = generated.text()
    pinned = pin(goal)
    records = [
        queue_removal(pinned),
        queue_removal(pinned),
        surfaced_request(pinned),
        operator(pin(generated.text())),
        surfaced_request(pinned),
    ]
    return records, goal


def one_text_absorbed_three_times() -> Case:
    goal = generated.text()
    pinned = pin(goal)
    records = [
        queue_removal(pinned),
        queue_removal(pinned),
        queue_removal(pinned),
        surfaced_request(pinned),
        surfaced_request(pinned),
        operator(pin(generated.text())),
        surfaced_request(pinned),
    ]
    return records, goal


def two_absorbs_surfaced_in_one_request() -> Case:
    goal = generated.text()
    first, second = pin(goal), pin(generated.text())
    return [queue_removal(first), queue_removal(second), surfaced_together(second, first)], goal


def request_surfacing_two_absorbs_beside_a_result() -> Case:
    goal = generated.text()
    first, second = pin(generated.text()), pin(goal)
    result = {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: generated.lowercase_token(),
        protocol.CONTENT: generated.text(),
    }
    texts = [
        {protocol.TYPE: protocol.TEXT, protocol.TEXT: protocol.MID_TURN_PREFIX + text + protocol.MID_TURN_SUFFIX}
        for text in (first, second)
    ]
    carrier = {
        protocol.TYPE: protocol.API_REQUEST_BLOB,
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: [result, *texts]},
    }
    return [queue_removal(first), queue_removal(second), carrier], goal


PIN_CASES = (
    request_surfacing_two_absorbs_beside_a_result,
    peer_surfaced_first,
    typed_between_absorb_and_surface,
    unsurfaced_absorb_then_its_attachment,
    pin_then_retired,
    met_after_unmet,
    rows_past_a_page,
    one_text_absorbed_twice,
    one_text_absorbed_three_times,
    two_absorbs_surfaced_in_one_request,
)


@pytest.mark.parametrize("case", PIN_CASES)
def test_must_pin_the_goal_the_newest_operator_event_names(case: Callable[[], Case]) -> None:
    records, goal = case()
    assert Bench().goal(records) == goal


def typed_goal() -> list[Record]:
    return [operator(pin(generated.text()))]


def absorbed_goal() -> list[Record]:
    pinned = pin(generated.text())
    return [queue_removal(pinned), surfaced_request(pinned)]


def rows_returned(goal: list[Record], surfaced: int) -> int:
    bench, stores = Bench(), FakeStores()
    bench.write([*goal, *(surfaced_request(pin(generated.text())) for _ in range(surfaced))])
    pins = goal_pin.process_pins(fake_adapters(bench.files, stores=stores))
    goal_pin.pinned_read(bench.transcript, pins)
    stores.counting = True
    goal_pin.pinned_read(bench.transcript, pins)
    return stores.returned


@pytest.mark.parametrize("goal", [typed_goal, absorbed_goal])
def test_must_read_no_more_rows_however_many_messages_surfaced_since_the_goal(
    goal: Callable[[], list[Record]],
) -> None:
    few = generated.count()
    assert rows_returned(goal(), few + generated.count()) == rows_returned(goal(), few)


def test_must_judge_a_message_surfaced_after_the_goal_was_first_read() -> None:
    bench, stores, goal = Bench(), FakeStores(), generated.text()
    pins, pinned = goal_pin.process_pins(fake_adapters(bench.files, stores=stores)), pin(goal)
    bench.write([*absorbed_goal(), queue_removal(pinned)])
    goal_pin.goal_in_force(bench.transcript, pins=pins)
    bench.append(surfaced_request(pinned))
    assert goal_pin.goal_in_force(bench.transcript, pins=pins) == goal


def test_must_find_the_newest_surfaced_goal_across_pages_of_surfaced_messages() -> None:
    goal = generated.text()
    earlier, newest = pin(generated.text()), pin(goal)
    chatter = [surfaced_request(generated.text()) for _ in range(session.WALK_ROWS)]
    records = [queue_removal(earlier), surfaced_request(earlier), *chatter]
    assert Bench().goal([*records, queue_removal(newest), surfaced_request(newest), *chatter]) == goal


def test_must_read_a_met_goal_as_achieved() -> None:
    goal = generated.text()
    assert Bench().achieved([status(goal, False), status(goal, True)]) is True


def test_control_a_met_goal_with_a_goal_line_still_pinned_is_not_achieved() -> None:
    goal = generated.text()
    assert Bench().achieved([operator(pin(generated.text())), status(goal, False), status(goal, True)]) is False


def test_control_an_unmet_goal_is_not_achieved() -> None:
    assert Bench().achieved([status(generated.text(), False)]) is False


def test_control_a_session_with_no_goal_record_is_not_achieved() -> None:
    assert Bench().achieved([operator(generated.text())]) is False


def test_control_a_goal_absorbed_mid_turn_and_never_surfaced_pins_nothing() -> None:
    assert Bench().goal([queue_removal(pin(generated.text()))]) is None


def test_must_read_an_operator_message_quoting_the_hooks_line_as_theirs() -> None:
    goal = generated.text()
    quoted = generated.text() + generated.blank() + hook_marks.STOP_HOOK_MARK + generated.blank() + generated.text()
    assert Bench().goal([operator(quoted + text_lines.LINE_END + pin(goal))]) == goal


def test_control_a_message_opening_with_the_hooks_line_after_blanks_is_not_theirs() -> None:
    opened = generated.blank() + hook_marks.STOP_HOOK_MARK + generated.blank() + generated.text()
    assert Bench().goal([operator(opened + text_lines.LINE_END + pin(generated.text()))]) is None


def test_must_keep_a_pin_through_its_latch_once_later_records_name_none() -> None:
    bench, goal = Bench(), generated.text()
    bench.write([operator(pin(goal))])
    bench.latched_goal()
    bench.append(operator(generated.text()))
    assert bench.latched_goal() == goal


def test_must_write_the_latch_with_the_goal_in_force() -> None:
    bench, goal = Bench(), generated.text()
    bench.write([operator(pin(goal))])
    bench.latched_goal()
    path = str(goal_pin.latch_path(bench.root, bench.session, bench.transcript))
    assert json.loads(bench.files.read_text(path))[goal_pin.TEXT_PIN] == goal


def test_must_answer_from_the_latch_alone_with_no_transcript() -> None:
    bench, command = Bench(), generated.text()
    bench.latch(latched(command))
    assert bench.latched_goal() == command


def test_must_answer_from_the_latch_when_the_store_is_unavailable() -> None:
    bench, command = Bench(), generated.text()
    bench.write([operator(pin(generated.text()))])
    bench.latch(latched(command))
    bench.unavailable = True
    assert bench.latched_goal() == command


def test_control_an_unavailable_store_with_no_latch_has_no_goal() -> None:
    bench = Bench()
    bench.write([operator(pin(generated.text()))])
    bench.unavailable = True
    assert bench.latched_goal() is None


def test_control_a_latch_missing_a_field_is_no_latch() -> None:
    bench = Bench()
    path = bench.latch({goal_pin.COMMAND: generated.text()})
    assert goal_pin.read_latch(path, bench.files) is None


def test_control_a_missing_latch_reads_as_none() -> None:
    bench = Bench()
    assert goal_pin.read_latch(str(goal_pin.latch_path(bench.root, bench.session, handle.EMPTY)), bench.files) is None


def test_must_still_answer_when_the_latch_cannot_be_written() -> None:
    bench, goal = Bench(RefusingFolders()), generated.text()
    bench.write([operator(pin(goal))])
    assert bench.latched_goal() == goal


def test_must_name_the_latch_for_the_session() -> None:
    root, session = generated.lowercase_token(), generated.lowercase_token()
    assert goal_pin.latch_path(root, session, handle.EMPTY) == os.path.join(root, session + goal_pin.GOAL_JSON)


def test_must_name_the_latch_for_the_transcript_with_no_session() -> None:
    root, stem = generated.lowercase_token(), generated.lowercase_token()
    transcript = transcript_fixtures.placed(generated.lowercase_token(), stem)
    assert goal_pin.latch_path(root, None, transcript) == os.path.join(root, stem + goal_pin.GOAL_JSON)


def test_must_spell_an_unsafe_session_character_safely() -> None:
    root, first, second = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    expected = os.path.join(root, first + safe_names.SAFE_REPLACEMENT + second + goal_pin.GOAL_JSON)
    assert goal_pin.latch_path(root, first + os.sep + second, handle.EMPTY) == expected


def test_must_name_the_latch_unknown_with_neither_session_nor_transcript() -> None:
    root = generated.lowercase_token()
    assert goal_pin.latch_path(root, None, handle.EMPTY) == os.path.join(root, safe_names.UNKNOWN + goal_pin.GOAL_JSON)


def test_control_no_state_root_names_no_latch() -> None:
    assert goal_pin.latch_path(None, generated.lowercase_token(), handle.EMPTY) is None


def test_control_a_goal_set_by_a_record_whose_time_does_not_parse_has_no_set_time() -> None:
    bench = Bench()
    bench.write([{**operator(pin(generated.text())), protocol.TIMESTAMP: generated.text()}])
    assert goal_pin.goal_set_time(bench.transcript, bench.pins()) is None


def test_control_a_goal_set_by_a_record_with_no_time_has_no_set_time() -> None:
    bench = Bench()
    bench.write([operator(pin(generated.text()))])
    assert goal_pin.goal_set_time(bench.transcript, bench.pins()) is None


def test_must_time_the_goal_by_the_record_that_set_it() -> None:
    bench, at = Bench(), moment()
    bench.write([stamped(operator(pin(generated.text())), at), stamped(operator(generated.text()), moment())])
    assert goal_pin.goal_set_time(bench.transcript, bench.pins()) == at.timestamp()


def test_must_keep_the_time_when_a_stop_restates_the_goal_command() -> None:
    bench, at, goal = Bench(), moment(), generated.text()
    bench.write([stamped(status(goal, False), at), stamped(status(goal, False), moment())])
    assert goal_pin.goal_set_time(bench.transcript, bench.pins()) == at.timestamp()


def test_must_time_a_goal_line_a_met_goal_command_hands_back_to_by_the_met_record() -> None:
    bench, goal, met = Bench(), generated.text(), moment()
    bench.write(
        [
            stamped(operator(pin(generated.text())), moment()),
            stamped(status(goal, False), moment()),
            stamped(status(goal, True), met),
        ]
    )
    assert goal_pin.goal_set_time(bench.transcript, bench.pins()) == met.timestamp()


def test_must_time_a_goal_command_run_after_another_condition_by_the_first_of_its_run() -> None:
    bench, goal, first = Bench(), generated.text(), moment()
    bench.write(
        [
            stamped(status(generated.text(), False), moment()),
            stamped(status(goal, False), first),
            stamped(status(goal, False), moment()),
        ]
    )
    assert goal_pin.goal_set_time(bench.transcript, bench.pins()) == first.timestamp()


def test_control_a_session_with_no_goal_has_no_set_time() -> None:
    bench = Bench()
    bench.write([stamped(operator(generated.text()), moment())])
    assert goal_pin.goal_set_time(bench.transcript, bench.pins()) is None


def test_must_name_the_active_goal_commands_condition() -> None:
    bench, goal = Bench(), generated.text()
    bench.write([status(goal, False)])
    assert goal_pin.active_goal_command(bench.transcript, pins=bench.pins()) == goal


def test_control_a_goal_line_is_no_active_goal_command() -> None:
    bench = Bench()
    bench.write([operator(pin(generated.text()))])
    assert goal_pin.active_goal_command(bench.transcript, pins=bench.pins()) is None


def verdict(records: list[Record]) -> bool | None:
    bench = Bench()
    bench.write(records)
    return goal_pin.stop_verdict(bench.transcript, bench.pins())


def test_must_read_the_verdict_after_the_last_assistant_record() -> None:
    assert verdict([assistant(), status(generated.text(), True)]) is True


def test_must_keep_the_first_verdict_after_the_last_assistant_record() -> None:
    goal = generated.text()
    assert verdict([assistant(), status(goal, False), status(goal, True)]) is False


def test_control_a_sentinel_is_no_verdict() -> None:
    assert verdict([assistant(), status(generated.text(), False, sentinel=True)]) is None


def test_control_a_verdict_before_the_last_assistant_record_judges_no_stop_now() -> None:
    assert verdict([assistant(), status(generated.text(), True), assistant()]) is None


def test_control_a_verdict_with_no_assistant_record_before_it_judges_no_stop() -> None:
    assert verdict([status(generated.text(), True)]) is None


def test_control_a_transcript_that_cannot_be_read_has_no_verdict() -> None:
    pins = goal_pin.process_pins(fake_adapters(FakeFiles()))
    assert goal_pin.stop_verdict(handle.named(generated.lowercase_token()), pins) is None
