import json
import os
from datetime import UTC, datetime
from typing import Any

from harness.hooks import declaration_fields, transcript_scan
from harness.hooks import gate_cadence_check as gate
from harness.shared import claude_code_protocol, claude_temp, workspace_names
from harness.testing import generated
from tests import picks
from tests.hooks.cadence_bench import Bench, empty_scan, powershell_command, single_quoted
from tests.words import folder, word


def iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def run(command: str, state: str, at: str | None = None, output: str | None = None) -> dict[str, Any]:
    return {
        claude_code_protocol.BLOCK_ID: generated.hex_token(),
        claude_code_protocol.COMMAND: command,
        gate.STATE: state,
        claude_code_protocol.TIMESTAMP: at,
        gate.OUTPUT_FILE: output,
    }


def probe_of(path: str) -> str:
    return powershell_command(path, gate.ONLY_OPTION, single_quoted(word()))


def pending_now(command: str, now: float) -> dict[str, Any]:
    return run(command, declaration_fields.PENDING, iso(now))


def classified_a_gate(text: object) -> str:
    return gate.SCRIPT


def busy(bench: Bench, own: list[dict[str, Any]], now: float, probe: bool = False) -> object:
    transcript = bench.transcript()
    return gate.machine_busy(
        own, transcript, now, folder(word()), classified_a_gate, probe=probe, cadence=bench.cadence
    )


def test_must_read_a_gate_launch_given_only_as_a_probe() -> None:
    assert gate.is_probe_command(probe_of(folder(word(), workspace_names.GATE_PS1)))


def test_must_read_a_gate_launch_given_probe_as_a_probe() -> None:
    command = powershell_command(folder(word(), workspace_names.GATE_PS1), gate.PROBE_OPTION, single_quoted(word()))
    assert gate.is_probe_command(command)


def test_control_a_gate_launch_given_another_option_is_no_probe() -> None:
    command = powershell_command(
        folder(word(), workspace_names.GATE_PS1), gate.ONLY_OPTION + word(), single_quoted(word())
    )
    assert not gate.is_probe_command(command)


def test_control_another_script_given_only_is_no_probe() -> None:
    assert not gate.is_probe_command(probe_of(folder(word(), generated.file_name(workspace_names.POWERSHELL_SUFFIX))))


def test_control_no_command_is_no_probe() -> None:
    assert not gate.is_probe_command(None)


def test_must_read_a_bare_gate_launch_as_a_full_launch() -> None:
    assert gate.is_full_gate_launch(powershell_command(folder(word(), workspace_names.GATE_PS1)))


def test_control_a_probe_is_no_full_launch() -> None:
    assert not gate.is_full_gate_launch(probe_of(folder(word(), workspace_names.GATE_PS1)))


def test_control_another_script_is_no_full_launch() -> None:
    assert not gate.is_full_gate_launch(
        powershell_command(folder(word(), generated.file_name(workspace_names.POWERSHELL_SUFFIX)))
    )


def test_must_count_a_pending_foreground_call_within_the_limit_live() -> None:
    now = generated.number()
    pending = run(word(), declaration_fields.PENDING, iso(now - gate.FOREGROUND_LIMIT_SECONDS))
    assert gate.is_live(pending, now, cadence=Bench().cadence)


def test_control_a_pending_foreground_call_past_the_limit_is_over() -> None:
    now = gate.FOREGROUND_LIMIT_SECONDS + generated.number()
    over = generated.positive_below(now - gate.FOREGROUND_LIMIT_SECONDS)
    pending = run(word(), declaration_fields.PENDING, iso(now - gate.FOREGROUND_LIMIT_SECONDS - over))
    assert not gate.is_live(pending, now, cadence=Bench().cadence)


def test_control_a_pending_call_with_no_readable_launch_time_is_over() -> None:
    assert not gate.is_live(
        run(word(), declaration_fields.PENDING, word()), generated.number(), cadence=Bench().cadence
    )


def test_must_count_a_peers_pending_call_live_only_where_its_session_folder_is() -> None:
    bench = Bench()
    now = generated.number()
    session = folder(word(), word())
    bench.files.make_dirs(session)
    assert gate.is_live(pending_now(word(), now), now, session, cadence=bench.cadence)


def test_control_a_peers_pending_call_from_another_machine_is_not_live_here() -> None:
    now = generated.number()
    assert not gate.is_live(pending_now(word(), now), now, folder(word(), word()), cadence=Bench().cadence)


def test_must_count_a_background_task_whose_output_is_fresh_live() -> None:
    bench = Bench()
    now = generated.number()
    output = folder(word(), word())
    bench.files.write_text(output, word())
    bench.files.stamps[os.path.normpath(output)] = now - gate.BACKGROUND_STALE_SECONDS
    assert gate.is_live(run(word(), gate.BACKGROUND, output=output), now, cadence=bench.cadence)


def test_control_a_background_task_whose_output_went_stale_is_over() -> None:
    bench = Bench()
    now = generated.number()
    output = folder(word(), word())
    bench.files.write_text(output, word())
    bench.files.stamps[os.path.normpath(output)] = now - gate.BACKGROUND_STALE_SECONDS - generated.number()
    assert not gate.is_live(run(word(), gate.BACKGROUND, output=output), now, cadence=bench.cadence)


def test_control_a_background_task_with_no_local_output_file_is_not_live_here() -> None:
    background = run(word(), gate.BACKGROUND, output=folder(word(), word()))
    assert not gate.is_live(background, generated.number(), cadence=Bench().cadence)


def test_control_a_background_task_naming_no_output_is_not_live() -> None:
    assert not gate.is_live(run(word(), gate.BACKGROUND), generated.number(), cadence=Bench().cadence)


def test_control_a_finished_run_is_not_live() -> None:
    now = generated.number()
    assert not gate.is_live(run(word(), gate.FINISHED, iso(now)), now, cadence=Bench().cadence)


def test_must_match_the_call_being_judged_by_its_id() -> None:
    command = word()
    judged = run(command, gate.FINISHED)
    gates = [judged, run(command, declaration_fields.PENDING, iso(generated.number()))]
    assert (
        gate.current_call_id(gates, command, judged[claude_code_protocol.BLOCK_ID])
        == judged[claude_code_protocol.BLOCK_ID]
    )


def test_must_match_the_call_being_judged_without_an_id_by_its_newest_pending_launch() -> None:
    command = word()
    first = generated.number()
    newest = run(command, declaration_fields.PENDING, iso(first + generated.number()))
    gates = [newest, run(command, declaration_fields.PENDING, iso(first))]
    assert gate.current_call_id(gates, command, None) == newest[claude_code_protocol.BLOCK_ID]


def test_must_rank_a_timed_pending_launch_above_an_untimed_one() -> None:
    command = word()
    timed = run(command, declaration_fields.PENDING, iso(generated.number()))
    gates = [run(command, declaration_fields.PENDING), timed]
    assert gate.current_call_id(gates, command, None) == timed[claude_code_protocol.BLOCK_ID]


def test_control_a_finished_launch_of_the_command_is_not_the_call_being_judged() -> None:
    command = word()
    assert gate.current_call_id([run(command, gate.FINISHED, iso(generated.number()))], command, None) is None


def test_control_a_pending_launch_of_another_command_is_not_the_call_being_judged() -> None:
    assert (
        gate.current_call_id([run(word(), declaration_fields.PENDING, iso(generated.number()))], word(), None) is None
    )


def test_must_keep_this_sessions_gate_on_the_probed_checkout_as_freezing_it() -> None:
    bench = Bench()
    command, checkout = bench.workspace_gate(generated.repo_name())
    same = {claude_code_protocol.COMMAND: command}
    assert gate.gates_freezing_checkout([same], checkout, bench.workspace, cadence=bench.cadence) == [same]


def test_control_this_sessions_gate_on_another_checkout_freezes_nothing_probed() -> None:
    bench = Bench()
    checkout = bench.workspace_gate(generated.repo_name()).checkout
    other = bench.workspace_gate(generated.repo_name()).command
    assert (
        gate.gates_freezing_checkout(
            [{claude_code_protocol.COMMAND: other}], checkout, bench.workspace, cadence=bench.cadence
        )
        == []
    )


def test_must_keep_a_run_whose_checkout_cannot_be_read_as_freezing_it() -> None:
    bench = Bench()
    checkout = bench.workspace_gate(generated.repo_name()).checkout
    unreadable = {
        claude_code_protocol.COMMAND: powershell_command(
            folder(word(), generated.file_name(workspace_names.POWERSHELL_SUFFIX))
        )
    }
    assert gate.gates_freezing_checkout([unreadable], checkout, bench.workspace, cadence=bench.cadence) == [unreadable]


def test_must_refuse_a_gate_while_this_sessions_own_run_is_live_naming_the_newest() -> None:
    bench = Bench()
    now = generated.number()
    own = [pending_now(word(), now), pending_now(word(), now)]
    assert busy(bench, own, now) == (
        gate.DENY,
        gate.GATE_PROTOCOL_HEAD + gate.IN_FLIGHT_REASON.format(command=picks.last(own)[claude_code_protocol.COMMAND]),
    )


def test_must_refuse_a_probe_beside_this_sessions_own_live_full_gate() -> None:
    bench = Bench()
    now = generated.number()
    own = [pending_now(bench.gate_command(), now)]
    assert busy(bench, own, now, probe=True) == (
        gate.DENY,
        gate.GATE_PROTOCOL_HEAD + gate.IN_FLIGHT_REASON.format(command=picks.first(own)[claude_code_protocol.COMMAND]),
    )


def test_control_a_probe_beside_this_sessions_own_live_probe_is_let_through_to_the_probe_lock() -> None:
    bench = Bench()
    now = generated.number()
    assert busy(bench, [pending_now(probe_of(folder(word(), workspace_names.GATE_PS1)), now)], now, probe=True) is None


def test_must_refuse_a_full_gate_beside_this_sessions_own_live_probe() -> None:
    bench = Bench()
    now = generated.number()
    own = [pending_now(probe_of(folder(word(), workspace_names.GATE_PS1)), now)]
    assert busy(bench, own, now) == (
        gate.DENY,
        gate.GATE_PROTOCOL_HEAD + gate.IN_FLIGHT_REASON.format(command=picks.first(own)[claude_code_protocol.COMMAND]),
    )


def test_control_a_finished_own_run_holds_nothing() -> None:
    bench = Bench()
    now = generated.number()
    assert busy(bench, [run(word(), gate.FINISHED, iso(now))], now) is None


def test_must_refuse_a_gate_while_the_slot_is_held_naming_its_holder() -> None:
    bench = Bench()
    bench.hold_slot()
    holder = {
        claude_temp.GATE_SLOT_OWNER: word(),
        gate.SLOT_PID: generated.number(),
        claude_temp.GATE_SLOT_ACQUIRED_AT: word(),
    }
    bench.files.write_text(os.path.join(bench.slot, claude_temp.GATE_SLOT_RECORD), json.dumps(holder))
    reason = gate.GATE_PROTOCOL_HEAD + gate.SLOT_REASON.format(
        owner=holder[claude_temp.GATE_SLOT_OWNER],
        pid=holder[gate.SLOT_PID],
        since=holder[claude_temp.GATE_SLOT_ACQUIRED_AT],
    )
    assert busy(bench, [], generated.number()) == (gate.DENY, reason)


def test_must_refuse_a_gate_on_a_held_slot_that_left_no_record() -> None:
    bench = Bench()
    bench.hold_slot()
    holder = gate.UNRECORDED_HOLDER
    reason = gate.GATE_PROTOCOL_HEAD + gate.SLOT_REASON.format(
        owner=holder[claude_temp.GATE_SLOT_OWNER],
        pid=holder[gate.SLOT_PID],
        since=holder[claude_temp.GATE_SLOT_ACQUIRED_AT],
    )
    assert busy(bench, [], generated.number()) == (gate.DENY, reason)


def test_control_a_probe_waits_on_no_held_slot() -> None:
    bench = Bench()
    bench.hold_slot()
    assert busy(bench, [], generated.number(), probe=True) is None


def test_control_a_gate_on_a_free_machine_waits_on_nothing() -> None:
    assert busy(Bench(), [], generated.number()) is None


class Peers:
    def __init__(self, bench: Bench, now: float) -> None:
        self.bench, self.now = bench, now
        root = folder(word())
        self.temp_root = folder(word())
        self.own = os.path.join(root, word(), generated.session_id() + claude_code_protocol.TRANSCRIPT_SUFFIX)
        self.peer = os.path.join(root, word(), generated.session_id() + claude_code_protocol.TRANSCRIPT_SUFFIX)
        bench.files.write_bytes(self.own, b"")
        bench.files.write_bytes(self.peer, b"")
        bench.files.stamps[os.path.normpath(self.peer)] = now
        bench.scans[self.own] = empty_scan()
        bench.scans[self.peer] = empty_scan()

    def launched(self, command: str) -> str:
        call = generated.hex_token()
        launch = {
            claude_code_protocol.BLOCK_ID: call,
            claude_code_protocol.COMMAND: command,
            claude_code_protocol.TIMESTAMP: iso(self.now),
        }
        self.bench.scans[self.peer][transcript_scan.GATES][call] = launch
        self.bench.files.make_dirs(gate.session_temp_dir(self.peer, self.temp_root))
        return call

    def judged(self) -> object:
        return gate.machine_busy([], self.own, self.now, self.temp_root, classified_a_gate, cadence=self.bench.cadence)


def test_must_refuse_a_gate_while_a_peer_on_this_machine_runs_one() -> None:
    bench = Bench()
    peers = Peers(bench, generated.number())
    command = bench.gate_command()
    peers.launched(command)
    assert peers.judged() == (
        gate.DENY,
        gate.GATE_PROTOCOL_HEAD + gate.PEER_REASON.format(command=command, transcript=peers.peer),
    )


def test_control_a_peers_probe_is_no_gate_to_wait_on() -> None:
    bench = Bench()
    peers = Peers(bench, generated.number())
    peers.launched(probe_of(folder(word(), workspace_names.GATE_PS1)))
    assert peers.judged() is None


def test_control_a_peer_launch_this_sessions_own_transcript_holds_is_its_own() -> None:
    bench = Bench()
    peers = Peers(bench, generated.number())
    call = peers.launched(bench.gate_command())
    bench.scans[peers.own][transcript_scan.GATES][call] = {
        claude_code_protocol.BLOCK_ID: call,
        claude_code_protocol.COMMAND: word(),
    }
    assert peers.judged() is None


def test_control_a_peer_transcript_older_than_the_peer_window_is_not_read() -> None:
    bench = Bench()
    now = generated.number()
    peers = Peers(bench, now)
    peers.launched(bench.gate_command())
    bench.files.stamps[os.path.normpath(peers.peer)] = now - gate.PEER_WINDOW_SECONDS - generated.number()
    assert peers.judged() is None


def test_control_a_peer_gate_from_another_machine_holds_nothing_here() -> None:
    bench = Bench()
    peers = Peers(bench, generated.number())
    peers.launched(bench.gate_command())
    peers.temp_root = folder(word())
    assert peers.judged() is None


def test_control_a_peer_gate_in_a_slot_free_step_holds_nothing() -> None:
    bench = Bench()
    peers = Peers(bench, generated.number())
    command, checkout = bench.workspace_gate(generated.repo_name())
    peers.launched(command)
    bench.record(checkout, {gate.VERDICT: gate.RUNNING, gate.SLOTRELEASED: True})
    assert peers.judged() is None
