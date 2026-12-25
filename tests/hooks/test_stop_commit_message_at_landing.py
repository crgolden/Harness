import pytest

from harness.hooks import landing_claims, landing_words
from harness.hooks import stop_check as check
from harness.shared import plain_words, stop_tokens, text_lines
from harness.testing import generated
from tests import picks
from tests.words import line, word


def token(name: str) -> str:
    return name + stop_tokens.TOKEN_COLON


def landing(landing_verb: str = picks.first(landing_words.LANDING_VERBS)) -> str:
    return line(landing_verb, word())


def fenced(text: str) -> str:
    return text_lines.LINE_END.join((plain_words.FENCE, text, plain_words.FENCE))


def test_must_owe_the_message_on_a_done_line() -> None:
    assert check.owes_commit_message(line(token(stop_tokens.DONE), generated.text())) is True


@pytest.mark.parametrize("landing_verb", landing_words.LANDING_VERBS)
def test_must_owe_the_message_on_a_needed_line_asking_a_landing(landing_verb: str) -> None:
    assert check.owes_commit_message(line(token(stop_tokens.NEEDED), landing(landing_verb=landing_verb))) is True


@pytest.mark.parametrize("landing_condition", landing_claims.LANDING_CONDITIONS)
def test_must_owe_the_message_on_a_wait_for_a_landing(landing_condition: str) -> None:
    condition = landing_condition
    text = text_lines.LINE_END.join((generated.text(), line(token(stop_tokens.QUEUED), condition, landing())))
    assert check.owes_commit_message(text) is True


def test_must_owe_the_message_on_a_closing_question_asking_a_landing() -> None:
    assert check.owes_commit_message(landing() + stop_tokens.QUESTION_MARK) is True


def test_control_a_wait_on_its_own_run_owes_nothing() -> None:
    assert check.owes_commit_message(line(token(stop_tokens.WAITING), generated.text())) is False


def test_control_a_needed_line_asking_no_landing_owes_nothing() -> None:
    assert check.owes_commit_message(line(token(stop_tokens.NEEDED), generated.text())) is False


def test_control_a_closing_question_asking_no_landing_owes_nothing() -> None:
    assert check.owes_commit_message(generated.text() + stop_tokens.QUESTION_MARK) is False


def test_control_a_quiet_line_owes_nothing() -> None:
    assert check.owes_commit_message(generated.text()) is False


def test_control_no_text_owes_nothing() -> None:
    assert check.owes_commit_message(None) is False


def test_control_a_done_line_inside_a_fence_owes_nothing() -> None:
    assert check.owes_commit_message(fenced(line(token(stop_tokens.DONE), generated.text()))) is False
