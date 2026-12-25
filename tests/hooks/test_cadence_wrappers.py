import os

import pytest

from harness.hooks import command_history
from harness.hooks import gate_cadence_check as check
from harness.shared import gates_checkout, git_args, python_args, workspace_names
from tests import picks
from tests.hooks.cadence_bench import (
    ASSIGN,
    CLOSE_CALL,
    DOT,
    OPEN_CALL,
    VARIABLE,
    Bench,
    call,
    gate_path,
    import_line,
    launch,
    listed,
    powershell_command,
    powershell_harness,
    powershell_script,
    python_command,
    python_harness,
    python_script,
    single_quoted,
    source,
)
from tests.words import folder, line, quoted, word

COMMENT = "#"
OPTION = "-"
COLON = ":"
SLASH = "/"
PLUS = " + "
PIPE = "|"


def work() -> str:
    return line(word(), word())


def flag() -> str:
    return OPTION + word()


def started(*arguments: str) -> str:
    return call(check.SUBPROCESS + DOT + word(), *arguments)


def environment_value(name: str) -> str:
    return VARIABLE + word() + COLON + name


def variable() -> str:
    return VARIABLE + word()


def harness_path(name: str) -> str:
    return folder(word(), name)


def executable() -> str:
    return check.SYS_EXECUTABLE


def wrapper_reason(path: str, target: str) -> str:
    return check.GATE_PROTOCOL_HEAD + check.WRAPPER_REASON.format(script=os.path.basename(path), target=target)


def refusal(bench: Bench, command: str) -> str | None:
    return check.script_abuse(command, bench.workspace, cadence=bench.cadence)


def test_must_refuse_a_wrapper_calling_a_gate_through_the_call_operator() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), line(check.CALL_OPERATOR, quoted(gate_path()), word()), work())
    assert refusal(bench, powershell_command(path)) == wrapper_reason(path, workspace_names.GATE_PS1)


def test_must_refuse_a_wrapper_calling_a_gate_held_in_a_variable() -> None:
    bench = Bench()
    name = variable()
    path = bench.script(
        powershell_script(), name + ASSIGN + single_quoted(gate_path()), line(check.CALL_OPERATOR, name)
    )
    assert refusal(bench, powershell_command(path)) == wrapper_reason(path, workspace_names.GATE_PS1)


def test_must_refuse_a_wrapper_running_a_harness_with_the_shell() -> None:
    bench = Bench()
    harness = powershell_harness()
    target = OPEN_CALL + line(word(), variable(), single_quoted(harness_path(harness))) + CLOSE_CALL
    path = bench.script(powershell_script(), line(check.CALL_OPERATOR, check.PWSH, check.FILE_OPTION, target))
    assert refusal(bench, powershell_command(path)) == wrapper_reason(path, harness)


def test_must_refuse_a_wrapper_running_a_harness_through_a_runner() -> None:
    bench = Bench()
    harness = python_harness()
    path = bench.script(
        powershell_script(), line(check.CALL_OPERATOR, check.PYTHON, single_quoted(harness_path(harness)))
    )
    assert refusal(bench, powershell_command(path)) == wrapper_reason(path, harness)


def test_must_refuse_a_wrapper_assigning_a_harness_and_running_the_variable() -> None:
    bench = Bench()
    harness = python_harness()
    name = variable()
    assigned = name + ASSIGN + line(word(), variable(), single_quoted(harness_path(harness)))
    path = bench.script(powershell_script(), assigned, line(check.CALL_OPERATOR, check.PYTHON, name))
    assert refusal(bench, powershell_command(path)) == wrapper_reason(path, harness)


def test_must_refuse_a_python_wrapper_launching_a_harness_from_an_argument_list() -> None:
    bench = Bench()
    harness = python_harness()
    arguments = listed(executable(), call(word(), quoted(word()), quoted(harness)))
    held = word()
    path = bench.script(python_script(), held + ASSIGN + arguments, started(held))
    assert refusal(bench, python_command(path)) == wrapper_reason(path, harness)


def test_must_refuse_a_python_wrapper_run_with_interpreter_flags() -> None:
    bench = Bench()
    harness = python_harness()
    path = bench.script(python_script(), launch(executable(), quoted(harness_path(harness))))
    command = line(check.PYTHON, flag(), quoted(path))
    assert refusal(bench, command) == wrapper_reason(path, harness)


def test_must_refuse_a_python_wrapper_running_a_harness_held_in_a_name() -> None:
    bench = Bench()
    harness = python_harness()
    name = word()
    assigned = name + ASSIGN + quoted(harness_path(harness))
    path = bench.script(python_script(), assigned, launch(executable(), quoted(flag()), name))
    assert refusal(bench, python_command(path)) == wrapper_reason(path, harness)


def test_must_refuse_a_wrapper_even_when_the_setting_lists_it_as_data() -> None:
    bench = Bench()
    path = bench.data_script(powershell_script(), line(check.CALL_OPERATOR, single_quoted(gate_path())))
    assert refusal(bench, powershell_command(path)) == wrapper_reason(path, workspace_names.GATE_PS1)


def test_control_a_script_reading_a_gate_as_data_runs_no_gate() -> None:
    bench = Bench()
    read = line(git_args.GIT, word(), quoted(word() + SLASH + workspace_names.GATE_PS1), PIPE, word(), variable())
    path = bench.script(powershell_script(), read)
    assert refusal(bench, powershell_command(path)) is None


def test_control_a_script_building_a_gate_command_as_data_runs_no_gate() -> None:
    bench = Bench()
    held = word() + ASSIGN + quoted(line(check.PWSH, check.FILE_OPTION, gate_path()))
    git = started(listed(quoted(git_args.GIT), quoted(word())))
    path = bench.script(python_script(), import_line(check.SUBPROCESS), held, git)
    assert refusal(bench, python_command(path)) is None


def test_control_a_git_run_over_harness_names_runs_no_harness() -> None:
    bench = Bench()
    names = word()
    held = names + ASSIGN + listed(quoted(python_harness()), quoted(workspace_names.GATE_PS1))
    git = started(listed(quoted(git_args.GIT), quoted(word())) + PLUS + names)
    path = bench.script(python_script(), import_line(check.SUBPROCESS), held, git)
    assert refusal(bench, python_command(path)) is None


@pytest.mark.parametrize("member", [check.PY_COMPILE, check.COMPILEALL])
def test_control_compiling_a_harness_runs_nothing(member: str) -> None:
    bench = Bench()
    compiler = member
    compiled = launch(executable(), quoted(python_args.MODULE_OPTION), quoted(compiler), quoted(python_harness()))
    path = bench.script(python_script(), compiled)
    assert refusal(bench, python_command(path)) is None


def test_must_refuse_a_python_wrapper_launching_a_harness_on_a_line_of_its_own() -> None:
    bench = Bench()
    harness = python_harness()
    path = bench.script(python_script(), started(listed(executable(), quoted(harness))))
    assert refusal(bench, python_command(path)) == wrapper_reason(path, harness)


def test_control_a_script_naming_a_harness_as_data_runs_no_harness() -> None:
    bench = Bench()
    evidence = variable()
    held = evidence + ASSIGN + single_quoted(line(harness_path(powershell_harness()), word()))
    run = line(check.CALL_OPERATOR, check.PYTHON, variable(), word(), variable() + word(), evidence)
    path = bench.script(powershell_script(), held, run)
    assert refusal(bench, powershell_command(path)) is None


def test_must_find_the_library_loaded_through_its_variable() -> None:
    name = variable()
    code = source(name + ASSIGN + environment_value(gates_checkout.GATE_LIBRARY), line(DOT, name))
    assert check.loads_gate_library(code)


def test_must_find_the_library_dot_sourced_by_its_file_name() -> None:
    loaded = line(
        DOT, OPEN_CALL + line(word(), variable(), single_quoted(folder(word(), check.GATE_LIBRARY_FILE))) + CLOSE_CALL
    )
    assert check.loads_gate_library(source(loaded, work()))


def test_must_find_the_library_imported_as_a_module() -> None:
    assert check.loads_gate_library(line(check.IMPORT_MODULE, folder(word(), check.GATE_LIBRARY_FILE)))


def test_control_a_script_only_setting_the_library_variable_loads_nothing() -> None:
    setting = environment_value(gates_checkout.GATE_LIBRARY) + ASSIGN + folder(word(), check.GATE_LIBRARY_FILE)
    assert not check.loads_gate_library(source(setting, work()))


def test_control_a_variable_unrelated_to_the_library_loads_nothing() -> None:
    held, other = variable(), variable()
    code = source(held + ASSIGN + environment_value(gates_checkout.GATE_LIBRARY), line(DOT, other))
    assert not check.loads_gate_library(code)


def test_must_judge_a_script_that_loads_the_library_a_gate() -> None:
    code = line(check.IMPORT_MODULE, folder(word(), check.GATE_LIBRARY_FILE))
    assert check.script_judgment(powershell_script(), code, data=False) == (False, code, True)


@pytest.mark.parametrize("catalog_script", check.CATALOG_SCRIPTS)
def test_must_judge_a_script_running_a_gate_step_a_gate(catalog_script: str) -> None:
    code = line(check.CALL_OPERATOR, catalog_script)
    assert picks.last(check.script_judgment(powershell_script(), code, data=False))


@pytest.mark.parametrize("member", [command_history.DOTNET, line(command_history.NPM, command_history.RUN_WORD)])
def test_must_judge_a_script_running_steps_through_a_variable_a_gate(member: str) -> None:
    code = line(member, variable())
    assert picks.last(check.script_judgment(powershell_script(), code, data=False))


def test_must_judge_a_script_named_for_a_gate_a_gate() -> None:
    assert picks.last(check.script_judgment(folder(word(), workspace_names.GATE_PS1), work(), data=False))


def test_control_a_script_doing_only_work_is_no_gate() -> None:
    assert not picks.last(check.script_judgment(powershell_script(), source(work(), work()), data=False))


@pytest.mark.parametrize("catalog_script", check.CATALOG_SCRIPTS)
def test_control_a_gate_step_named_only_in_comments_makes_no_gate(catalog_script: str) -> None:
    step = catalog_script
    commented = source(line(COMMENT, step), check.COMMENT_BLOCK_OPEN + step + check.COMMENT_BLOCK_CLOSE, work())
    assert not picks.last(check.script_judgment(powershell_script(), commented, data=False))


@pytest.mark.parametrize("catalog_script", check.CATALOG_SCRIPTS)
def test_must_judge_a_gate_step_in_code_beside_the_same_step_in_a_comment_a_gate(catalog_script: str) -> None:
    step = catalog_script
    assert picks.last(
        check.script_judgment(powershell_script(), source(line(COMMENT, step), line(word(), step)), data=False)
    )


@pytest.mark.parametrize("catalog_script", check.CATALOG_SCRIPTS)
def test_control_a_script_listed_as_data_is_exempt_whatever_steps_it_names(catalog_script: str) -> None:
    code = line(word(), catalog_script)
    assert check.script_judgment(powershell_script(), code, data=True) == (True, code, False)


@pytest.mark.parametrize("catalog_script", check.CATALOG_SCRIPTS)
def test_must_take_a_script_the_setting_lists_out_of_the_gate(catalog_script: str) -> None:
    bench = Bench()
    path = bench.data_script(powershell_script(), line(check.CALL_OPERATOR, catalog_script))
    assert check.classify(powershell_command(path), cadence=bench.cadence) is None


@pytest.mark.parametrize("catalog_script", check.CATALOG_SCRIPTS)
def test_control_the_same_script_unlisted_is_a_gate(catalog_script: str) -> None:
    bench = Bench()
    _, path = bench.workspace_script(powershell_script(), line(check.CALL_OPERATOR, catalog_script))
    assert check.classify(powershell_command(path), cadence=bench.cadence) == check.SCRIPT


@pytest.mark.parametrize("catalog_script", check.CATALOG_SCRIPTS)
def test_must_judge_a_skill_call_by_the_script_its_action_maps_to(catalog_script: str) -> None:
    bench = Bench()
    relative, _ = bench.workspace_script(powershell_script(), line(check.CALL_OPERATOR, catalog_script))
    action = word()
    bootstrap = bench.skill_bootstrap(action, relative)
    assert check.classify(python_command(bootstrap, action), cadence=bench.cadence) == check.SCRIPT


@pytest.mark.parametrize("catalog_script", check.CATALOG_SCRIPTS)
def test_control_a_skill_call_naming_an_unmapped_action_is_judged_as_itself(catalog_script: str) -> None:
    bench = Bench()
    relative, _ = bench.workspace_script(powershell_script(), line(check.CALL_OPERATOR, catalog_script))
    bootstrap = bench.skill_bootstrap(word(), relative)
    assert check.classify(python_command(bootstrap, word()), cadence=bench.cadence) is None
