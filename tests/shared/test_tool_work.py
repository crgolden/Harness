from typing import Any

import pytest

from harness.shared import claude_code_protocol as protocol
from harness.shared import git_args, tool_work, workspace_names
from tests import picks
from tests.words import folder, line, quoted, word


def call(name: str, **arguments: str) -> tuple[str, dict[str, Any]]:
    return name, arguments


def shell(command: str, shell_tool: str = picks.first(tool_work.SHELL_TOOLS)) -> tuple[str, dict[str, Any]]:
    return call(shell_tool, **{protocol.COMMAND: command})


def git(*words: str) -> str:
    return line(git_args.GIT, tool_work.GIT_DIRECTORY_OPTION, quoted(folder(word())), *words)


@pytest.mark.parametrize("read_only_tool", sorted(tool_work.READ_ONLY_TOOLS))
def test_must_count_a_read_only_tool_as_no_work(read_only_tool: str) -> None:
    assert tool_work.call_is_work(*call(read_only_tool)) is False


@pytest.mark.parametrize("read_only_artifact_action", sorted(tool_work.READ_ONLY_ARTIFACT_ACTIONS))
@pytest.mark.parametrize("artifact_tool", tool_work.ACTION_TOOLS)
def test_must_count_a_reading_artifact_action_as_no_work(read_only_artifact_action: str, artifact_tool: str) -> None:
    action = read_only_artifact_action
    assert tool_work.call_is_work(*call(artifact_tool, **{protocol.ACTION: action.upper()})) is False


@pytest.mark.parametrize("artifact_tool", tool_work.ACTION_TOOLS)
def test_must_count_a_writing_artifact_action_as_work(artifact_tool: str) -> None:
    assert tool_work.call_is_work(*call(artifact_tool, **{protocol.ACTION: word()})) is True


def test_must_count_an_artifact_call_naming_no_action_as_a_publish() -> None:
    assert tool_work.call_is_work(*call(protocol.ARTIFACT)) is True


@pytest.mark.parametrize("read_only_git_verb", tool_work.READ_ONLY_GIT_VERBS)
def test_must_count_a_looking_shell_command_as_no_work(read_only_git_verb: str) -> None:
    assert tool_work.call_is_work(*shell(git(read_only_git_verb))) is False


@pytest.mark.parametrize("shell_tool", tool_work.SHELL_TOOLS)
def test_must_count_a_changing_shell_command_as_work(shell_tool: str) -> None:
    assert tool_work.call_is_work(*shell(git(word()), shell_tool=shell_tool)) is True


@pytest.mark.parametrize("shell_tool", tool_work.SHELL_TOOLS)
def test_must_count_a_shell_call_naming_no_command_as_work(shell_tool: str) -> None:
    assert tool_work.call_is_work(*call(shell_tool)) is True


def test_must_count_a_tool_the_hook_does_not_know_as_work() -> None:
    assert tool_work.call_is_work(*call(word())) is True


@pytest.mark.parametrize("read_only_verb", tool_work.READ_ONLY_VERBS)
def test_must_count_a_read_only_cmdlet_as_no_work(read_only_verb: str) -> None:
    cmdlet = read_only_verb + tool_work.CMDLET_JOIN + word()
    assert tool_work.read_only_command(line(cmdlet, folder(word()))) is True


@pytest.mark.parametrize("read_only_verb", tool_work.READ_ONLY_VERBS)
def test_must_count_a_called_read_only_cmdlet_as_no_work(read_only_verb: str) -> None:
    cmdlet = read_only_verb + tool_work.CMDLET_JOIN + word()
    assert tool_work.read_only_command(line(tool_work.CALL_OPERATOR, cmdlet)) is True


@pytest.mark.parametrize("read_only_command", tool_work.READ_ONLY_COMMANDS)
def test_must_count_a_read_only_command_as_no_work(read_only_command: str) -> None:
    assert tool_work.read_only_command(line(read_only_command, word())) is True


def test_control_a_changing_cmdlet_is_work() -> None:
    assert tool_work.read_only_command(line(word() + tool_work.CMDLET_JOIN + word(), word())) is False


@pytest.mark.parametrize("read_only_git_verb", tool_work.READ_ONLY_GIT_VERBS)
def test_must_count_a_git_read_in_another_checkout_as_no_work(read_only_git_verb: str) -> None:
    assert tool_work.read_only_command(git(read_only_git_verb)) is True


@pytest.mark.parametrize("read_only_git_phrase", tool_work.READ_ONLY_GIT_PHRASES)
def test_must_count_a_two_word_git_read_as_no_work(read_only_git_phrase: tuple[str, ...]) -> None:
    assert tool_work.read_only_command(git(*read_only_git_phrase)) is True


@pytest.mark.parametrize("read_only_git_phrase", tool_work.READ_ONLY_GIT_PHRASES)
def test_control_the_first_word_of_a_two_word_git_read_alone_is_work(read_only_git_phrase: tuple[str, ...]) -> None:
    assert tool_work.read_only_command(git(picks.first(read_only_git_phrase), word())) is False


def test_control_a_git_verb_that_changes_something_is_work() -> None:
    assert tool_work.read_only_command(git(word())) is False


@pytest.mark.parametrize("gate_state_script", tool_work.GATE_STATE_SCRIPTS)
def test_must_count_a_poll_of_the_gate_state_as_no_work(gate_state_script: tuple[str, ...]) -> None:
    script, option = gate_state_script
    command = line(tool_work.PWSH, tool_work.FILE_OPTION, quoted(folder(word(), script)), option)
    assert tool_work.read_only_command(command) is True


@pytest.mark.parametrize("gate_state_script", tool_work.GATE_STATE_SCRIPTS)
def test_control_acting_on_the_gate_state_is_work(gate_state_script: tuple[str, ...]) -> None:
    script, _ = gate_state_script
    command = line(
        tool_work.PWSH, tool_work.FILE_OPTION, quoted(folder(word(), script)), tool_work.CMDLET_JOIN + word()
    )
    assert tool_work.read_only_command(command) is False


@pytest.mark.parametrize("status_script", tool_work.STATUS_SCRIPTS)
def test_must_count_a_read_of_the_gate_records_as_no_work(status_script: str) -> None:
    script = status_script + workspace_names.PYTHON_SUFFIX
    assert tool_work.read_only_command(line(tool_work.PYTHON, quoted(folder(word(), script)), word())) is True


def test_control_running_another_script_is_work() -> None:
    script = word() + workspace_names.PYTHON_SUFFIX
    assert tool_work.read_only_command(line(tool_work.PYTHON, quoted(folder(word(), script)))) is False


def record_command(script: str = tool_work.SESSION_RECORD_SCRIPT) -> str:
    return line(tool_work.PYTHON, quoted(folder(word(), script)), word())


@pytest.mark.parametrize("shell_tool", tool_work.SHELL_TOOLS)
def test_must_see_a_session_record_command_as_keeping_the_record(shell_tool: str) -> None:
    assert tool_work.keeps_the_record(*shell(record_command(), shell_tool=shell_tool)) is True


def test_must_still_count_a_session_record_command_as_work() -> None:
    assert tool_work.call_is_work(*shell(record_command())) is True


def test_control_another_script_keeps_no_record() -> None:
    script = word() + workspace_names.PYTHON_SUFFIX
    assert tool_work.keeps_the_record(*shell(record_command(script))) is False


def test_control_a_script_whose_name_only_ends_like_the_record_command_keeps_no_record() -> None:
    script = word() + tool_work.SESSION_RECORD_SCRIPT
    assert tool_work.keeps_the_record(*shell(record_command(script))) is False


def test_control_another_script_handed_the_record_commands_name_keeps_no_record() -> None:
    command = line(record_command(word() + workspace_names.PYTHON_SUFFIX), tool_work.SESSION_RECORD_SCRIPT)
    assert tool_work.keeps_the_record(*shell(command)) is False


def test_control_a_tool_that_runs_no_command_keeps_no_record() -> None:
    assert tool_work.keeps_the_record(*call(word(), **{protocol.COMMAND: record_command()})) is False


@pytest.mark.parametrize("shell_tool", tool_work.SHELL_TOOLS)
def test_control_a_shell_call_naming_no_command_keeps_no_record(shell_tool: str) -> None:
    assert tool_work.keeps_the_record(*call(shell_tool)) is False


@pytest.mark.parametrize("db_read_tool", sorted(protocol.DB_READ_TOOLS))
def test_must_count_a_db_read_as_no_work(db_read_tool: str) -> None:
    assert tool_work.call_is_work(*call(db_read_tool)) is False
