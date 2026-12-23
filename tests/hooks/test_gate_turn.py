import json
import os
from collections.abc import Sequence
from typing import Any

from harness.hooks import gate_turn
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles
from tests.words import folder, word


class Bench:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.slot_root, self.latch_root = folder(word()), folder(word())
        self.session, self.transcript, self.repo = generated.session_id(), handle.named(folder(word(), word())), word()
        self.next_head = (generated.session_id(), word())
        self.killed_peers: list[tuple[str, str]] = [self.next_head]
        self.expired_head: tuple[str, str] | None = None
        self.released_head: tuple[str, str] | None = None
        self.ahead_of: str | None = None
        self.slot_live = False
        self.own_launch_live = False
        self.launched_asks: list[handle.Session] = []
        self.error: Exception | None = None
        self.released_asks: list[tuple[str, handle.Session, str]] = []
        self.killed_asks: list[tuple[str, handle.Session, str]] = []
        self.expired_asks: list[tuple[str, handle.Session, str]] = []
        self.ahead_asks: list[tuple[handle.Session, str]] = []
        self.held_asks: list[str] = []
        self.errors: list[BaseException] = []

    def turns(self) -> gate_turn.Turns:
        return gate_turn.Turns(
            files=self.files,
            slot_root=self.slot_root,
            latch_root=self.latch_root,
            released=self.released,
            killed=self.killed,
            expired=self.expired,
            ahead=self.ahead,
            held=self.held,
            launched=self.launched,
            record=self.errors.append,
        )

    def launched(self, transcript: handle.Session) -> bool:
        self.launched_asks.append(transcript)
        return self.own_launch_live

    def released(self, session: str, transcript: handle.Session, directory: str) -> tuple[str, str] | None:
        self.released_asks.append((session, transcript, directory))
        if self.error is not None:
            raise self.error
        return self.released_head

    def killed(self, session: str, transcript: handle.Session, directory: str) -> list[tuple[str, str]]:
        self.killed_asks.append((session, transcript, directory))
        if self.error is not None:
            raise self.error
        return self.killed_peers

    def expired(self, session: str, transcript: handle.Session, directory: str) -> tuple[str, str] | None:
        self.expired_asks.append((session, transcript, directory))
        if self.error is not None:
            raise self.error
        return self.expired_head

    def ahead(self, transcript: handle.Session, directory: str) -> str | None:
        self.ahead_asks.append((transcript, directory))
        if self.error is not None:
            raise self.error
        return self.ahead_of

    def held(self, directory: str) -> bool:
        self.held_asks.append(directory)
        return self.slot_live

    def slot(self, owner: str, acquired: str | None = None) -> None:
        record = {claude_temp.GATE_SLOT_OWNER: owner, claude_temp.GATE_SLOT_ACQUIRED_AT: acquired or word()}
        self.files.write_text(os.path.join(self.slot_root, claude_temp.GATE_SLOT_RECORD), json.dumps(record))

    def queue(self, *entries: Any) -> None:
        self.write_queue(list(entries))

    def queue_alone(self, entry: Any) -> None:
        self.write_queue(entry)

    def write_queue(self, held: Any) -> None:
        self.files.write_text(os.path.join(self.slot_root, claude_temp.GATE_QUEUE_RECORD), json.dumps(held))

    def entry(self, session: str | None = None) -> dict[str, str]:
        return {
            claude_temp.GATE_QUEUE_SESSION: session or self.session,
            claude_temp.GATE_QUEUE_REPO: self.repo,
            claude_temp.GATE_QUEUE_JOINED_AT: word(),
        }

    def owed(self) -> Sequence[str]:
        return gate_turn.handover_owed(self.session, self.transcript, self.turns())

    def notice(self) -> str | None:
        return gate_turn.turn_notice(self.session, self.transcript, self.turns())


def owner_naming(session: str) -> str:
    return word() + session.upper() + word()


def handover_line(head: tuple[str, str]) -> str:
    return gate_turn.HANDOVER_LINE.format(session=picks.first(head), address=picks.second(head))


def test_must_owe_a_running_session_a_message_when_this_sessions_gate_stopped_holding_the_slot() -> None:
    bench = Bench()
    bench.slot(owner_naming(bench.session))
    assert bench.owed() == [handover_line(bench.next_head)]


def test_must_owe_every_running_session_its_own_message_when_this_sessions_gate_stopped() -> None:
    bench, other = Bench(), (generated.session_id(), word())
    bench.slot(owner_naming(bench.session))
    bench.killed_peers = [bench.next_head, other]
    assert bench.owed() == [handover_line(bench.next_head), handover_line(other)]


def test_must_ask_the_killed_gate_judgment_of_this_session_its_transcript_and_the_slot_root() -> None:
    bench = Bench()
    bench.slot(owner_naming(bench.session))
    bench.owed()
    assert bench.killed_asks == [(bench.session, bench.transcript, bench.slot_root)]


def test_control_a_slot_record_naming_another_session_asks_no_killed_gate() -> None:
    bench = Bench()
    bench.slot(owner_naming(generated.session_id()))
    assert (bench.owed(), bench.killed_asks) == ([], [])


def test_control_no_slot_record_owes_nothing() -> None:
    bench = Bench()
    assert (bench.owed(), bench.killed_asks) == ([], [])


def test_control_a_slot_record_that_is_no_json_owes_nothing() -> None:
    bench = Bench()
    bench.files.write_text(os.path.join(bench.slot_root, claude_temp.GATE_SLOT_RECORD), word())
    assert bench.owed() == []


def test_control_no_running_session_owed_a_message_owes_nothing() -> None:
    bench = Bench()
    bench.slot(owner_naming(bench.session))
    bench.killed_peers = []
    assert bench.owed() == []


def test_must_record_a_killed_gate_judgment_that_raised_and_owe_nothing() -> None:
    bench = Bench()
    bench.slot(owner_naming(bench.session))
    bench.error = LookupError(word())
    assert (bench.owed(), bench.errors) == ([], [bench.error])


def test_must_owe_the_next_entry_a_message_once_this_heads_turn_expired() -> None:
    bench = Bench()
    bench.expired_head = bench.next_head
    assert bench.owed() == [
        gate_turn.EXPIRED_LINE.format(session=picks.first(bench.next_head), address=picks.second(bench.next_head))
    ]


def test_must_ask_the_expired_turn_judgment_of_this_session_its_transcript_and_the_slot_root() -> None:
    bench = Bench()
    bench.owed()
    assert bench.expired_asks == [(bench.session, bench.transcript, bench.slot_root)]


def test_control_a_killed_gate_owed_first_never_asks_the_expired_turn() -> None:
    bench = Bench()
    bench.slot(owner_naming(bench.session))
    bench.expired_head = (generated.session_id(), word())
    assert (bench.owed(), bench.expired_asks) == ([handover_line(bench.next_head)], [])


def test_must_owe_the_queue_head_a_message_once_this_sessions_gate_released_the_slot() -> None:
    bench = Bench()
    bench.released_head = bench.next_head
    assert bench.owed() == [
        gate_turn.RELEASED_LINE.format(session=picks.first(bench.next_head), address=picks.second(bench.next_head))
    ]


def test_must_ask_the_released_slot_judgment_of_this_session_its_transcript_and_the_slot_root() -> None:
    bench = Bench()
    bench.owed()
    assert bench.released_asks == [(bench.session, bench.transcript, bench.slot_root)]


def test_control_a_released_handover_owed_first_never_asks_the_killed_or_expired_judgments() -> None:
    bench = Bench()
    bench.slot(owner_naming(bench.session))
    bench.released_head = (generated.session_id(), word())
    bench.owed()
    assert (bench.killed_asks, bench.expired_asks) == ([], [])


def test_must_record_a_released_slot_judgment_that_raised_and_owe_nothing() -> None:
    bench = Bench()
    bench.error = LookupError(word())
    assert (bench.owed(), bench.errors) == ([], [bench.error])


def test_control_no_transcript_owes_nothing() -> None:
    bench = Bench()
    bench.slot(owner_naming(bench.session))
    assert gate_turn.handover_owed(bench.session, handle.EMPTY, bench.turns()) == []


def test_control_no_session_owes_nothing() -> None:
    bench = Bench()
    assert gate_turn.handover_owed(None, bench.transcript, bench.turns()) == []


def test_must_tell_a_queued_session_its_turn_once_the_slot_is_free_and_nothing_is_ahead() -> None:
    bench = Bench()
    bench.queue(bench.entry(generated.session_id()), bench.entry())
    assert bench.notice() == gate_turn.TURN_NOTICE.format(repo=bench.repo)


def test_must_ask_the_slot_and_the_queue_ahead_of_this_transcript_at_the_slot_root() -> None:
    bench = Bench()
    bench.queue_alone(bench.entry())
    bench.notice()
    assert (bench.held_asks, bench.ahead_asks) == ([bench.slot_root], [(bench.transcript, bench.slot_root)])


def test_must_tell_the_turn_once_per_slot_transition() -> None:
    bench = Bench()
    bench.queue_alone(bench.entry())
    bench.notice()
    assert bench.notice() is None


def test_must_tell_the_turn_again_after_the_slot_was_taken_and_released() -> None:
    bench = Bench()
    bench.queue_alone(bench.entry())
    bench.notice()
    bench.slot(owner_naming(generated.session_id()))
    assert bench.notice() == gate_turn.TURN_NOTICE.format(repo=bench.repo)


def test_must_keep_the_latch_under_the_latch_root_by_session() -> None:
    bench = Bench()
    bench.queue_alone(bench.entry())
    bench.notice()
    assert bench.files.exists(gate_turn.latch_path(bench.session, bench.turns()))
    assert gate_turn.latch_path(bench.session, bench.turns()).startswith(bench.latch_root)


def test_must_read_a_queue_of_one_mapping_as_a_queue_of_one() -> None:
    bench = Bench()
    bench.queue_alone(bench.entry())
    assert bench.notice() == gate_turn.TURN_NOTICE.format(repo=bench.repo)


def test_must_match_this_sessions_entry_in_any_capitals() -> None:
    bench = Bench()
    bench.queue_alone(bench.entry(bench.session.upper()))
    assert bench.notice() == gate_turn.TURN_NOTICE.format(repo=bench.repo)


def test_control_a_session_not_in_the_queue_is_told_nothing_and_asks_nothing() -> None:
    bench = Bench()
    bench.queue_alone(bench.entry(generated.session_id()))
    assert (bench.notice(), bench.held_asks, bench.ahead_asks) == (None, [], [])


def test_control_no_queue_tells_nothing() -> None:
    assert Bench().notice() is None


def test_control_an_entry_naming_no_repo_tells_nothing() -> None:
    bench = Bench()
    bench.queue_alone({claude_temp.GATE_QUEUE_SESSION: bench.session, claude_temp.GATE_QUEUE_JOINED_AT: word()})
    assert bench.notice() is None


def test_control_a_slot_record_naming_no_owner_asks_no_killed_gate() -> None:
    bench = Bench()
    record = {claude_temp.GATE_SLOT_ACQUIRED_AT: word()}
    bench.files.write_text(os.path.join(bench.slot_root, claude_temp.GATE_SLOT_RECORD), json.dumps(record))
    bench.owed()
    assert bench.killed_asks == []


def test_control_a_held_slot_tells_nothing() -> None:
    bench = Bench()
    bench.queue_alone(bench.entry())
    bench.slot_live = True
    assert (bench.notice(), bench.ahead_asks) == (None, [])


def test_control_a_launch_of_this_sessions_own_not_yet_holding_the_slot_tells_nothing() -> None:
    bench = Bench()
    bench.queue_alone(bench.entry())
    bench.own_launch_live = True
    assert (bench.notice(), bench.ahead_asks) == (None, [])


def test_must_ask_whether_this_sessions_own_launch_is_live_by_its_transcript() -> None:
    bench = Bench()
    bench.queue_alone(bench.entry())
    bench.notice()
    assert bench.launched_asks == [bench.transcript]


def test_control_a_live_session_ahead_tells_nothing() -> None:
    bench = Bench()
    bench.queue_alone(bench.entry())
    bench.ahead_of = generated.session_id()
    assert bench.notice() is None


def test_must_record_a_turn_read_that_raised_and_tell_nothing() -> None:
    bench = Bench()
    bench.queue_alone(bench.entry())
    bench.error = LookupError(word())
    assert (bench.notice(), bench.errors) == (None, [bench.error])


def test_must_judge_the_payloads_session_and_transcript_after_a_tool() -> None:
    bench = Bench()
    bench.queue_alone(bench.entry())
    payload = {protocol.SESSION_ID: bench.session}
    notice = gate_turn.after_tool(payload, bench.transcript, turns=bench.turns())
    assert notice == gate_turn.TURN_NOTICE.format(repo=bench.repo)


def test_control_a_payload_with_no_session_is_told_nothing() -> None:
    bench = Bench()
    bench.queue_alone(bench.entry())
    assert gate_turn.after_tool({}, bench.transcript, turns=bench.turns()) is None
