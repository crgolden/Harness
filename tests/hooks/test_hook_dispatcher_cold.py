import importlib
import os
from typing import Any
from unittest import mock

from harness.hooks import card_owed_check, transcript_index
from harness.hooks import invoke_hook_dispatcher as dispatcher
from harness.shared import claude_code_protocol, gate_status, pwsh_args, workspace_names
from harness.testing import generated
from tests.hooks import card_bench
from tests.hooks.dispatch_bench import Bench, call_payload, gates, judging, verdict
from tests.words import folder, word


def marking(outcome: object, full_gate: bool = False, into_card: bool = False) -> mock.Mock:
    def judge(_call: dispatcher.Call) -> object:
        transcript_index.mark_behind(generated.lowercase_token())
        return outcome

    module = mock.Mock()
    module.judge.side_effect = judge
    module.is_full_gate_launch.return_value = full_gate
    module.writes_into_a_card.return_value = into_card
    return module


def real_cold(name: str, payload: dict[str, Any], adapters: object = None) -> dispatcher.Cold:
    with transcript_index.watched() as watch:
        transcript_index.mark_behind(generated.lowercase_token())
    call = dispatcher.Call(payload, {}, None, adapters)
    return dispatcher.Cold(name, importlib.import_module(name), call, watch)


def card_owing(bench: card_bench.Bench) -> card_owed_check.Owing:
    return card_owed_check.Owing(
        cards=bench.cards(),
        master=False,
        own_page=lambda _session: None,
        scratch_root=folder(word()),
        record=bench.errors.append,
        launch_refused=lambda _checkout, _transcript: None,
    )


def cold_outcome(module: mock.Mock, rule: dispatcher.ColdRule, tool: str, tool_input: object = None) -> Any:
    gate = generated.lowercase_token()
    bench = Bench({gate: module})
    payload = call_payload(tool, tool_input=tool_input)
    [(_, outcome, _)] = dispatcher.run(gates(gate), payload, dispatcher.is_verdict, bench.dispatch(), {gate: rule})
    return outcome


def decision(outcome: Any) -> str:
    found, _ = outcome
    return str(found)


def test_must_name_a_cold_rule_for_every_gate_that_judges_a_tool_call() -> None:
    assert {name for name, _, _ in dispatcher.PRE_GATES} == set(dispatcher.COLD_RULES)


def test_must_hold_a_write_behind_a_gate_whose_reads_are_catching_up() -> None:
    outcome = cold_outcome(marking(verdict(dispatcher.ALLOW)), dispatcher.reads_only, claude_code_protocol.WRITE)
    assert decision(outcome) == dispatcher.DENY


def test_control_a_read_passes_a_gate_whose_reads_are_catching_up() -> None:
    outcome = cold_outcome(marking(verdict(dispatcher.DENY)), dispatcher.reads_only, claude_code_protocol.READ)
    assert outcome == dispatcher.NOT_IN_SCOPE


def test_control_a_gate_whose_reads_reached_the_end_keeps_its_own_verdict() -> None:
    ruled = verdict(dispatcher.DENY)
    assert cold_outcome(judging(ruled), dispatcher.reads_only, claude_code_protocol.READ) == ruled


def test_must_hold_a_full_gate_launch_while_the_cadence_history_is_catching_up() -> None:
    module = marking(verdict(dispatcher.ALLOW), full_gate=True)
    assert decision(cold_outcome(module, dispatcher.full_gate_held, claude_code_protocol.POWERSHELL)) == dispatcher.DENY


def test_control_a_probe_passes_while_the_cadence_history_is_catching_up() -> None:
    module = marking(verdict(dispatcher.DENY))
    assert cold_outcome(module, dispatcher.full_gate_held, claude_code_protocol.POWERSHELL) == dispatcher.NOT_IN_SCOPE


def test_must_hold_an_edit_into_a_carded_checkout_while_the_owed_cards_are_catching_up() -> None:
    module = marking(verdict(dispatcher.ALLOW), into_card=True)
    assert decision(cold_outcome(module, dispatcher.writes_held, claude_code_protocol.EDIT)) == dispatcher.DENY


def test_control_an_edit_outside_every_carded_checkout_passes_while_the_owed_cards_are_catching_up() -> None:
    outcome = cold_outcome(marking(verdict(dispatcher.DENY)), dispatcher.writes_held, claude_code_protocol.EDIT)
    assert outcome == dispatcher.NOT_IN_SCOPE


def test_must_hold_a_bare_gate_launch_through_the_real_cadence_module() -> None:
    command = pwsh_args.FILE_COMMAND.format(os.path.join(folder(word()), workspace_names.GATE_PS1))
    payload = call_payload(claude_code_protocol.POWERSHELL, tool_input={claude_code_protocol.COMMAND: command})
    cold = real_cold(dispatcher.INVOKE_GATE_CADENCE_GATE, payload)
    assert decision(dispatcher.COLD_RULES[dispatcher.INVOKE_GATE_CADENCE_GATE](cold, None)) == dispatcher.DENY


def test_must_hold_an_edit_into_a_card_through_the_real_card_module() -> None:
    bench = card_bench.Bench()
    bench.card(gate_status.VERDICT_PASSED, generated.lowercase_token())
    edit = {claude_code_protocol.FILE_PATH: os.path.join(bench.checkout, word())}
    payload = {
        **call_payload(claude_code_protocol.EDIT, tool_input=edit),
        claude_code_protocol.SESSION_ID: bench.session,
    }
    cold = real_cold(dispatcher.INVOKE_CARD_OWED_GATE, payload, card_owing(bench))
    assert decision(dispatcher.COLD_RULES[dispatcher.INVOKE_CARD_OWED_GATE](cold, None)) == dispatcher.DENY


def test_control_a_read_passes_while_the_owed_cards_are_catching_up() -> None:
    outcome = cold_outcome(marking(verdict(dispatcher.DENY)), dispatcher.writes_held, claude_code_protocol.READ)
    assert outcome == dispatcher.NOT_IN_SCOPE


def test_must_hold_a_page_write_while_the_artifact_state_is_catching_up() -> None:
    tool = claude_code_protocol.ARTIFACT_DATA
    assert decision(cold_outcome(marking(verdict(dispatcher.ALLOW)), dispatcher.binds_held, tool)) == dispatcher.DENY


def test_control_a_page_read_passes_while_the_artifact_state_is_catching_up() -> None:
    read = {claude_code_protocol.ACTION: claude_code_protocol.ARTIFACT_GET}
    outcome = cold_outcome(
        marking(verdict(dispatcher.DENY)), dispatcher.binds_held, claude_code_protocol.ARTIFACT_DATA, read
    )
    assert outcome == dispatcher.NOT_IN_SCOPE


def test_must_keep_the_verdict_of_a_gate_whose_unread_tail_only_refuses() -> None:
    ruled = verdict(dispatcher.ALLOW)
    assert cold_outcome(marking(ruled), dispatcher.kept, claude_code_protocol.WRITE) == ruled


def test_must_hold_a_write_a_behind_gate_would_have_allowed() -> None:
    outcome = cold_outcome(marking(verdict(dispatcher.ALLOW)), dispatcher.held_unless_read, claude_code_protocol.WRITE)
    assert decision(outcome) == dispatcher.DENY


def test_control_a_behind_gate_keeps_its_own_refusal_of_a_write() -> None:
    ruled = verdict(dispatcher.DENY)
    assert cold_outcome(marking(ruled), dispatcher.held_unless_read, claude_code_protocol.WRITE) == ruled


def test_control_a_behind_gate_keeps_its_own_refusal_of_a_read() -> None:
    ruled = verdict(dispatcher.DENY)
    assert cold_outcome(marking(ruled), dispatcher.held_unless_read, claude_code_protocol.READ) == ruled


def test_must_let_a_reply_through_a_behind_gate_on_its_own_verdict() -> None:
    ruled = verdict(dispatcher.ALLOW)
    tool = claude_code_protocol.SEND_MESSAGE
    assert cold_outcome(marking(ruled), dispatcher.held_unless_read, tool) == ruled


def test_must_name_the_gate_and_what_is_behind_in_a_catching_up_reason() -> None:
    gate, kind = generated.lowercase_token(), generated.lowercase_token()
    with transcript_index.watched() as watch:
        transcript_index.mark_behind(kind)
    cold = dispatcher.Cold(
        gate, mock.Mock(), dispatcher.Call(call_payload(claude_code_protocol.WRITE), {}, None, None), watch
    )
    _, reason = dispatcher.catching_up(cold)
    assert (gate in str(reason), kind in str(reason)) == (True, True)
