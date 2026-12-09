from typing import Any

from harness.hooks import tool_work
from harness.shared import claude_code_protocol as protocol
from harness.shared import git_args, workspace_names
from harness.testing import generated
from tests.words import folder, line, quoted, word


def call(name: str, **arguments: str) -> dict[str, Any]:
    return {protocol.TYPE: protocol.TOOL_USE, protocol.TOOL_NAME_FIELD: name, protocol.TOOL_INPUT_FIELD: arguments}


def shell(command: str) -> dict[str, Any]:
    return call(generated.one_of(tool_work.SHELL_TOOLS), **{protocol.COMMAND: command})


def git(*words: str) -> str:
    return line(git_args.GIT, tool_work.GIT_DIRECTORY_OPTION, quoted(folder(word())), *words)


def test_must_count_a_read_only_tool_as_no_work() -> None:
    assert tool_work.tool_use_is_work(call(generated.one_of(sorted(tool_work.READ_ONLY_TOOLS)))) is False


def test_must_count_a_reading_artifact_action_as_no_work() -> None:
    action = generated.one_of(sorted(tool_work.READ_ONLY_ARTIFACT_ACTIONS))
    block = call(generated.one_of(tool_work.ARTIFACT_TOOLS), **{protocol.ACTION: action.upper()})
    assert tool_work.tool_use_is_work(block) is False


def test_must_count_a_writing_artifact_action_as_work() -> None:
    block = call(generated.one_of(tool_work.ARTIFACT_TOOLS), **{protocol.ACTION: protocol.ARTIFACT_SET})
    assert tool_work.tool_use_is_work(block) is True


def test_must_count_an_artifact_call_naming_no_action_as_a_publish() -> None:
    assert tool_work.tool_use_is_work(call(protocol.ARTIFACT)) is True


def test_must_count_a_looking_shell_command_as_no_work() -> None:
    assert tool_work.tool_use_is_work(shell(git(generated.one_of(tool_work.READ_ONLY_GIT_VERBS)))) is False


def test_must_count_a_changing_shell_command_as_work() -> None:
    assert tool_work.tool_use_is_work(shell(git(word()))) is True


def test_must_count_a_shell_call_naming_no_command_as_work() -> None:
    assert tool_work.tool_use_is_work(call(generated.one_of(tool_work.SHELL_TOOLS))) is True


def test_must_count_a_tool_the_hook_does_not_know_as_work() -> None:
    assert tool_work.tool_use_is_work(call(word())) is True


def test_must_count_a_read_only_cmdlet_as_no_work() -> None:
    cmdlet = generated.one_of(tool_work.READ_ONLY_VERBS) + tool_work.CMDLET_JOIN + word()
    assert tool_work.read_only_command(line(cmdlet, folder(word()))) is True


def test_must_count_a_called_read_only_cmdlet_as_no_work() -> None:
    cmdlet = generated.one_of(tool_work.READ_ONLY_VERBS) + tool_work.CMDLET_JOIN + word()
    assert tool_work.read_only_command(line(tool_work.CALL_OPERATOR, cmdlet)) is True


def test_must_count_a_read_only_command_as_no_work() -> None:
    assert tool_work.read_only_command(line(generated.one_of(tool_work.READ_ONLY_COMMANDS), word())) is True


def test_control_a_changing_cmdlet_is_work() -> None:
    assert tool_work.read_only_command(line(word() + tool_work.CMDLET_JOIN + word(), word())) is False


def test_must_count_a_git_read_in_another_checkout_as_no_work() -> None:
    assert tool_work.read_only_command(git(generated.one_of(tool_work.READ_ONLY_GIT_VERBS))) is True


def test_must_count_a_two_word_git_read_as_no_work() -> None:
    assert tool_work.read_only_command(git(*generated.one_of(tool_work.READ_ONLY_GIT_PHRASES))) is True


def test_control_the_first_word_of_a_two_word_git_read_alone_is_work() -> None:
    assert tool_work.read_only_command(git(generated.one_of(tool_work.READ_ONLY_GIT_PHRASES)[0], word())) is False


def test_control_a_git_verb_that_changes_something_is_work() -> None:
    assert tool_work.read_only_command(git(word())) is False


def test_must_count_a_poll_of_the_gate_state_as_no_work() -> None:
    script, option = generated.one_of(tool_work.GATE_STATE_SCRIPTS)
    command = line(tool_work.PWSH, tool_work.FILE_OPTION, quoted(folder(word(), script)), option)
    assert tool_work.read_only_command(command) is True


def test_control_acting_on_the_gate_state_is_work() -> None:
    script, _ = generated.one_of(tool_work.GATE_STATE_SCRIPTS)
    command = line(
        tool_work.PWSH, tool_work.FILE_OPTION, quoted(folder(word(), script)), tool_work.CMDLET_JOIN + word()
    )
    assert tool_work.read_only_command(command) is False


def test_must_count_a_read_of_the_gate_records_as_no_work() -> None:
    script = generated.one_of(tool_work.STATUS_SCRIPTS) + workspace_names.PYTHON_SUFFIX
    assert tool_work.read_only_command(line(tool_work.PYTHON, quoted(folder(word(), script)), word())) is True


def test_control_running_another_script_is_work() -> None:
    script = word() + workspace_names.PYTHON_SUFFIX
    assert tool_work.read_only_command(line(tool_work.PYTHON, quoted(folder(word(), script)))) is False


def test_must_judge_a_call_by_name_and_input_as_its_block() -> None:
    action = generated.one_of(sorted(tool_work.READ_ONLY_ARTIFACT_ACTIONS))
    assert tool_work.call_is_work(protocol.ARTIFACT_DATA, {protocol.ACTION: action}) is False


def test_control_a_call_judged_by_name_that_changes_something_is_work() -> None:
    assert tool_work.call_is_work(protocol.EDIT, {protocol.FILE_PATH: folder(word())}) is True
