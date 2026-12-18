import functools
from collections.abc import Callable, Iterable, Iterator
from typing import Any

import pytest

from harness.hooks import landing_words
from harness.hooks import push_check as gate
from harness.shared import claude_code_protocol as protocol
from harness.shared import messages
from harness.testing import generated
from tests import picks
from tests.words import folder, line, word


class Bench:
    def __init__(self, pushes: list[str], parked: list[str] | None = None) -> None:
        self.transcript = folder(word())
        self.ids = [word() for _ in pushes]
        self.pushes = pushes
        self.parked_ids = parked
        self.asked: list[tuple[str, tuple[bytes, ...]]] = []
        self.errors: list[BaseException] = []

    def records(self, path: str, needles: Iterable[bytes]) -> Iterator[dict[str, Any]]:
        self.asked.append((path, tuple(needles)))
        for call_id, message in zip(self.ids, self.pushes, strict=True):
            block = {
                protocol.TYPE: protocol.TOOL_USE,
                protocol.BLOCK_ID: call_id,
                protocol.TOOL_NAME_FIELD: protocol.PUSH_NOTIFICATION,
                protocol.TOOL_INPUT_FIELD: {protocol.MESSAGE: message},
            }
            yield {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [block]}}

    def fold(self, path: str, _kind: str, needles: Iterable[bytes], initial: Callable[[], Any], step: Any) -> Any:
        return functools.reduce(step, self.records(path, needles), initial())

    def parked(self, path: str) -> list[tuple[Any, str]]:
        if self.parked_ids is None:
            raise OSError(path)
        return [(word(), number + gate.ID_JOIN + word()) for number in self.parked_ids]

    def judge(
        self, message: str, tool: str = protocol.PUSH_NOTIFICATION, call: str | None = None
    ) -> tuple[str, messages.Text | None]:
        pushes = gate.Pushes(fold=self.fold, parked=self.parked, record=self.errors.append)
        return gate.evaluate(tool, {protocol.MESSAGE: message}, self.transcript, call, pushes=pushes)


def question() -> tuple[str, str]:
    number = str(generated.number())
    return number, gate.QUESTION_PREFIX + number


def asking(name: str, decision_word: str = picks.first(gate.DECISION_WORDS)) -> str:
    return line(name, word(), decision_word, word())


def test_must_block_a_push_naming_a_question_the_session_never_parked() -> None:
    number, name = question()
    other = str(int(number) + generated.number())
    assert Bench([], [gate.QUESTION_PREFIX + other]).judge(asking(name)) == (
        gate.DENY,
        gate.UNPARKED_REASON.format(ids=name),
    )


@pytest.mark.parametrize("decision_word", gate.DECISION_WORDS)
def test_control_a_push_naming_a_parked_question_reaches_the_operator(decision_word: str) -> None:
    _, name = question()
    assert Bench([], [name]).judge(asking(name, decision_word=decision_word)) == (gate.DEFER, None)


def test_must_record_a_parked_read_that_failed_and_let_the_push_through() -> None:
    _, name = question()
    bench = Bench([], None)
    assert (bench.judge(asking(name)), bench.errors) == ((gate.DEFER, None), [picks.first(bench.errors)])


def test_control_a_push_carrying_no_message_text_defers() -> None:
    pushes = gate.Pushes(fold=Bench([]).fold, parked=Bench([]).parked, record=Bench([]).errors.append)
    assert gate.evaluate(protocol.PUSH_NOTIFICATION, {}, folder(word()), None, pushes=pushes) == (gate.DEFER, None)


def test_must_block_a_push_that_asks_nothing() -> None:
    assert Bench([]).judge(line(word(), word(), word())) == (gate.DENY, messages.text(gate.NOTHING_REASON))


@pytest.mark.parametrize("landing_verb", landing_words.LANDING_VERBS)
def test_must_block_a_push_whose_only_ask_is_negated(landing_verb: str) -> None:
    message = line(word(), gate.NOTHING, gate.NEGATION_LINK, landing_verb)
    assert Bench([]).judge(message) == (gate.DENY, messages.text(gate.NOTHING_REASON))


@pytest.mark.parametrize("decision_word", gate.DECISION_WORDS)
def test_must_block_a_push_negating_an_ask_with_words_between(decision_word: str) -> None:
    between = [word() for _ in range(gate.WORDS_BETWEEN)]
    message = line(word(), gate.NO, *between, gate.NEGATION_LINK, decision_word)
    assert Bench([]).judge(message) == (gate.DENY, messages.text(gate.NOTHING_REASON))


@pytest.mark.parametrize("decision_word", gate.DECISION_WORDS)
def test_control_an_ask_negated_past_its_reach_still_asks(decision_word: str) -> None:
    between = [word() for _ in range(gate.WORDS_BETWEEN + generated.count())]
    message = line(word(), gate.NO, *between, gate.NEGATION_LINK, decision_word)
    assert Bench([]).judge(message) == (gate.DEFER, None)


@pytest.mark.parametrize("decision_word", gate.DECISION_WORDS)
def test_control_a_push_asking_a_decision_reaches_the_operator(decision_word: str) -> None:
    assert Bench([]).judge(line(word(), decision_word, word())) == (gate.DEFER, None)


def test_must_block_the_same_text_pushed_twice_whatever_its_spacing_and_case() -> None:
    _, name = question()
    earlier = asking(name)
    assert Bench([earlier]).judge(earlier.upper() + "  ") == (gate.DENY, messages.text(gate.REPEAT_REASON))


def test_must_block_a_push_naming_only_questions_an_earlier_push_named() -> None:
    _, name = question()
    assert Bench([asking(name)]).judge(asking(name)) == (gate.DENY, gate.REPEATED_IDS_REASON.format(ids=name))


@pytest.mark.parametrize("landing_verb", landing_words.LANDING_VERBS)
def test_control_a_landing_ask_after_the_question_reaches_the_operator(landing_verb: str) -> None:
    _, name = question()
    message = line(name, word(), landing_verb, word())
    assert Bench([asking(name)]).judge(message) == (gate.DEFER, None)


def test_control_a_new_question_reaches_the_operator() -> None:
    number, name = question()
    newer = gate.QUESTION_PREFIX + str(int(number) + generated.number())
    assert Bench([asking(name)], [newer]).judge(asking(newer)) == (gate.DEFER, None)


def test_control_another_tool_is_not_judged() -> None:
    bench = Bench([])
    assert (bench.judge(word(), tool=protocol.SEND_MESSAGE), bench.asked) == ((gate.DEFER, None), [])


def test_control_the_call_being_judged_is_not_its_own_earlier_push() -> None:
    _, name = question()
    current = asking(name)
    bench = Bench([current], [name])
    assert bench.judge(current, call=picks.first(bench.ids)) == (gate.DEFER, None)


def test_must_read_the_same_text_under_another_call_id_as_a_repeat() -> None:
    _, name = question()
    current = asking(name)
    assert Bench([current]).judge(current, call=word()) == (gate.DENY, messages.text(gate.REPEAT_REASON))


def test_must_ask_for_the_pushes_in_this_transcript() -> None:
    bench = Bench([])
    bench.judge(asking(word()))
    assert bench.asked == [(bench.transcript, gate.PUSH_NEEDLES)]


def test_must_read_no_earlier_push_with_no_transcript() -> None:
    bench = Bench([])
    pushes = gate.Pushes(fold=bench.fold, parked=bench.parked, record=bench.errors.append)
    found = gate.evaluate(protocol.PUSH_NOTIFICATION, {protocol.MESSAGE: asking(word())}, None, None, pushes=pushes)
    assert (found, bench.asked) == ((gate.DEFER, None), [])
