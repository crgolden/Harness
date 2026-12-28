import json
import os
from datetime import UTC, datetime
from typing import Any

from harness.hooks import command_history, declaration_fields
from harness.hooks import gate_cadence_check as check
from harness.shared import claude_temp, workspace_names
from harness.testing import generated
from harness.transcripts import session
from tests import picks
from tests.hooks.cadence_bench import Bench, empty_scan, launched, powershell_command, single_quoted
from tests.transcripts import transcript_fixtures
from tests.words import folder, word


def iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def run(command: str, state: str, at: str | None = None, output: str | None = None) -> dict[str, Any]:
    return {**launched(generated.hex_token(), command, at), check.STATE: state, check.OUTPUT_FILE: output}


def probe_of(path: str) -> str:
    return powershell_command(path, check.ONLY_OPTION, single_quoted(word()))


def pending_now(command: str, now: float) -> dict[str, Any]:
    return run(command, declaration_fields.PENDING, iso(now))


def classified_a_gate(text: object) -> str:
    return check.SCRIPT


def busy(bench: Bench, own: list[dict[str, Any]], now: float, probe: bool = False) -> object:
    transcript = bench.transcript()
    return check.machine_busy(
        own, transcript, now, folder(word()), classified_a_gate, probe=probe, cadence=bench.cadence
    )


def test_must_read_a_gate_launch_given_only_as_a_probe() -> None:
    assert check.is_probe_command(probe_of(folder(word(), workspace_names.GATE_PS1)))


def test_must_read_a_gate_launch_given_probe_as_a_probe() -> None:
    command = powershell_command(folder(word(), workspace_names.GATE_PS1), check.PROBE_OPTION, single_quoted(word()))
    assert check.is_probe_command(command)


def test_control_a_gate_launch_given_another_option_is_no_probe() -> None:
    command = powershell_command(
        folder(word(), workspace_names.GATE_PS1), check.ONLY_OPTION + word(), single_quoted(word())
    )
    assert not check.is_probe_command(command)


def test_control_another_script_given_only_is_no_probe() -> None:
    assert not check.is_probe_command(probe_of(folder(word(), generated.file_name(workspace_names.POWERSHELL_SUFFIX))))


def test_control_no_command_is_no_probe() -> None:
    assert not check.is_probe_command(None)


def test_must_read_a_bare_gate_launch_as_a_full_launch() -> None:
    assert check.is_full_gate_launch(powershell_command(folder(word(), workspace_names.GATE_PS1)))


def test_control_a_probe_is_no_full_launch() -> None:
    assert not check.is_full_gate_launch(probe_of(folder(word(), workspace_names.GATE_PS1)))


def test_control_another_script_is_no_full_launch() -> None:
    assert not check.is_full_gate_launch(
        powershell_command(folder(word(), generated.file_name(workspace_names.POWERSHELL_SUFFIX)))
    )


def test_must_count_a_pending_foreground_call_within_the_limit_live() -> None:
    now = generated.number()
    pending = run(word(), declaration_fields.PENDING, iso(now - check.FOREGROUND_LIMIT_SECONDS))
    assert check.is_live(pending, now, cadence=Bench().cadence)


def test_control_a_pending_foreground_call_past_the_limit_is_over() -> None:
    now = check.FOREGROUND_LIMIT_SECONDS + generated.number()
    over = generated.positive_below(now - check.FOREGROUND_LIMIT_SECONDS)
    pending = run(word(), declaration_fields.PENDING, iso(now - check.FOREGROUND_LIMIT_SECONDS - over))
    assert not check.is_live(pending, now, cadence=Bench().cadence)


def test_control_a_pending_call_with_no_readable_launch_time_is_over() -> None:
    assert not check.is_live(
        run(word(), declaration_fields.PENDING, word()), generated.number(), cadence=Bench().cadence
    )


def test_must_count_a_peers_pending_call_live_only_where_its_session_folder_is() -> None:
    bench = Bench()
    now = generated.number()
    session_folder = folder(word(), word())
    bench.files.make_dirs(session_folder)
    assert check.is_live(pending_now(word(), now), now, session_folder, cadence=bench.cadence)


def test_control_a_peers_pending_call_from_another_machine_is_not_live_here() -> None:
    now = generated.number()
    assert not check.is_live(pending_now(word(), now), now, folder(word(), word()), cadence=Bench().cadence)


def test_must_count_a_background_task_whose_output_is_fresh_live() -> None:
    bench = Bench()
    now = generated.number()
    output = folder(word(), word())
    bench.files.write_text(output, word())
    bench.files.stamps[os.path.normpath(output)] = now - check.BACKGROUND_STALE_SECONDS
    assert check.is_live(run(word(), check.BACKGROUND, output=output), now, cadence=bench.cadence)


def test_control_a_background_task_whose_output_went_stale_is_over() -> None:
    bench = Bench()
    now = generated.number()
    output = folder(word(), word())
    bench.files.write_text(output, word())
    bench.files.stamps[os.path.normpath(output)] = now - check.BACKGROUND_STALE_SECONDS - generated.number()
    assert not check.is_live(run(word(), check.BACKGROUND, output=output), now, cadence=bench.cadence)


def test_control_a_background_task_with_no_local_output_file_is_not_live_here() -> None:
    background = run(word(), check.BACKGROUND, output=folder(word(), word()))
    assert not check.is_live(background, generated.number(), cadence=Bench().cadence)


def test_control_a_background_task_naming_no_output_is_not_live() -> None:
    assert not check.is_live(run(word(), check.BACKGROUND), generated.number(), cadence=Bench().cadence)


def test_control_a_finished_run_is_not_live() -> None:
    now = generated.number()
    assert not check.is_live(run(word(), check.FINISHED, iso(now)), now, cadence=Bench().cadence)


def test_must_match_the_call_being_judged_by_its_id() -> None:
    command = word()
    judged = run(command, check.FINISHED)
    gates = [judged, run(command, declaration_fields.PENDING, iso(generated.number()))]
    assert check.current_call_id(gates, command, judged[command_history.GATE_ID]) == judged[command_history.GATE_ID]


def test_must_match_the_call_being_judged_without_an_id_by_its_newest_pending_launch() -> None:
    command = word()
    first = generated.number()
    newest = run(command, declaration_fields.PENDING, iso(first + generated.number()))
    gates = [newest, run(command, declaration_fields.PENDING, iso(first))]
    assert check.current_call_id(gates, command, None) == newest[command_history.GATE_ID]


def test_must_rank_a_timed_pending_launch_above_an_untimed_one() -> None:
    command = word()
    timed = run(command, declaration_fields.PENDING, iso(generated.number()))
    gates = [run(command, declaration_fields.PENDING), timed]
    assert check.current_call_id(gates, command, None) == timed[command_history.GATE_ID]


def test_control_a_finished_launch_of_the_command_is_not_the_call_being_judged() -> None:
    command = word()
    assert check.current_call_id([run(command, check.FINISHED, iso(generated.number()))], command, None) is None


def test_control_a_pending_launch_of_another_command_is_not_the_call_being_judged() -> None:
    assert (
        check.current_call_id([run(word(), declaration_fields.PENDING, iso(generated.number()))], word(), None) is None
    )


def test_must_keep_this_sessions_gate_on_the_probed_checkout_as_freezing_it() -> None:
    bench = Bench()
    command, checkout = bench.workspace_gate(generated.repo_name())
    same = {command_history.GATE_COMMAND: command}
    assert check.gates_freezing_checkout([same], checkout, bench.workspace, cadence=bench.cadence) == [same]


def test_control_this_sessions_gate_on_another_checkout_freezes_nothing_probed() -> None:
    bench = Bench()
    checkout = bench.workspace_gate(generated.repo_name()).checkout
    other = bench.workspace_gate(generated.repo_name()).command
    assert (
        check.gates_freezing_checkout(
            [{command_history.GATE_COMMAND: other}], checkout, bench.workspace, cadence=bench.cadence
        )
        == []
    )


def test_must_keep_a_run_whose_checkout_cannot_be_read_as_freezing_it() -> None:
    bench = Bench()
    checkout = bench.workspace_gate(generated.repo_name()).checkout
    unreadable = {
        command_history.GATE_COMMAND: powershell_command(
            folder(word(), generated.file_name(workspace_names.POWERSHELL_SUFFIX))
        )
    }
    assert check.gates_freezing_checkout([unreadable], checkout, bench.workspace, cadence=bench.cadence) == [unreadable]


def test_must_refuse_a_gate_while_this_sessions_own_run_is_live_naming_the_newest() -> None:
    bench = Bench()
    now = generated.number()
    own = [pending_now(word(), now), pending_now(word(), now)]
    assert busy(bench, own, now) == (
        check.DENY,
        check.GATE_PROTOCOL_HEAD + check.IN_FLIGHT_REASON.format(command=picks.last(own)[command_history.GATE_COMMAND]),
    )


def test_must_refuse_a_probe_beside_this_sessions_own_live_full_gate() -> None:
    bench = Bench()
    now = generated.number()
    own = [pending_now(bench.gate_command(), now)]
    assert busy(bench, own, now, probe=True) == (
        check.DENY,
        check.GATE_PROTOCOL_HEAD
        + check.IN_FLIGHT_REASON.format(command=picks.first(own)[command_history.GATE_COMMAND]),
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
        check.DENY,
        check.GATE_PROTOCOL_HEAD
        + check.IN_FLIGHT_REASON.format(command=picks.first(own)[command_history.GATE_COMMAND]),
    )


def test_control_a_finished_own_run_holds_nothing() -> None:
    bench = Bench()
    now = generated.number()
    assert busy(bench, [run(word(), check.FINISHED, iso(now))], now) is None


def test_must_refuse_a_gate_while_the_slot_is_held_naming_its_holder() -> None:
    bench = Bench()
    bench.hold_slot()
    holder = {
        claude_temp.GATE_SLOT_OWNER: word(),
        check.SLOT_PID: generated.number(),
        claude_temp.GATE_SLOT_ACQUIRED_AT: word(),
    }
    bench.files.write_text(os.path.join(bench.slot, claude_temp.GATE_SLOT_RECORD), json.dumps(holder))
    reason = check.GATE_PROTOCOL_HEAD + check.SLOT_REASON.format(
        owner=holder[claude_temp.GATE_SLOT_OWNER],
        pid=holder[check.SLOT_PID],
        since=holder[claude_temp.GATE_SLOT_ACQUIRED_AT],
    )
    assert busy(bench, [], generated.number()) == (check.DENY, reason)


def test_must_refuse_a_gate_on_a_held_slot_that_left_no_record() -> None:
    bench = Bench()
    bench.hold_slot()
    holder = check.UNRECORDED_HOLDER
    reason = check.GATE_PROTOCOL_HEAD + check.SLOT_REASON.format(
        owner=holder[claude_temp.GATE_SLOT_OWNER],
        pid=holder[check.SLOT_PID],
        since=holder[claude_temp.GATE_SLOT_ACQUIRED_AT],
    )
    assert busy(bench, [], generated.number()) == (check.DENY, reason)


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
        self.own = transcript_fixtures.placed(os.path.join(root, word()), generated.session_id())
        self.peer_id = generated.session_id()
        self.peer = transcript_fixtures.placed(os.path.join(root, word()), self.peer_id)
        transcript_fixtures.write_bytes(bench.files, self.own, b"")
        transcript_fixtures.stamp(bench.files, transcript_fixtures.write_bytes(bench.files, self.peer, b""), now)
        bench.scans[self.own] = empty_scan()
        bench.scans[self.peer] = empty_scan()

    def launched(self, command: str) -> str:
        call = generated.hex_token()
        self.bench.scans[self.peer][command_history.GATES][call] = launched(call, command, iso(self.now))
        self.bench.files.make_dirs(session.temp_folder(self.peer, self.temp_root))
        return call

    def judged(self) -> object:
        return check.machine_busy([], self.own, self.now, self.temp_root, classified_a_gate, cadence=self.bench.cadence)


def test_must_refuse_a_gate_while_a_peer_on_this_machine_runs_one() -> None:
    bench = Bench()
    peers = Peers(bench, generated.number())
    command = bench.gate_command()
    peers.launched(command)
    assert peers.judged() == (
        check.DENY,
        check.GATE_PROTOCOL_HEAD + check.PEER_REASON.format(command=command, session=peers.peer_id),
    )


def test_must_ask_this_sessions_own_launches_only_about_a_live_peer_gate() -> None:
    bench = Bench()
    peers = Peers(bench, generated.number())
    call = peers.launched(bench.gate_command())
    peers.judged()
    assert bench.launch_asks == [{call}]


def test_control_a_peer_running_no_live_gate_asks_nothing_of_this_sessions_own_launches() -> None:
    bench = Bench()
    peers = Peers(bench, generated.number())
    peers.launched(probe_of(folder(word(), workspace_names.GATE_PS1)))
    peers.judged()
    assert bench.launch_asks == []


def test_control_a_peers_probe_is_no_gate_to_wait_on() -> None:
    bench = Bench()
    peers = Peers(bench, generated.number())
    peers.launched(probe_of(folder(word(), workspace_names.GATE_PS1)))
    assert peers.judged() is None


def test_control_a_peer_launch_this_sessions_own_transcript_holds_is_its_own() -> None:
    bench = Bench()
    peers = Peers(bench, generated.number())
    call = peers.launched(bench.gate_command())
    bench.scans[peers.own][command_history.GATES][call] = launched(call, word())
    assert peers.judged() is None


def test_control_a_peer_transcript_older_than_the_peer_window_is_not_read() -> None:
    bench = Bench()
    now = generated.number()
    peers = Peers(bench, now)
    peers.launched(bench.gate_command())
    transcript_fixtures.stamp(bench.files, peers.peer, now - check.PEER_WINDOW_SECONDS - generated.number())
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
    bench.record(checkout, {check.VERDICT: check.RUNNING, check.SLOTRELEASED: True})
    assert peers.judged() is None
