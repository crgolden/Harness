import dataclasses
import types
from typing import Any

from harness.hooks import stop_check as gate
from harness.testing import generated
from tests import picks
from tests.fakes import bound, fake_adapters, narrowed
from tests.words import folder, line, word


class Recorder:
    def __init__(self, answer: Any, log: list[Recorder]) -> None:
        self.answer = answer
        self.log = log
        self.asked: list[tuple[Any, ...]] = []
        self.handed: list[dict[str, Any]] = []

    def __call__(self, *arguments: Any, **bundles: Any) -> Any:
        self.asked.append(arguments)
        self.handed.append(bundles)
        self.log.append(self)
        return self.answer


def checks(**answers: Any) -> tuple[gate.Allows, list[Recorder]]:
    log: list[Recorder] = []
    fields = dataclasses.fields(gate.Allows)
    return gate.Allows(**{field.name: Recorder(answers.get(field.name), log) for field in fields}), log


def stop(text: str | None, queued_open: list[tuple[str, str]], gate_workspace: str | None, decision: Any = None) -> Any:
    return types.SimpleNamespace(
        decision=gate.Decision() if decision is None else decision,
        facts={
            gate.ASSISTANT_TEXT: text,
            gate.LAST_USER_TEXT: line(word(), word()),
            gate.TOOL_CALLS: generated.number(),
            gate.MESSAGED: [word()],
            gate.MESSAGED_TO: [word()],
        },
        transcript_path=folder(word()),
        temp_root=folder(word()),
        gate_workspace=gate_workspace,
        state_root=folder(word()),
        session_id=generated.session_id(),
        workspace=folder(word()),
        queued_open=queued_open,
        slot_directory=folder(word()),
        worktrees=folder(word()),
        adapters=fake_adapters(),
    )


def spoken() -> Any:
    return stop(line(word(), word()), [], folder(word()))


def test_must_allow_a_stop_with_no_text_before_asking_any_check() -> None:
    allows, log = checks()
    assert (gate.allow_signal(stop(None, [], folder(word())), allows), log) == (gate.NO_TEXT_SIGNAL, [])


def test_must_allow_the_operators_grant_read_from_their_own_words() -> None:
    v, (allows, _) = spoken(), checks(operator_granted_stop=True)
    assert gate.allow_signal(v, allows) == gate.GRANT_SIGNAL
    assert narrowed(allows.operator_granted_stop, Recorder).asked == [(v.facts[gate.LAST_USER_TEXT],)]


def test_must_allow_input_the_operator_queued_under_its_own_signal_never_the_grant() -> None:
    v, (allows, _) = spoken(), checks(operator_input_queued=True)
    assert gate.allow_signal(v, allows) == gate.QUEUED_INPUT_SIGNAL
    assert narrowed(allows.operator_input_queued, Recorder).asked == [(v.transcript_path,)]


def test_must_report_the_grant_when_the_operator_both_granted_and_queued_input() -> None:
    v, (allows, _) = spoken(), checks(operator_granted_stop=True, operator_input_queued=True)
    assert gate.allow_signal(v, allows) == gate.GRANT_SIGNAL


def test_must_ask_no_later_check_once_an_earlier_one_holds() -> None:
    allows, log = checks(operator_granted_stop=True)
    gate.allow_signal(spoken(), allows)
    assert log == [allows.operator_granted_stop]


def test_must_name_what_the_impossible_check_found() -> None:
    found = word()
    v, (allows, _) = spoken(), checks(continuing_is_impossible=found)
    assert gate.allow_signal(v, allows) == gate.ALLOW_PREFIX + found
    assert narrowed(allows.continuing_is_impossible, Recorder).asked == [(v.facts[gate.ASSISTANT_TEXT],)]


def test_must_allow_complete_work_judged_by_its_text_and_tool_calls() -> None:
    v, (allows, _) = spoken(), checks(work_is_complete=True)
    assert gate.allow_signal(v, allows) == gate.WORK_COMPLETE_SIGNAL
    assert narrowed(allows.work_is_complete, Recorder).asked == [
        (v.facts[gate.ASSISTANT_TEXT], v.facts[gate.TOOL_CALLS])
    ]


def test_must_allow_a_queued_gate_asked_with_every_place_it_reads() -> None:
    v, (allows, _) = spoken(), checks(queued_for_a_gate=True)
    assert gate.allow_signal(v, allows) == gate.QUEUED_GATE_SIGNAL
    assert narrowed(allows.queued_for_a_gate, Recorder).asked == [
        (
            v.facts[gate.ASSISTANT_TEXT],
            v.facts[gate.MESSAGED],
            v.transcript_path,
            v.temp_root,
            v.gate_workspace,
            v.facts[gate.MESSAGED_TO],
            v.slot_directory,
            v.worktrees,
        )
    ]


def test_must_allow_a_queued_peer_wait() -> None:
    v, (allows, _) = spoken(), checks(queued_on_peer_waits=True)
    assert gate.allow_signal(v, allows) == gate.QUEUED_PEER_SIGNAL
    assert narrowed(allows.queued_on_peer_waits, Recorder).asked == [
        (v.facts[gate.ASSISTANT_TEXT], v.transcript_path, v.gate_workspace)
    ]


def test_control_an_open_item_asks_neither_queued_path() -> None:
    allows, _ = checks(queued_for_a_gate=True, queued_on_peer_waits=True)
    v = stop(line(word(), word()), [(word(), word())], folder(word()))
    assert gate.allow_signal(v, allows) is None
    assert (
        narrowed(allows.queued_for_a_gate, Recorder).asked,
        narrowed(allows.queued_on_peer_waits, Recorder).asked,
    ) == ([], [])


def test_must_allow_a_wait_on_the_sessions_own_gate() -> None:
    v, (allows, _) = spoken(), checks(waiting_on_own_gate=True)
    assert gate.allow_signal(v, allows) == gate.OWN_GATE_SIGNAL
    assert narrowed(allows.waiting_on_own_gate, Recorder).asked == [
        (v.facts[gate.ASSISTANT_TEXT], v.transcript_path, v.temp_root, v.gate_workspace, v.slot_directory)
    ]


def test_must_allow_an_idle_master() -> None:
    v, (allows, _) = spoken(), checks(master_idle=True)
    assert gate.allow_signal(v, allows) == gate.MASTER_IDLE_SIGNAL
    assert narrowed(allows.master_idle, Recorder).asked == [
        (v.facts[gate.ASSISTANT_TEXT], v.transcript_path, v.gate_workspace)
    ]


def test_must_allow_a_masters_wake_judged_by_its_messages() -> None:
    v, (allows, _) = spoken(), checks(master_wake_sent=True)
    assert gate.allow_signal(v, allows) == gate.MASTER_WAKE_SIGNAL
    assert narrowed(allows.master_wake_sent, Recorder).asked == [(v.facts[gate.MESSAGED],)]


def test_must_allow_a_poke_judged_by_its_messages() -> None:
    v, (allows, _) = spoken(), checks(poke_sent=True)
    assert gate.allow_signal(v, allows) == gate.POKE_SIGNAL
    assert narrowed(allows.poke_sent, Recorder).asked == [(v.facts[gate.MESSAGED],)]


def test_must_allow_a_bugged_claim_its_review_finds_no_problem_with() -> None:
    v, (allows, _) = spoken(), checks(bugged_claims=[word()])
    assert gate.allow_signal(v, allows) == gate.BUGGED_SIGNAL
    assert narrowed(allows.bugged_problem, Recorder).asked == [
        (v.facts[gate.ASSISTANT_TEXT], v.transcript_path, v.state_root, v.session_id, v.gate_workspace)
    ]


def test_must_review_a_bugged_claim_against_the_workspace_with_no_gate_workspace() -> None:
    v, (allows, _) = stop(line(word(), word()), [], None), checks(bugged_claims=[word()])
    gate.allow_signal(v, allows)
    assert picks.last(picks.first(narrowed(allows.bugged_problem, Recorder).asked)) == v.workspace


def test_control_a_bugged_claim_its_review_refuses_earns_nothing() -> None:
    allows, _ = checks(bugged_claims=[word()], bugged_problem=word())
    assert gate.allow_signal(spoken(), allows) is None


def test_control_no_bugged_claim_asks_no_review() -> None:
    allows, _ = checks()
    gate.allow_signal(spoken(), allows)
    assert narrowed(allows.bugged_problem, Recorder).asked == []


def test_control_nothing_holding_earns_no_signal() -> None:
    allows, log = checks()
    assert gate.allow_signal(spoken(), allows) is None
    asked = {getattr(allows, field.name) for field in dataclasses.fields(gate.Allows)}
    assert set(log) == asked - {allows.bugged_problem}


def test_must_ask_the_decisions_checks_when_none_are_handed_in() -> None:
    allows, _ = checks(operator_granted_stop=True)
    v = stop(line(word(), word()), [], folder(word()), gate.Decision(allows=allows))
    assert gate.allow_signal(v) == gate.GRANT_SIGNAL


def test_must_hand_the_queued_gate_check_the_decisions_queues() -> None:
    queues, (allows, _) = gate.process_queues(fake_adapters()), checks(queued_for_a_gate=True)
    gate.allow_signal(stop(line(word(), word()), [], folder(word()), gate.Decision(queues=queues)), allows)
    assert narrowed(allows.queued_for_a_gate, Recorder).handed == [dict(queues=queues)]


def test_must_hand_the_own_gate_check_the_decisions_waits() -> None:
    waits, (allows, _) = gate.process_waits(fake_adapters()), checks(waiting_on_own_gate=True)
    gate.allow_signal(stop(line(word(), word()), [], folder(word()), gate.Decision(waits=waits)), allows)
    assert narrowed(allows.waiting_on_own_gate, Recorder).handed == [dict(waits=waits)]


def test_must_hand_the_queued_gate_check_the_stops_adapters_when_the_decision_holds_no_queues() -> None:
    allows, _ = checks(queued_for_a_gate=True)
    v = stop(line(word(), word()), [], folder(word()))
    gate.allow_signal(v, allows)
    assert narrowed(allows.queued_for_a_gate, Recorder).handed == [dict(queues=v.adapters)]


def test_must_hand_the_own_gate_check_the_stops_adapters_when_the_decision_holds_no_waits() -> None:
    allows, _ = checks(waiting_on_own_gate=True)
    v = stop(line(word(), word()), [], folder(word()))
    gate.allow_signal(v, allows)
    assert narrowed(allows.waiting_on_own_gate, Recorder).handed == [dict(waits=v.adapters)]


def test_must_ask_the_live_checks_this_module_holds_when_called() -> None:
    allows = gate.process_allows(fake_adapters())
    unbound = (
        allows.operator_granted_stop,
        allows.continuing_is_impossible,
        allows.work_is_complete,
        allows.bugged_claims,
    )
    assert unbound == (
        gate.operator_granted_stop,
        gate.continuing_is_impossible,
        gate.work_is_complete,
        gate.bugged_claims,
    )


def test_must_bind_the_handed_environment_to_every_master_check() -> None:
    adapters = fake_adapters()
    allows = gate.process_allows(adapters)
    wake, poke = allows.master_wake_sent, allows.poke_sent
    assert (bound(wake), bound(poke)) == (
        (gate.master_wake_sent, dict(environ=adapters.environ)),
        (gate.poke_sent, dict(environ=adapters.environ)),
    )


def test_must_bind_the_handed_adapters_to_every_live_check_that_reads() -> None:
    adapters = fake_adapters()
    allows = gate.process_allows(adapters)
    queued, peers, own = allows.queued_for_a_gate, allows.queued_on_peer_waits, allows.waiting_on_own_gate
    idle, bugged, queued_input = allows.master_idle, allows.bugged_problem, allows.operator_input_queued
    assert (
        bound(queued),
        bound(peers),
        bound(own),
        bound(idle),
        bound(bugged),
        bound(queued_input),
    ) == (
        (gate.queued_for_a_gate, dict(queues=adapters)),
        (gate.queued_on_peer_waits, dict(peer_waits=adapters)),
        (gate.waiting_on_own_gate, dict(waits=adapters)),
        (gate.master_idle, dict(idles=adapters, environ=adapters.environ)),
        (gate.bugged_problem, dict(bugged=adapters)),
        (gate.operator_input_queued, dict(adapters=adapters)),
    )
