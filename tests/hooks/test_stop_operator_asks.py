from typing import Any

import pytest

from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, stop_tokens
from harness.testing import generated
from harness.transcripts import session
from tests.hooks.items_bench import Bench as ItemsBench
from tests.hooks.stop_bench import Recorder
from tests.words import line, word


class Sentences:
    def __init__(self, *sentences: str) -> None:
        self.sentences = list(sentences)
        self.asked: list[str | None] = []

    def operator_sentences(self, text: str | None) -> list[str]:
        self.asked.append(text)
        return self.sentences


def asks(cadence: Any = None, read_only: set[str] | None = None) -> check.Asks:
    return check.Asks(lambda: cadence, Recorder(read_only or set()))


def command(name: str) -> str:
    return (
        protocol.TAG_OPEN
        + protocol.COMMAND_NAME_TAG
        + protocol.TAG_CLOSE
        + protocol.COMMAND_SLASH
        + name
        + protocol.CLOSING_TAG_OPEN
        + protocol.COMMAND_NAME_TAG
        + protocol.TAG_CLOSE
    )


def question(*words: str) -> str:
    return line(*words) + stop_tokens.QUESTION_MARK


def directive(*words: str) -> str:
    return line(check.COMMIT, *words)


def test_must_read_the_session_audit_command_as_asking_no_work() -> None:
    text = command(claude_temp.SESSION_AUDIT)
    assert check.operator_asked_no_work(text, asks=check.Asks(lambda: None, check.read_only_skills)) is True


def test_must_read_work_into_a_sentence_opening_on_a_directive_verb() -> None:
    assert check.directs_work(directive(word())) is True


def test_must_read_work_into_a_directive_verb_followed_by_punctuation() -> None:
    assert check.directs_work(check.COMMIT + stop_tokens.TOKEN_COLON) is True


@pytest.mark.parametrize("directive_filler_word", check.DIRECTIVE_FILLER_WORDS)
def test_must_read_work_into_a_directive_past_the_fillers(directive_filler_word: str) -> None:
    filler = directive_filler_word
    assert check.directs_work(line(filler, filler.upper(), directive(word()))) is True


def test_must_read_work_into_a_directive_past_a_number() -> None:
    assert check.directs_work(line(str(generated.number()), directive(word()))) is True


@pytest.mark.parametrize("directive_frame", check.DIRECTIVE_FRAMES)
def test_must_read_work_into_a_framed_directive(directive_frame: str) -> None:
    assert check.directs_work(line(directive_frame, directive(word()))) is True


@pytest.mark.parametrize("directive_frame", check.DIRECTIVE_FRAMES)
@pytest.mark.parametrize("directive_filler_word", check.DIRECTIVE_FILLER_WORDS)
def test_must_read_work_into_a_framed_directive_past_a_filler(directive_frame: str, directive_filler_word: str) -> None:
    frame, filler = directive_frame, directive_filler_word
    assert check.directs_work(line(frame, filler, directive(word()))) is True


@pytest.mark.parametrize("directive_frame", check.DIRECTIVE_FRAMES)
def test_control_a_framed_sentence_with_no_directive_verb_directs_nothing(directive_frame: str) -> None:
    assert check.directs_work(line(directive_frame, word(), word())) is False


def test_control_a_sentence_opening_on_another_word_directs_nothing() -> None:
    assert check.directs_work(line(word(), check.COMMIT)) is False


@pytest.mark.parametrize("directive_filler_word", check.DIRECTIVE_FILLER_WORDS)
def test_control_a_sentence_of_fillers_alone_directs_nothing(directive_filler_word: str) -> None:
    assert check.directs_work(directive_filler_word) is False


def test_control_a_directive_ending_in_a_question_mark_directs_nothing() -> None:
    assert check.directs_work(question(check.COMMIT, word())) is False


def test_must_read_a_message_that_only_asks_as_asking_no_work() -> None:
    text = question(word(), word())
    assert check.operator_asked_no_work(text, asks=asks(Sentences(text))) is True


def test_control_a_question_then_a_directive_asks_for_work() -> None:
    first, second = question(word()), directive(word())
    assert check.operator_asked_no_work(line(first, second), asks=asks(Sentences(first, second))) is False


def test_control_a_directive_alone_asks_for_work() -> None:
    text = directive(word())
    assert check.operator_asked_no_work(text, asks=asks(Sentences(text))) is False


def test_must_split_the_message_with_the_cadence_hook() -> None:
    text, sentences = line(word(), word()), Sentences(question(word()))
    check.operator_asked_no_work(text, asks=asks(sentences))
    assert sentences.asked == [text]


def test_must_read_the_whole_message_as_one_sentence_when_the_cadence_hook_did_not_load() -> None:
    assert check.operator_asked_no_work(question(word()), asks=asks()) is True


def test_must_read_a_read_only_skill_command_as_asking_no_work() -> None:
    name = word()
    assert check.operator_asked_no_work(command(name), asks=asks(read_only={name})) is True


def test_must_read_a_namespaced_read_only_skill_command_by_its_skill() -> None:
    name = word()
    namespaced = word() + protocol.SKILL_NAMESPACE_MARK + name.upper()
    assert check.operator_asked_no_work(command(namespaced), asks=asks(read_only={name})) is True


def test_control_a_working_skill_command_asks_for_work_without_splitting_sentences() -> None:
    sentences = Sentences(question(word()))
    assert (check.operator_asked_no_work(command(word()), asks=asks(sentences)), sentences.asked) == (False, [])


def test_must_answer_first_when_the_operator_only_asked() -> None:
    bench, item = ItemsBench(), word()
    bench.operator.answer = question(word())
    found = check.next_item_action(item, bench.transcript, items=bench.items)
    assert found == check.said(check.ASKED_ITEM_ACTION, item=item)


def test_must_not_ask_for_an_answer_an_earlier_stop_already_gave() -> None:
    bench, item = ItemsBench(), word()
    bench.operator.answer = question(word())
    found = check.next_item_action(item, bench.transcript, items=bench.items, ask_open=False)
    assert check.opening(check.ASKED_ITEM_ACTION) not in found


def test_must_read_an_ask_as_open_until_a_stop_follows_it() -> None:
    offset = session.TranscriptMark(generated.number())
    earlier = session.TranscriptMark(offset - generated.positive_below(offset))
    assert (check.ask_open_since(offset, earlier), check.ask_open_since(offset, offset)) == (True, False)


def test_must_read_an_ask_as_open_when_no_stop_was_marked() -> None:
    assert check.ask_open_since(session.TranscriptMark(generated.number()), None)


def test_must_hand_the_answer_first_check_the_items_read_only_skills() -> None:
    bench, item, name = ItemsBench(), word(), word()
    bench.operator.answer = command(name)
    bench.read_only.answer = {name}
    assert check.next_item_action(item, bench.transcript, items=bench.items) == check.said(
        check.ASKED_ITEM_ACTION, item=item
    )
