from harness.hooks import gate_cadence_check as check
from harness.shared import git_args, pytest_args, python_args, workspace_names
from tests import picks
from tests.hooks.cadence_bench import (
    ASSIGN,
    CLOSE_LIST,
    DOT,
    VARIABLE,
    call,
    gate_path,
    import_line,
    launch,
    listed,
    powershell_harness,
    powershell_script,
    python_harness,
    python_script,
    single_quoted,
    source,
)
from tests.words import folder, line, quoted, word

HELPER_LAUNCH = """\
{} {}
def {}():
    return [{}, {}]
{}.{}({}())
"""


def runs_a_gate_step(code: str) -> bool:
    return check.is_gate_step(check.code_text(check.launched_text(code)))


def tools_path() -> str:
    return single_quoted(folder(word(), word()))


def package_import(*parts: str) -> str:
    return import_line(DOT.join((check.PACKAGE_NAME, *parts)))


def path_mutation() -> str:
    return call(check.SYS_PATH + DOT + picks.first(check.PATH_MUTATIONS), tools_path())


def test_must_name_the_gate_a_call_operator_runs_by_a_single_quoted_path() -> None:
    assert check.invoked_gate_target(line(check.CALL_OPERATOR, single_quoted(gate_path()))) == workspace_names.GATE_PS1


def test_must_name_the_gate_a_call_operator_runs_by_a_double_quoted_path() -> None:
    assert check.invoked_gate_target(line(check.CALL_OPERATOR, quoted(gate_path()))) == workspace_names.GATE_PS1


def test_control_a_quoted_gate_path_with_no_runner_runs_nothing() -> None:
    assert check.invoked_gate_target(line(word(), quoted(gate_path()))) is None


def test_control_a_gate_path_handed_to_a_reader_beside_another_operand_runs_nothing() -> None:
    assert check.invoked_gate_target(line(word(), single_quoted(gate_path()), single_quoted(word()))) is None


def test_must_name_the_harness_pwsh_runs() -> None:
    harness = powershell_harness()
    assert check.invoked_gate_target(line(check.PWSH, check.FILE_OPTION, folder(word(), harness))) == harness


def test_must_name_the_harness_a_python_launcher_runs() -> None:
    harness = python_harness()
    code = source(import_line(check.SUBPROCESS), launch(quoted(check.PYTHON), quoted(folder(word(), harness))))
    assert check.invoked_gate_target(code, python=True) == harness


def test_must_name_a_gate_held_in_a_variable_then_run() -> None:
    name = word()
    code = source(VARIABLE + name + ASSIGN + single_quoted(gate_path()), line(check.CALL_OPERATOR, VARIABLE + name))
    assert check.invoked_gate_target(code) == workspace_names.GATE_PS1


def test_control_a_gate_path_inside_a_quoted_command_string_runs_nothing() -> None:
    command = quoted(line(check.PWSH, check.FILE_OPTION, gate_path()))
    assert check.invoked_gate_target(VARIABLE + word() + ASSIGN + command) is None


def test_control_a_call_operator_inside_a_quoted_string_runs_nothing() -> None:
    command = quoted(line(check.CALL_OPERATOR, single_quoted(gate_path())))
    assert check.invoked_gate_target(VARIABLE + word() + ASSIGN + command) is None


def test_control_compiling_a_harness_runs_nothing() -> None:
    compiled = call(check.PY_COMPILE + DOT + word(), single_quoted(folder(word(), python_harness())))
    assert check.invoked_gate_target(source(import_line(check.PY_COMPILE), compiled), python=True) is None


def test_control_a_git_launch_naming_a_harness_runs_nothing() -> None:
    shown = launch(single_quoted(git_args.GIT), single_quoted(word()), single_quoted(folder(word(), python_harness())))
    assert check.invoked_gate_target(source(import_line(check.SUBPROCESS), shown), python=True) is None


def test_control_a_planner_that_builds_a_pytest_argv_and_launches_only_git_runs_no_test() -> None:
    planned = word() + ASSIGN + listed(quoted(check.PYTHON), quoted(python_args.MODULE_OPTION), quoted(check.PYTEST))
    code = source(import_line(check.SUBPROCESS), planned, launch(quoted(git_args.GIT), quoted(word())))
    assert check.script_test_call(code, python=True) is None


def test_must_name_the_pytest_argv_a_planner_hands_its_launcher() -> None:
    name = word()
    planned = name + ASSIGN + listed(quoted(check.PYTHON), quoted(python_args.MODULE_OPTION), quoted(check.PYTEST))
    code = source(import_line(check.SUBPROCESS), planned, call(check.SUBPROCESS + DOT + word(), name))
    assert check.script_test_call(code, python=True) == quoted(check.PYTEST) + CLOSE_LIST


def test_must_name_an_import_of_pytest_whatever_the_file_launches() -> None:
    code = source(import_line(check.PYTEST), call(check.PYTEST + DOT + word(), listed()))
    assert check.script_test_call(code, python=True) == import_line(check.PYTEST)


def test_control_a_script_printing_a_gate_tool_s_name_runs_no_gate_step() -> None:
    printed = call(word(), quoted(line(check.MYPY, word())), check.MYPY + DOT + word())
    assert not runs_a_gate_step(source(import_line(check.MYPY + DOT + word()), printed))


def test_must_find_a_gate_tool_handed_to_a_launcher_directly() -> None:
    assert runs_a_gate_step(source(import_line(check.SUBPROCESS), launch(quoted(check.MYPY), quoted(DOT))))


def test_must_find_a_gate_tool_handed_to_a_launcher_through_a_variable() -> None:
    name = word()
    held = name + ASSIGN + quoted(line(check.MYPY, DOT))
    assert runs_a_gate_step(source(import_line(check.SUBPROCESS), held, call(check.SUBPROCESS + DOT + word(), name)))


def test_must_find_a_gate_tool_a_helper_returns_to_a_launcher() -> None:
    helper = word()
    code = HELPER_LAUNCH.format(
        check.IMPORT, check.SUBPROCESS, helper, quoted(check.MYPY), quoted(DOT), check.SUBPROCESS, word(), helper
    )
    assert runs_a_gate_step(code)


def test_control_a_tracked_program_importing_its_sibling_module_runs_no_test() -> None:
    code = source(path_mutation(), package_import(word()))
    assert check.script_test_call(code, python=True, program=True) is None


def test_must_name_a_scratch_script_s_import_after_a_path_change() -> None:
    statement = package_import(word())
    assert check.script_test_call(source(path_mutation(), statement), python=True) == statement


def test_must_name_the_import_statement_the_script_holds_not_a_rebuilt_one() -> None:
    statement = line(check.FROM, DOT.join((check.PACKAGE_NAME, word())), check.IMPORT, word())
    assert check.script_test_call(source(path_mutation(), statement), python=True) == statement


def test_must_name_a_tracked_program_s_import_of_a_test_module() -> None:
    statement = package_import(pytest_args.TEST_PREFIX + word())
    code = source(path_mutation(), package_import(word()), statement)
    assert check.script_test_call(code, python=True, program=True) == statement


def test_control_an_import_with_no_path_change_runs_no_test() -> None:
    assert check.script_test_call(source(tools_path(), package_import(word())), python=True) is None


def test_must_judge_a_script_named_as_the_gate_a_gate_whatever_it_holds() -> None:
    body = line(word(), word())
    assert check.script_judgment(folder(word(), workspace_names.GATE_PS1), body, data=False) == (False, body, True)


def test_control_the_same_text_under_another_name_is_no_gate() -> None:
    body = line(word(), word())
    assert check.script_judgment(folder(word(), python_script()), body, data=False) == (False, body, False)


def test_must_exempt_a_script_listed_as_data_whatever_it_runs() -> None:
    body = source(word(), line(check.MYPY, word()))
    assert check.script_judgment(folder(word(), powershell_script()), body, data=True) == (True, body, False)


def test_control_a_script_running_a_gate_step_unlisted_is_a_gate() -> None:
    body = source(word(), line(check.MYPY, word()))
    assert check.script_judgment(folder(word(), powershell_script()), body, data=False) == (False, body, True)
