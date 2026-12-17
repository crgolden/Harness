import types

from harness.hooks import stop_check as gate
from harness.testing import generated
from tests.hooks.test_gate_turn import Bench
from tests.words import word


def judged(bench: Bench, sessionless: bool = False) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        session_id=None if sessionless else bench.session,
        transcript_path=bench.transcript,
        decision=gate.Decision(turns=bench.turns()),
        adapters=None,
    )


def test_must_name_the_repo_of_an_open_gate_turn() -> None:
    bench = Bench()
    bench.queue(bench.entry())
    assert gate.open_gate_turn(judged(bench)) == bench.repo


def test_must_ask_the_open_turn_of_this_session_and_its_transcript() -> None:
    bench = Bench()
    bench.queue(bench.entry())
    gate.open_gate_turn(judged(bench))
    assert bench.ahead_asks == [(bench.transcript, bench.slot_root)]


def test_control_a_held_slot_opens_no_turn() -> None:
    bench = Bench()
    bench.queue(bench.entry())
    bench.slot_live = True
    assert gate.open_gate_turn(judged(bench)) is None


def test_control_this_sessions_own_launch_before_it_takes_the_slot_opens_no_turn() -> None:
    bench = Bench()
    bench.queue(bench.entry())
    bench.own_launch_live = True
    assert gate.open_gate_turn(judged(bench)) is None


def test_control_a_session_not_in_the_queue_opens_no_turn() -> None:
    bench = Bench()
    bench.queue(bench.entry(generated.session_id()))
    assert gate.open_gate_turn(judged(bench)) is None


def test_control_no_session_opens_no_turn_and_reads_nothing() -> None:
    bench = Bench()
    bench.queue(bench.entry())
    assert (gate.open_gate_turn(judged(bench, sessionless=True)), bench.held_asks) == (None, [])


def test_must_record_a_turn_read_that_raised_through_the_handed_turns() -> None:
    bench = Bench()
    bench.queue(bench.entry())
    bench.error = LookupError(word())
    assert (gate.open_gate_turn(judged(bench)), bench.errors) == (None, [bench.error])


def test_must_judge_every_token_but_the_grant_and_a_refusal_a_hand_off() -> None:
    assert gate.hands_off(word())


def test_control_the_grant_hands_nothing_off() -> None:
    assert not gate.hands_off(gate.GRANT_SIGNAL)


def test_control_a_stop_for_the_operators_queued_input_hands_nothing_off() -> None:
    assert not gate.hands_off(gate.QUEUED_INPUT_SIGNAL)


def test_control_a_refusal_hands_nothing_off() -> None:
    assert not gate.hands_off(gate.REFUSAL_PREFIX + word())


def test_control_no_signal_hands_nothing_off() -> None:
    assert not gate.hands_off(None)


def test_must_refuse_a_hand_off_naming_the_repo_whose_gate_turn_is_open() -> None:
    repo = word()
    refused = gate.gate_turn_refusal(types.SimpleNamespace(gate_turn_open=repo))
    assert refused == (gate.refused(gate.GATE_TURN_BLOCK, repo=repo), gate.GATE_TURN_TAG)


def test_must_list_the_gate_turn_refusal_under_its_phase_field() -> None:
    assert (gate.GATE_TURN_OPEN, gate.gate_turn_refusal) in gate.REFUSALS
