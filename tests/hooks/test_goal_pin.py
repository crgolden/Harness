import io
import json
import os
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from typing import Any, BinaryIO

from harness.hooks import goal_pin, mid_turn, stop_tokens, transcript_index
from harness.shared import claude_code_protocol as protocol
from harness.shared import json_fields, safe_names, text_lines, utc_marks
from harness.testing import generated
from tests import picks, transcript_records
from tests.fakes import CRLF, FakeFiles, GrowingFiles, RefusingByteReads, RefusingFolders

type Record = dict[str, Any]


class Bench:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = files or FakeFiles()
        self.root = os.path.join(self.files.temp, generated.lowercase_token())
        self.session = generated.session_id()
        self.transcript = os.path.join(self.files.temp, generated.file_name(protocol.TRANSCRIPT_SUFFIX))

    def pins(self) -> goal_pin.Pins:
        return goal_pin.Pins(self.files, self.fold)

    def fold(
        self, path: str, kind: str, needles: Sequence[bytes], initial: Callable[[], Record], step: goal_pin.Step
    ) -> Record:
        state = initial()
        for line in self.matching(path, needles):
            state = step(state, json.loads(line))
        return state

    def matching(self, path: str | None, needles: Sequence[bytes]) -> list[str]:
        lines = self.files.read_lines(path) if path and self.files.is_file(path) else []
        return [line for line in lines if any(needle.decode() in line for needle in needles)]

    def write(self, records: list[Record]) -> None:
        self.files.write_text(self.transcript, "".join(line(record) for record in records))

    def append(self, record: Record) -> None:
        self.files.append_text(self.transcript, line(record))

    def goal(self, records: list[Record]) -> str | None:
        self.write(records)
        return goal_pin.goal_in_force(self.transcript, pins=self.pins())

    def latched_goal(self) -> str | None:
        return goal_pin.goal_in_force(self.transcript, self.root, self.session, pins=self.pins())

    def latched_at_end(self) -> Record:
        data = self.files.read_bytes(self.transcript)
        return {**latched(None, len(data)), goal_pin.HEAD: goal_pin.head_digest(data)}

    def latch(self, state: Record) -> str:
        path = str(goal_pin.latch_path(self.root, self.session, self.transcript))
        self.files.write_text(path, json.dumps(state))
        return path


def line(record: Record) -> str:
    return json.dumps(record, separators=json_fields.COMPACT_SEPARATORS) + text_lines.LINE_END


def pin(goal: str) -> str:
    return goal_pin.PIN_MARK + generated.blank() + goal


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


def latched(command: str | None, offset: int) -> Record:
    return {
        goal_pin.OFFSET: offset,
        goal_pin.HEAD: goal_pin.fresh_latch()[goal_pin.HEAD],
        goal_pin.COMMAND: command,
        goal_pin.TEXT_PIN: None,
    }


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
    feedback = protocol.STOP_FEEDBACK_PREFIX + generated.blank() + stop_tokens.STOP_HOOK_MARK + generated.blank()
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
    mark = picks.first(goal_pin.QUOTE_MARKS)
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
    stray = generated.text() + picks.first(goal_pin.QUOTE_MARKS) + text_lines.LINE_END + pin(goal)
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
    assert goal_pin.goal_cleared(status(generated.text(), True)) is True


def test_control_an_unmet_goal_record_clears_nothing() -> None:
    assert goal_pin.goal_cleared(status(generated.text(), False)) is False


def test_control_a_met_goal_record_names_no_goal_command() -> None:
    assert goal_pin.goal_command(status(generated.text(), True)) is None


def test_must_read_no_text_from_content_that_is_neither_text_nor_blocks() -> None:
    assert goal_pin.block_text(generated.number()) is None


def test_must_join_only_the_text_blocks_of_a_list() -> None:
    first, second = generated.text(), generated.text()
    blocks = [
        {protocol.TYPE: protocol.TEXT, protocol.TEXT: first},
        {protocol.TYPE: protocol.TOOL_USE},
        {protocol.TYPE: protocol.TEXT},
        {protocol.TYPE: protocol.TEXT, protocol.TEXT: second},
    ]
    assert goal_pin.block_text(blocks) == text_lines.LINE_END.join((first, second))


def test_control_a_goal_command_with_a_blank_condition_leaves_the_goal() -> None:
    goal = generated.text()
    assert Bench().goal([operator(pin(goal)), status(generated.blank(), False)]) == goal


def queue_removal(content: str) -> Record:
    return {
        protocol.TYPE: protocol.QUEUE_OPERATION,
        protocol.OPERATION: protocol.REMOVE,
        protocol.CONTENT: content,
        mid_turn.REASON: mid_turn.ABSORBED_MID_TURN,
    }


def surfaced_request(text: str) -> Record:
    block = {protocol.TYPE: protocol.TEXT, protocol.TEXT: mid_turn.MID_TURN_PREFIX + text + mid_turn.MID_TURN_SUFFIX}
    return {
        protocol.TYPE: protocol.API_REQUEST_BLOB,
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: [block]},
    }


def test_must_pin_a_goal_absorbed_mid_turn_once_the_request_surfaces_it() -> None:
    goal = generated.text()
    pinned = pin(goal)
    state = goal_pin.unpinned()
    goal_pin.absorb(state, queue_removal(pinned))
    goal_pin.absorb(state, surfaced_request(pinned))
    assert goal_pin.in_force(state) == goal


def test_control_a_goal_absorbed_mid_turn_and_never_surfaced_pins_nothing() -> None:
    state = goal_pin.unpinned()
    goal_pin.absorb(state, queue_removal(pin(generated.text())))
    assert goal_pin.in_force(state) is None


def test_must_read_an_operator_message_quoting_the_gates_line_as_theirs() -> None:
    text = generated.text() + generated.blank() + stop_tokens.STOP_HOOK_MARK + generated.blank() + generated.text()
    assert goal_pin.operator_text(operator(text)) == text


def test_control_a_message_opening_with_the_gates_line_after_blanks_is_not_theirs() -> None:
    text = generated.blank() + stop_tokens.STOP_HOOK_MARK + generated.blank() + generated.text()
    assert goal_pin.operator_text(operator(text)) is None


def test_control_a_user_record_holding_no_text_block_is_not_theirs() -> None:
    record = rider(generated.text(), protocol.HUMAN)
    first, *_ = record[protocol.MESSAGE][protocol.CONTENT]
    record[protocol.MESSAGE][protocol.CONTENT] = [first]
    assert goal_pin.operator_text(record) is None


def test_must_keep_a_pin_through_its_latch_once_later_records_name_none() -> None:
    bench, goal = Bench(), generated.text()
    bench.write([operator(pin(goal))])
    bench.latched_goal()
    bench.append(operator(generated.text()))
    assert bench.latched_goal() == goal


def test_must_write_the_latch_at_the_offset_it_reached() -> None:
    bench = Bench()
    bench.write([operator(pin(generated.text()))])
    bench.latched_goal()
    path = str(goal_pin.latch_path(bench.root, bench.session, bench.transcript))
    assert json.loads(bench.files.read_text(path))[goal_pin.OFFSET] == bench.files.size(bench.transcript)


def test_must_leave_a_line_still_being_written_for_the_next_read() -> None:
    bench, goal = Bench(), generated.text()
    bench.files.write_text(bench.transcript, line(operator(pin(goal))) + line(operator(pin(generated.text()))).strip())
    assert bench.latched_goal() == goal


def test_must_fold_again_over_a_latch_missing_a_field_a_new_latch_holds() -> None:
    bench, goal = Bench(), generated.text()
    bench.write([operator(pin(goal))])
    held = bench.latched_at_end()
    bench.latch({goal_pin.OFFSET: held[goal_pin.OFFSET], goal_pin.HEAD: held[goal_pin.HEAD]})
    assert bench.latched_goal() == goal


def test_must_answer_from_a_latch_whose_reader_changed_without_reading_the_transcript_again() -> None:
    bench, command = Bench(), generated.text()
    bench.write([operator(pin(generated.text()))])
    bench.latch({**bench.latched_at_end(), goal_pin.COMMAND: command})
    assert bench.latched_goal() == command


def test_must_answer_from_the_latch_alone_with_no_transcript() -> None:
    bench, command = Bench(), generated.text()
    bench.latch(latched(command, generated.number()))
    assert bench.latched_goal() == command


def test_control_a_latch_with_no_whole_offset_is_no_latch() -> None:
    bench = Bench()
    path = bench.latch({**latched(generated.text(), generated.number()), goal_pin.OFFSET: generated.text()})
    assert goal_pin.read_latch(path, bench.files) is None


def test_control_a_missing_latch_reads_as_none() -> None:
    bench = Bench()
    assert goal_pin.read_latch(str(goal_pin.latch_path(bench.root, bench.session, None)), bench.files) is None


def test_must_still_answer_when_the_latch_cannot_be_written() -> None:
    bench, goal = Bench(RefusingFolders()), generated.text()
    bench.write([operator(pin(goal))])
    assert bench.latched_goal() == goal


def budgeted_latch(budget_of: Callable[[int, int], int]) -> tuple[int, int, list[str]]:
    bench, first, second = Bench(), operator(pin(generated.text())), operator(pin(generated.text()))
    bench.write([first, second, operator(pin(generated.text()))])
    size, length = bench.files.size(bench.transcript), len(line(first).encode())
    cut_line_end = length + len(line(second).encode())
    with transcript_index.watched(budget_of(size, length)) as watch:
        found = read_latched(bench, goal_pin.fresh_latch(), length)
    return found[goal_pin.OFFSET], cut_line_end, watch.behind


def test_must_finish_the_line_the_watch_budget_cuts_and_mark_the_latch_behind() -> None:
    reached, cut_line_end, behind = budgeted_latch(lambda _size, first: first + transcript_index.LF_LENGTH)
    assert (reached, behind) == (cut_line_end, [goal_pin.LATCH_KIND])


def test_control_a_latch_read_whose_budget_covers_the_transcript_marks_nothing() -> None:
    _, _, behind = budgeted_latch(lambda size, _first: size)
    assert behind == []


def read_latched(bench: Bench, state: Record, chunk_bytes: int = goal_pin.LATCH_CHUNK_BYTES) -> Record:
    return goal_pin.read_from_latch(bench.transcript, state, bench.files, chunk_bytes)


class Closer:
    def __init__(self) -> None:
        self.closed = False

    def __call__(self) -> None:
        self.closed = True


def seed_of(records: list[Record], limit: int, closer: Closer | None = None) -> Callable[[str], goal_pin.Seeded | None]:
    lines = [line(record).rstrip(text_lines.LINE_END).encode() for record in records]

    def seeded(_path: str) -> goal_pin.Seeded | None:
        return lines, limit, closer or Closer()

    return seeded


def test_must_close_a_seed_the_latch_used() -> None:
    bench, closer = Bench(), Closer()
    bench.write([status(generated.text(), False)])
    seeded_latch(bench, seed_of([operator(pin(generated.text()))], bench.files.size(bench.transcript), closer), None)
    assert closer.closed is True


def test_must_close_a_seed_past_the_end_of_the_transcript() -> None:
    bench, closer = Bench(), Closer()
    bench.write([operator(pin(generated.text()))])
    size = bench.files.size(bench.transcript)
    seeded_latch(bench, seed_of([operator(pin(generated.text()))], size + generated.count(), closer), None)
    assert closer.closed is True


def seeded_latch(bench: Bench, seeded: Callable[[str], goal_pin.Seeded | None], state: Record | None) -> Record:
    return goal_pin.read_from_latch(bench.transcript, state, bench.files, goal_pin.LATCH_CHUNK_BYTES, seeded)


def test_must_start_a_new_latch_from_the_index_seed_without_reading_before_it() -> None:
    bench, goal = Bench(), generated.text()
    bench.write([status(generated.text(), False)])
    size = bench.files.size(bench.transcript)
    state = seeded_latch(bench, seed_of([operator(pin(goal))], size), None)
    assert (state[goal_pin.OFFSET], state[goal_pin.TEXT_PIN]) == (size, goal)


class SeedAfterGrowth:
    def __init__(self, files: GrowingFiles, records: list[Record]) -> None:
        self.files = files
        self.lines = [line(record).rstrip(text_lines.LINE_END).encode() for record in records]

    def seeded(self, path: str) -> goal_pin.Seeded | None:
        self.files.grow(path)
        return self.lines, self.files.size(path), Closer()


def test_must_seed_a_latch_from_an_index_that_read_past_the_size_the_latch_opened_at() -> None:
    files, goal = GrowingFiles(line(status(generated.text(), False))), generated.text()
    bench = Bench(files)
    bench.write([status(generated.text(), False)])
    state = seeded_latch(bench, SeedAfterGrowth(files, [operator(pin(goal))]).seeded, None)
    assert (state[goal_pin.OFFSET], state[goal_pin.TEXT_PIN]) == (files.size(bench.transcript), goal)


def test_control_a_seed_past_the_end_of_the_transcript_is_not_used() -> None:
    bench, goal = Bench(), generated.text()
    bench.write([operator(pin(goal))])
    size = bench.files.size(bench.transcript)
    seeded = seed_of([operator(pin(generated.text()))], size + generated.count())
    state = seeded_latch(bench, seeded, None)
    assert (state[goal_pin.OFFSET], state[goal_pin.TEXT_PIN]) == (size, goal)


def test_control_a_latch_already_reading_the_transcript_is_not_seeded_again() -> None:
    bench, goal = Bench(), generated.text()
    bench.write([operator(pin(goal))])
    size = bench.files.size(bench.transcript)
    resumed = seeded_latch(bench, goal_pin.no_seed, None)
    seeded = seed_of([operator(pin(generated.text()))], size)
    assert seeded_latch(bench, seeded, resumed)[goal_pin.TEXT_PIN] == goal


def test_must_start_over_from_a_latch_past_the_end_of_the_transcript() -> None:
    bench, goal = Bench(), generated.text()
    bench.write([operator(pin(goal))])
    size = bench.files.size(bench.transcript)
    state = read_latched(bench, latched(None, size + generated.count()))
    assert (state[goal_pin.OFFSET], state[goal_pin.TEXT_PIN]) == (size, goal)


class SeekedHandle(io.BytesIO):
    def __init__(self, data: bytes, offsets: list[int]) -> None:
        super().__init__(data)
        self.offsets = offsets

    def seek(self, offset: int, whence: int = io.SEEK_SET) -> int:
        self.offsets.append(offset)
        return super().seek(offset, whence)


class SeekedFiles(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.offsets: list[int] = []

    def handle(self, data: bytes) -> BinaryIO:
        return SeekedHandle(data, self.offsets)


def test_must_resume_a_second_read_from_the_latched_offset() -> None:
    files = SeekedFiles()
    bench = Bench(files)
    bench.write([status(generated.text(), False)])
    bench.latched_goal()
    files.offsets.clear()
    bench.latched_goal()
    start, size = text_lines.FILE_START, bench.files.size(bench.transcript)
    assert files.offsets == [start, size, start]


def test_must_read_only_what_the_transcript_gained_since_the_latch() -> None:
    bench, goal = Bench(), generated.text()
    bench.write([operator(pin(generated.text()))])
    held = bench.latched_at_end()
    bench.append(operator(pin(goal)))
    state = read_latched(bench, held)
    assert (state[goal_pin.OFFSET], state[goal_pin.TEXT_PIN]) == (bench.files.size(bench.transcript), goal)


def test_control_a_line_before_a_latch_short_of_the_head_size_is_not_read_again_after_an_append() -> None:
    bench = Bench()
    bench.write([operator(pin(generated.text()))])
    held = bench.latched_at_end()
    bench.append(assistant())
    assert held[goal_pin.OFFSET] < goal_pin.LATCH_HEAD_BYTES
    assert read_latched(bench, held)[goal_pin.TEXT_PIN] is None


def test_must_start_over_when_the_bytes_before_the_latch_were_rewritten() -> None:
    bench, goal = Bench(), generated.text()
    bench.write([operator(pin(generated.text()))])
    held = bench.latched_at_end()
    bench.write([operator(pin(goal)), operator(pin(goal))])
    state = read_latched(bench, held)
    assert (state[goal_pin.OFFSET], state[goal_pin.TEXT_PIN]) == (bench.files.size(bench.transcript), goal)


def test_control_a_latch_with_no_head_starts_over() -> None:
    bench, goal = Bench(), generated.text()
    bench.write([operator(pin(goal))])
    state = read_latched(bench, latched(None, bench.files.size(bench.transcript)))
    assert state[goal_pin.TEXT_PIN] == goal


def test_must_absorb_a_pin_line_spread_over_many_chunks() -> None:
    bench, goal = Bench(), generated.text()
    bench.write([operator(pin(goal))])
    state = read_latched(bench, latched(None, text_lines.FILE_START), len(goal_pin.LINE_BREAK))
    assert (state[goal_pin.OFFSET], state[goal_pin.TEXT_PIN]) == (bench.files.size(bench.transcript), goal)


def test_control_an_unended_last_line_waits_for_its_line_break() -> None:
    bench = Bench()
    bench.write([operator(pin(generated.text()))])
    held = bench.latched_at_end()
    bench.files.append_text(bench.transcript, line(operator(pin(generated.text()))).rstrip())
    state = read_latched(bench, held)
    assert (state[goal_pin.OFFSET], state[goal_pin.TEXT_PIN]) == (held[goal_pin.OFFSET], None)


def test_must_not_mutate_the_latch_it_was_handed() -> None:
    bench = Bench()
    bench.write([operator(pin(generated.text()))])
    held = latched(None, text_lines.FILE_START)
    read_latched(bench, held)
    assert held == latched(None, text_lines.FILE_START)


def test_must_take_a_line_holding_both_needles_once_in_transcript_order() -> None:
    first = line(operator(pin(generated.text()) + protocol.GOAL_STATUS)).encode()
    second = line(status(generated.text(), False)).encode()
    assert goal_pin.needle_lines(first + second) == [first.rstrip(), second.rstrip()]


def test_must_skip_a_line_opening_as_bookkeeping_that_holds_a_pin() -> None:
    planted = transcript_records.bookkeeping_opened_where_json_loads_keeps_the_last_type(
        operator(pin(generated.text()))
    )
    state = goal_pin.unpinned()
    goal_pin.absorb_lines(state, planted)
    assert state == goal_pin.unpinned()


def test_control_the_same_pin_opening_as_itself_is_absorbed() -> None:
    goal = generated.text()
    state = goal_pin.unpinned()
    goal_pin.absorb_lines(state, transcript_records.compact_line(operator(pin(goal))))
    assert state[goal_pin.TEXT_PIN] == goal


def test_control_data_holding_no_needle_names_no_line() -> None:
    assert goal_pin.needle_lines(line(assistant()).encode()) == []


def test_must_read_past_refused_transcript_reads_short_of_the_attempts() -> None:
    refused = generated.positive_below(goal_pin.TRANSCRIPT_READ_ATTEMPTS)
    bench, goal = Bench(RefusingByteReads(refused)), generated.text()
    bench.write([operator(pin(goal))])
    assert bench.latched_goal() == goal


def test_must_answer_from_the_latch_when_every_read_is_refused() -> None:
    bench, command = Bench(RefusingByteReads(goal_pin.TRANSCRIPT_READ_ATTEMPTS)), generated.text()
    bench.write([operator(pin(generated.text()))])
    bench.latch(latched(command, text_lines.FILE_START))
    assert bench.latched_goal() == command


def test_control_every_read_refused_with_no_latch_has_no_goal() -> None:
    bench = Bench(RefusingByteReads(goal_pin.TRANSCRIPT_READ_ATTEMPTS))
    bench.write([operator(pin(generated.text()))])
    assert bench.latched_goal() is None


def test_must_pass_over_a_needle_line_that_is_no_json() -> None:
    state = goal_pin.unpinned()
    goal_pin.absorb_lines(state, pin(generated.text()).encode())
    assert state == goal_pin.unpinned()


def test_must_name_the_latch_for_the_session() -> None:
    root, session = generated.lowercase_token(), generated.lowercase_token()
    assert goal_pin.latch_path(root, session, None) == os.path.join(root, session + goal_pin.GOAL_JSON)


def test_must_name_the_latch_for_the_transcript_with_no_session() -> None:
    root, stem = generated.lowercase_token(), generated.lowercase_token()
    transcript = os.path.join(generated.lowercase_token(), stem + protocol.TRANSCRIPT_SUFFIX)
    assert goal_pin.latch_path(root, None, transcript) == os.path.join(root, stem + goal_pin.GOAL_JSON)


def test_must_spell_an_unsafe_session_character_safely() -> None:
    root, first, second = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    expected = os.path.join(root, first + safe_names.SAFE_REPLACEMENT + second + goal_pin.GOAL_JSON)
    assert goal_pin.latch_path(root, first + os.sep + second, None) == expected


def test_must_name_the_latch_unknown_with_neither_session_nor_transcript() -> None:
    root = generated.lowercase_token()
    assert goal_pin.latch_path(root, None, None) == os.path.join(root, safe_names.UNKNOWN + goal_pin.GOAL_JSON)


def test_control_no_state_root_names_no_latch() -> None:
    assert goal_pin.latch_path(None, generated.lowercase_token(), None) is None


def test_must_read_a_records_zulu_time_as_posix_seconds() -> None:
    at = moment()
    assert goal_pin.record_seconds({protocol.TIMESTAMP: zulu(at)}) == at.timestamp()


def test_control_a_time_that_does_not_parse_reads_as_none() -> None:
    assert goal_pin.record_seconds({protocol.TIMESTAMP: generated.text()}) is None


def test_control_a_time_that_is_no_text_reads_as_none() -> None:
    assert goal_pin.record_seconds({protocol.TIMESTAMP: generated.number()}) is None


def test_control_a_record_with_no_time_reads_as_none() -> None:
    assert goal_pin.record_seconds({}) is None


def test_must_time_the_goal_by_the_record_that_set_it() -> None:
    bench, at = Bench(), moment()
    bench.write([stamped(operator(pin(generated.text())), at), stamped(operator(generated.text()), moment())])
    assert goal_pin.goal_set_time(bench.transcript, bench.pins()) == at.timestamp()


def test_must_keep_the_time_when_a_stop_restates_the_goal_command() -> None:
    bench, at, goal = Bench(), moment(), generated.text()
    bench.write([stamped(status(goal, False), at), stamped(status(goal, False), moment())])
    assert goal_pin.goal_set_time(bench.transcript, bench.pins()) == at.timestamp()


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


def test_control_a_fold_that_cannot_read_has_no_verdict() -> None:
    def refusing(*arguments: object) -> Record:
        raise OSError

    pins = goal_pin.Pins(FakeFiles(), refusing)
    assert goal_pin.stop_verdict(generated.lowercase_token(), pins) is None
