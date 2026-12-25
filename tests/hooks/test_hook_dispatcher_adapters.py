import functools
from collections.abc import Callable
from unittest import mock

import pytest

from harness.hooks import invoke_hook_dispatcher as dispatcher
from harness.shared import claude_code_protocol as protocol
from harness.shared import env_names, session_home
from harness.testing import generated
from tests.hooks.dispatch_bench import call_of, call_payload


def tool() -> str:
    return generated.uppercase_token()


class PartialOf:
    def __init__(self, func: Callable[..., object], *arguments: object) -> None:
        self.func, self.arguments = func, arguments

    def __eq__(self, other: object) -> bool:
        return isinstance(other, functools.partial) and (other.func, other.args) == (self.func, self.arguments)


def test_must_hand_the_peer_check_the_transcript_tool_input_session_agent_and_adapters() -> None:
    check = mock.Mock()
    payload = {**call_payload(tool()), protocol.AGENT_ID: generated.hex_token()}
    call = call_of(payload)
    assert dispatcher.peer_check(check, call) is check.decide.return_value
    check.decide.assert_called_once_with(
        call.transcript,
        payload[protocol.TOOL_NAME],
        tool_input=payload[protocol.TOOL_INPUT],
        session_id=payload[protocol.SESSION_ID],
        agent_id=payload[protocol.AGENT_ID],
        peers=call.adapters,
    )


def test_control_a_main_session_call_hands_the_peer_check_no_agent() -> None:
    check = mock.Mock()
    payload = call_payload(tool())
    call = call_of(payload)
    dispatcher.peer_check(check, call)
    check.decide.assert_called_once_with(
        call.transcript,
        payload[protocol.TOOL_NAME],
        tool_input=payload[protocol.TOOL_INPUT],
        session_id=payload[protocol.SESSION_ID],
        agent_id=None,
        peers=call.adapters,
    )


@pytest.mark.parametrize("variable", [env_names.USERPROFILE, env_names.HOME])
def test_must_hand_the_shell_check_the_command_session_home_and_permission_mode(variable: str) -> None:
    check = mock.Mock()
    check.evaluate.return_value = (generated.lowercase_token(), generated.text(), generated.number())
    command, profile, mode = generated.text(), generated.lowercase_token(), generated.lowercase_token()
    payload = {
        **call_payload(protocol.POWERSHELL, tool_input={protocol.COMMAND: command}),
        protocol.PERMISSION_MODE: mode,
    }
    call = call_of(payload, {variable: profile})
    dispatcher.shell_check(check, call)
    session = payload[protocol.SESSION_ID]
    check.evaluate.assert_called_once_with(command, session, profile, shell=call.adapters, mode=mode)


def test_must_keep_the_shell_checks_decision_and_reason_without_its_exit_code() -> None:
    check = mock.Mock()
    decision, reason = generated.lowercase_token(), generated.text()
    check.evaluate.return_value = (decision, reason, generated.number())
    assert dispatcher.shell_check(check, call_of(call_payload(protocol.POWERSHELL))) == (decision, reason)


def test_control_a_command_that_is_no_text_and_no_profile_reach_the_shell_check_as_none() -> None:
    check = mock.Mock()
    check.evaluate.return_value = (generated.lowercase_token(), generated.text(), generated.number())
    payload = call_payload(protocol.POWERSHELL, tool_input={protocol.COMMAND: generated.number()})
    call = call_of(payload)
    dispatcher.shell_check(check, call)
    check.evaluate.assert_called_once_with(None, payload[protocol.SESSION_ID], None, shell=call.adapters, mode=None)


def test_must_hand_the_cadence_check_the_command_transcript_use_id_tool_and_input() -> None:
    check = mock.Mock()
    command = generated.text()
    payload = call_payload(protocol.POWERSHELL, tool_input={protocol.COMMAND: command})
    call = call_of(payload)
    assert dispatcher.cadence_check(check, call) is check.timed_decide.return_value
    check.process_cadence.assert_called_once_with(call.adapters)
    check.timed_decide.assert_called_once_with(
        command,
        call.transcript,
        payload[protocol.TOOL_USE_ID],
        tool_name=payload[protocol.TOOL_NAME],
        tool_input=payload[protocol.TOOL_INPUT],
        cadence=check.process_cadence.return_value,
    )


def test_must_hand_the_agents_doc_check_the_file_cwd_and_transcript() -> None:
    check = mock.Mock()
    path = generated.lowercase_token()
    payload = call_payload(protocol.EDIT, tool_input={protocol.FILE_PATH: path})
    call = call_of(payload)
    assert dispatcher.agents_doc_check(check, call) is check.evaluate.return_value
    check.evaluate.assert_called_once_with(path, payload[dispatcher.CWD], call.transcript, check=call.adapters)


def test_control_an_edit_naming_no_file_is_not_in_the_agents_doc_checks_scope() -> None:
    check = mock.Mock()
    assert dispatcher.agents_doc_check(check, call_of(call_payload(protocol.EDIT))) == dispatcher.NOT_IN_SCOPE
    check.evaluate.assert_not_called()


def test_must_hand_the_doc_state_check_a_writes_whole_content() -> None:
    check = mock.Mock()
    path, content = generated.lowercase_token(), generated.text()
    payload = call_payload(protocol.WRITE, tool_input={protocol.FILE_PATH: path, protocol.CONTENT: content})
    call = call_of(payload)
    assert dispatcher.doc_state_check(check, call) is check.evaluate.return_value
    check.evaluate.assert_called_once_with(path, content, None, docs=call.adapters)


def test_must_hand_the_doc_state_check_an_edits_new_and_old_strings() -> None:
    check = mock.Mock()
    path, new, old = generated.lowercase_token(), generated.text(), generated.text()
    tool_input = {protocol.FILE_PATH: path, protocol.NEW_STRING: new, protocol.OLD_STRING: old}
    call = call_of(call_payload(protocol.EDIT, tool_input=tool_input))
    dispatcher.doc_state_check(check, call)
    check.evaluate.assert_called_once_with(path, new, old, docs=call.adapters)


def test_must_hand_the_doc_state_check_a_write_carrying_no_text_so_a_declaration_is_still_judged() -> None:
    check = mock.Mock()
    path = generated.lowercase_token()
    payload = call_payload(protocol.WRITE, tool_input={protocol.FILE_PATH: path})
    call = call_of(payload)
    assert dispatcher.doc_state_check(check, call) is check.evaluate.return_value
    check.evaluate.assert_called_once_with(path, None, None, docs=call.adapters)


def test_control_a_write_naming_no_file_is_not_in_the_doc_state_checks_scope() -> None:
    check = mock.Mock()
    payload = call_payload(protocol.WRITE, tool_input={protocol.CONTENT: generated.text()})
    assert dispatcher.doc_state_check(check, call_of(payload)) == dispatcher.NOT_IN_SCOPE
    check.evaluate.assert_not_called()


def test_must_hand_the_comment_reminder_the_whole_payload_files_and_environment() -> None:
    reminder = mock.Mock()
    payload = call_payload(protocol.EDIT, event=protocol.POST_TOOL_USE)
    call = call_of(payload)
    assert dispatcher.comment_reminder(reminder, call) is reminder.reminder.return_value
    reminder.reminder.assert_called_once_with(
        call.payload, files=call.files, environ=call.environ, record=call.adapters.record
    )


def test_must_hand_the_prose_reminder_the_payload_its_loaded_lint_and_its_built_prose() -> None:
    reminder = mock.Mock()
    reminder.in_scope.return_value = True
    payload = call_payload(protocol.EDIT, event=protocol.POST_TOOL_USE)
    call = call_of(payload)
    prose = reminder.process_prose.return_value
    assert dispatcher.doc_prose_reminder(reminder, call) is reminder.reminder.return_value
    assert (
        reminder.process_prose.call_args.args,
        reminder.load_lint.call_args.args,
        reminder.in_scope.call_args.args,
        reminder.reminder.call_args.args,
    ) == (
        (call.adapters,),
        (call.adapters.record,),
        (call.payload, prose),
        (call.payload, reminder.load_lint.return_value, prose),
    )


def test_control_the_prose_reminder_loads_no_lint_for_a_payload_out_of_its_scope() -> None:
    reminder = mock.Mock()
    reminder.in_scope.return_value = False
    assert dispatcher.doc_prose_reminder(reminder, call_of(call_payload(protocol.EDIT))) is None
    reminder.load_lint.assert_not_called()


def test_must_hand_the_page_read_reminder_the_whole_payload_and_the_transcript() -> None:
    reminder = mock.Mock()
    call = call_of(call_payload(tool(), event=protocol.POST_TOOL_USE))
    assert dispatcher.page_read_reminder(reminder, call) is reminder.after_tool.return_value
    reminder.after_tool.assert_called_once_with(call.payload, call.transcript, notices=call.adapters)


def test_must_hand_the_deferred_refusal_reminder_the_whole_payload_the_transcript_and_the_calls_adapters() -> None:
    reminder = mock.Mock()
    call = call_of(call_payload(tool(), event=protocol.POST_TOOL_USE))
    assert dispatcher.deferred_refusal_reminder(reminder, call) is reminder.after_tool.return_value
    reminder.after_tool.assert_called_once_with(call.payload, call.transcript, deferred=call.adapters)


def test_must_hand_a_record_the_whole_payload_and_say_nothing() -> None:
    recorder = mock.Mock()
    call = call_of(call_payload(protocol.WRITE, event=protocol.POST_TOOL_USE))
    assert dispatcher.write_record(recorder, call) is None
    recorder.record.assert_called_once_with(call.payload, write=call.adapters)


def test_must_hand_a_card_publish_record_the_whole_payload_the_transcript_and_its_adapters() -> None:
    recorder = mock.Mock()
    call = call_of(call_payload(protocol.ARTIFACT_DATA, event=protocol.POST_TOOL_USE))
    assert dispatcher.card_publish_record(recorder, call) is None
    recorder.record.assert_called_once_with(call.payload, call.transcript, cards=call.adapters)


def test_must_hand_the_command_writes_check_the_whole_payload_before_the_call() -> None:
    check = mock.Mock()
    call = call_of(call_payload(protocol.POWERSHELL))
    assert dispatcher.command_writes_before(check, call) is check.evaluate.return_value
    check.evaluate.assert_called_once_with(call.payload, writes=call.adapters)


def test_must_hand_the_command_writes_recorder_the_whole_payload_after_the_call() -> None:
    recorder = mock.Mock()
    call = call_of(call_payload(protocol.POWERSHELL, event=protocol.POST_TOOL_USE))
    assert dispatcher.command_writes_after(recorder, call) is recorder.record_after.return_value
    recorder.record_after.assert_called_once_with(call.payload, writes=call.adapters)


def test_must_hand_the_card_owed_check_the_tool_input_session_transcript_and_turns() -> None:
    check = mock.Mock()
    payload = call_payload(tool())
    call = call_of(payload)
    assert dispatcher.card_owed_check(check, call) is check.evaluate.return_value
    check.gate_turn.process_turns.assert_called_once_with(call.adapters)
    check.evaluate.assert_called_once_with(
        payload[protocol.TOOL_NAME],
        payload[protocol.TOOL_INPUT],
        payload[protocol.SESSION_ID],
        call.transcript,
        turns=check.gate_turn.process_turns.return_value,
        owing=call.adapters,
    )


def test_must_hand_the_gate_turn_reminder_the_payload_transcript_and_adapters() -> None:
    reminder = mock.Mock()
    call = call_of(call_payload(tool()))
    assert dispatcher.gate_turn_reminder(reminder, call) is reminder.after_tool.return_value
    reminder.after_tool.assert_called_once_with(call.payload, call.transcript, turns=call.adapters)


def test_control_a_card_owed_check_finding_nothing_leaves_the_call_out_of_its_scope() -> None:
    check = mock.Mock()
    check.evaluate.return_value = None
    assert dispatcher.card_owed_check(check, call_of(call_payload(tool()))) == dispatcher.NOT_IN_SCOPE


def test_must_hand_the_main_checkout_check_the_tool_input_files_and_environment() -> None:
    check = mock.Mock()
    payload = call_payload(protocol.EDIT)
    call = call_of(payload)
    assert dispatcher.main_checkout_check(check, call) is check.evaluate.return_value
    check.evaluate.assert_called_once_with(
        payload[protocol.TOOL_NAME], payload[protocol.TOOL_INPUT], files=call.files, environ=call.environ
    )


def test_control_a_tool_input_that_is_no_object_reaches_a_check_as_an_empty_one() -> None:
    check = mock.Mock()
    payload = call_payload(protocol.EDIT, tool_input=generated.text())
    call = call_of(payload)
    dispatcher.main_checkout_check(check, call)
    check.evaluate.assert_called_once_with(payload[protocol.TOOL_NAME], {}, files=call.files, environ=call.environ)


def test_must_hand_the_goal_check_the_tool_transcript_session_and_input() -> None:
    check = mock.Mock()
    payload = call_payload(protocol.READ)
    call = call_of(payload)
    assert dispatcher.goal_check(check, call) is check.evaluate.return_value
    check.evaluate.assert_called_once_with(
        payload[protocol.TOOL_NAME],
        call.transcript,
        payload[protocol.SESSION_ID],
        tool_input=payload[protocol.TOOL_INPUT],
        goals=call.adapters,
    )


def test_must_hand_the_read_scope_check_the_tool_input_cwd_and_adapters() -> None:
    check = mock.Mock()
    payload = call_payload(protocol.GREP)
    call = call_of(payload)
    assert dispatcher.read_scope_check(check, call) is check.evaluate.return_value
    check.evaluate.assert_called_once_with(
        payload[protocol.TOOL_NAME], payload[protocol.TOOL_INPUT], payload[dispatcher.CWD], scope=call.adapters
    )


def test_must_hand_the_artifact_check_the_tool_input_session_and_transcript() -> None:
    check = mock.Mock()
    payload = call_payload(protocol.ARTIFACT_DATA)
    call = call_of(payload)
    assert dispatcher.artifact_check(check, call) is check.evaluate.return_value
    check.evaluate.assert_called_once_with(
        payload[protocol.TOOL_NAME],
        payload[protocol.TOOL_INPUT],
        session_id=payload[protocol.SESSION_ID],
        transcript=call.transcript,
        page=call.adapters,
    )


def test_must_hand_the_short_path_check_the_tool_input_and_files() -> None:
    check = mock.Mock()
    payload = call_payload(protocol.GLOB)
    call = call_of(payload)
    assert dispatcher.short_path_check(check, call) is check.evaluate.return_value
    check.evaluate.assert_called_once_with(payload[protocol.TOOL_NAME], payload[protocol.TOOL_INPUT], files=call.files)


def test_must_hand_the_protected_path_check_the_tool_input_environment_transcript_and_files() -> None:
    check = mock.Mock()
    payload = call_payload(protocol.WRITE)
    call = call_of(payload)
    assert dispatcher.protected_path_check(check, call) is check.evaluate.return_value
    check.evaluate.assert_called_once_with(
        payload[protocol.TOOL_NAME],
        payload[protocol.TOOL_INPUT],
        call.environ,
        transcript=call.transcript,
        files=call.files,
    )


def test_must_hand_the_push_check_the_tool_input_transcript_and_use_id() -> None:
    check = mock.Mock()
    payload = call_payload(protocol.PUSH_NOTIFICATION)
    call = call_of(payload)
    assert dispatcher.push_check(check, call) is check.evaluate.return_value
    check.evaluate.assert_called_once_with(
        payload[protocol.TOOL_NAME],
        payload[protocol.TOOL_INPUT],
        call.transcript,
        payload[protocol.TOOL_USE_ID],
        pushes=call.adapters,
    )


def test_must_hand_the_session_name_check_the_tool_input_files_and_the_environments_pattern() -> None:
    check = mock.Mock()
    payload = call_payload(protocol.SEND_MESSAGE)
    call = call_of(payload)
    assert dispatcher.session_name_check(check, call) is check.evaluate.return_value
    check.registry_in.assert_called_once_with(call.environ)
    check.evaluate.assert_called_once_with(
        payload[protocol.TOOL_NAME],
        payload[protocol.TOOL_INPUT],
        check.registry_in.return_value,
        files=call.files,
        session_name=PartialOf(session_home.session_name_pattern_in, call.environ),
    )


def test_must_hand_the_deferral_check_the_transcript_session_use_id_agent_and_adapters() -> None:
    check = mock.Mock()
    payload = {**call_payload(tool()), protocol.AGENT_ID: generated.hex_token()}
    call = call_of(payload)
    assert dispatcher.deferral_check(check, call) is check.evaluate.return_value
    check.evaluate.assert_called_once_with(
        call.transcript,
        payload[protocol.SESSION_ID],
        payload[protocol.TOOL_USE_ID],
        payload[protocol.AGENT_ID],
        adapters=call.adapters,
        shown=call.adapters,
    )


def test_control_a_main_session_call_hands_the_deferral_check_no_agent() -> None:
    check = mock.Mock()
    payload = call_payload(tool())
    call = call_of(payload)
    dispatcher.deferral_check(check, call)
    check.evaluate.assert_called_once_with(
        call.transcript,
        payload[protocol.SESSION_ID],
        payload[protocol.TOOL_USE_ID],
        None,
        adapters=call.adapters,
        shown=call.adapters,
    )


def test_must_hand_the_answer_owed_check_the_transcript_session_use_id_and_agent() -> None:
    check = mock.Mock()
    payload = {**call_payload(tool()), protocol.AGENT_ID: generated.hex_token()}
    call = call_of(payload)
    assert dispatcher.answer_owed_check(check, call) is check.evaluate.return_value
    check.evaluate.assert_called_once_with(
        call.transcript,
        payload[protocol.SESSION_ID],
        payload[protocol.TOOL_USE_ID],
        owed=call.adapters,
        agent_id=payload[protocol.AGENT_ID],
    )


def test_control_a_main_session_call_hands_the_answer_owed_check_no_agent() -> None:
    check = mock.Mock()
    payload = call_payload(tool())
    call = call_of(payload)
    dispatcher.answer_owed_check(check, call)
    check.evaluate.assert_called_once_with(
        call.transcript,
        payload[protocol.SESSION_ID],
        payload[protocol.TOOL_USE_ID],
        owed=call.adapters,
        agent_id=None,
    )


def test_must_hand_the_rejection_hold_check_the_tool_input_and_transcript() -> None:
    check = mock.Mock()
    payload = call_payload(tool())
    call = call_of(payload)
    assert dispatcher.rejection_hold_check(check, call) is check.evaluate.return_value
    check.evaluate.assert_called_once_with(
        payload[protocol.TOOL_NAME], payload[protocol.TOOL_INPUT], call.transcript, held=call.adapters
    )
