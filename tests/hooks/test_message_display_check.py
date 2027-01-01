import json

import pytest

from harness.hooks import hook_timings, parking_lot_fields, question_mentions
from harness.hooks import message_display_check as display
from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import FakeFiles, fake_adapters, narrowed
from tests.hooks import parked_bench
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, word


def short_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def test_must_time_a_display_under_its_event_and_session() -> None:
    session_id = generated.session_id()
    expected = hook_timings.run_fields(protocol.MESSAGE_DISPLAY, session_id)
    assert display.timing_fields({protocol.SESSION_ID: session_id}) == expected


def waiting(asked: str) -> str:
    return line(word(), asked, word())


def settled(*shorts: str) -> dict[str, str]:
    return {short + display.ID_JOIN + word(): parking_lot_fields.ANSWERED for short in shorts}


class Turns:
    def __init__(self) -> None:
        self.files, self.asked = FakeFiles(), list[handle.Session]()
        self.transcript = transcript_fixtures.placed(self.files.temp)
        self.adapters = fake_adapters(self.files)
        self.read = display.process_turns(self.adapters)

    def hold(self, *open_shorts: str, answered: tuple[str, ...] = ()) -> Turns:
        held = [parked_bench.recorded_question(short + display.ID_JOIN + word()) for short in (*open_shorts, *answered)]
        answers = tuple(
            parked_bench.recorded_answer(row[parking_lot_fields.ROW_ID]) for row in held[len(open_shorts) :]
        )
        parked_bench.keep_record(self.files, self.adapters, self.transcript, *held, answers=answers)
        return self

    def __call__(self, transcript: handle.Session) -> display.Statuses:
        self.asked.append(transcript)
        return self.read(self.transcript)


def displayed(text: str, turns: Turns) -> str | None:
    return display.displayed(text, turns(turns.transcript))


def test_control_the_record_holding_the_question_open_leaves_the_line_as_written() -> None:
    asked = short_id()
    assert displayed(waiting(asked), Turns().hold(asked)) is None


def test_must_mark_a_line_whose_question_the_record_shows_answered() -> None:
    asked = short_id()
    text = waiting(asked)
    assert displayed(text, Turns().hold(answered=(asked,))) == text + display.MARK.format(ids=asked)


def test_must_mark_only_the_settled_one_of_two_recorded_questions() -> None:
    waits, answered = short_id(), short_id()
    text = waiting(waits) + text_lines.LINE_END + waiting(answered)
    turns = Turns().hold(waits, answered=(answered,))
    assert displayed(text, turns) == text + display.MARK.format(ids=answered)


def test_must_mark_a_line_whose_question_was_withdrawn() -> None:
    asked = short_id()
    statuses = {asked + display.ID_JOIN + word(): parking_lot_fields.WITHDRAWN}
    assert display.unshown(waiting(asked), statuses) == [asked]


def test_must_mark_a_question_named_by_a_session_with_no_record() -> None:
    asked = short_id()
    text = waiting(asked)
    assert displayed(text, Turns()) == text + display.MARK.format(ids=asked)


def test_control_a_question_id_inside_a_double_quoted_quote_names_nothing() -> None:
    asked = short_id()
    quoted = line(word(), '"' + line(word(), asked, word()) + '"')
    assert display.displayed(quoted, settled(asked)) is None


def test_control_a_line_naming_no_question_is_never_touched() -> None:
    assert display.displayed(line(word(), word()), settled(short_id())) is None


def test_must_mark_only_the_line_naming_the_question() -> None:
    asked, marked, other = short_id(), line(word(), word()), line(word(), word())
    named = line(marked, asked)
    expected = named + display.MARK.format(ids=asked) + text_lines.LINE_END + other
    assert display.displayed(named + text_lines.LINE_END + other, settled(asked)) == expected


def test_must_name_every_question_a_line_marks_in_order() -> None:
    first, second = sorted([short_id(), short_id()])
    text = line(word(), first, second)
    expected = text + display.MARK.format(ids=display.MARK_JOIN.join([first, second]))
    assert display.displayed(text, settled(first, second)) == expected


@pytest.mark.parametrize("report_verb", question_mentions.REPORT_VERBS)
def test_control_a_line_reporting_the_question_answered_names_nothing(report_verb: str) -> None:
    asked = short_id()
    assert display.unshown(line(asked, report_verb, parking_lot_fields.ANSWERED), settled(asked)) == []


def test_control_a_table_row_with_no_operator_wait_cue_names_nothing() -> None:
    asked = short_id()
    assert display.unshown("| " + asked + " | " + word() + " |", settled(asked)) == []


def test_control_a_question_id_inside_a_url_names_nothing() -> None:
    asked = short_id()
    assert display.unshown(line(word(), generated.url(generated.host(), asked)), settled(asked)) == []


def test_must_name_a_question_the_record_does_not_hold() -> None:
    asked = short_id()
    held = {asked + str(generated.number()) + display.ID_JOIN + word(): parking_lot_fields.OPEN}
    assert display.unshown(waiting(asked), held) == [asked]


def test_must_respond_with_the_marked_delta_as_the_display_content() -> None:
    asked = short_id()
    text = waiting(asked)
    turns = Turns().hold(answered=(asked,))
    printed = display.respond({display.DELTA: text}, handle.named(folder(word())), turns, {})
    assert json.loads(narrowed(printed, str)) == {
        protocol.HOOK_SPECIFIC_OUTPUT: {
            protocol.HOOK_EVENT_NAME_OUTPUT: protocol.MESSAGE_DISPLAY,
            display.DISPLAYCONTENT: text + display.MARK.format(ids=asked),
        }
    }


def test_must_render_the_mark_under_the_catalog() -> None:
    asked, override = short_id(), word() + display.MARK
    text = waiting(asked)
    turns = Turns().hold(answered=(asked,))
    printed = display.respond({display.DELTA: text}, handle.named(folder(word())), turns, {display.MARK.key: override})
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
    turns = Turns().hold(asked)
    assert display.respond({display.DELTA: waiting(asked)}, handle.named(folder(word())), turns, {}) is None
