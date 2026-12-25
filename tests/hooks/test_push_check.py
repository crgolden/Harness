from typing import Any

import pytest

from harness.hooks import landing_words, parked_questions, parking_lot_fields
from harness.hooks import push_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import messages
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.transcript_records import compact_line
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, word


class Bench:
    def __init__(self, pushes: list[str], parked: list[str] | None = None) -> None:
        self.files = FakeFiles()
        self.transcript = transcript_fixtures.placed(self.files.temp)
        self.ids = [word() for _ in pushes]
        records = b"".join(
            compact_line(push_record(call_id, said)) for call_id, said in zip(self.ids, pushes, strict=True)
        )
        transcript_fixtures.write_bytes(self.files, self.transcript, records)
        self.parked_ids = parked
        self.asked: list[handle.Session] = []
        self.errors: list[BaseException] = []
        self.real = check.process_pushes(fake_adapters(self.files))

    def repeated(self, transcript: handle.Session, message: str, current: str | None) -> bool:
        self.asked.append(transcript)
        return self.real.repeated(transcript, message, current)

    def parked(self, transcript: handle.Session) -> list[tuple[Any, str]]:
        if self.parked_ids is None:
            raise OSError(transcript)
        return [(word(), number + parked_questions.ID_SEPARATOR + word()) for number in self.parked_ids]

    def handed(self) -> check.Pushes:
        return check.Pushes(
            repeated=self.repeated, named_before=self.real.named_before, parked=self.parked, record=self.errors.append
        )

    def judge(
        self, message: str, tool: str = protocol.PUSH_NOTIFICATION, call: str | None = None
    ) -> tuple[str, messages.Text | None]:
        return check.evaluate(tool, {protocol.MESSAGE: message}, self.transcript, call, pushes=self.handed())


def push_record(call_id: str, message: str) -> dict[str, Any]:
    block = {
        protocol.TYPE: protocol.TOOL_USE,
        protocol.BLOCK_ID: call_id,
        protocol.TOOL_NAME_FIELD: protocol.PUSH_NOTIFICATION,
        protocol.TOOL_INPUT_FIELD: {protocol.MESSAGE: message},
    }
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: [block]}}


def question() -> tuple[str, str]:
    number = str(generated.number())
    return number, parking_lot_fields.QUESTION_LETTER + number


def asking(name: str, decision_word: str = picks.first(check.DECISION_WORDS)) -> str:
    return line(name, word(), decision_word, word())


def test_must_block_a_push_naming_a_question_the_session_never_parked() -> None:
    number, name = question()
    other = str(int(number) + generated.number())
    assert Bench([], [parking_lot_fields.QUESTION_LETTER + other]).judge(asking(name)) == (
        check.DENY,
        check.UNPARKED_REASON.format(ids=name),
    )


@pytest.mark.parametrize("decision_word", check.DECISION_WORDS)
def test_control_a_push_naming_a_parked_question_reaches_the_operator(decision_word: str) -> None:
    _, name = question()
    assert Bench([], [name]).judge(asking(name, decision_word=decision_word)) == (check.DEFER, None)


def test_must_record_a_parked_read_that_failed_and_let_the_push_through() -> None:
    _, name = question()
    bench = Bench([], None)
    assert (bench.judge(asking(name)), bench.errors) == ((check.DEFER, None), [picks.first(bench.errors)])


def test_control_a_push_carrying_no_message_text_defers() -> None:
    pushes = Bench([]).handed()
    transcript = handle.named(folder(word()))
    assert check.evaluate(protocol.PUSH_NOTIFICATION, {}, transcript, None, pushes=pushes) == (check.DEFER, None)


def test_must_block_a_push_that_asks_nothing() -> None:
    assert Bench([]).judge(line(word(), word(), word())) == (check.DENY, messages.text(check.NOTHING_REASON))


@pytest.mark.parametrize("landing_verb", landing_words.LANDING_VERBS)
def test_must_block_a_push_whose_only_ask_is_negated(landing_verb: str) -> None:
    message = line(word(), check.NOTHING, check.NEGATION_LINK, landing_verb)
    assert Bench([]).judge(message) == (check.DENY, messages.text(check.NOTHING_REASON))


@pytest.mark.parametrize("decision_word", check.DECISION_WORDS)
def test_must_block_a_push_negating_an_ask_with_words_between(decision_word: str) -> None:
    between = [word() for _ in range(check.WORDS_BETWEEN)]
    message = line(word(), check.NO, *between, check.NEGATION_LINK, decision_word)
    assert Bench([]).judge(message) == (check.DENY, messages.text(check.NOTHING_REASON))


@pytest.mark.parametrize("decision_word", check.DECISION_WORDS)
def test_control_an_ask_negated_past_its_reach_still_asks(decision_word: str) -> None:
    between = [word() for _ in range(check.WORDS_BETWEEN + generated.count())]
    message = line(word(), check.NO, *between, check.NEGATION_LINK, decision_word)
    assert Bench([]).judge(message) == (check.DEFER, None)


@pytest.mark.parametrize("decision_word", check.DECISION_WORDS)
def test_control_a_push_asking_a_decision_reaches_the_operator(decision_word: str) -> None:
    assert Bench([]).judge(line(word(), decision_word, word())) == (check.DEFER, None)


def test_must_block_the_same_text_pushed_twice_whatever_its_spacing_and_case() -> None:
    _, name = question()
    earlier = asking(name)
    assert Bench([earlier]).judge(earlier.upper() + "  ") == (check.DENY, messages.text(check.REPEAT_REASON))


def test_must_block_a_push_naming_only_questions_an_earlier_push_named() -> None:
    _, name = question()
    assert Bench([asking(name)]).judge(asking(name)) == (check.DENY, check.REPEATED_IDS_REASON.format(ids=name))


@pytest.mark.parametrize("landing_verb", landing_words.LANDING_VERBS)
def test_control_a_landing_ask_after_the_question_reaches_the_operator(landing_verb: str) -> None:
    _, name = question()
    message = line(name, word(), landing_verb, word())
    assert Bench([asking(name)]).judge(message) == (check.DEFER, None)


def test_control_a_new_question_reaches_the_operator() -> None:
    number, name = question()
    newer = parking_lot_fields.QUESTION_LETTER + str(int(number) + generated.number())
    assert Bench([asking(name)], [newer]).judge(asking(newer)) == (check.DEFER, None)


def test_control_another_tool_is_not_judged() -> None:
    bench = Bench([])
    assert (bench.judge(word(), tool=protocol.SEND_MESSAGE), bench.asked) == ((check.DEFER, None), [])


def test_control_the_call_being_judged_is_not_its_own_earlier_push() -> None:
    _, name = question()
    current = asking(name)
    bench = Bench([current], [name])
    assert bench.judge(current, call=picks.first(bench.ids)) == (check.DEFER, None)


def test_must_read_the_same_text_under_another_call_id_as_a_repeat() -> None:
    _, name = question()
    current = asking(name)
    assert Bench([current]).judge(current, call=word()) == (check.DENY, messages.text(check.REPEAT_REASON))


def test_must_ask_for_the_pushes_in_this_transcript() -> None:
    bench = Bench([])
    bench.judge(asking(word()))
    assert bench.asked == [bench.transcript]


def test_must_read_no_earlier_push_with_no_transcript() -> None:
    bench = Bench([])
    found = check.evaluate(
        protocol.PUSH_NOTIFICATION, {protocol.MESSAGE: asking(word())}, handle.EMPTY, None, pushes=bench.handed()
    )
    assert (found, bench.asked) == ((check.DEFER, None), [])


def test_control_an_earlier_push_naming_a_longer_question_id_names_no_shorter_one() -> None:
    _, name = question()
    longer = name + str(generated.number())
    assert Bench([asking(longer)], [name]).judge(asking(name)) == (check.DEFER, None)


def test_must_read_a_question_an_earlier_push_named_in_capitals_as_named() -> None:
    _, name = question()
    assert Bench([asking(name.upper())]).judge(asking(name)) == (check.DENY, check.REPEATED_IDS_REASON.format(ids=name))


def test_control_text_differing_from_an_earlier_push_is_no_repeat() -> None:
    _, name = question()
    found = Bench([asking(name)], [name]).judge(asking(name) + generated.blank() + word())
    assert found == (check.DENY, check.REPEATED_IDS_REASON.format(ids=name))
