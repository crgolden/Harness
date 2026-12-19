import base64
import functools
import json
import os
from collections.abc import Callable
from typing import Any

import pytest

from harness.hooks import answer_owed as owed_module
from harness.hooks import operator_words, stop_tokens
from harness.shared import claude_code_protocol as protocol
from harness.shared import messages, plain_words, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, RefusingFolders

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
        self.folds: list[tuple[str, owed_module.Groups]] = []
        self.transcript = os.path.join(DRIVE, generated.file_name(protocol.TRANSCRIPT_SUFFIX))
        self.session = generated.session_id()
        self.pauses: list[float] = []
        self.late: list[dict[str, Any]] = []

    def pause(self, seconds: float) -> None:
        self.pauses.append(seconds)
        self.write(*self.late)
        self.late = []

    def fold(
        self,
        path: str,
        kind: str,
        initial: Callable[[], owed_module.State],
        step: owed_module.LineStep,
        groups: owed_module.Groups,
    ) -> owed_module.State:
        self.folds.append((kind, groups))
        state, offset = initial(), text_lines.FILE_START
        for raw in self.files.read_bytes(path).splitlines(keepends=True):
            state = step(state, raw, offset)
            offset += len(raw)
        return state

    def owed(self) -> owed_module.Owed:
        return owed_module.Owed(
            files=self.files,
            fold=self.fold,
            judge=self.judge,
            state_root=lambda: ROOT,
            pause=self.pause,
        )

    def write(self, *records: dict[str, Any]) -> None:
        held = [self.files.read_text(self.transcript)] if self.files.exists(self.transcript) else []
        added = [json.dumps(record) + text_lines.LINE_END for record in records]
        self.files.write_text(self.transcript, "".join([*held, *added]))

    def stop(self) -> None:
        owed_module.mark_stopped(ROOT, self.session, self.transcript, self.owed())

    def answers(self, said: str) -> bool:
        return owed_module.answering_stop(self.transcript, ROOT, self.session, said, self.owed())

    def judged(self, call_id: str | None) -> tuple[str, messages.Text | None]:
        return owed_module.evaluate(self.transcript, self.session, call_id, self.owed())


def typed(said: str) -> dict[str, Any]:
    return {
        protocol.TYPE: protocol.USER,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: said},
    }


def rejection(feedback: str) -> dict[str, Any]:
    said = operator_words.REJECTION_PREFIX + owed_module.BLANK + protocol.REJECTION_SAID + owed_module.BLANK + feedback
    return {
        protocol.TYPE: protocol.USER,
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: []},
        protocol.TOOL_USE_RESULT: said,
    }


def queued(said: str, kind: str = protocol.HUMAN) -> dict[str, Any]:
    return {
        protocol.TYPE: protocol.ATTACHMENT,
        protocol.ATTACHMENT: {
            protocol.TYPE: protocol.QUEUED_COMMAND,
            protocol.ORIGIN: {protocol.ORIGIN_KIND: kind},
            protocol.PROMPT: said,
        },
    }


def assistant(*blocks: dict[str, Any]) -> dict[str, Any]:
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: list(blocks)}}


def text(said: str) -> dict[str, Any]:
    return {protocol.TYPE: protocol.TEXT, protocol.TEXT: said}


def call(call_id: str) -> dict[str, Any]:
    return {protocol.TYPE: protocol.TOOL_USE, protocol.BLOCK_ID: call_id}


def test_must_restart_a_cold_ask_fold_at_any_record_carrying_the_operator_words() -> None:
    records = [typed(generated.text()), rejection(generated.text()), queued(generated.text())]
    assert [owed_module.restarts(json.dumps(record).encode()) for record in records] == [True, True, True]


def test_control_assistant_text_or_a_line_that_is_no_record_restarts_no_ask_fold() -> None:
    spoken = json.dumps(assistant(text(generated.text()))).encode()
    assert [owed_module.restarts(spoken), owed_module.restarts(generated.lowercase_token().encode())] == [False, False]


def folded_asks(lines: list[tuple[int, dict[str, Any]]]) -> owed_module.State:
    judge = Judge()

    def fold(state: owed_module.State, line: tuple[int, dict[str, Any]]) -> owed_module.State:
        number, record = line
        return owed_module.fold_ask(state, json.dumps(record).encode(), number, judge)

    return functools.reduce(fold, lines, owed_module.initial())


def test_must_owe_the_same_answer_folding_from_the_newest_operator_record_as_from_the_first() -> None:
    asked = question()
    earlier = [typed(question()), assistant(call(generated.lowercase_token()))]
    turn = [typed(asked), assistant(text(generated.text()), call(generated.lowercase_token()))]
    lines = list(enumerate([*earlier, *turn]))
    whole, tail = folded_asks(lines), folded_asks(lines[len(earlier) :])
    assert (whole, tail[owed_module.ASK]) == (tail, asked[: owed_module.SAID_WIDTH])


def signed(label: str) -> str:
    head = generated.lowercase_token(generated.count()).encode() + bytes([owed_module.SIGNATURE_LABEL_TAG, len(label)])
    return base64.b64encode(head + label.encode() + generated.lowercase_token().encode()).decode()


def thinking(said: str, label: str = owed_module.NARRATION) -> dict[str, Any]:
    return {protocol.TYPE: owed_module.THINKING, owed_module.THINKING: said, owed_module.SIGNATURE: signed(label)}


def question() -> str:
    return generated.text() + stop_tokens.QUESTION_MARK


def directive() -> str:
    return DIRECTIVE + owed_module.BLANK + generated.text()


def asks(said: str | None) -> bool:
    return owed_module.operator_asks(said, Judge())


def test_must_arm_on_a_question() -> None:
    assert asks(question())


def test_control_an_instruction_without_a_question_mark_asks_nothing() -> None:
    assert not asks(generated.lowercase_token() + owed_module.BLANK + generated.text())


@pytest.mark.parametrize("filler_member", sorted(owed_module.FILLERS))
def test_control_an_instruction_past_a_filler_asks_nothing(filler_member: str) -> None:
    filler = filler_member
    assert not asks(filler + owed_module.BLANK + generated.lowercase_token() + owed_module.BLANK + generated.text())


@pytest.mark.parametrize("polite_opener", owed_module.POLITE_OPENERS)
def test_must_arm_on_a_polite_request_for_an_answer(polite_opener: str) -> None:
    opener = polite_opener
    assert asks(
        opener
        + owed_module.BLANK
        + owed_module.YOU
        + owed_module.BLANK
        + generated.lowercase_token()
        + owed_module.BLANK
        + question()
    )


def test_control_a_question_beside_a_directive_asks_for_work() -> None:
    assert not asks(question() + owed_module.BLANK + directive())


@pytest.mark.parametrize("polite_opener", owed_module.POLITE_OPENERS)
def test_control_a_polite_request_naming_a_directive_verb_directs_work(polite_opener: str) -> None:
    opener = polite_opener
    assert not asks(
        opener
        + owed_module.BLANK
        + owed_module.YOU
        + owed_module.BLANK
        + owed_module.PLEASE
        + owed_module.BLANK
        + DIRECTIVE
        + owed_module.BLANK
        + question()
    )


def test_control_a_plain_directive_asks_nothing() -> None:
    assert not asks(directive())


def test_control_a_question_in_double_quotes_asks_nothing() -> None:
    assert not asks(
        generated.text() + owed_module.BLANK + plain_words.DOUBLE_QUOTE + question() + plain_words.DOUBLE_QUOTE
    )


def test_control_a_question_in_curly_quotes_asks_nothing() -> None:
    assert not asks(
        generated.text() + owed_module.BLANK + plain_words.CURLY_OPEN + question() + plain_words.CURLY_CLOSE
    )


def test_control_a_question_in_a_code_span_asks_nothing() -> None:
    assert not asks(generated.text() + owed_module.BLANK + owed_module.CODE_MARK + question() + owed_module.CODE_MARK)


def test_control_a_question_in_a_fence_asks_nothing() -> None:
    assert not asks(plain_words.FENCE + text_lines.LINE_END + question() + text_lines.LINE_END + plain_words.FENCE)


def test_control_a_question_in_pasted_text_asks_nothing() -> None:
    pasted = owed_module.PASTED_OPEN + owed_module.BLANK + question() + owed_module.PASTED_CLOSE
    assert not asks(pasted + owed_module.BLANK + generated.text())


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
    token = stop_token + stop_tokens.TOKEN_COLON + owed_module.BLANK + generated.text()
    assert not bench.answers(generated.text() + text_lines.LINE_END + token)


def test_control_an_empty_stop_is_no_answer() -> None:
    bench = Bench()
    bench.write(typed(question()))
    assert not bench.answers(generated.blank())


def test_control_a_stop_with_no_transcript_is_no_answer() -> None:
    bench = Bench()
    assert not owed_module.answering_stop(None, ROOT, bench.session, generated.text(), bench.owed())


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
    bench.write(ridden(operator_words.RIDER_TAG_OPENING + question()))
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
    assert owed_module.stopped_at(ROOT, bench.session, bench.files) == bench.files.size(bench.transcript)


def test_must_keep_the_previous_stop_s_size_when_it_marks_a_stop() -> None:
    bench = Bench()
    bench.write(typed(question()))
    bench.stop()
    first = bench.files.size(bench.transcript)
    bench.write(typed(question()))
    bench.stop()
    assert owed_module.stopped_before(ROOT, bench.session, bench.files) == first


def test_control_the_first_stop_has_no_previous_stop() -> None:
    bench = Bench()
    bench.write(typed(question()))
    bench.stop()
    assert owed_module.stopped_before(ROOT, bench.session, bench.files) == owed_module.NO_STOP


def test_control_a_missing_stop_marker_reads_as_no_stop() -> None:
    assert owed_module.stopped_at(ROOT, generated.session_id(), FakeFiles()) == owed_module.NO_STOP


def test_control_an_unparsable_stop_marker_reads_as_no_stop() -> None:
    session = generated.session_id()
    files = FakeFiles({owed_module.stopped_path(ROOT, session): generated.text()})
    assert owed_module.stopped_at(ROOT, session, files) == owed_module.NO_STOP


def test_control_a_marker_holding_no_size_reads_as_no_stop() -> None:
    session = generated.session_id()
    files = FakeFiles({owed_module.stopped_path(ROOT, session): json.dumps({owed_module.SIZE: generated.text()})})
    assert owed_module.stopped_at(ROOT, session, files) == owed_module.NO_STOP


def test_control_a_stop_with_no_transcript_marks_nothing() -> None:
    bench = Bench()
    owed_module.mark_stopped(ROOT, bench.session, None, bench.owed())
    assert bench.files.texts == {}


def test_control_a_marker_that_cannot_be_written_is_skipped() -> None:
    bench = Bench(RefusingFolders())
    bench.write(typed(question()))
    bench.stop()
    assert owed_module.stopped_at(ROOT, bench.session, bench.files) == owed_module.NO_STOP


def test_must_fold_by_its_kind_and_needle_groups() -> None:
    bench = Bench()
    bench.write(typed(question()))
    bench.answers(generated.text())
    assert bench.folds == [(owed_module.FOLD_KIND, owed_module.GROUPS)]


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


def test_must_reread_the_transcript_the_set_times_before_letting_through_a_call_it_does_not_hold() -> None:
    bench = Bench()
    bench.write(typed(directive()), queued(directive()))
    bench.judged(generated.lowercase_token())
    judging_read, rereads = [bench.transcript], range(owed_module.CALL_REREADS)
    _, *paused = rereads
    assert (len(bench.folds), bench.pauses) == (
        len([*judging_read, *rereads]),
        [owed_module.CALL_REREAD_SECONDS for _ in paused],
    )


def test_must_refuse_a_mid_turn_call_whose_tool_use_reaches_the_transcript_during_a_reread() -> None:
    bench, said, called = Bench(), directive(), generated.lowercase_token()
    bench.write(typed(directive()), queued(said))
    bench.late = [assistant(call(called))]
    assert bench.judged(called) == (owed_module.DENY, owed_module.MID_TURN_REASON.format(said=said))


def test_control_a_mid_turn_call_with_no_id_is_let_through_without_a_reread() -> None:
    bench = Bench()
    bench.write(typed(directive()), queued(directive()))
    assert (bench.judged(None), bench.pauses) == ((owed_module.DEFER, None), [])


def test_control_a_task_notice_asking_something_arms_nothing() -> None:
    bench, called = Bench(), generated.lowercase_token()
    bench.write(typed(directive()), queued(question(), protocol.TASK_NOTIFICATION), assistant(call(called)))
    assert bench.judged(called) == (owed_module.DEFER, None)


def test_must_refuse_a_call_after_a_mid_turn_directive_with_no_text_after_it() -> None:
    bench, said, called = Bench(), directive(), generated.lowercase_token()
    bench.write(typed(directive()), queued(said), assistant(call(called)))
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
    reasoning = thinking(ANSWER, owed_module.THINKING)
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


def test_control_no_transcript_defers() -> None:
    bench = Bench()
    verdict = owed_module.evaluate(None, bench.session, generated.lowercase_token(), bench.owed())
    assert (verdict, bench.folds) == ((owed_module.DEFER, None), [])


def test_control_no_session_defers() -> None:
    bench = Bench()
    verdict = owed_module.evaluate(bench.transcript, None, generated.lowercase_token(), bench.owed())
    assert (verdict, bench.folds) == ((owed_module.DEFER, None), [])


def test_must_read_a_narrations_label_from_its_signature() -> None:
    assert owed_module.signature_label(signed(owed_module.NARRATION)) == owed_module.NARRATION


def test_control_an_unreadable_signature_names_no_kind() -> None:
    assert owed_module.signature_label(stop_tokens.QUESTION_MARK + generated.lowercase_token()) is None


def test_control_no_signature_names_no_kind() -> None:
    assert owed_module.signature_label(None) is None


def test_control_a_signature_with_no_tag_names_no_kind() -> None:
    plain = base64.b64encode(generated.lowercase_token().encode()).decode()
    assert owed_module.signature_label(plain) is None


def test_must_keep_only_the_newest_calls() -> None:
    oldest, kept, newest = generated.lowercase_token(), generated.lowercase_token(), generated.lowercase_token()
    _, *kept_calls = [kept] * owed_module.RECENT_CALLS
    state = {**owed_module.initial(), owed_module.CALLS: [oldest, *kept_calls]}
    folded = owed_module.fold_block(state, call(newest))
    assert folded[owed_module.CALLS] == [*kept_calls, newest]


def test_control_a_block_that_is_no_mapping_folds_nothing() -> None:
    state = owed_module.initial()
    assert owed_module.fold_block(state, generated.text()) == state


def test_control_a_line_that_is_no_json_folds_nothing() -> None:
    state = owed_module.initial()
    assert owed_module.fold_ask(state, generated.text().encode(), text_lines.FILE_START, Judge()) == state
