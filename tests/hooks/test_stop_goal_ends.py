import json
from collections.abc import Callable
from typing import Any

import pytest

from harness.hooks import goal_pin, parked_questions
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol, plain_words, stop_tokens, text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import bound, fake_adapters
from tests.hooks.stop_bench import FakeCadence, Raising, Recorder
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, phrase, quoted, word


class Cadence(FakeCadence):
    def __init__(self) -> None:
        super().__init__()
        self.said = [word()]
        self.reads: list[tuple[handle.Session, object, str]] = []
        self.approves = True
        self.judged: list[tuple[str, list[str]]] = []

    def said_since(self, transcript: handle.Session, since: object, key: str) -> list[str]:
        self.reads.append((transcript, since, key))
        return self.said

    def operator_approved(self, quote: str, said: Callable[[str], list[str]]) -> bool:
        self.judged.append((quote, said(quote)))
        return self.approves


class Bench:
    def __init__(self) -> None:
        self.session = generated.session_id()
        self.transcript = transcript_fixtures.placed(folder(word()), self.session)
        self.state_root = folder(word())
        self.cadence: Any = Cadence()
        self.said_since = self.cadence.said_since
        self.goal: Any = Recorder(line(word(), word()))
        self.since = Recorder(word())
        self.errors: list[BaseException] = []

    @property
    def ends(self) -> check.GoalEnds:
        return check.GoalEnds(
            cadence_module=lambda: self.cadence,
            active_goal_command=self.goal,
            goal_set_time=self.since,
            said_since=self.said_since,
            record=self.errors.append,
        )

    def ended(self, signal: str, text: str | None = None) -> bool:
        return check.ends_over_goal(signal, self.transcript, self.state_root, self.session, text, ends=self.ends)

    def retired(self, text: str | None) -> bool:
        return self.ended(check.WORK_COMPLETE_SIGNAL, text)


RETIRE_WORDS = sorted(check.GOAL_RETIRE_WORDS)


def quote_of(count: int, retire_word: str = picks.first(RETIRE_WORDS)) -> str:
    _, _, *rest = phrase(count).split()
    return line(parked_questions.GOAL_WORD, retire_word, *rest)


def retiring() -> str:
    return quote_of(check.GOAL_RETIRE_MIN_WORDS)


def done_line(*parts: str) -> str:
    return stop_tokens.DONE + stop_tokens.TOKEN_COLON + plain_words.SPACE + line(word(), *parts)


def test_must_build_the_live_bundle_from_the_module_readers() -> None:
    adapters = fake_adapters()
    reads = check.process_goal_ends(adapters)
    loader, command, since = reads.cadence_module, reads.active_goal_command, reads.goal_set_time
    assert bound(reads.said_since) == (check.said_since, dict(adapters=adapters))
    (command_reader, command_keywords), (since_reader, since_keywords) = bound(command), bound(since)
    built = (*bound(loader), command_reader, since_reader, command_keywords == since_keywords, reads.record)
    expected = (
        check.cadence_module,
        dict(adapters=adapters),
        goal_pin.active_goal_command,
        goal_pin.goal_set_time,
        True,
    )
    assert built == (*expected, adapters.record)


def test_control_a_signal_with_no_clause_ends_nothing_and_reads_no_goal() -> None:
    bench = Bench()
    assert (bench.ended(check.GRANT_SIGNAL), bench.goal.asked) == (False, False)


def test_must_end_a_held_stop_over_an_active_goal() -> None:
    assert Bench().ended(check.BLOCKER_SIGNAL) is True


def wait_line(token: str) -> str:
    return token + stop_tokens.TOKEN_COLON + plain_words.SPACE + phrase()


@pytest.mark.parametrize("wait_token", [stop_tokens.QUEUED, stop_tokens.WAITING])
def test_must_end_the_operators_grant_beside_a_wait_line_over_an_active_goal(wait_token: str) -> None:
    text = line(phrase()) + text_lines.LINE_END + wait_line(wait_token)
    assert Bench().ended(check.GRANT_SIGNAL, text) is True


def test_must_carry_the_grants_clause_into_the_ended_turns_reason() -> None:
    text = wait_line(stop_tokens.QUEUED)
    output = json.loads(check.envelope(check.GRANT_SIGNAL, None, True, text) or "{}")
    expected_clause = check.GOAL_HELD_CLAUSES[check.GRANT_SIGNAL]
    actual = (output[check.CONTINUE], expected_clause in output[claude_code_protocol.STOP_REASON])
    assert actual == (False, True)


def test_control_the_grant_beside_a_wait_word_mid_line_ends_nothing() -> None:
    text = line(word(), wait_line(stop_tokens.QUEUED))
    assert Bench().ended(check.GRANT_SIGNAL, text) is False


def test_control_the_grant_beside_a_wait_line_ends_nothing_without_a_goal() -> None:
    bench = Bench()
    bench.goal.answer = None
    assert bench.ended(check.GRANT_SIGNAL, wait_line(stop_tokens.QUEUED)) is False


def test_must_end_a_refusal_over_an_active_goal() -> None:
    assert Bench().ended(check.REFUSAL_PREFIX + word()) is True


def test_control_no_active_goal_ends_nothing() -> None:
    bench = Bench()
    bench.goal.answer = None
    assert bench.ended(check.BLOCKER_SIGNAL) is False


def test_must_ask_for_the_goal_of_this_transcript_state_and_session() -> None:
    bench = Bench()
    bench.ended(check.BLOCKER_SIGNAL)
    assert bench.goal.args == (bench.transcript, bench.state_root, bench.session)


def test_must_record_a_goal_read_that_raised_and_end_nothing() -> None:
    bench, raising = Bench(), Raising()
    bench.goal = raising
    ended = bench.ended(check.BLOCKER_SIGNAL)
    assert (ended, str(picks.first(bench.errors))) == (False, raising.message)


def test_control_a_done_with_no_quote_ends_nothing() -> None:
    assert Bench().retired(done_line(word())) is False


def test_control_a_done_with_no_text_ends_nothing() -> None:
    assert Bench().retired(None) is False


def test_must_end_a_done_quoting_the_operator_retiring_the_goal() -> None:
    assert Bench().retired(done_line(quoted(retiring()))) is True


def test_must_hand_the_operator_judge_the_quote_and_the_operator_words() -> None:
    bench, quote = Bench(), retiring()
    bench.retired(done_line(quoted(quote)))
    assert bench.cadence.judged == [(quote, bench.cadence.said)]


def test_must_read_the_operator_words_since_the_goal_was_pinned() -> None:
    bench, quote = Bench(), retiring()
    bench.retired(done_line(quoted(quote)))
    assert bench.since.args == (bench.transcript,)
    assert bench.cadence.reads == [(bench.transcript, bench.since.answer, quote)]


def test_must_read_the_operator_words_once_for_every_quote() -> None:
    bench, first, second = Bench(), retiring(), retiring()
    bench.cadence.approves = False
    bench.retired(done_line(quoted(first), word(), quoted(second), word(), quoted(first)))
    said = bench.cadence.said
    reads = [(bench.transcript, bench.since.answer, first), (bench.transcript, bench.since.answer, second)]
    expected = (reads, [(first, said), (second, said), (first, said)])
    actual = (bench.cadence.reads, bench.cadence.judged)
    assert actual == expected


def test_control_a_quote_the_operator_never_wrote_ends_nothing() -> None:
    bench = Bench()
    bench.cadence.approves = False
    assert bench.retired(done_line(quoted(retiring()))) is False


def test_control_no_cadence_retires_nothing() -> None:
    bench = Bench()
    bench.cadence = None
    assert bench.retired(done_line(quoted(retiring()))) is False


@pytest.mark.parametrize("goal_retire_negation", sorted(check.GOAL_RETIRE_NEGATIONS))
def test_control_a_negated_quote_retires_nothing_and_asks_no_judge(goal_retire_negation: str) -> None:
    bench = Bench()
    negated = line(retiring(), goal_retire_negation)
    assert (bench.retired(done_line(quoted(negated))), bench.cadence.judged) == (False, [])


@pytest.mark.parametrize("goal_retire_contraction", check.GOAL_RETIRE_CONTRACTIONS)
def test_control_a_contracted_negation_retires_nothing(goal_retire_contraction: str) -> None:
    negated = line(retiring(), goal_retire_contraction)
    assert Bench().retired(done_line(quoted(negated))) is False


@pytest.mark.parametrize("goal_retire_contraction", check.GOAL_RETIRE_CONTRACTIONS)
def test_control_a_curly_contracted_negation_retires_nothing(goal_retire_contraction: str) -> None:
    contraction = goal_retire_contraction
    curly = contraction.replace(plain_words.APOSTROPHE, picks.first(plain_words.CURLY_APOSTROPHES))
    assert Bench().retired(done_line(quoted(line(retiring(), curly)))) is False


def test_must_retire_on_a_quote_naming_the_goal_in_a_contraction() -> None:
    _, *rest = retiring().split()
    contracted = parked_questions.GOAL_WORD + plain_words.APOSTROPHE + generated.letter()
    assert Bench().retired(done_line(quoted(line(contracted, *rest)))) is True


@pytest.mark.parametrize("retire_word", RETIRE_WORDS)
def test_must_retire_on_a_quote_at_the_word_floor(retire_word: str) -> None:
    assert Bench().retired(done_line(quoted(quote_of(check.GOAL_RETIRE_MIN_WORDS, retire_word)))) is True


def test_control_a_quote_one_word_short_of_the_floor_retires_nothing() -> None:
    *short, _ = quote_of(check.GOAL_RETIRE_MIN_WORDS).split()
    assert Bench().retired(done_line(quoted(line(*short)))) is False


def test_control_a_quote_naming_no_goal_retires_nothing() -> None:
    quote = line(picks.first(RETIRE_WORDS), phrase(check.GOAL_RETIRE_MIN_WORDS))
    assert Bench().retired(done_line(quoted(quote))) is False


def test_control_a_quote_naming_no_retiring_word_retires_nothing() -> None:
    quote = line(parked_questions.GOAL_WORD, phrase(check.GOAL_RETIRE_MIN_WORDS))
    assert Bench().retired(done_line(quoted(quote))) is False


def test_control_the_pinned_goal_s_own_words_retire_nothing() -> None:
    bench, quote = Bench(), retiring()
    bench.goal.answer = line(word(), quote, word())
    assert bench.retired(done_line(quoted(quote))) is False


def test_control_a_quote_outside_the_done_line_retires_nothing() -> None:
    text = quoted(retiring()) + text_lines.LINE_END + done_line(word())
    assert Bench().retired(text) is False
