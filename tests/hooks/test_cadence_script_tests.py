import os

import pytest

from harness.hooks import gate_cadence_check as check
from harness.shared import gates_checkout, pytest_args, python_args, workspace_names
from tests import picks
from tests.hooks.cadence_bench import (
    ASSIGN,
    CLOSE_LIST,
    DOT,
    OPEN_CALL,
    VARIABLE,
    Bench,
    call,
    import_line,
    launch,
    listed,
    powershell_command,
    powershell_script,
    python_command,
    python_script,
    single_quoted,
    source,
)
from tests.words import folder, line, quoted, word


def work() -> str:
    return line(word(), word())


def package_module(suffix: str) -> str:
    return folder(word(), check.PACKAGE_NAME, word() + suffix)


def library_module(library: str, suffix: str) -> str:
    return folder(word(), library, word() + suffix)


def path_mutation() -> str:
    return call(check.SYS_PATH + DOT + picks.first(check.PATH_MUTATIONS), quoted(folder(word(), word())))


def package_import(*parts: str) -> str:
    return import_line(DOT.join((check.PACKAGE_NAME, *parts)))


def dot_sourced(path: str) -> str:
    return line(check.DOT_SOURCE, OPEN_CALL + line(word(), VARIABLE + word(), path))


def reason(path: str, test: str) -> str:
    return check.GATE_PROTOCOL_HEAD + check.TEST_SCRIPT_REASON.format(script=os.path.basename(path), call=test)


def refusal(bench: Bench, command: str) -> str | None:
    return check.script_abuse(command, bench.workspace, cadence=bench.cadence)


def with_library(bench: Bench) -> str:
    library = word()
    bench.environ[gates_checkout.GATE_LIBRARY] = os.path.join(folder(word(), library), check.GATE_LIBRARY_FILE)
    return library


@pytest.mark.parametrize("pester_run", check.PESTER_RUNS)
def test_must_find_a_pester_run(pester_run: str) -> None:
    run = pester_run
    assert check.script_test_call(source(work(), line(run, word()))) == run


@pytest.mark.parametrize("pester_run", check.PESTER_RUNS)
def test_must_find_a_pester_run_called_by_its_quoted_name(pester_run: str) -> None:
    run = pester_run
    assert check.script_test_call(line(check.CALL_OPERATOR, single_quoted(run), word())) == run


@pytest.mark.parametrize("pester_run", check.PESTER_RUNS)
def test_must_find_a_pester_run_inside_a_quoted_command_line(pester_run: str) -> None:
    run = pester_run
    assert check.script_test_call(line(check.PWSH, word(), quoted(line(run, word())))) == run


@pytest.mark.parametrize("pester_run", check.PESTER_RUNS)
def test_must_find_a_pester_run_inside_a_python_argument_list(pester_run: str) -> None:
    run = pester_run
    code = launch(quoted(check.PWSH), quoted(word()), quoted(line(run, word())))
    assert check.script_test_call(code, python=True) == run


def test_must_find_a_unittest_main_call() -> None:
    assert check.script_test_call(call(check.UNITTEST_MAIN), python=True) == check.UNITTEST_MAIN + OPEN_CALL


@pytest.mark.parametrize("member", [check.PYTEST, check.UNITTEST])
def test_must_find_a_test_framework_imported(member: str) -> None:
    imported = import_line(member)
    assert check.script_test_call(source(imported, work()), python=True) == imported


@pytest.mark.parametrize("member", [check.PYTEST, check.UNITTEST])
def test_must_find_a_test_framework_run_as_a_module(member: str) -> None:
    run = line(python_args.MODULE_OPTION, member)
    assert check.script_test_call(line(check.PYTHON, run)) == run


def test_must_find_a_bare_pytest_run_behind_the_call_operator() -> None:
    run = line(check.CALL_OPERATOR, check.PYTEST)
    assert check.script_test_call(line(run, word())) == run


def test_must_find_a_bare_pytest_run_opening_a_line() -> None:
    assert check.script_test_call(line(check.PYTEST, word())) == check.PYTEST


def test_must_find_a_pytest_run_spelled_in_capitals() -> None:
    assert check.script_test_call(line(check.PYTEST.upper(), word())) == check.PYTEST.upper()


def test_control_a_variable_named_pytest_opening_a_line_runs_no_test() -> None:
    code = source(check.PYTEST.upper() + ASSIGN + call(word()), call(word(), check.PYTEST.upper()))
    assert check.script_test_call(code, python=True) is None


def test_control_the_word_pytest_in_printed_prose_runs_no_test() -> None:
    printed = call(word(), quoted(line(word(), check.PYTEST, word())))
    assert check.script_test_call(printed, python=True) is None


def test_must_find_a_pytest_argument_list_in_a_file_that_starts_a_process() -> None:
    code = launch(check.SYS_EXECUTABLE, quoted(python_args.MODULE_OPTION), quoted(check.PYTEST))
    assert check.script_test_call(code, python=True) == quoted(check.PYTEST) + CLOSE_LIST


def test_control_a_planner_building_a_pytest_argument_list_as_data_runs_no_test() -> None:
    planned = word() + ASSIGN + listed(check.SYS_EXECUTABLE, quoted(python_args.MODULE_OPTION), quoted(check.PYTEST))
    assert check.script_test_call(source(planned, work()), python=True) is None


@pytest.mark.parametrize("py_file_loader", check.PY_FILE_LOADERS)
def test_must_find_a_python_load_of_a_package_module_by_file(py_file_loader: str) -> None:
    loader = py_file_loader
    code = call(loader, quoted(word()), quoted(package_module(workspace_names.PYTHON_SUFFIX)))
    assert check.script_test_call(code, python=True) == loader + OPEN_CALL


@pytest.mark.parametrize("py_file_loader", check.PY_FILE_LOADERS)
def test_control_a_python_file_load_naming_no_package_folder_runs_no_test(py_file_loader: str) -> None:
    code = call(py_file_loader, quoted(word()), quoted(folder(word(), python_script())))
    assert check.script_test_call(code, python=True) is None


@pytest.mark.parametrize("py_file_loader", check.PY_FILE_LOADERS)
def test_control_a_program_loading_its_own_modules_by_file_runs_no_test(py_file_loader: str) -> None:
    code = call(py_file_loader, quoted(word()), quoted(package_module(workspace_names.PYTHON_SUFFIX)))
    assert check.script_test_call(code, python=True, program=True) is None


@pytest.mark.parametrize("py_file_loader", check.PY_FILE_LOADERS)
def test_must_find_a_program_loading_a_test_module_by_file(py_file_loader: str) -> None:
    loader = py_file_loader
    harness = folder(word(), check.PACKAGE_NAME, pytest_args.TEST_PREFIX + word())
    code = call(loader, quoted(word()), quoted(harness))
    assert check.script_test_call(code, python=True, program=True) == loader + OPEN_CALL


def test_must_find_a_package_module_imported_after_a_path_change() -> None:
    statement = package_import(word(), word())
    assert check.script_test_call(source(path_mutation(), statement), python=True) == statement


def test_must_find_a_package_module_imported_from_its_package_after_a_path_change() -> None:
    statement = line(check.FROM, DOT.join((check.PACKAGE_NAME, word())), check.IMPORT, word())
    assert check.script_test_call(source(path_mutation(), statement), python=True) == statement


@pytest.mark.parametrize("path_only_module", sorted(check.PATH_ONLY_MODULES))
def test_control_a_path_only_owner_imported_from_its_package_runs_no_test(path_only_module: str) -> None:
    package, _, owner = path_only_module.rpartition(DOT)
    statement = line(check.FROM, package, check.IMPORT, owner)
    assert check.script_test_call(source(path_mutation(), statement), python=True) is None


@pytest.mark.parametrize("path_only_module", sorted(check.PATH_ONLY_MODULES))
def test_control_a_name_imported_from_a_path_only_owner_runs_no_test(path_only_module: str) -> None:
    statement = line(check.FROM, path_only_module, check.IMPORT, word())
    assert check.script_test_call(source(path_mutation(), statement), python=True) is None


@pytest.mark.parametrize("path_only_module", sorted(check.PATH_ONLY_MODULES))
def test_must_find_a_package_module_imported_beside_a_path_only_owner(path_only_module: str) -> None:
    package, _, owner = path_only_module.rpartition(DOT)
    statement = line(check.FROM, package, check.IMPORT, owner + check.LIST_COMMA, word())
    assert check.script_test_call(source(path_mutation(), statement), python=True) == statement


def test_control_another_package_imported_after_a_path_change_runs_no_test() -> None:
    statement = import_line(DOT.join((word(), word())))
    assert check.script_test_call(source(path_mutation(), statement), python=True) is None


@pytest.mark.parametrize("member", [workspace_names.POWERSHELL_SUFFIX, check.POWERSHELL_MODULE_SUFFIX])
def test_must_find_a_powershell_dot_source_of_a_library_module(member: str) -> None:
    library = word()
    suffix = member
    loaded = dot_sourced(library_module(library, suffix))
    assert check.script_test_call(source(loaded, work()), library=library) == loaded


def test_must_find_a_dot_source_with_no_space_after_the_dot() -> None:
    library = word()
    loaded = (
        check.DOT_SOURCE
        + OPEN_CALL
        + line(word(), VARIABLE + word(), library_module(library, workspace_names.POWERSHELL_SUFFIX))
    )
    assert check.script_test_call(loaded, library=library) == loaded


def test_must_find_a_powershell_module_import_from_the_library_folder() -> None:
    library = word()
    loaded = line(check.IMPORT_MODULE, library_module(library, check.POWERSHELL_MODULE_SUFFIX))
    assert check.script_test_call(loaded, library=library) == loaded


def test_control_with_no_gate_library_configured_a_dot_source_runs_no_test() -> None:
    assert check.script_test_call(dot_sourced(library_module(word(), workspace_names.POWERSHELL_SUFFIX))) is None


def test_control_a_dot_source_from_another_folder_runs_no_test() -> None:
    loaded = dot_sourced(library_module(word(), workspace_names.POWERSHELL_SUFFIX))
    assert check.script_test_call(loaded, library=word()) is None


def test_control_a_program_loading_a_sibling_in_the_library_folder_runs_no_test() -> None:
    library = word()
    path = library_module(library, workspace_names.POWERSHELL_SUFFIX)
    assert check.script_test_call(dot_sourced(path), program=library, library=library) is None


def test_must_find_a_program_elsewhere_reaching_into_the_library_folder() -> None:
    library = word()
    loaded = dot_sourced(library_module(library, workspace_names.POWERSHELL_SUFFIX))
    assert check.script_test_call(loaded, program=word(), library=library) == loaded


def test_control_a_script_that_only_reads_files_runs_no_test() -> None:
    reader = call(word(), call(word(), quoted(folder(word(), word()))) + DOT + call(word()))
    assert check.script_test_call(source(import_line(word()), reader), python=True) is None


@pytest.mark.parametrize("pester_run", check.PESTER_RUNS)
def test_must_refuse_a_session_script_running_pester_naming_the_run(pester_run: str) -> None:
    bench = Bench()
    run = pester_run
    path = bench.script(powershell_script(), line(run, word()))
    assert refusal(bench, powershell_command(path)) == reason(path, run)


def test_must_refuse_a_session_script_dot_sourcing_a_library_module() -> None:
    bench = Bench()
    loaded = dot_sourced(library_module(with_library(bench), workspace_names.POWERSHELL_SUFFIX))
    path = bench.script(powershell_script(), loaded, work())
    assert refusal(bench, powershell_command(path)) == reason(path, loaded)


def test_control_a_session_script_that_only_reads_files_is_no_refusal() -> None:
    bench = Bench()
    path = bench.script(python_script(), import_line(word()), call(word(), quoted(folder(word(), word()))))
    assert refusal(bench, python_command(path)) is None


def test_control_a_reviewed_script_loading_a_library_module_is_its_own_repos_judgment() -> None:
    bench = Bench()
    path = bench.script(
        powershell_script(), dot_sourced(library_module(with_library(bench), workspace_names.POWERSHELL_SUFFIX))
    )
    bench.reviewed_paths.add(path)
    assert refusal(bench, powershell_command(path)) is None
