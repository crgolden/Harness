import json
import os
from typing import Any

import pytest

from harness.hooks import answer_owed as owed_module
from harness.shared import claude_code_protocol as protocol
from harness.shared import messages, plain_words, stop_tokens, text_lines
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, RefusingFolders, fake_adapters
from tests.transcript_records import compact_lines, rejection, signed
from tests.transcripts import transcript_fixtures

DRIVE = generated.upper_letter() + ":" + os.sep
ROOT = os.path.join(DRIVE, generated.lowercase_token())
DIRECTIVE = generated.lowercase_token()
ANSWER = generated.lowercase_token(owed_module.SAID_WIDTH)


class Judge:
    def __init__(self) -> None:
        self.loads: list[owed_module.WorkJudge] = []

    def __call__(self) -> owed_module.WorkJudge:
        self.loads.append((self.directs, frozenset({DIRECTIVE})))
        return self.directs, frozenset({DIRECTIVE})

    def directs(self, sentence: str) -> bool:
        return picks.first(sentence.split()) == DIRECTIVE if sentence.split() else False


class Bench:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = files or FakeFiles()
        self.judge = Judge()
        self.turns: list[handle.Session] = []
        self.transcript = transcript_fixtures.placed(DRIVE)
        self.session = generated.session_id()
        self.handled = owed_module.process_owed(fake_adapters(self.files))
        self.unreadable = False

    def turn(self, transcript: handle.Session) -> session.Turn | session.Unavailable:
        self.turns.append(transcript)
        return session.Unavailable.STORE if self.unreadable else self.handled.turn(transcript)

    def prompted(self, said: object) -> None:
        owed_module.mark_prompted(self.transcript, self.session, said, self.owed())

    def owed(self) -> owed_module.Owed:
        return owed_module.Owed(
            files=self.files,
            turn=self.turn,
            judge=self.judge,
            state_root=lambda: ROOT,
        )

    def write(self, *records: dict[str, Any]) -> None:
        present = transcript_fixtures.present(self.files, self.transcript)
        held = transcript_fixtures.read_bytes(self.files, self.transcript) if present else b""
        transcript_fixtures.write_bytes(self.files, self.transcript, held + compact_lines(*records))

    def stop(self) -> None:
        owed_module.mark_stopped(ROOT, self.session, self.transcript, self.owed())

    def answers(self, said: str) -> bool:
        return owed_module.answering_stop(self.transcript, ROOT, self.session, said, self.owed())

    def judged(self, call_id: str | None, agent_id: str | None = None) -> tuple[str, messages.Text | None]:
        return owed_module.evaluate(self.transcript, self.session, call_id, self.owed(), agent_id)


def typed(said: str) -> dict[str, Any]:
    return {
        protocol.TYPE: protocol.USER,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: said},
    }


def queued(said: str, kind: str = protocol.HUMAN, source: str | None = None) -> dict[str, Any]:
    return {
        protocol.TYPE: protocol.ATTACHMENT,
        protocol.ATTACHMENT: {
            protocol.TYPE: protocol.QUEUED_COMMAND,
            protocol.ORIGIN: {protocol.ORIGIN_KIND: kind},
            protocol.PROMPT: said,
            protocol.SOURCE_UUID: source,
        },
    }


def assistant(*blocks: dict[str, Any]) -> dict[str, Any]:
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: list(blocks)}}


def text(said: str) -> dict[str, Any]:
    return {protocol.TYPE: protocol.TEXT, protocol.TEXT: said}


def call(call_id: str) -> dict[str, Any]:
    return {protocol.TYPE: protocol.TOOL_USE, protocol.BLOCK_ID: call_id}


def test_must_owe_the_answer_to_the_newest_operator_ask_only() -> None:
    bench, asked, called = Bench(), question(), generated.lowercase_token()
    earlier = [typed(question()), assistant(call(generated.lowercase_token()))]
    bench.write(*earlier, typed(asked), assistant(text(generated.text()), call(called)))
    assert bench.judged(called) == (owed_module.DENY, owed_module.REASON.format(ask=asked))


def test_must_let_a_subagent_s_call_through_while_its_parent_owes_an_answer() -> None:
    bench, called = Bench(), generated.lowercase_token()
    bench.write(typed(question()), assistant(call(called)))
    assert bench.judged(called, generated.lowercase_token()) == (owed_module.DEFER, None)


def test_control_a_blank_agent_id_is_the_parent_s_own_call() -> None:
    bench, asked, called = Bench(), question(), generated.lowercase_token()
    bench.write(typed(asked), assistant(call(called)))
    blank = generated.blank()
    assert bench.judged(called, blank) == (owed_module.DENY, owed_module.REASON.format(ask=asked))


def test_must_deny_a_call_while_an_unreadable_turn_s_prompted_ask_is_owed() -> None:
    bench, asked = Bench(), question()
    bench.write(typed(asked))
    bench.prompted(asked)
    bench.unreadable = True
    assert bench.judged(generated.lowercase_token()) == (owed_module.DENY, owed_module.REASON.format(ask=asked))


def test_control_the_answering_stop_clears_an_unreadable_turn_s_prompted_ask() -> None:
    bench, asked = Bench(), question()
    bench.write(typed(asked))
    bench.prompted(asked)
    bench.write(assistant(text(generated.text())))
    bench.stop()
    bench.unreadable = True
    assert bench.judged(generated.lowercase_token()) == (owed_module.DEFER, None)


def test_control_an_unreadable_turn_s_prompted_directive_owes_no_answer() -> None:
    bench, said = Bench(), directive()
    bench.write(typed(said))
    bench.prompted(said)
    bench.unreadable = True
    assert bench.judged(generated.lowercase_token()) == (owed_module.DEFER, None)


def test_control_an_unreadable_turn_with_no_prompt_marked_owes_no_answer() -> None:
    bench = Bench()
    bench.write(typed(question()))
    bench.unreadable = True
    assert bench.judged(generated.lowercase_token()) == (owed_module.DEFER, None)


def test_must_mark_no_prompt_that_carries_no_words() -> None:
    bench = Bench()
    bench.write(typed(question()))
    bench.prompted(generated.blank())
    assert bench.files.exists(owed_module.prompted_path(ROOT, bench.session)) is False


def test_control_a_prompt_with_words_is_marked() -> None:
    bench = Bench()
    bench.write(typed(question()))
    bench.prompted(question())
    assert bench.files.exists(owed_module.prompted_path(ROOT, bench.session)) is True


def thinking(said: str, label: str = protocol.NARRATION) -> dict[str, Any]:
    return {protocol.TYPE: protocol.THINKING, protocol.THINKING: said, protocol.SIGNATURE: signed(label)}


def question() -> str:
    return generated.text() + stop_tokens.QUESTION_MARK


def directive() -> str:
    return DIRECTIVE + plain_words.SPACE + generated.text()


def asks(said: str | None) -> bool:
    return owed_module.operator_asks(said, Judge())


def test_must_arm_on_a_question() -> None:
    assert asks(question())


def test_control_an_instruction_without_a_question_mark_asks_nothing() -> None:
    assert not asks(generated.lowercase_token() + plain_words.SPACE + generated.text())


@pytest.mark.parametrize("filler_member", sorted(owed_module.FILLERS))
def test_control_an_instruction_past_a_filler_asks_nothing(filler_member: str) -> None:
    filler = filler_member
    assert not asks(filler + plain_words.SPACE + generated.lowercase_token() + plain_words.SPACE + generated.text())


@pytest.mark.parametrize("polite_opener", owed_module.POLITE_OPENERS)
def test_must_arm_on_a_polite_request_for_an_answer(polite_opener: str) -> None:
    opener = polite_opener
    assert asks(
        opener
        + plain_words.SPACE
        + owed_module.YOU
        + plain_words.SPACE
        + generated.lowercase_token()
        + plain_words.SPACE
        + question()
    )


def test_control_a_question_beside_a_directive_asks_for_work() -> None:
    assert not asks(question() + plain_words.SPACE + directive())


@pytest.mark.parametrize("polite_opener", owed_module.POLITE_OPENERS)
def test_control_a_polite_request_naming_a_directive_verb_directs_work(polite_opener: str) -> None:
    opener = polite_opener
    assert not asks(
        opener
        + plain_words.SPACE
        + owed_module.YOU
        + plain_words.SPACE
        + owed_module.PLEASE
        + plain_words.SPACE
        + DIRECTIVE
        + plain_words.SPACE
        + question()
    )


def test_control_a_plain_directive_asks_nothing() -> None:
    assert not asks(directive())


def test_control_a_question_in_double_quotes_asks_nothing() -> None:
    assert not asks(
        generated.text() + plain_words.SPACE + plain_words.DOUBLE_QUOTE + question() + plain_words.DOUBLE_QUOTE
    )


def test_control_a_question_in_curly_quotes_asks_nothing() -> None:
    assert not asks(
        generated.text() + plain_words.SPACE + plain_words.CURLY_OPEN + question() + plain_words.CURLY_CLOSE
    )


def test_control_a_question_in_a_code_span_asks_nothing() -> None:
    assert not asks(generated.text() + plain_words.SPACE + owed_module.CODE_MARK + question() + owed_module.CODE_MARK)


def test_control_a_question_in_a_fence_asks_nothing() -> None:
    assert not asks(plain_words.FENCE + text_lines.LINE_END + question() + text_lines.LINE_END + plain_words.FENCE)


def test_control_a_question_in_pasted_text_asks_nothing() -> None:
    pasted = owed_module.PASTED_OPEN + plain_words.SPACE + question() + owed_module.PASTED_CLOSE
    assert not asks(pasted + plain_words.SPACE + generated.text())


def test_control_no_words_ask_nothing() -> None:
    assert not asks(None)


def test_control_words_that_ask_nothing_never_load_the_judge() -> None:
    judge = Judge()
    owed_module.operator_asks(generated.text(), judge)
    assert judge.loads == []


def test_must_read_a_stop_with_no_token_after_an_ask_as_its_answer() -> None:
    bench = Bench()
    bench.write(typed(question()))
    assert bench.answers(generated.text())


@pytest.mark.parametrize("stop_token", owed_module.STOP_TOKENS)
def test_control_a_stop_carrying_a_token_is_no_answer(stop_token: str) -> None:
    bench = Bench()
    bench.write(typed(question()))
    token = stop_token + stop_tokens.TOKEN_COLON + plain_words.SPACE + generated.text()
    assert not bench.answers(generated.text() + text_lines.LINE_END + token)


def test_control_an_empty_stop_is_no_answer() -> None:
    bench = Bench()
    bench.write(typed(question()))
    assert not bench.answers(generated.blank())


def test_control_a_stop_with_no_transcript_is_no_answer() -> None:
    bench = Bench()
    assert not owed_module.answering_stop(handle.EMPTY, ROOT, bench.session, generated.text(), bench.owed())


def test_control_an_ask_the_stop_marker_has_passed_is_answered() -> None:
    bench = Bench()
    bench.write(typed(question()))
    bench.stop()
    assert not bench.answers(generated.text())


def test_control_a_directive_after_the_ask_lifts_it() -> None:
    bench = Bench()
    bench.write(typed(question()), typed(directive()))
    assert not bench.answers(generated.text())


def test_must_arm_on_an_ask_typed_with_a_rejection() -> None:
    bench = Bench()
    bench.write(typed(directive()), rejection(question()))
    assert bench.answers(generated.text())


def ridden(said: str) -> dict[str, Any]:
    result = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: generated.lowercase_token()}
    return {
        protocol.TYPE: protocol.USER,
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: [result, text(said)]},
    }


def test_must_arm_on_an_ask_riding_a_tool_result() -> None:
    bench = Bench()
    bench.write(typed(directive()))
    bench.stop()
    bench.write(ridden(question()))
    assert bench.answers(generated.text())


def test_control_a_tagged_rider_asking_something_arms_nothing() -> None:
    bench = Bench()
    bench.write(typed(directive()))
    bench.stop()
    bench.write(ridden(protocol.TAG_OPEN + question()))
    assert not bench.answers(generated.text())


def test_must_arm_again_on_an_ask_newer_than_the_stop_marker() -> None:
    bench = Bench()
    bench.write(typed(directive()))
    bench.stop()
    bench.write(typed(question()))
    assert bench.answers(generated.text())


def test_must_mark_the_transcripts_size_at_a_stop() -> None:
    bench = Bench()
    bench.write(typed(question()))
    bench.stop()
    size = transcript_fixtures.size(bench.files, bench.transcript)
    assert owed_module.stopped_at(ROOT, bench.session, bench.files) == size


def test_must_keep_the_previous_stop_s_size_when_it_marks_a_stop() -> None:
    bench = Bench()
    bench.write(typed(question()))
    bench.stop()
    first = transcript_fixtures.size(bench.files, bench.transcript)
    bench.write(typed(question()))
    bench.stop()
    assert owed_module.stopped_before(ROOT, bench.session, bench.files) == first


def test_control_the_first_stop_has_no_previous_stop() -> None:
    bench = Bench()
    bench.write(typed(question()))
    bench.stop()
    assert owed_module.stopped_before(ROOT, bench.session, bench.files) is None


def test_control_a_missing_stop_marker_reads_as_no_stop() -> None:
    assert owed_module.stopped_at(ROOT, generated.session_id(), FakeFiles()) is None


def test_control_an_unparsable_stop_marker_reads_as_no_stop() -> None:
    session_id = generated.session_id()
    files = FakeFiles({owed_module.stopped_path(ROOT, session_id): generated.text()})
    assert owed_module.stopped_at(ROOT, session_id, files) is None


def test_control_a_marker_holding_no_size_reads_as_no_stop() -> None:
    session_id = generated.session_id()
    files = FakeFiles({owed_module.stopped_path(ROOT, session_id): json.dumps({owed_module.SIZE: generated.text()})})
    assert owed_module.stopped_at(ROOT, session_id, files) is None


def test_must_read_a_marker_written_before_any_previous_stop_as_having_none() -> None:
    session_id = generated.session_id()
    marker = json.dumps({owed_module.SIZE: generated.number(), owed_module.PREVIOUS: -generated.number()})
    files = FakeFiles({owed_module.stopped_path(ROOT, session_id): marker})
    assert owed_module.stopped_before(ROOT, session_id, files) is None


def test_control_a_stop_with_no_transcript_marks_nothing() -> None:
    bench = Bench()
    owed_module.mark_stopped(ROOT, bench.session, handle.EMPTY, bench.owed())
    assert bench.files.texts == {}


def test_control_a_marker_that_cannot_be_written_is_skipped() -> None:
    bench = Bench(RefusingFolders())
    bench.write(typed(question()))
    bench.stop()
    assert owed_module.stopped_at(ROOT, bench.session, bench.files) is None


def test_must_refuse_a_read_after_an_ask_answered_only_with_a_teaser() -> None:
    bench, asked, called = Bench(), question(), generated.lowercase_token()
    bench.write(typed(asked), assistant(text(generated.text()), call(called)))
    assert bench.judged(called) == (owed_module.DENY, owed_module.REASON.format(ask=asked))


def test_must_quote_the_ask_cut_to_its_width() -> None:
    bench, kept, called = Bench(), generated.lowercase_token(owed_module.QUOTED_WIDTH), generated.lowercase_token()
    bench.write(typed(kept + question()), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DENY, owed_module.REASON.format(ask=kept))


def test_must_refuse_a_call_after_a_full_answer_sent_with_no_stop_since() -> None:
    bench, asked, called = Bench(), question(), generated.lowercase_token()
    bench.write(typed(asked), assistant(text(ANSWER)), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DENY, owed_module.REASON.format(ask=asked))


def test_control_a_call_after_an_answer_the_turn_stopped_on_is_allowed() -> None:
    bench, called = Bench(), generated.lowercase_token()
    bench.write(typed(question()), assistant(text(ANSWER)))
    bench.stop()
    bench.write(assistant(call(called)))
    assert bench.judged(called) == (owed_module.DEFER, None)


def test_must_refuse_an_asked_call_before_its_tool_use_is_in_the_transcript() -> None:
    bench, asked = Bench(), question()
    bench.write(typed(asked))
    assert bench.judged(generated.lowercase_token()) == (owed_module.DENY, owed_module.REASON.format(ask=asked))


def test_control_a_mid_turn_call_whose_tool_use_is_not_in_the_transcript_is_let_through() -> None:
    bench = Bench()
    bench.write(typed(directive()), queued(directive()))
    assert bench.judged(generated.lowercase_token()) == (owed_module.DEFER, None)


def test_must_judge_a_mid_turn_call_from_one_read_of_the_transcript() -> None:
    bench = Bench()
    bench.write(typed(directive()), queued(directive()))
    bench.judged(generated.lowercase_token())
    assert bench.turns == [bench.transcript]


def test_control_a_mid_turn_call_with_no_id_is_let_through() -> None:
    bench = Bench()
    bench.write(typed(directive()), queued(directive()))
    assert bench.judged(None) == (owed_module.DEFER, None)


def test_control_a_task_notice_asking_something_arms_nothing() -> None:
    bench, called = Bench(), generated.lowercase_token()
    bench.write(typed(directive()), queued(question(), protocol.TASK_NOTIFICATION), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DEFER, None)


def test_must_refuse_a_call_after_a_mid_turn_directive_with_no_text_after_it() -> None:
    bench, said, called = Bench(), directive(), generated.lowercase_token()
    bench.write(typed(directive()), queued(said), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DENY, owed_module.MID_TURN_REASON.format(said=said))


def test_must_refuse_a_call_after_a_mid_turn_directive_with_text_only_before_it() -> None:
    bench, said, called = Bench(), directive(), generated.lowercase_token()
    before = [typed(directive()), assistant(text(generated.text()))]
    bench.write(*before, queued(said), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DENY, owed_module.MID_TURN_REASON.format(said=said))


def test_control_text_after_a_mid_turn_directive_lets_the_call_through() -> None:
    bench, called = Bench(), generated.lowercase_token()
    bench.write(typed(directive()), queued(directive()), assistant(text(generated.text()), call(called)))
    assert bench.judged(called) == (owed_module.DEFER, None)


def test_must_refuse_a_call_after_a_mid_turn_ask_answered_only_in_a_narration() -> None:
    bench, asked, called = Bench(), question(), generated.lowercase_token()
    bench.write(typed(directive()), queued(asked), assistant(thinking(ANSWER)), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DENY, owed_module.REASON.format(ask=asked))


def test_must_count_a_narration_as_the_reply_to_a_mid_turn_directive() -> None:
    bench, called = Bench(), generated.lowercase_token()
    bench.write(typed(directive()), queued(directive()), assistant(thinking(generated.text()), call(called)))
    assert bench.judged(called) == (owed_module.DEFER, None)


def test_control_reasoning_with_words_is_no_reply() -> None:
    bench, said, called = Bench(), directive(), generated.lowercase_token()
    reasoning = thinking(ANSWER, protocol.THINKING)
    bench.write(typed(directive()), queued(said), assistant(reasoning), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DENY, owed_module.MID_TURN_REASON.format(said=said))


def test_control_an_empty_narration_is_no_reply() -> None:
    bench, said, called = Bench(), directive(), generated.lowercase_token()
    bench.write(typed(directive()), queued(said), assistant(thinking(generated.blank())), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DENY, owed_module.MID_TURN_REASON.format(said=said))


def test_must_hold_a_mid_turn_ask_to_a_stop_after_a_full_answer() -> None:
    bench, asked, called = Bench(), question(), generated.lowercase_token()
    bench.write(typed(directive()), queued(asked), assistant(text(ANSWER), call(called)))
    assert bench.judged(called) == (owed_module.DENY, owed_module.REASON.format(ask=asked))


def absorbed(said: str, command: str | None = None) -> dict[str, Any]:
    return {
        protocol.TYPE: protocol.QUEUE_OPERATION,
        protocol.OPERATION: protocol.REMOVE,
        protocol.OPERATION_REASON: protocol.ABSORBED_MID_TURN,
        protocol.CONTENT: said,
        protocol.COMMAND_UUID: command,
    }


def test_must_refuse_a_call_after_a_mid_turn_ask_claude_code_has_absorbed_before_writing_its_attachment() -> None:
    bench, asked, called = Bench(), question(), generated.lowercase_token()
    bench.write(typed(directive()), absorbed(asked), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DENY, owed_module.REASON.format(ask=asked))


def test_must_refuse_a_call_after_an_absorbed_mid_turn_directive_with_no_text_after_it() -> None:
    bench, said, called = Bench(), directive(), generated.lowercase_token()
    bench.write(typed(directive()), absorbed(said), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DENY, owed_module.MID_TURN_REASON.format(said=said))


def test_control_an_absorbed_peer_message_arms_nothing() -> None:
    bench, called = Bench(), generated.lowercase_token()
    bench.write(typed(directive()), absorbed(protocol.TAG_OPEN + question()), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DEFER, None)


def test_control_the_attachment_landing_after_a_reply_to_its_absorbed_directive_owes_no_second_reply() -> None:
    bench, said, command, called = Bench(), directive(), generated.lowercase_token(), generated.lowercase_token()
    bench.write(typed(directive()), absorbed(said, command), assistant(text(generated.text())))
    bench.write(queued(said, source=command), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DEFER, None)


def test_control_the_attachment_landing_after_the_stop_that_answered_its_absorbed_ask_owes_nothing() -> None:
    bench, asked, command, called = Bench(), question(), generated.lowercase_token(), generated.lowercase_token()
    bench.write(typed(directive()), absorbed(asked, command), assistant(text(ANSWER)))
    bench.stop()
    bench.write(queued(asked, source=command), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DEFER, None)


def test_control_a_late_attachment_whose_text_differs_from_its_absorbed_removal_owes_no_second_reply() -> None:
    bench, command, called = Bench(), generated.lowercase_token(), generated.lowercase_token()
    bench.write(typed(directive()), absorbed(directive(), command), assistant(text(generated.text())))
    bench.write(queued(directive(), source=command), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DEFER, None)


def test_must_still_open_a_turn_on_an_attachment_no_absorbed_removal_carried() -> None:
    bench, said, called = Bench(), directive(), generated.lowercase_token()
    bench.write(typed(directive()), absorbed(said, generated.lowercase_token()), assistant(text(generated.text())))
    bench.write(queued(said, source=generated.lowercase_token()), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DENY, owed_module.MID_TURN_REASON.format(said=said))


def test_must_open_no_turn_on_an_attachment_a_tag_opened_removal_carried() -> None:
    bench, command, called = Bench(), generated.lowercase_token(), generated.lowercase_token()
    bench.write(typed(directive()), absorbed(protocol.TAG_OPEN + directive(), command))
    bench.write(queued(directive(), source=command), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DEFER, None)


def test_control_an_attachment_a_tag_opened_removal_did_not_carry_still_opens_a_turn() -> None:
    bench, said, called = Bench(), directive(), generated.lowercase_token()
    bench.write(typed(directive()), absorbed(protocol.TAG_OPEN + directive(), generated.lowercase_token()))
    bench.write(queued(said, source=generated.lowercase_token()), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DENY, owed_module.MID_TURN_REASON.format(said=said))


def test_control_no_transcript_defers() -> None:
    bench = Bench()
    verdict = owed_module.evaluate(handle.EMPTY, bench.session, generated.lowercase_token(), bench.owed())
    assert (verdict, bench.turns) == ((owed_module.DEFER, None), [])


def test_control_no_session_defers() -> None:
    bench = Bench()
    verdict = owed_module.evaluate(bench.transcript, None, generated.lowercase_token(), bench.owed())
    assert (verdict, bench.turns) == ((owed_module.DEFER, None), [])
