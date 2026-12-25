import json

import pytest

from harness.hooks import command_history
from harness.hooks import gate_cadence_check as check
from harness.shared import plain_words, python_args, text_lines
from harness.testing import generated
from tests import picks
from tests.words import folder, line, quoted, word

OPTION_MARK = "-"
LONG_OPTION_MARK = "--"
NAME_JOIN = "."
SEPARATOR = ";"
CALL_OPERATOR = "&"
ASSIGN = "="
VARIABLE_MARK = "$"
BLOCK_OPEN = "{"
BLOCK_CLOSE = "}"
CALL_OPEN = "("
CALL_CLOSE = ")"
TARGET_MARK = ":"


def pester() -> str:
    return picks.first(check.PESTER_RUNS)


def option() -> str:
    return OPTION_MARK + word()


def separated(command: str) -> str:
    return line(word(), word()) + SEPARATOR + plain_words.SPACE + command


def call(function: str, *arguments: object) -> str:
    return function + CALL_OPEN + json.dumps(list(arguments)) + CALL_CLOSE


def launched(*arguments: object) -> str:
    return call(check.SUBPROCESS + NAME_JOIN + command_history.RUN_WORD, *arguments)


def test_must_block_pytest_as_the_command() -> None:
    assert check.is_gate_step(line(check.PYTEST, option()))


def test_must_block_pytest_after_the_module_option() -> None:
    assert check.is_gate_step(line(check.PYTHON, python_args.MODULE_OPTION, check.PYTEST, word(), option()))


def test_must_block_pytest_after_the_py_launcher() -> None:
    assert check.is_gate_step(line(check.PY_LAUNCHER, python_args.MODULE_OPTION, check.PYTEST))


def test_must_block_the_dotted_spelling() -> None:
    assert check.is_gate_step(line(picks.second(check.PY_TEST_SPELLINGS), word()))


def test_must_block_pytest_by_path_through_the_call_operator() -> None:
    path = folder(word(), word(), check.PYTEST + check.EXE_SUFFIX)
    assert check.is_gate_step(line(CALL_OPERATOR, quoted(path), option()))


def test_must_block_pytest_after_a_run_verb() -> None:
    assert check.is_gate_step(line(word(), command_history.RUN_WORD, check.PYTEST))


def test_must_block_pytest_through_start_process() -> None:
    assert check.is_gate_step(line(check.START_PROCESS, check.PYTEST))


def test_must_block_pytest_after_a_separator() -> None:
    assert check.is_gate_step(separated(check.PYTEST))


def test_must_block_a_launch_list_naming_the_module_option() -> None:
    source = (
        line(check.IMPORT, check.SUBPROCESS)
        + text_lines.LINE_END
        + launched(check.PYTHON, python_args.MODULE_OPTION, check.PYTEST, word())
    )
    assert check.is_gate_step(source)


def test_must_block_a_launch_list_naming_pytest() -> None:
    assert check.is_gate_step(launched(check.PYTEST, option()))


def test_must_block_a_launch_list_held_in_a_variable() -> None:
    held = word()
    run = check.SUBPROCESS + NAME_JOIN + command_history.RUN_WORD + CALL_OPEN + held + CALL_CLOSE
    assert check.is_gate_step(line(held, ASSIGN, json.dumps([check.PYTEST, word()])) + text_lines.LINE_END + run)


def test_must_block_pytest_main() -> None:
    source = line(check.IMPORT, check.PYTEST) + text_lines.LINE_END + call(word(), call(check.PYTEST_MAIN, option()))
    assert check.is_gate_step(source)


def test_control_pytest_named_after_another_word_is_no_gate_step() -> None:
    assert not check.is_gate_step(line(check.PYTHON, python_args.MODULE_OPTION, word(), word(), check.PYTEST))


def test_control_a_pip_install_naming_pytest_is_no_gate_step() -> None:
    assert not check.is_gate_step(
        line(check.PYTHON, python_args.MODULE_OPTION, check.PIP, check.INSTALL_WORD, check.PYTEST, word())
    )


def test_control_a_plugin_named_after_pytest_is_no_gate_step() -> None:
    assert not check.is_gate_step(check.PYTEST + OPTION_MARK + word())


def test_control_a_file_named_after_pytest_is_no_gate_step() -> None:
    assert not check.is_gate_step(line(word(), check.PYTEST + NAME_JOIN + word()))


def build(*options: str) -> str:
    solution = quoted(folder(word(), generated.file_name(generated.extension())))
    return line(command_history.DOTNET, command_history.BUILD_WORD, solution, *options)


def test_control_a_plain_build_is_no_gate_step() -> None:
    assert not check.is_gate_step(build())


def test_control_a_build_with_options_naming_no_target_is_no_gate_step() -> None:
    assert not check.is_gate_step(build(LONG_OPTION_MARK + word(), option()))


@pytest.mark.parametrize("option_lead", check.OPTION_LEADS)
@pytest.mark.parametrize("target_option", check.TARGET_OPTIONS)
def test_must_block_a_build_naming_a_target(option_lead: str, target_option: str) -> None:
    target = option_lead + target_option + TARGET_MARK + word()
    assert check.is_gate_step(build(target))


def test_must_block_pester_as_the_command() -> None:
    assert check.is_gate_step(line(pester(), option(), word()))


def test_must_block_pester_after_a_separator() -> None:
    assert check.is_gate_step(separated(pester()))


def test_must_block_pester_assigned() -> None:
    assert check.is_gate_step(line(VARIABLE_MARK + word(), ASSIGN, pester(), option()))


def test_must_block_pester_in_a_script_block() -> None:
    assert check.is_gate_step(line(CALL_OPERATOR, BLOCK_OPEN, pester(), BLOCK_CLOSE))


def test_control_pester_named_after_another_word_is_no_gate_step() -> None:
    assert not check.is_gate_step(line(word(), pester()))
