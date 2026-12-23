from collections.abc import Sequence
from typing import Any

import pytest

from harness.hooks import deferral_check
from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.test_deferral import FakeSession, defers, item, view
from tests.transcript_records import compact_lines, signed
from tests.transcripts import transcript_fixtures
from tests.words import folder, word

type Record = dict[str, Any]


class Bench:
    def __init__(self, records: Sequence[Record] = ()) -> None:
        self.files = FakeFiles()
        self.path = transcript_fixtures.placed(folder(word()), word())
        if records:
            transcript_fixtures.write_bytes(self.files, self.path, compact_lines(*records))
        self.adapters = fake_adapters(self.files)

    def since(self, current: str | None) -> str:
        return deferral_check.shown_since_last_call(self.path, current, adapters=self.adapters)

    def evaluate(self, fake: FakeSession, current: str | None, agent: str | None = None) -> Any:
        shown = deferral_check.process_shown(self.adapters)
        return deferral_check.evaluate(
            self.path, generated.session_id(), current, agent, adapters=fake.session(), shown=shown
        )


def assistant(*blocks: object) -> Record:
    return {protocol.TYPE: protocol.ASSISTANT, protocol.MESSAGE: {protocol.CONTENT: list(blocks)}}


def said(words: str) -> Record:
    return {protocol.TYPE: protocol.TEXT, protocol.TEXT: words}


def called(call_id: str) -> Record:
    return {protocol.TYPE: protocol.TOOL_USE, protocol.BLOCK_ID: call_id}


def thought(words: str, label: str) -> Record:
    return {protocol.TYPE: protocol.THINKING, protocol.THINKING: words, protocol.SIGNATURE: signed(label)}


def since(records: Sequence[Record], current: str) -> str:
    return Bench(records).since(current)


def test_must_deny_the_tool_call_that_follows_a_deferral() -> None:
    current = generated.lowercase_token()
    bench, fake = Bench([assistant(said(defers()), called(current))]), FakeSession(view(item()))
    decision, reason = bench.evaluate(fake, current)
    assert (decision, bool(reason)) == (deferral_check.DENY, True)


def test_control_a_subagent_call_defers_without_reading_the_transcript() -> None:
    fake = FakeSession(view(item()))
    found = Bench().evaluate(fake, generated.lowercase_token(), generated.lowercase_token())
    assert (found, fake.made) == ((deferral_check.DEFER, None), [])


def test_control_a_tool_call_after_no_deferral_defers() -> None:
    current = generated.lowercase_token()
    bench = Bench([assistant(said(generated.text()), called(current))])
    assert bench.evaluate(FakeSession(view(item())), current) == (deferral_check.DEFER, None)


def test_control_no_transcript_reads_nothing() -> None:
    found = deferral_check.evaluate(
        handle.EMPTY, generated.session_id(), adapters=FakeSession(None).session(), shown=Bench().adapters
    )
    assert found == (deferral_check.DEFER, None)


def test_control_no_session_reads_nothing() -> None:
    bench = Bench()
    found = deferral_check.evaluate(bench.path, None, adapters=FakeSession(None).session(), shown=bench.adapters)
    assert found == (deferral_check.DEFER, None)


def test_must_raise_when_the_transcript_cannot_be_read() -> None:
    with pytest.raises(session.Unreadable):
        Bench().since(generated.lowercase_token())


def test_must_give_the_same_text_with_earlier_calls_as_without_them() -> None:
    current, words = generated.lowercase_token(), [generated.lowercase_token(), generated.lowercase_token()]
    earlier = [assistant(said(generated.text()), called(generated.lowercase_token()))]
    turn = [
        assistant(said(generated.text()), called(generated.lowercase_token())),
        assistant(said(picks.first(words))),
        assistant(called(current), said(picks.last(words))),
    ]
    assert since([*earlier, *turn], current) == since(turn, current) == text_lines.LINE_END.join(words)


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
    assert since([assistant(thought(words, protocol.NARRATION), called(current))], current) == words


def test_control_reasoning_before_the_current_call_is_not_judged() -> None:
    words, current = generated.text(), generated.lowercase_token()
    assert since([assistant(thought(words, protocol.THINKING), called(current))], current) == ""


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
