import os
from typing import Any

import pytest

from harness.hooks import stop_check as gate
from harness.hooks import stop_tokens
from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines, workspace_names
from harness.testing import generated
from tests.fakes import FakeFiles
from tests.hooks.items_bench import Bench as ItemsBench
from tests.hooks.stop_bench import Recorder
from tests.words import SPACE, folder, line, word

KEY_GAP = ": "


class Sentences:
    def __init__(self, *sentences: str) -> None:
        self.sentences = list(sentences)
        self.asked: list[str | None] = []

    def operator_sentences(self, text: str | None) -> list[str]:
        self.asked.append(text)
        return self.sentences


class Skills:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.root = folder(word())

    def write(self, name: str, *lines: str) -> None:
        self.files.write_text(os.path.join(self.root, name, workspace_names.SKILL_MD), text_lines.LINE_END.join(lines))

    def read_only(self) -> set[str]:
        return gate.read_only_skills(self.root, files=self.files)


def read_only_line() -> str:
    return gate.READ_ONLY_KEY + KEY_GAP + gate.READ_ONLY_VALUE


def asks(cadence: Any = None, read_only: set[str] | None = None) -> gate.Asks:
    return gate.Asks(lambda: cadence, Recorder(read_only or set()))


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
    return line(gate.COMMIT, *words)


def test_must_find_a_skill_whose_frontmatter_marks_it_read_only() -> None:
    skills, name = Skills(), word()
    skills.write(name, gate.FRONTMATTER_MARK, read_only_line(), gate.FRONTMATTER_MARK)
    assert skills.read_only() == {name}


def test_must_find_a_read_only_mark_with_space_around_its_value() -> None:
    skills, name = Skills(), word()
    skills.write(name, gate.FRONTMATTER_MARK, read_only_line() + SPACE, gate.FRONTMATTER_MARK)
    assert skills.read_only() == {name}


def test_must_name_a_read_only_skill_in_lowercase() -> None:
    skills, name = Skills(), word()
    skills.write(name.upper(), gate.FRONTMATTER_MARK, read_only_line(), gate.FRONTMATTER_MARK)
    assert skills.read_only() == {name}


def test_control_a_skill_with_no_read_only_mark_is_not_read_only() -> None:
    skills = Skills()
    skills.write(word(), gate.FRONTMATTER_MARK, word() + KEY_GAP + word(), gate.FRONTMATTER_MARK)
    assert skills.read_only() == set()


def test_control_a_read_only_mark_in_the_body_counts_for_nothing() -> None:
    skills = Skills()
    skills.write(word(), gate.FRONTMATTER_MARK, word() + KEY_GAP + word(), gate.FRONTMATTER_MARK, read_only_line())
    assert skills.read_only() == set()


def test_control_a_read_only_mark_mid_line_counts_for_nothing() -> None:
    skills = Skills()
    skills.write(word(), gate.FRONTMATTER_MARK, line(word(), read_only_line()), gate.FRONTMATTER_MARK)
    assert skills.read_only() == set()


def test_control_a_head_with_one_frontmatter_mark_holds_no_frontmatter() -> None:
    skills = Skills()
    skills.write(word(), gate.FRONTMATTER_MARK, read_only_line())
    assert skills.read_only() == set()


def test_control_a_head_not_opening_on_the_mark_holds_no_frontmatter() -> None:
    skills = Skills()
    skills.write(word(), word(), gate.FRONTMATTER_MARK, read_only_line(), gate.FRONTMATTER_MARK)
    assert skills.read_only() == set()


def test_control_frontmatter_past_the_head_counts_for_nothing() -> None:
    skills = Skills()
    padding = gate.FRONTMATTER_MARK + text_lines.LINE_END * gate.READ_ONLY_HEAD_CHARACTERS
    skills.write(word(), padding, read_only_line(), gate.FRONTMATTER_MARK)
    assert skills.read_only() == set()


def test_must_find_a_read_only_skill_past_one_with_no_skill_file() -> None:
    skills, name = Skills(), word()
    skills.files.make_dirs(os.path.join(skills.root, word()))
    skills.write(name, gate.FRONTMATTER_MARK, read_only_line(), gate.FRONTMATTER_MARK)
    assert skills.read_only() == {name}


def test_must_find_no_read_only_skill_in_a_missing_folder() -> None:
    assert gate.read_only_skills(folder(word()), files=FakeFiles()) == set()


def test_must_read_work_into_a_sentence_opening_on_a_directive_verb() -> None:
    assert gate.directs_work(directive(word())) is True


def test_must_read_work_into_a_directive_verb_followed_by_punctuation() -> None:
    assert gate.directs_work(gate.COMMIT + stop_tokens.TOKEN_COLON) is True


@pytest.mark.parametrize("directive_filler_word", gate.DIRECTIVE_FILLER_WORDS)
def test_must_read_work_into_a_directive_past_the_fillers(directive_filler_word: str) -> None:
    filler = directive_filler_word
    assert gate.directs_work(line(filler, filler.upper(), directive(word()))) is True


def test_must_read_work_into_a_directive_past_a_number() -> None:
    assert gate.directs_work(line(str(generated.number()), directive(word()))) is True


@pytest.mark.parametrize("directive_frame", gate.DIRECTIVE_FRAMES)
def test_must_read_work_into_a_framed_directive(directive_frame: str) -> None:
    assert gate.directs_work(line(directive_frame, directive(word()))) is True


@pytest.mark.parametrize("directive_frame", gate.DIRECTIVE_FRAMES)
@pytest.mark.parametrize("directive_filler_word", gate.DIRECTIVE_FILLER_WORDS)
def test_must_read_work_into_a_framed_directive_past_a_filler(directive_frame: str, directive_filler_word: str) -> None:
    frame, filler = directive_frame, directive_filler_word
    assert gate.directs_work(line(frame, filler, directive(word()))) is True


@pytest.mark.parametrize("directive_frame", gate.DIRECTIVE_FRAMES)
def test_control_a_framed_sentence_with_no_directive_verb_directs_nothing(directive_frame: str) -> None:
    assert gate.directs_work(line(directive_frame, word(), word())) is False


def test_control_a_sentence_opening_on_another_word_directs_nothing() -> None:
    assert gate.directs_work(line(word(), gate.COMMIT)) is False


@pytest.mark.parametrize("directive_filler_word", gate.DIRECTIVE_FILLER_WORDS)
def test_control_a_sentence_of_fillers_alone_directs_nothing(directive_filler_word: str) -> None:
    assert gate.directs_work(directive_filler_word) is False


def test_control_a_directive_ending_in_a_question_mark_directs_nothing() -> None:
    assert gate.directs_work(question(gate.COMMIT, word())) is False


def test_must_read_a_message_that_only_asks_as_asking_no_work() -> None:
    text = question(word(), word())
    assert gate.operator_asked_no_work(text, asks=asks(Sentences(text))) is True


def test_control_a_question_then_a_directive_asks_for_work() -> None:
    first, second = question(word()), directive(word())
    assert gate.operator_asked_no_work(line(first, second), asks=asks(Sentences(first, second))) is False


def test_control_a_directive_alone_asks_for_work() -> None:
    text = directive(word())
    assert gate.operator_asked_no_work(text, asks=asks(Sentences(text))) is False


def test_must_split_the_message_with_the_cadence_hook() -> None:
    text, sentences = line(word(), word()), Sentences(question(word()))
    gate.operator_asked_no_work(text, asks=asks(sentences))
    assert sentences.asked == [text]


def test_must_read_the_whole_message_as_one_sentence_when_the_cadence_hook_did_not_load() -> None:
    assert gate.operator_asked_no_work(question(word()), asks=asks()) is True


def test_must_read_a_read_only_skill_command_as_asking_no_work() -> None:
    name = word()
    assert gate.operator_asked_no_work(command(name), asks=asks(read_only={name})) is True


def test_must_read_a_namespaced_read_only_skill_command_by_its_skill() -> None:
    name = word()
    namespaced = word() + protocol.SKILL_NAMESPACE_MARK + name.upper()
    assert gate.operator_asked_no_work(command(namespaced), asks=asks(read_only={name})) is True


def test_control_a_working_skill_command_asks_for_work_without_splitting_sentences() -> None:
    sentences = Sentences(question(word()))
    assert (gate.operator_asked_no_work(command(word()), asks=asks(sentences)), sentences.asked) == (False, [])


def test_must_answer_first_when_the_operator_only_asked() -> None:
    bench, item = ItemsBench(), word()
    bench.operator.answer = question(word())
    found = gate.next_item_action(item, bench.transcript, items=bench.items)
    assert found == gate.said(gate.ASKED_ITEM_ACTION, item=item)


def test_must_hand_the_answer_first_check_the_items_read_only_skills() -> None:
    bench, item, name = ItemsBench(), word(), word()
    bench.operator.answer = command(name)
    bench.read_only.answer = {name}
    assert gate.next_item_action(item, bench.transcript, items=bench.items) == gate.said(
        gate.ASKED_ITEM_ACTION, item=item
    )
