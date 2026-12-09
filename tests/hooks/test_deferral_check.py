from collections.abc import Callable, Sequence
from typing import Any

from harness.hooks import answer_owed, deferral_check
from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines
from harness.testing import generated
from tests.hooks.test_answer_owed import signed
from tests.hooks.test_deferral import FakeSession, defers, item, view

type Record = dict[str, Any]


class ReplayFold:
    def __init__(self, records: Sequence[Record] = ()) -> None:
        self.records = list(records)
        self.asked: list[tuple[str, str, tuple[bytes, ...]]] = []

    def __call__(
        self,
        path: str,
        kind: str,
        needles: tuple[bytes, ...],
        initial: Callable[[], Record],
        step: Callable[[Record, Record], Record],
    ) -> Record:
        self.asked.append((path, kind, needles))
        state = initial()
        for record in self.records:
            state = step(state, record)
        return state


def assistant(*blocks: object) -> Record:
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: list(blocks)}}


def said(words: str) -> Record:
    return {protocol.TYPE: protocol.TEXT, protocol.TEXT: words}


def called(call_id: str) -> Record:
    return {protocol.TYPE: protocol.TOOL_USE, protocol.BLOCK_ID: call_id}


def thought(words: str, label: str) -> Record:
    return {protocol.TYPE: answer_owed.THINKING, answer_owed.THINKING: words, answer_owed.SIGNATURE: signed(label)}


def since(records: Sequence[Record], current: str) -> str:
    return deferral_check.text_since_last_call(generated.lowercase_token(), current, ReplayFold(records))


def test_must_deny_the_tool_call_that_follows_a_deferral() -> None:
    current, transcript, session = generated.lowercase_token(), generated.lowercase_token(), generated.session_id()
    fold = ReplayFold([assistant(said(defers()), called(current))])
    fake = FakeSession(view(item()))
    decision, reason = deferral_check.evaluate(transcript, session, current, adapters=fake.session(), fold=fold)
    assert (decision, bool(reason)) == (deferral_check.DENY, True)
    assert fake.made == [(transcript, session, fake.path)]


def test_control_a_tool_call_after_no_deferral_defers() -> None:
    current = generated.lowercase_token()
    fold = ReplayFold([assistant(said(generated.text()), called(current))])
    fake = FakeSession(view(item()))
    found = deferral_check.evaluate(
        generated.lowercase_token(), generated.session_id(), current, adapters=fake.session(), fold=fold
    )
    assert found == (deferral_check.DEFER, None)


def test_control_no_transcript_folds_nothing() -> None:
    fold = ReplayFold()
    found = deferral_check.evaluate(None, generated.session_id(), adapters=FakeSession(None).session(), fold=fold)
    assert (found, fold.asked) == ((deferral_check.DEFER, None), [])


def test_control_no_session_folds_nothing() -> None:
    fold = ReplayFold()
    found = deferral_check.evaluate(generated.lowercase_token(), None, adapters=FakeSession(None).session(), fold=fold)
    assert (found, fold.asked) == ((deferral_check.DEFER, None), [])


def test_must_fold_the_transcript_for_assistant_records() -> None:
    fold, transcript = ReplayFold(), generated.lowercase_token()
    deferral_check.text_since_last_call(transcript, generated.lowercase_token(), fold)
    assert fold.asked == [(transcript, deferral_check.FOLD_KIND, deferral_check.NEEDLES)]


def test_must_judge_the_text_written_before_the_current_call() -> None:
    words, current = generated.text(), generated.lowercase_token()
    assert since([assistant(said(words), called(current))], current) == words


def test_must_join_every_text_before_the_current_call_in_order() -> None:
    first, second, current = generated.text(), generated.text(), generated.lowercase_token()
    found = since([assistant(said(first), said(second), called(current))], current)
    assert found == text_lines.LINE_END.join([first, second])


def test_control_text_before_an_earlier_call_is_not_judged_again() -> None:
    earlier_words, current = generated.text(), generated.lowercase_token()
    records = [assistant(said(earlier_words), called(generated.lowercase_token())), assistant(called(current))]
    assert since(records, current) == ""


def test_must_judge_text_after_the_last_call_when_the_current_call_is_not_yet_recorded() -> None:
    words = generated.text()
    records = [assistant(called(generated.lowercase_token()), said(words))]
    assert since(records, generated.lowercase_token()) == words


def test_must_judge_a_narration_written_before_the_current_call() -> None:
    words, current = generated.text(), generated.lowercase_token()
    assert since([assistant(thought(words, answer_owed.NARRATION), called(current))], current) == words


def test_control_reasoning_before_the_current_call_is_not_judged() -> None:
    words, current = generated.text(), generated.lowercase_token()
    assert since([assistant(thought(words, answer_owed.THINKING), called(current))], current) == ""


def test_control_a_record_that_is_no_assistant_turn_is_not_judged() -> None:
    current = generated.lowercase_token()
    other = {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.CONTENT: [said(generated.text())]}}
    assert since([other, assistant(called(current))], current) == ""


def test_control_a_block_that_is_no_mapping_is_skipped() -> None:
    words, current = generated.text(), generated.lowercase_token()
    assert since([assistant(generated.text(), said(words), called(current))], current) == words


def test_control_a_call_with_no_id_starts_no_new_span() -> None:
    first, second, current = generated.text(), generated.text(), generated.lowercase_token()
    records = [assistant(said(first), {protocol.TYPE: protocol.TOOL_USE}, said(second), called(current))]
    assert since(records, current) == text_lines.LINE_END.join([first, second])
