import copy
import dataclasses
from typing import Any

import pytest

from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol
from harness.transcripts import handle, session
from tests import picks
from tests.artifact_results import as_text, written
from tests.fakes import FakeFiles, fake_adapters
from tests.transcript_records import compact_lines, user
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, word


def general_block(
    target: str = picks.first(check.WRITE_TARGETS),
    state: str = picks.first(check.WRITE_STATES),
    blocked: str = picks.first(check.BLOCKED_STATES),
) -> str:
    return line(word(), target, check.WRITE_NOUN, state, blocked, word())


def page_claim(
    lead: str = picks.first(check.UNABLE_LEADS),
    verb: str = picks.first(check.WRITING_VERBS),
    place: str = picks.first(check.WRITE_PLACES),
    owner: str = picks.first(check.PLACE_OWNERS),
    target: str = picks.first(check.WRITE_TARGETS),
) -> str:
    return line(word(), lead, verb, place, owner, target, word())


BLOCKED_CLAIM = general_block()


def write_call(call_id: str, action: str = claude_code_protocol.ARTIFACT_SET) -> dict[str, Any]:
    part = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.TOOL_NAME_FIELD: claude_code_protocol.ARTIFACT_DATA,
        claude_code_protocol.BLOCK_ID: call_id,
        claude_code_protocol.TOOL_INPUT_FIELD: {claude_code_protocol.ACTION: action},
    }
    return {
        claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [part]},
    }


def write_result(call_id: str, text: str, is_error: bool = False) -> dict[str, Any]:
    part = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT,
        claude_code_protocol.TOOL_USE_ID: call_id,
        claude_code_protocol.CONTENT: text,
        claude_code_protocol.IS_ERROR: is_error,
    }
    return {
        claude_code_protocol.TYPE: claude_code_protocol.USER,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [part]},
    }


def committed() -> str:
    return as_text(written())


@dataclasses.dataclass
class Turn:
    records: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    transcript: handle.Session = dataclasses.field(default_factory=lambda: transcript_fixtures.placed(folder(word())))
    files: FakeFiles = dataclasses.field(default_factory=FakeFiles)
    errors: list[BaseException] = dataclasses.field(default_factory=list)
    raises: bool = False
    written: bool = True

    def bundle(self) -> check.TurnWrites:
        if self.written:
            opened = [user(word()), *self.records]
            transcript_fixtures.write_bytes(self.files, self.transcript, compact_lines(*opened))
        handled = check.process_turn_writes(fake_adapters(self.files))
        calls = self.fail if self.raises else handled.calls
        return copy.replace(handled, calls=calls, record=self.errors.append)

    def fail(self, transcript: handle.Session) -> list[session.CallResult]:
        raise OSError(word())

    def judged(self, text: str = BLOCKED_CLAIM) -> str | None:
        return check.false_write_block(text, self.transcript, turn=self.bundle())


def test_must_refuse_a_blocked_writes_claim_after_a_write_landed() -> None:
    call = word()
    assert Turn([write_call(call), write_result(call, committed())]).judged() == BLOCKED_CLAIM


def test_control_a_blocked_writes_claim_with_only_refused_writes_stands() -> None:
    call = word()
    assert Turn([write_call(call), write_result(call, committed(), is_error=True)]).judged() is None


def test_control_a_result_that_committed_nothing_is_no_landed_write() -> None:
    call = word()
    assert Turn([write_call(call), write_result(call, word())]).judged() is None


def test_control_a_read_that_returned_the_marker_is_no_landed_write() -> None:
    call = word()
    records = [write_call(call, claude_code_protocol.ARTIFACT_GET), write_result(call, committed())]
    assert Turn(records).judged() is None


def test_control_a_result_for_another_call_is_no_landed_write() -> None:
    assert Turn([write_call(word()), write_result(word(), committed())]).judged() is None


def judged_for(action: str) -> str | None:
    call = word()
    return Turn([write_call(call, action), write_result(call, committed())]).judged()


def every_write_action_judged() -> list[str | None]:
    return [judged_for(action) for action in check.ARTIFACT_WRITE_ACTIONS]


def test_must_count_every_write_action_as_a_write() -> None:
    assert set(every_write_action_judged()) == {BLOCKED_CLAIM}


def test_must_count_a_write_whose_result_rides_in_with_the_operator_s_words() -> None:
    call = word()
    rider = write_result(call, committed())
    rider[claude_code_protocol.ORIGIN] = {claude_code_protocol.ORIGIN_KIND: claude_code_protocol.HUMAN}
    said = {claude_code_protocol.TYPE: claude_code_protocol.TEXT, claude_code_protocol.TEXT: word()}
    rider[claude_code_protocol.MESSAGE][claude_code_protocol.CONTENT].append(said)
    assert Turn([write_call(call), rider]).judged() == BLOCKED_CLAIM


def test_control_a_write_landed_before_the_turn_opened_is_no_landed_write() -> None:
    call = word()
    turn = Turn([write_call(call), write_result(call, committed()), user(word())])
    assert turn.judged() is None


def test_must_count_a_db_write_that_committed_as_a_landed_write() -> None:
    call = word()
    part = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.TOOL_NAME_FIELD: claude_code_protocol.DB_WRITE,
        claude_code_protocol.BLOCK_ID: call,
        claude_code_protocol.TOOL_INPUT_FIELD: {
            claude_code_protocol.DB_SLUG: word(),
            claude_code_protocol.DB_OPS: [{claude_code_protocol.WRITE_OP: claude_code_protocol.ARTIFACT_SET}],
        },
    }
    use = {
        claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [part]},
    }
    records = [use, write_result(call, committed())]
    assert Turn(records).judged() == BLOCKED_CLAIM


def test_control_a_missing_transcript_reads_nothing() -> None:
    turn = Turn(written=False)
    assert (turn.judged(), turn.errors) == (None, [])


def test_control_a_reply_claiming_no_block_reads_nothing() -> None:
    turn = Turn(raises=True)
    assert (turn.judged(word()), turn.errors) == (None, [])


def test_must_record_a_failed_read_and_let_the_claim_stand() -> None:
    turn = Turn(raises=True)
    assert (turn.judged(), [type(error) for error in turn.errors]) == (None, [OSError])


@pytest.mark.parametrize("target", check.WRITE_TARGETS)
def test_must_find_a_general_block_naming_each_write_target(target: str) -> None:
    claim = general_block(target=target)
    assert check.writes_blocked_line(claim) == claim


@pytest.mark.parametrize("state", check.WRITE_STATES)
def test_must_find_a_general_block_in_each_write_state(state: str) -> None:
    claim = general_block(state=state)
    assert check.writes_blocked_line(claim) == claim


@pytest.mark.parametrize("blocked", check.BLOCKED_STATES)
def test_must_find_a_general_block_in_each_blocked_state(blocked: str) -> None:
    claim = general_block(blocked=blocked)
    assert check.writes_blocked_line(claim) == claim


@pytest.mark.parametrize("lead", check.UNABLE_LEADS)
def test_must_find_a_page_claim_after_each_unable_lead(lead: str) -> None:
    claim = page_claim(lead=lead)
    assert check.writes_blocked_line(claim) == claim


@pytest.mark.parametrize("verb", check.WRITING_VERBS)
def test_must_find_a_page_claim_naming_each_writing_verb(verb: str) -> None:
    claim = page_claim(verb=verb)
    assert check.writes_blocked_line(claim) == claim


@pytest.mark.parametrize("place", check.WRITE_PLACES)
def test_must_find_a_page_claim_naming_each_write_place(place: str) -> None:
    claim = page_claim(place=place)
    assert check.writes_blocked_line(claim) == claim


@pytest.mark.parametrize("owner", check.PLACE_OWNERS)
def test_must_find_a_page_claim_naming_each_place_owner(owner: str) -> None:
    claim = page_claim(owner=owner)
    assert check.writes_blocked_line(claim) == claim


@pytest.mark.parametrize("target", check.WRITE_TARGETS)
def test_must_find_a_page_claim_naming_each_write_target(target: str) -> None:
    claim = page_claim(target=target)
    assert check.writes_blocked_line(claim) == claim


@pytest.mark.parametrize("blocked", check.BLOCKED_STATES)
def test_control_one_refused_call_named_is_no_block(blocked: str) -> None:
    named = line(word(), blocked, word(), check.WRITE_NOUN, word())
    assert check.writes_blocked_line(named) is None


def test_control_a_claim_inside_a_code_fence_is_no_block() -> None:
    assert not check.writes_blocked_line("```\n" + BLOCKED_CLAIM + "\n```")
