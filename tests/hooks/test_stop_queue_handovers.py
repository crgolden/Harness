import json
import os
import types
from datetime import UTC, datetime
from typing import Any

from harness.hooks import gate_handover, parking_lot_fields
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol, claude_temp, env_names, plain_words
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.hooks.stop_bench import FakeCadence, Recorder
from tests.transcripts import transcript_fixtures
from tests.words import folder, word


class Bench:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.slot = folder(word())
        self.session = generated.session_id()
        self.transcript = transcript_fixtures.placed(folder(word()), self.session)
        self.peers = Recorder([])
        self.sent = Recorder([])
        self.held = Recorder(False)
        self.expiry = Recorder(None)
        self.now = seconds()
        self.errors: list[BaseException] = []

    @property
    def handovers(self) -> check.Handovers:
        return check.Handovers(
            files=self.files,
            slot_root=lambda: self.slot,
            reachable_peers=self.peers,
            sent_messages=self.sent,
            slot_held=self.held,
            expiry=self.expiry,
            clock=lambda: self.now,
            record=self.errors.append,
        )

    def write(self, name: str, value: Any) -> None:
        self.files.write_text(os.path.join(self.slot, name), json.dumps(value))

    def queue(self, *sessions: str) -> None:
        self.write(check.GATE_QUEUE_FILE, [entry(session) for session in sessions])

    def turn(self, peers: list[dict[str, Any]]) -> str | None:
        return check.queue_turn_holder(self.transcript, peers, self.slot, handovers=self.handovers)


def seconds() -> float:
    return float(generated.number() * generated.number())


def stamp(moment: float) -> str:
    return datetime.fromtimestamp(moment, UTC).isoformat()


def entry(session: str, **fields: Any) -> dict[str, Any]:
    return {claude_code_protocol.REGISTRY_SESSION_ID: session, **fields}


def peer(session: str, socket: str | None = None) -> dict[str, Any]:
    return {
        claude_code_protocol.REGISTRY_SESSION_ID: session,
        claude_code_protocol.REGISTRY_SOCKET: word() if socket is None else socket,
    }


def address(socket: str) -> str:
    return claude_code_protocol.UDS_SCHEME + socket


def head(session: str, socket: str | None) -> dict[str, Any]:
    return {claude_code_protocol.REGISTRY_SESSION_ID: session, claude_code_protocol.REGISTRY_SOCKET: socket}


def test_must_name_the_head_by_its_messaging_socket() -> None:
    socket = word()
    assert check.names_head(address(socket), head(generated.session_id(), socket)) is True


def test_must_name_the_head_by_its_session_id() -> None:
    session = generated.session_id()
    assert check.names_head(session, head(session, word())) is True


def test_must_name_the_head_in_any_case() -> None:
    socket = word()
    assert check.names_head(address(socket).upper(), head(generated.session_id(), socket)) is True


def test_control_another_socket_names_no_head() -> None:
    assert check.names_head(address(word()), head(generated.session_id(), word())) is False


def test_control_no_address_names_no_head() -> None:
    assert check.names_head(None, head(generated.session_id(), word())) is False


def test_must_count_a_message_to_the_head() -> None:
    session = generated.session_id()
    assert check.messaged([word(), session], head(session, word())) is True


def test_control_no_message_counts_nothing() -> None:
    assert check.messaged([], head(generated.session_id(), word())) is False


def test_control_a_message_to_another_session_counts_nothing() -> None:
    assert check.messaged([generated.session_id()], head(generated.session_id(), word())) is False


def test_must_take_the_head_s_socket_from_its_peer_entry() -> None:
    session, socket = generated.session_id(), word()
    assert check.head_entry(session, [peer(session, socket)]) == head(session, socket)


def test_must_match_the_head_s_peer_entry_in_any_case() -> None:
    session, socket = generated.session_id(), word()
    assert check.head_entry(session.upper(), [peer(session, socket)]) == head(session.upper(), socket)


def test_control_a_head_with_no_peer_entry_has_no_socket() -> None:
    session = generated.session_id()
    assert check.head_entry(session, [peer(generated.session_id())]) == head(session, None)


def test_must_hand_the_turn_to_a_running_peer_ahead_of_this_session() -> None:
    bench, ahead = Bench(), generated.session_id()
    bench.queue(ahead, bench.session)
    assert bench.turn([peer(ahead)]) == ahead


def test_must_keep_the_turn_of_a_head_waiting_on_the_operator() -> None:
    bench, ahead = Bench(), generated.session_id()
    bench.queue(ahead, bench.session)
    assert bench.turn([{**peer(ahead), parking_lot_fields.STATUS: check.WAITING}]) == ahead


def test_control_this_session_first_waits_behind_no_turn() -> None:
    bench, behind = Bench(), generated.session_id()
    bench.queue(bench.session, behind)
    assert bench.turn([peer(behind)]) is None


def test_control_a_queued_session_not_running_here_is_passed_over() -> None:
    bench = Bench()
    bench.queue(generated.session_id(), bench.session)
    assert bench.turn([peer(generated.session_id())]) is None


def test_control_a_sessionless_entry_ahead_is_no_sessionless_peer_s_turn() -> None:
    bench = Bench()
    bench.write(check.GATE_QUEUE_FILE, [{}, entry(bench.session)])
    assert bench.turn([{claude_code_protocol.REGISTRY_SOCKET: word()}]) is None


def test_must_find_this_session_in_the_queue_in_any_case() -> None:
    bench, behind = Bench(), generated.session_id()
    bench.queue(bench.session.upper(), behind)
    assert bench.turn([peer(behind)]) is None


def test_must_pass_over_a_head_first_for_longer_than_the_expiry() -> None:
    bench, ahead = Bench(), generated.session_id()
    since, bench.expiry.answer = seconds(), float(generated.number())
    bench.write(check.GATE_QUEUE_FILE, [entry(ahead, **{check.HEAD_SINCE: stamp(since)}), entry(bench.session)])
    bench.now = since + bench.expiry.answer + generated.number()
    assert bench.turn([peer(ahead)]) is None


def test_control_a_head_first_for_exactly_the_expiry_keeps_its_turn() -> None:
    bench, ahead = Bench(), generated.session_id()
    since, bench.expiry.answer = seconds(), float(generated.number())
    bench.write(check.GATE_QUEUE_FILE, [entry(ahead, **{check.HEAD_SINCE: stamp(since)}), entry(bench.session)])
    bench.now = since + bench.expiry.answer
    assert bench.turn([peer(ahead)]) == ahead


def test_control_a_stamped_head_keeps_its_turn_while_no_expiry_is_set() -> None:
    bench, ahead = Bench(), generated.session_id()
    since = seconds()
    bench.write(check.GATE_QUEUE_FILE, [entry(ahead, **{check.HEAD_SINCE: stamp(since)}), entry(bench.session)])
    bench.now = since * since
    assert bench.turn([peer(ahead)]) == ahead


def test_control_an_unstamped_head_never_reads_the_expiry() -> None:
    bench, ahead = Bench(), generated.session_id()
    bench.queue(ahead, bench.session)
    bench.turn([peer(ahead)])
    assert bench.expiry.asked is False


def test_control_an_unreadable_stamp_keeps_the_head_s_turn() -> None:
    bench, ahead = Bench(), generated.session_id()
    bench.expiry.answer = float(generated.number())
    bench.write(check.GATE_QUEUE_FILE, [entry(ahead, **{check.HEAD_SINCE: word()}), entry(bench.session)])
    assert bench.turn([peer(ahead)]) == ahead


def test_control_no_queue_file_holds_no_turn() -> None:
    bench = Bench()
    assert bench.turn([peer(generated.session_id())]) is None


def test_must_read_a_queue_file_opening_with_a_byte_order_mark() -> None:
    bench, ahead = Bench(), generated.session_id()
    path = os.path.join(bench.slot, check.GATE_QUEUE_FILE)
    bench.files.write_text(path, plain_words.BYTE_ORDER_MARK + json.dumps([entry(ahead), entry(bench.session)]))
    assert bench.turn([peer(ahead)]) == ahead


def test_must_read_a_queue_file_holding_one_entry() -> None:
    bench, ahead = Bench(), generated.session_id()
    bench.write(check.GATE_QUEUE_FILE, entry(ahead))
    assert bench.turn([peer(ahead)]) == ahead


def test_must_read_the_account_s_slot_folder_when_none_is_named() -> None:
    bench, ahead = Bench(), generated.session_id()
    bench.queue(ahead, bench.session)
    assert check.queue_turn_holder(bench.transcript, [peer(ahead)], handovers=bench.handovers) == ahead


def test_must_say_a_peer_is_ahead_while_the_turn_is_its() -> None:
    bench, ahead = Bench(), generated.session_id()
    bench.queue(ahead, bench.session)
    assert check.peer_ahead_in_queue(bench.transcript, [peer(ahead)], bench.slot, handovers=bench.handovers) is True


def test_control_no_peer_is_ahead_while_this_session_is_first() -> None:
    bench, behind = Bench(), generated.session_id()
    bench.queue(bench.session, behind)
    assert check.peer_ahead_in_queue(bench.transcript, [peer(behind)], bench.slot, handovers=bench.handovers) is False


def test_must_wait_behind_a_turn_while_this_session_is_queued() -> None:
    bench, ahead = Bench(), generated.session_id()
    bench.queue(ahead, bench.session)
    bench.peers.answer = [peer(ahead)]
    assert check.queued_behind_a_turn(bench.transcript, bench.slot, handovers=bench.handovers) == ahead


def test_control_a_session_not_in_the_queue_waits_behind_no_turn() -> None:
    bench, ahead = Bench(), generated.session_id()
    bench.queue(ahead)
    bench.peers.answer = [peer(ahead)]
    assert check.queued_behind_a_turn(bench.transcript, bench.slot, handovers=bench.handovers) is None


def test_must_ask_this_session_s_peers_for_the_turn() -> None:
    bench = Bench()
    bench.queue(generated.session_id(), bench.session)
    check.queued_behind_a_turn(bench.transcript, bench.slot, handovers=bench.handovers)
    assert bench.peers.args == (bench.transcript,)


def test_must_find_a_queued_session_in_any_case() -> None:
    bench, session = Bench(), generated.session_id()
    bench.queue(session)
    assert check.still_queued(bench.slot, session.upper(), handovers=bench.handovers) is True


def test_control_no_queue_file_holds_nobody() -> None:
    bench = Bench()
    assert check.still_queued(bench.slot, generated.session_id(), handovers=bench.handovers) is False


def released(bench: Bench, ahead: str, *, sender: str | None = None, delivered: bool = False) -> float:
    since = seconds()
    record = {
        gate_handover.FROM: bench.session if sender is None else sender,
        gate_handover.TO: ahead,
        gate_handover.SINCE: stamp(since),
        gate_handover.DELIVERED: delivered,
    }
    bench.write(gate_handover.HANDOVER_FILE, record)
    bench.queue(ahead)
    return since


def owed(bench: Bench) -> dict[str, Any] | None:
    return check.owed_handover(bench.session, bench.transcript, bench.slot, handovers=bench.handovers)


def test_must_owe_the_head_an_undelivered_handover_naming_its_socket() -> None:
    bench, ahead, socket = Bench(), generated.session_id(), word()
    released(bench, ahead)
    bench.peers.answer = [peer(ahead, socket)]
    assert owed(bench) == {
        claude_code_protocol.COMMAND: check.said(check.RELEASED_HANDOVER),
        check.NEXT_HEAD: head(ahead, socket),
    }


def test_must_owe_a_head_with_no_peer_entry_by_its_session_id_alone() -> None:
    bench, ahead = Bench(), generated.session_id()
    released(bench, ahead)
    assert owed(bench) == {
        claude_code_protocol.COMMAND: check.said(check.RELEASED_HANDOVER),
        check.NEXT_HEAD: head(ahead, None),
    }


def test_must_ask_for_the_messages_sent_since_the_handover() -> None:
    bench, ahead = Bench(), generated.session_id()
    since = released(bench, ahead)
    owed(bench)
    assert bench.sent.args == (bench.transcript, since)


def test_control_a_message_to_the_head_since_the_handover_settles_it() -> None:
    bench, ahead = Bench(), generated.session_id()
    released(bench, ahead)
    bench.sent.answer = [ahead]
    assert owed(bench) is None


def test_control_a_delivered_handover_owes_nothing() -> None:
    bench, ahead = Bench(), generated.session_id()
    released(bench, ahead, delivered=True)
    assert owed(bench) is None


def test_control_a_session_first_in_the_queue_after_its_own_release_owes_itself_nothing() -> None:
    bench = Bench()
    released(bench, bench.session.upper())
    assert owed(bench) is None


def test_control_another_session_s_handover_owes_this_session_nothing() -> None:
    bench, ahead = Bench(), generated.session_id()
    released(bench, ahead, sender=generated.session_id())
    assert owed(bench) is None


def test_control_another_session_s_handover_never_reads_the_transcript() -> None:
    bench, ahead = Bench(), generated.session_id()
    released(bench, ahead, sender=generated.session_id())
    owed(bench)
    assert bench.sent.asked is False


def test_control_a_head_that_left_the_queue_is_owed_nothing() -> None:
    bench, ahead = Bench(), generated.session_id()
    released(bench, ahead)
    bench.queue()
    assert owed(bench) is None


def test_control_a_slot_held_again_owes_nothing() -> None:
    bench, ahead = Bench(), generated.session_id()
    released(bench, ahead)
    bench.held.answer = True
    assert owed(bench) is None


def test_must_ask_whether_the_named_slot_folder_is_held() -> None:
    bench = Bench()
    released(bench, generated.session_id())
    owed(bench)
    assert bench.held.args == (bench.slot,)


def test_must_read_a_slot_the_cadence_hook_names_a_holder_of_as_held() -> None:
    assert check.cadence_slot_held(FakeCadence(holder={word(): word()}), folder(word())) is True


def test_control_a_slot_with_no_holder_is_not_held() -> None:
    assert check.cadence_slot_held(FakeCadence(), folder(word())) is False


def test_control_no_cadence_hook_reads_no_slot_as_held() -> None:
    assert check.cadence_slot_held(None, folder(word())) is False


def test_must_ask_the_cadence_hook_for_the_named_slot_folder() -> None:
    cadence, slot = FakeCadence(), folder(word())
    check.cadence_slot_held(cadence, slot)
    assert cadence.slot_reads == [slot]


def test_control_no_session_id_owes_nothing() -> None:
    bench = Bench()
    released(bench, generated.session_id())
    assert check.owed_handover(None, bench.transcript, bench.slot, handovers=bench.handovers) is None


def test_control_no_handover_file_owes_nothing_and_records_nothing() -> None:
    bench = Bench()
    assert (owed(bench), bench.errors) == (None, [])


def test_must_record_a_handover_file_that_is_no_json_and_owe_nothing() -> None:
    bench = Bench()
    bench.files.write_text(os.path.join(bench.slot, gate_handover.HANDOVER_FILE), word())
    assert (owed(bench), [type(error) for error in bench.errors]) == (None, [json.JSONDecodeError])


def test_must_record_a_handover_whose_time_cannot_be_read_and_owe_nothing() -> None:
    bench, ahead = Bench(), generated.session_id()
    record = {gate_handover.FROM: bench.session, gate_handover.TO: ahead, gate_handover.SINCE: word()}
    bench.write(gate_handover.HANDOVER_FILE, record)
    bench.queue(ahead)
    assert (owed(bench), [type(error) for error in bench.errors]) == (None, [ValueError])


def killed(bench: Bench, ahead: str, *, owner: str | None = None, acquired: str | None = None) -> float:
    moment = seconds()
    holder = {
        claude_temp.GATE_SLOT_OWNER: word() + plain_words.SPACE + (bench.session if owner is None else owner),
        claude_temp.GATE_SLOT_ACQUIRED_AT: stamp(moment) if acquired is None else acquired,
    }
    bench.write(check.GATE_SLOT_FILE, holder)
    bench.queue(ahead, generated.session_id())
    bench.peers.answer = [peer(ahead)]
    return moment


def killed_owed(bench: Bench) -> dict[str, Any] | None:
    return check.killed_gate_handover(bench.session, bench.transcript, bench.slot, handovers=bench.handovers)


def test_must_owe_the_head_a_handover_when_this_session_s_gate_was_killed_holding_the_slot() -> None:
    bench, ahead = Bench(), generated.session_id()
    killed(bench, ahead)
    socket = picks.first(bench.peers.answer)[claude_code_protocol.REGISTRY_SOCKET]
    assert killed_owed(bench) == {
        claude_code_protocol.COMMAND: check.said(check.KILLED_HANDOVER),
        check.NEXT_HEAD: head(ahead, socket),
    }


def killed_unqueued(bench: Bench, first: str, second: str) -> float:
    moment = killed(bench, first)
    bench.queue()
    bench.peers.answer = [peer(first), peer(second)]
    return moment


def killed_broadcast(bench: Bench) -> list[dict[str, Any]]:
    return check.killed_gate_broadcast(bench.session, bench.transcript, bench.slot, handovers=bench.handovers)


def test_must_owe_every_running_session_a_message_when_a_killed_gate_left_nobody_queued() -> None:
    bench, first, second = Bench(), generated.session_id(), generated.session_id()
    killed_unqueued(bench, first, second)
    first_peer, second_peer = bench.peers.answer
    expected = [
        head(first, first_peer[claude_code_protocol.REGISTRY_SOCKET]),
        head(second, second_peer[claude_code_protocol.REGISTRY_SOCKET]),
    ]
    assert killed_broadcast(bench) == expected


def test_control_a_running_session_messaged_since_the_kill_is_owed_nothing_more() -> None:
    bench, first, second = Bench(), generated.session_id(), generated.session_id()
    killed_unqueued(bench, first, second)
    bench.sent.answer = [first]
    _, second_peer = bench.peers.answer
    assert killed_broadcast(bench) == [head(second, second_peer[claude_code_protocol.REGISTRY_SOCKET])]


def test_must_ask_for_the_messages_sent_since_the_kill() -> None:
    bench, first, second = Bench(), generated.session_id(), generated.session_id()
    moment = killed_unqueued(bench, first, second)
    killed_broadcast(bench)
    assert bench.sent.args == (bench.transcript, moment)


def test_must_name_a_running_session_the_handover_owes_when_nobody_is_queued() -> None:
    bench, first, second = Bench(), generated.session_id(), generated.session_id()
    killed_unqueued(bench, first, second)
    first_peer, _ = bench.peers.answer
    assert killed_owed(bench) == {
        claude_code_protocol.COMMAND: check.said(check.KILLED_HANDOVER),
        check.NEXT_HEAD: head(first, first_peer[claude_code_protocol.REGISTRY_SOCKET]),
    }


def test_control_a_killed_gate_whose_head_was_messaged_since_owes_nothing() -> None:
    bench, ahead = Bench(), generated.session_id()
    killed(bench, ahead)
    bench.sent.answer = [ahead]
    assert killed_owed(bench) is None


def test_control_a_killed_gate_whose_head_was_messaged_at_its_socket_owes_nothing() -> None:
    bench, ahead = Bench(), generated.session_id()
    killed(bench, ahead)
    bench.sent.answer = [address(picks.first(bench.peers.answer)[claude_code_protocol.REGISTRY_SOCKET])]
    assert killed_owed(bench) is None


def test_control_a_slot_record_naming_another_session_owes_nothing() -> None:
    bench = Bench()
    killed(bench, generated.session_id(), owner=generated.session_id())
    assert killed_owed(bench) is None


def test_control_a_slot_held_by_a_live_process_owes_nothing() -> None:
    bench = Bench()
    killed(bench, generated.session_id())
    bench.held.answer = True
    assert killed_owed(bench) is None


def expired(bench: Bench, *behind: str) -> float:
    since, bench.expiry.answer = seconds(), float(generated.number())
    bench.write(
        check.GATE_QUEUE_FILE,
        [entry(bench.session, **{check.HEAD_SINCE: stamp(since)}), *(entry(session) for session in behind)],
    )
    bench.peers.answer = [peer(session) for session in behind]
    bench.now = since + bench.expiry.answer + generated.number()
    return since


def expired_owed(bench: Bench) -> dict[str, Any] | None:
    return check.expired_head_handover(bench.session, bench.transcript, bench.slot, handovers=bench.handovers)


def test_must_owe_the_next_live_entry_a_handover_once_this_heads_turn_expired_with_the_slot_free() -> None:
    bench, behind = Bench(), generated.session_id()
    expired(bench, behind)
    socket = picks.first(bench.peers.answer)[claude_code_protocol.REGISTRY_SOCKET]
    assert expired_owed(bench) == {
        claude_code_protocol.COMMAND: check.said(check.EXPIRED_HANDOVER),
        check.NEXT_HEAD: head(behind, socket),
    }


def test_must_pass_over_a_queued_session_not_running_here_for_the_next_live_one() -> None:
    bench, gone, behind = Bench(), generated.session_id(), generated.session_id()
    expired(bench, gone, behind)
    bench.peers.answer = [peer(behind)]
    found = expired_owed(bench)
    assert found is not None
    assert found[check.NEXT_HEAD][claude_code_protocol.REGISTRY_SESSION_ID] == behind


def test_control_a_head_first_for_exactly_the_expiry_owes_nothing() -> None:
    bench = Bench()
    since = expired(bench, generated.session_id())
    bench.now = since + float(bench.expiry.answer)
    assert expired_owed(bench) is None


def test_control_an_expired_head_with_nobody_behind_it_owes_nothing() -> None:
    bench = Bench()
    expired(bench)
    assert expired_owed(bench) is None


def test_control_an_expired_session_that_is_not_first_owes_nothing() -> None:
    bench, ahead = Bench(), generated.session_id()
    expired(bench, generated.session_id())
    queue = json.loads(bench.files.read_text(os.path.join(bench.slot, check.GATE_QUEUE_FILE)))
    bench.write(check.GATE_QUEUE_FILE, [entry(ahead), *queue])
    bench.peers.answer = [*bench.peers.answer, peer(ahead)]
    assert expired_owed(bench) is None


def test_control_an_expired_head_that_messaged_the_next_since_owes_nothing() -> None:
    bench, behind = Bench(), generated.session_id()
    expired(bench, behind)
    bench.sent.answer = [behind]
    assert expired_owed(bench) is None


def test_must_ask_for_the_messages_sent_since_the_head_s_turn_began() -> None:
    bench, behind = Bench(), generated.session_id()
    since = expired(bench, behind)
    expired_owed(bench)
    assert bench.sent.args == (bench.transcript, since)


def test_control_an_expired_head_while_the_slot_is_held_owes_nothing() -> None:
    bench = Bench()
    expired(bench, generated.session_id())
    bench.held.answer = True
    assert expired_owed(bench) is None


def test_control_an_unreadable_head_stamp_owes_nothing() -> None:
    bench, behind = Bench(), generated.session_id()
    expired(bench, behind)
    bench.write(check.GATE_QUEUE_FILE, [entry(bench.session, **{check.HEAD_SINCE: word()}), entry(behind)])
    assert expired_owed(bench) is None


def test_control_no_session_id_owes_no_expired_handover() -> None:
    bench = Bench()
    expired(bench, generated.session_id())
    assert check.expired_head_handover(None, bench.transcript, bench.slot, handovers=bench.handovers) is None


def test_control_an_unreadable_acquisition_owes_nothing() -> None:
    bench = Bench()
    killed(bench, generated.session_id(), acquired=word())
    assert killed_owed(bench) is None


def stopping(bench: Bench, signal: str | None = None, goal_ask: bool = False) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        session_id=bench.session,
        transcript=bench.transcript,
        slot_directory=bench.slot,
        claimed=word() if signal is None else signal,
        goal_ask=goal_ask,
        decision=check.Decision(handovers=bench.handovers),
        adapters=None,
    )


def test_must_report_an_owed_handover_as_the_stop_s_unreported_gate() -> None:
    bench, ahead = Bench(), generated.session_id()
    released(bench, ahead)
    assert check.unreported_handover(stopping(bench)) == owed(bench)


def test_must_report_a_killed_gate_s_handover_when_none_was_released() -> None:
    bench, ahead = Bench(), generated.session_id()
    killed(bench, ahead)
    assert check.unreported_handover(stopping(bench)) == killed_owed(bench)


def test_control_no_handover_reports_no_unreported_gate() -> None:
    assert check.unreported_handover(stopping(Bench())) is None


def test_control_the_grant_reads_no_handover() -> None:
    bench = Bench()
    released(bench, generated.session_id())
    assert (check.unreported_handover(stopping(bench, signal=check.GRANT_SIGNAL)), bench.held.asked) == (None, False)


def test_control_an_ask_for_the_goal_reads_no_handover() -> None:
    bench = Bench()
    released(bench, generated.session_id())
    assert (check.unreported_handover(stopping(bench, goal_ask=True)), bench.held.asked) == (None, False)


def test_control_no_slot_record_owes_nothing() -> None:
    bench = Bench()
    bench.queue(generated.session_id())
    assert killed_owed(bench) is None


def test_control_a_killed_gate_with_no_running_session_owes_nothing() -> None:
    bench = Bench()
    killed(bench, generated.session_id())
    bench.peers.answer = []
    assert killed_owed(bench) is None


def test_control_a_killed_gate_with_no_session_id_owes_nothing() -> None:
    bench = Bench()
    killed(bench, generated.session_id())
    assert check.killed_gate_handover(None, bench.transcript, bench.slot, handovers=bench.handovers) is None


def test_must_read_the_queue_head_expiry_from_its_harness_setting() -> None:
    limit = float(generated.number())
    assert check.queue_head_expiry_in({env_names.HARNESS_QUEUE_HEAD_EXPIRY_SECONDS: str(limit)}) == limit


def test_control_a_zero_expiry_sets_none() -> None:
    assert check.queue_head_expiry_in({env_names.HARNESS_QUEUE_HEAD_EXPIRY_SECONDS: str(check.NO_EXPIRY)}) is None


def test_control_an_expiry_that_is_no_number_sets_none() -> None:
    assert check.queue_head_expiry_in({env_names.HARNESS_QUEUE_HEAD_EXPIRY_SECONDS: word()}) is None


def test_control_no_expiry_setting_sets_none() -> None:
    assert check.queue_head_expiry_in({}) is None
