import pytest

from harness.hooks import count_answers, stop_tokens
from harness.hooks import stop_check as gate
from harness.shared import plain_words, text_lines
from harness.testing import generated
from tests import picks
from tests.words import line, phrase, word


class Report:
    def __init__(self, goal: str | None = None) -> None:
        self.goal = goal
        self.asked: list[str | None] = []

    def __call__(self) -> str | None:
        self.asked.append(self.goal)
        return self.goal


class Asked:
    def __init__(self, question: str | None = None) -> None:
        self.question = question
        self.reads: list[str | None] = []

    def __call__(self) -> str | None:
        self.reads.append(self.question)
        return self.question


def token_line(token: str) -> str:
    return line(token + stop_tokens.TOKEN_COLON, phrase())


def allowed() -> tuple[str, str]:
    return gate.BLOCKER_SIGNAL, word()


def count_question() -> str:
    return line(*count_answers.COUNT_QUESTION, word()) + stop_tokens.QUESTION_MARK


def ranged_reply() -> tuple[str, str]:
    ranged = line(str(generated.number()), picks.first(count_answers.RANGE_JOINERS), str(generated.number()))
    return ranged, line(ranged, phrase()) + plain_words.FULL_STOP


def test_must_refuse_a_stop_token_beside_an_answer() -> None:
    found = gate.vetoed(allowed(), token_line(stop_tokens.NEEDED), True, Report(), asked=Asked())
    assert found == (gate.ANSWER_TOKEN_SIGNAL, gate.refused(gate.ANSWER_TOKEN_REASON))


def test_control_the_operators_grant_beside_an_answer_stands() -> None:
    decided = (gate.GRANT_SIGNAL, word())
    assert gate.vetoed(decided, phrase(), True, Report(), asked=Asked()) == decided


def test_control_a_refused_stop_beside_an_answer_keeps_its_refusal() -> None:
    decided = (gate.BLOCK_SIGNAL_PREFIX + word(), word())
    assert gate.vetoed(decided, phrase(), True, Report(), asked=Asked()) == decided


@pytest.mark.parametrize("future_work_phrase", gate.FUTURE_WORK_PHRASES)
def test_must_refuse_a_wait_that_promises_more_work(future_work_phrase: str) -> None:
    promise = future_work_phrase
    text = text_lines.LINE_END.join((line(promise, phrase()), token_line(stop_tokens.WAITING)))
    found = gate.vetoed((gate.OWN_GATE_SIGNAL, word()), text, False, Report(), asked=Asked())
    assert found == (gate.WAIT_PROMISE_SIGNAL, gate.refused(gate.WAIT_PROMISE_REASON, promise=promise))


def test_must_hand_an_audit_goal_owing_its_report_the_report_refusal() -> None:
    goal = phrase()
    found = gate.vetoed((gate.WORK_COMPLETE_SIGNAL, word()), phrase(), False, Report(goal), asked=Asked())
    assert found == (gate.AUDIT_REPORT_SIGNAL, gate.refused(gate.AUDIT_REPORT_REASON, goal=goal))


def test_control_a_stop_owing_no_report_never_asks_for_one() -> None:
    report = Report(phrase())
    gate.vetoed((gate.BLOCKER_SIGNAL, word()), phrase(), False, report, asked=Asked())
    assert report.asked == []


def test_control_a_hand_off_with_its_report_published_stands() -> None:
    decided = (gate.QUEUED_GATE_SIGNAL, word())
    assert gate.vetoed(decided, phrase(), False, Report(), asked=Asked()) == decided


def test_must_refuse_an_allowed_stop_answering_a_count_question_with_a_range() -> None:
    ranged, text = ranged_reply()
    found = gate.vetoed(allowed(), text, False, Report(), asked=Asked(count_question()))
    assert found == (gate.RANGED_COUNT_SIGNAL, gate.refused(gate.RANGED_COUNT_REASON, found=ranged))


def test_control_a_refused_stop_keeps_its_refusal_beside_a_ranged_count() -> None:
    decided = (gate.BLOCK_SIGNAL_PREFIX + word(), word())
    _, text = ranged_reply()
    assert gate.vetoed(decided, text, False, Report(), asked=Asked(count_question())) == decided


@pytest.mark.parametrize("ending", gate.OPERATOR_ENDINGS)
def test_control_an_operator_ending_keeps_its_verdict_beside_a_ranged_count(ending: str) -> None:
    decided = (ending, word())
    _, text = ranged_reply()
    assert gate.vetoed(decided, text, False, Report(), asked=Asked(count_question())) == decided


def test_control_a_reply_holding_no_range_never_reads_the_question() -> None:
    asked = Asked(count_question())
    gate.vetoed(allowed(), phrase(), False, Report(), asked=asked)
    assert asked.reads == []


def test_control_a_ranged_reply_to_no_count_question_keeps_its_verdict() -> None:
    decided = allowed()
    _, text = ranged_reply()
    assert gate.vetoed(decided, text, False, Report(), asked=Asked(phrase())) == decided


@pytest.mark.parametrize("future_work_phrase", gate.FUTURE_WORK_PHRASES)
def test_must_read_a_promise_beside_a_queued_line(future_work_phrase: str) -> None:
    promise = future_work_phrase
    text = text_lines.LINE_END.join((line(promise, phrase()), token_line(stop_tokens.QUEUED)))
    assert gate.promise_beside_wait(text) == promise


@pytest.mark.parametrize("waits_first_word", gate.WAITS_FIRST_WORDS)
@pytest.mark.parametrize("future_work_phrase", gate.FUTURE_WORK_PHRASES)
def test_control_a_promise_that_waits_first_is_no_promise(waits_first_word: str, future_work_phrase: str) -> None:
    waits = waits_first_word
    promise = future_work_phrase
    text = text_lines.LINE_END.join((line(waits, word(), promise, phrase()), token_line(stop_tokens.QUEUED)))
    assert gate.promise_beside_wait(text) is None


@pytest.mark.parametrize("future_work_phrase", gate.FUTURE_WORK_PHRASES)
def test_control_a_promise_with_no_wait_line_is_left_to_the_other_checks(future_work_phrase: str) -> None:
    text = text_lines.LINE_END.join((line(future_work_phrase, phrase()), token_line(stop_tokens.NEEDED)))
    assert gate.promise_beside_wait(text) is None


def test_control_a_wait_with_no_promise_is_none() -> None:
    assert gate.promise_beside_wait(text_lines.LINE_END.join((phrase(), token_line(stop_tokens.WAITING)))) is None


@pytest.mark.parametrize("future_work_phrase", gate.FUTURE_WORK_PHRASES)
def test_must_read_the_first_promise_of_a_later_sentence(future_work_phrase: str) -> None:
    promise = future_work_phrase
    text = text_lines.LINE_END.join(
        (phrase() + picks.first(gate.SENTENCE_MARKS), line(promise, phrase()), token_line(stop_tokens.WAITING))
    )
    assert gate.promise_beside_wait(text) == promise
