import json
from typing import Any

import pytest

from harness.hooks import hook_timings, parking_lot_fields, question_mentions
from harness.hooks import message_display_check as display
from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.artifact_results import fetched
from tests.fakes import FakeFiles, fake_adapters, narrowed
from tests.hooks import parked_bench
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, word


def short_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def human(text: str) -> dict[str, Any]:
    return {
        protocol.TYPE: protocol.USER,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: text},
    }


def test_must_time_a_display_under_its_event_and_session() -> None:
    session_id = generated.session_id()
    expected = hook_timings.run_fields(protocol.MESSAGE_DISPLAY, session_id)
    assert display.timing_fields({protocol.SESSION_ID: session_id}) == expected


def read_of(doc_id: str, status: str) -> list[dict[str, Any]]:
    tool_id = word()
    document = {parking_lot_fields.QUESTION: word(), parking_lot_fields.STATUS: status}
    call = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: tool_id,
        protocol.TOOL_NAME_FIELD: protocol.ARTIFACT_DATA,
        protocol.TOOL_INPUT_FIELD: {
            protocol.ACTION: protocol.ARTIFACT_GET,
            protocol.COLLECTION: parking_lot_fields.QUESTIONS,
            protocol.DOC_ID: doc_id,
        },
    }
    result = {
        protocol.TYPE: protocol.TOOL_RESULT,
        protocol.TOOL_USE_ID: tool_id,
        protocol.CONTENT: fetched(document),
    }
    return [
        {
            protocol.TYPE: protocol.ASSISTANT,
            protocol.MESSAGE: {protocol.ROLE: protocol.ASSISTANT, protocol.CONTENT: [call]},
        },
        {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: [result]}},
    ]


def waiting(asked: str) -> str:
    return line(word(), asked, word())


class Turns:
    def __init__(self, *records: dict[str, Any]) -> None:
        self.files, self.asked = FakeFiles(), list[handle.Session]()
        self.transcript = transcript_fixtures.placed(self.files.temp)
        written = [json.dumps(record, separators=protocol.RECORD_SEPARATORS) for record in records]
        joined = "".join(text + text_lines.LINE_END for text in written)
        transcript_fixtures.write_text(self.files, self.transcript, joined)
        self.adapters = fake_adapters(self.files)
        self.read = display.process_turns(self.adapters)

    def __call__(self, transcript: handle.Session) -> display.Statuses:
        self.asked.append(transcript)
        return self.read(self.transcript)


def displayed(text: str, records: list[dict[str, Any]]) -> str | None:
    turns = Turns(*records)
    return display.displayed(text, turns(turns.transcript))


def test_must_mark_a_line_naming_a_parked_question_no_read_covered() -> None:
    asked = short_id()
    text = waiting(asked)
    assert displayed(text, [human(word())]) == text + display.MARK.format(ids=asked)


def test_control_a_read_showing_the_question_open_leaves_the_line_as_written() -> None:
    asked = short_id()
    records = [human(word()), *read_of(asked + display.ID_JOIN + word(), display.OPEN)]
    assert displayed(waiting(asked), records) is None


def test_must_mark_a_line_whose_question_a_read_showed_answered() -> None:
    asked = short_id()
    text = waiting(asked)
    records = [human(word()), *read_of(asked + display.ID_JOIN + word(), parking_lot_fields.ANSWERED)]
    assert displayed(text, records) == text + display.MARK.format(ids=asked)


def test_must_take_the_status_from_the_session_record_with_no_read_of_a_page() -> None:
    waits, settled = short_id(), short_id()
    held = [parked_bench.recorded_question(short + display.ID_JOIN + word()) for short in (waits, settled)]
    answer = parked_bench.recorded_answer(picks.last(held)[parking_lot_fields.ROW_ID])
    turns = Turns(human(word()))
    parked_bench.keep_record(turns.files, turns.adapters, turns.transcript, *held, answers=(answer,))
    text = waiting(waits) + text_lines.LINE_END + waiting(settled)
    assert display.displayed(text, turns(turns.transcript)) == text + display.MARK.format(ids=settled)


def test_control_a_question_id_inside_a_double_quoted_quote_names_nothing() -> None:
    assert displayed(line(word(), '"' + line(word(), short_id(), word()) + '"'), [human(word())]) is None


def test_control_a_line_naming_no_question_is_never_touched() -> None:
    assert displayed(line(word(), word()), [human(word())]) is None


def test_must_mark_only_the_line_naming_the_question() -> None:
    asked, marked, other = short_id(), line(word(), word()), line(word(), word())
    named = line(marked, asked)
    expected = named + display.MARK.format(ids=asked) + text_lines.LINE_END + other
    assert displayed(named + text_lines.LINE_END + other, []) == expected


def test_must_name_every_question_a_line_marks_in_order() -> None:
    first, second = sorted([short_id(), short_id()])
    text = line(word(), first, second)
    assert displayed(text, []) == text + display.MARK.format(ids=display.MARK_JOIN.join([first, second]))


@pytest.mark.parametrize("report_verb", question_mentions.REPORT_VERBS)
def test_control_a_line_reporting_the_question_answered_names_nothing(report_verb: str) -> None:
    report = line(short_id(), report_verb, parking_lot_fields.ANSWERED)
    assert display.unshown(report, False, {}) == []


def test_control_a_table_row_with_no_operator_wait_cue_names_nothing() -> None:
    assert display.unshown("| " + short_id() + " | " + word() + " |", False, {}) == []


def test_control_a_question_id_inside_a_url_names_nothing() -> None:
    assert display.unshown(line(word(), generated.url(generated.host(), short_id())), False, {}) == []


def test_control_a_read_covering_every_question_shows_one_it_does_not_hold_as_open() -> None:
    assert display.unshown(waiting(short_id()), True, {}) == []


def test_must_name_a_question_no_read_covered() -> None:
    asked = short_id()
    assert display.unshown(waiting(asked), False, {}) == [asked]


def test_must_respond_with_the_marked_delta_as_the_display_content() -> None:
    asked = short_id()
    text = waiting(asked)
    printed = display.respond({display.DELTA: text}, handle.named(folder(word())), Turns(human(word())), {})
    assert json.loads(narrowed(printed, str)) == {
        protocol.HOOK_SPECIFIC_OUTPUT: {
            protocol.HOOK_EVENT_NAME_OUTPUT: protocol.MESSAGE_DISPLAY,
            display.DISPLAYCONTENT: text + display.MARK.format(ids=asked),
        }
    }


def test_must_render_the_mark_under_the_catalog() -> None:
    asked, override = short_id(), word() + display.MARK
    text = waiting(asked)
    catalog = {display.MARK.key: override}
    printed = display.respond({display.DELTA: text}, handle.named(folder(word())), Turns(human(word())), catalog)
    shown = json.loads(narrowed(printed, str))[protocol.HOOK_SPECIFIC_OUTPUT][display.DISPLAYCONTENT]
    assert shown == text + override.format(ids=asked)


def test_must_read_the_turn_of_the_transcript_handed_in() -> None:
    turns, transcript = Turns(), handle.named(folder(word()))
    display.respond({display.DELTA: waiting(short_id())}, transcript, turns, {})
    assert turns.asked == [transcript]


def test_control_a_delta_naming_no_question_reads_nothing_and_prints_nothing() -> None:
    turns = Turns()
    printed = display.respond({display.DELTA: line(word(), word())}, handle.named(folder(word())), turns, {})
    assert (printed, turns.asked) == (None, [])


def test_control_no_transcript_reads_nothing_and_prints_nothing() -> None:
    turns = Turns()
    assert (display.respond({display.DELTA: waiting(short_id())}, handle.EMPTY, turns, {}), turns.asked) == (None, [])


def test_control_an_event_that_is_no_mapping_prints_nothing() -> None:
    assert display.respond(word(), handle.named(folder(word())), Turns(), {}) is None


def test_control_a_delta_nothing_marks_prints_nothing() -> None:
    asked = short_id()
    turns = Turns(*read_of(asked + display.ID_JOIN + word(), display.OPEN))
    assert display.respond({display.DELTA: waiting(asked)}, handle.named(folder(word())), turns, {}) is None
