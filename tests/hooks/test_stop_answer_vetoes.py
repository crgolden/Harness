import pytest

from harness.hooks import count_answers
from harness.hooks import stop_check as check
from harness.shared import plain_words, stop_tokens, text_lines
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
    return check.BLOCKER_SIGNAL, word()


def count_question() -> str:
    return line(*count_answers.COUNT_QUESTION, word()) + stop_tokens.QUESTION_MARK


def ranged_reply() -> tuple[str, str]:
    ranged = line(str(generated.number()), picks.first(count_answers.RANGE_JOINERS), str(generated.number()))
    return ranged, line(ranged, phrase()) + plain_words.FULL_STOP


def test_must_refuse_a_stop_token_beside_an_answer() -> None:
    found = check.vetoed(allowed(), token_line(stop_tokens.NEEDED), True, Report(), asked=Asked())
    assert found == (check.ANSWER_TOKEN_SIGNAL, check.refused(check.ANSWER_TOKEN_REASON))


def test_control_the_operators_grant_beside_an_answer_stands() -> None:
    decided = (check.GRANT_SIGNAL, word())
    assert check.vetoed(decided, phrase(), True, Report(), asked=Asked()) == decided


def test_control_a_refused_stop_beside_an_answer_keeps_its_refusal() -> None:
    decided = (check.BLOCK_SIGNAL_PREFIX + word(), word())
    assert check.vetoed(decided, phrase(), True, Report(), asked=Asked()) == decided


@pytest.mark.parametrize("future_work_phrase", check.FUTURE_WORK_PHRASES)
def test_must_refuse_a_wait_that_promises_more_work(future_work_phrase: str) -> None:
    promise = future_work_phrase
    text = text_lines.LINE_END.join((line(promise, phrase()), token_line(stop_tokens.WAITING)))
    found = check.vetoed((check.OWN_GATE_SIGNAL, word()), text, False, Report(), asked=Asked())
    assert found == (check.WAIT_PROMISE_SIGNAL, check.refused(check.WAIT_PROMISE_REASON, promise=promise))


def test_must_hand_an_audit_goal_owing_its_report_the_report_refusal() -> None:
    goal = phrase()
    found = check.vetoed((check.WORK_COMPLETE_SIGNAL, word()), phrase(), False, Report(goal), asked=Asked())
    assert found == (check.AUDIT_REPORT_SIGNAL, check.refused(check.AUDIT_REPORT_REASON, goal=goal))


def test_control_a_stop_owing_no_report_never_asks_for_one() -> None:
    report = Report(phrase())
    check.vetoed((check.BLOCKER_SIGNAL, word()), phrase(), False, report, asked=Asked())
    assert report.asked == []


def test_control_a_hand_off_with_its_report_published_stands() -> None:
    decided = (check.QUEUED_GATE_SIGNAL, word())
    assert check.vetoed(decided, phrase(), False, Report(), asked=Asked()) == decided


def test_must_refuse_an_allowed_stop_answering_a_count_question_with_a_range() -> None:
    ranged, text = ranged_reply()
    found = check.vetoed(allowed(), text, False, Report(), asked=Asked(count_question()))
    assert found == (check.RANGED_COUNT_SIGNAL, check.refused(check.RANGED_COUNT_REASON, found=ranged))


def test_control_a_refused_stop_keeps_its_refusal_beside_a_ranged_count() -> None:
    decided = (check.BLOCK_SIGNAL_PREFIX + word(), word())
    _, text = ranged_reply()
    assert check.vetoed(decided, text, False, Report(), asked=Asked(count_question())) == decided


@pytest.mark.parametrize("ending", check.OPERATOR_ENDINGS)
def test_control_an_operator_ending_keeps_its_verdict_beside_a_ranged_count(ending: str) -> None:
    decided = (ending, word())
    _, text = ranged_reply()
    assert check.vetoed(decided, text, False, Report(), asked=Asked(count_question())) == decided


def test_control_a_reply_holding_no_range_never_reads_the_question() -> None:
    asked = Asked(count_question())
    check.vetoed(allowed(), phrase(), False, Report(), asked=asked)
    assert asked.reads == []


def test_control_a_ranged_reply_to_no_count_question_keeps_its_verdict() -> None:
    decided = allowed()
    _, text = ranged_reply()
    assert check.vetoed(decided, text, False, Report(), asked=Asked(phrase())) == decided


@pytest.mark.parametrize("future_work_phrase", check.FUTURE_WORK_PHRASES)
def test_must_read_a_promise_beside_a_queued_line(future_work_phrase: str) -> None:
    promise = future_work_phrase
    text = text_lines.LINE_END.join((line(promise, phrase()), token_line(stop_tokens.QUEUED)))
    assert check.promise_beside_wait(text) == promise


@pytest.mark.parametrize("waits_first_word", check.WAITS_FIRST_WORDS)
@pytest.mark.parametrize("future_work_phrase", check.FUTURE_WORK_PHRASES)
def test_control_a_promise_that_waits_first_is_no_promise(waits_first_word: str, future_work_phrase: str) -> None:
    waits = waits_first_word
    promise = future_work_phrase
    text = text_lines.LINE_END.join((line(waits, word(), promise, phrase()), token_line(stop_tokens.QUEUED)))
    assert check.promise_beside_wait(text) is None


@pytest.mark.parametrize("future_work_phrase", check.FUTURE_WORK_PHRASES)
def test_control_a_promise_with_no_wait_line_is_left_to_the_other_checks(future_work_phrase: str) -> None:
    text = text_lines.LINE_END.join((line(future_work_phrase, phrase()), token_line(stop_tokens.NEEDED)))
    assert check.promise_beside_wait(text) is None


def test_control_a_wait_with_no_promise_is_none() -> None:
    assert check.promise_beside_wait(text_lines.LINE_END.join((phrase(), token_line(stop_tokens.WAITING)))) is None


@pytest.mark.parametrize("future_work_phrase", check.FUTURE_WORK_PHRASES)
def test_must_read_the_first_promise_of_a_later_sentence(future_work_phrase: str) -> None:
    promise = future_work_phrase
    text = text_lines.LINE_END.join(
        (phrase() + picks.first(check.SENTENCE_MARKS), line(promise, phrase()), token_line(stop_tokens.WAITING))
    )
    assert check.promise_beside_wait(text) == promise


@pytest.mark.parametrize("wait_token", check.WAIT_TOKENS)
@pytest.mark.parametrize("undone_work_phrase", check.UNDONE_WORK_PHRASES)
def test_must_refuse_a_wait_that_names_undone_work(undone_work_phrase: str, wait_token: str) -> None:
    undone = undone_work_phrase
    text = text_lines.LINE_END.join((line(undone, phrase()), token_line(wait_token)))
    found = check.vetoed((check.QUEUED_GATE_SIGNAL, word()), text, False, Report(), asked=Asked())
    assert found == (check.WAIT_UNDONE_SIGNAL, check.refused(check.WAIT_UNDONE_REASON, undone=undone))


@pytest.mark.parametrize("undone_work_phrase", check.UNDONE_WORK_PHRASES)
def test_control_the_operators_grant_beside_undone_work_stands(undone_work_phrase: str) -> None:
    decided = (check.GRANT_SIGNAL, word())
    text = text_lines.LINE_END.join((line(undone_work_phrase, phrase()), token_line(stop_tokens.QUEUED)))
    assert check.vetoed(decided, text, False, Report(), asked=Asked()) == decided


@pytest.mark.parametrize("waits_first_word", check.WAITS_FIRST_WORDS)
@pytest.mark.parametrize("undone_work_phrase", check.UNDONE_WORK_PHRASES)
def test_control_undone_work_that_waits_first_is_a_wait(waits_first_word: str, undone_work_phrase: str) -> None:
    waiting = line(undone_work_phrase, phrase(), waits_first_word, phrase())
    text = text_lines.LINE_END.join((waiting, token_line(stop_tokens.QUEUED)))
    assert check.undone_beside_wait(text) is None


@pytest.mark.parametrize("undone_work_phrase", check.UNDONE_WORK_PHRASES)
def test_control_undone_work_with_no_wait_line_is_left_to_the_other_checks(undone_work_phrase: str) -> None:
    text = text_lines.LINE_END.join((line(undone_work_phrase, phrase()), token_line(stop_tokens.NEEDED)))
    assert check.undone_beside_wait(text) is None


def test_control_a_wait_naming_no_undone_work_is_none() -> None:
    assert check.undone_beside_wait(text_lines.LINE_END.join((phrase(), token_line(stop_tokens.WAITING)))) is None
