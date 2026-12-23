import dataclasses
import json
import os
from typing import Any

import pytest

from harness.hooks import triage_stop_check as stop_check
from harness.shared import claude_code_protocol, messages, plain_words, text_lines
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks, words
from tests.hooks import triage_bench
from tests.hooks.triage_bench import LinkedFiles
from tests.transcripts import transcript_fixtures

JSON_OPEN = "{"


@dataclasses.dataclass(frozen=True)
class StopBench:
    root: str
    files: LinkedFiles

    def stops(self) -> stop_check.Stops:
        return triage_bench.stops_of(self.files, triage_bench.environ_for(self.root))

    def run(self, transcript: handle.Session, stops: stop_check.Stops | None = None) -> str | None:
        return picks.first(stop_check.respond(stop_payload(transcript), stops or self.stops()))

    def transcript(
        self, records: list[dict[str, Any]], folder: str | None = None, session_id: str | None = None
    ) -> handle.Session:
        text = "".join(json.dumps(record) + text_lines.LINE_END for record in records)
        return transcript_fixtures.written(self.files, folder or self.root, text, session_id)


@pytest.fixture
def bench() -> StopBench:
    return StopBench(triage_bench.new_root(), LinkedFiles())


def stop_payload(transcript: handle.Session) -> bytes:
    payload = transcript_fixtures.carrying(transcript, {claude_code_protocol.STOP_HOOK_ACTIVE: False})
    return json.dumps(payload).encode()


def blocked_record() -> dict[str, Any]:
    reason = words.line(words.word(), stop_check.MARKER, words.word())
    feedback = claude_code_protocol.STOP_FEEDBACK_PREFIX + text_lines.LINE_END + reason
    return {
        claude_code_protocol.TYPE: claude_code_protocol.USER,
        claude_code_protocol.IS_META: True,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: feedback},
    }


def blocked_records(count: int) -> list[dict[str, Any]]:
    return [blocked_record() for _ in range(count)]


def result_record() -> dict[str, Any]:
    call = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.BLOCK_ID: generated.lowercase_token(),
        claude_code_protocol.TOOL_NAME_FIELD: claude_code_protocol.STRUCTURED_OUTPUT,
        claude_code_protocol.TOOL_INPUT_FIELD: {words.word(): words.word()},
    }
    return {
        claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [call]},
    }


def blocked(reason: str) -> dict[str, str]:
    return {
        claude_code_protocol.DECISION: claude_code_protocol.DECISION_BLOCK,
        claude_code_protocol.DECISION_REASON: stop_check.MARKER + plain_words.SPACE + reason,
    }


def test_must_block_a_session_with_no_structured_result_through_the_hook_json(bench: StopBench) -> None:
    out = bench.run(bench.transcript([]))
    assert json.loads(str(out)) == blocked(messages.render(messages.text(stop_check.NO_RESULT), {}))


def test_must_render_the_stop_reason_through_the_messages_override_behind_its_marker(bench: StopBench) -> None:
    override = generated.text()
    stops = dataclasses.replace(bench.stops(), catalog=lambda: {stop_check.NO_RESULT.key: override})
    assert json.loads(str(bench.run(bench.transcript([]), stops))) == blocked(override)


def test_must_not_read_a_transcript_outside_the_triage_root(bench: StopBench) -> None:
    assert bench.run(bench.transcript([], folder=triage_bench.new_root())) is None


def test_must_not_read_a_transcript_that_resolves_outside_the_triage_root(bench: StopBench) -> None:
    outside, session_id = triage_bench.new_root(), generated.session_id()
    bench.transcript([], folder=outside, session_id=session_id)
    link = os.path.join(bench.root, generated.lowercase_token())
    bench.files.link(link, outside)
    assert bench.run(transcript_fixtures.placed(link, session_id)) is None


def test_must_answer_on_stderr_and_let_the_stop_through_when_it_cannot_judge(bench: StopBench) -> None:
    raw = JSON_OPEN + words.word()
    with pytest.raises(json.JSONDecodeError) as raised:
        json.loads(raw)
    unjudged = messages.render(messages.text(stop_check.UNJUDGED, error=raised.value), {})
    assert stop_check.respond(raw.encode(), bench.stops()) == (None, unjudged)


def test_blocks_under_the_cap_still_block(bench: StopBench) -> None:
    under = generated.positive_below(stop_check.MAX_BLOCKS)
    assert bench.run(bench.transcript(blocked_records(under))) is not None


def test_control_the_stop_goes_through_after_the_cap_of_blocks(bench: StopBench) -> None:
    assert bench.run(bench.transcript(blocked_records(stop_check.MAX_BLOCKS))) is None


def test_control_the_stop_goes_through_once_a_structured_result_was_given(bench: StopBench) -> None:
    assert bench.run(bench.transcript([result_record()])) is None


def test_control_a_transcript_never_written_lets_the_stop_through(bench: StopBench) -> None:
    missing = transcript_fixtures.placed(bench.root)
    assert bench.run(missing) is None


def unreadable_store(transcript: handle.Session) -> session.Unavailable:
    return session.Unavailable.STORE


def test_must_block_a_stop_while_the_store_cannot_be_read(bench: StopBench) -> None:
    stops = dataclasses.replace(bench.stops(), blocks=unreadable_store, outputs=unreadable_store)
    assert bench.run(bench.transcript([]), stops) is not None
