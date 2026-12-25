import pytest

from harness.hooks import command_history
from harness.hooks import gate_cadence_check as check
from harness.shared import git_args, pytest_args, python_args, workspace_names
from harness.testing import generated
from tests import picks
from tests.hooks.cadence_bench import DOT, Bench, call
from tests.words import folder, line, quoted, word

COLON = ":"
HYPHEN = "-"
LONG_OPTION = "--"
JOINERS = ("; ", " | ")


def classified(command: str) -> str | None:
    return check.classify(command, cadence=Bench().cadence)


def path() -> str:
    return quoted(folder(word(), word()))


def spellings(name: str, suffix: str) -> tuple[str, str]:
    return name, name + suffix


@pytest.mark.parametrize("read_only_git_verb", check.READ_ONLY_GIT_VERBS)
def test_control_a_read_only_git_command_is_no_gate_step(read_only_git_verb: str) -> None:
    assert classified(line(git_args.GIT, read_only_git_verb, word())) is None


@pytest.mark.parametrize("read_only_reader", check.READ_ONLY_READERS)
@pytest.mark.parametrize("joiner", JOINERS)
def test_must_classify_a_read_only_head_that_pipes_into_an_evaluator_by_what_it_runs(
    read_only_reader: str, joiner: str
) -> None:
    reader = line(read_only_reader, word())
    command = reader + joiner + line(command_history.DOTNET, check.TEST_WORD)
    assert classified(command) == check.INLINE


def catalog(catalog_script: str = picks.first(check.CATALOG_SCRIPTS)) -> str:
    return folder(word(), catalog_script)


@pytest.mark.parametrize("read_only_reader", check.READ_ONLY_READERS)
def test_control_a_reader_naming_a_harness_reads_it(read_only_reader: str) -> None:
    harness = folder(word(), pytest_args.TEST_PREFIX + word() + workspace_names.PYTHON_SUFFIX)
    assert classified(line(read_only_reader, quoted(harness))) is None


@pytest.mark.parametrize("read_only_git_verb", check.READ_ONLY_GIT_VERBS)
def test_control_a_git_read_naming_a_catalog_script_reads_it(read_only_git_verb: str) -> None:
    directory = line(check.GIT_DIRECTORY_OPTION, path())
    read = line(git_args.GIT, directory, read_only_git_verb, LONG_OPTION, catalog())
    assert classified(read) is None


@pytest.mark.parametrize("read_only_reader", check.READ_ONLY_READERS)
def test_control_a_reader_naming_a_catalog_script_reads_it(read_only_reader: str) -> None:
    assert classified(line(read_only_reader, quoted(catalog()))) is None


@pytest.mark.parametrize("read_only_reader", check.READ_ONLY_READERS)
@pytest.mark.parametrize("evaluator", check.EVALUATORS)
def test_must_classify_a_reader_piped_into_an_evaluator_by_the_catalog_it_names(
    read_only_reader: str, evaluator: str
) -> None:
    reader = line(read_only_reader, quoted(catalog()))
    assert classified(reader + picks.second(JOINERS) + evaluator) == check.INLINE


@pytest.mark.parametrize("read_only_git_verb", check.READ_ONLY_GIT_VERBS)
@pytest.mark.parametrize("npm_step_script", check.NPM_STEP_SCRIPTS)
@pytest.mark.parametrize("joiner", JOINERS)
def test_must_classify_a_git_read_joined_to_a_gate_step_by_the_step(
    read_only_git_verb: str, npm_step_script: str, joiner: str
) -> None:
    read = line(git_args.GIT, check.GIT_DIRECTORY_OPTION, path(), read_only_git_verb)
    step = line(command_history.NPM, command_history.RUN_WORD, npm_step_script)
    assert classified(read + joiner + step) == check.INLINE


@pytest.mark.parametrize("catalog_script", check.CATALOG_SCRIPTS)
def test_must_classify_a_catalog_script_run_by_the_call_operator_as_a_gate_step(catalog_script: str) -> None:
    assert (
        classified(line(check.CALL_OPERATOR, quoted(catalog(catalog_script=catalog_script)), HYPHEN + word(), word()))
        == check.INLINE
    )


@pytest.mark.parametrize("catalog_script", check.CATALOG_SCRIPTS)
def test_must_classify_a_catalog_script_on_disk_as_a_gate_step_whatever_its_body_names(catalog_script: str) -> None:
    bench = Bench()
    path_on_disk = bench.script(catalog_script, line(word(), word()))
    command = line(check.PWSH, check.FILE_OPTION, quoted(path_on_disk), HYPHEN + word(), word())
    assert check.classify(command, cadence=bench.cadence) == check.INLINE


def test_control_a_dotnet_verb_no_step_names_is_no_gate_step() -> None:
    assert classified(line(command_history.DOTNET, word(), word())) is None


def test_control_a_dotnet_option_alone_is_no_gate_step() -> None:
    assert classified(line(command_history.DOTNET, LONG_OPTION + word())) is None


def test_control_a_hyphenated_build_tool_is_no_build() -> None:
    assert classified(line(command_history.DOTNET, command_history.BUILD_WORD + HYPHEN + word(), word())) is None


def test_control_an_npm_command_no_step_names_is_setup() -> None:
    assert classified(line(command_history.NPM, word())) is None


def test_control_the_synthetic_walker_is_no_gate_step() -> None:
    assert classified(line(command_history.NPM, command_history.RUN_WORD, check.SYNTHETIC_SCRIPT)) is None


def test_control_an_npm_script_no_step_names_is_no_gate_step() -> None:
    assert classified(line(command_history.NPM, command_history.RUN_WORD, word() + COLON + word())) is None


@pytest.mark.parametrize("python_launcher", check.PYTHON_LAUNCHERS)
def test_control_a_module_pip_install_naming_pytest_is_setup(python_launcher: str) -> None:
    launcher = python_launcher
    command = line(launcher, python_args.MODULE_OPTION, check.PIP, check.INSTALL_WORD, check.PYTEST, word())
    assert classified(command) is None


def test_control_a_bare_pip_install_naming_pytest_is_setup() -> None:
    assert classified(line(check.PIP + check.VERSION_THREE, check.INSTALL_WORD, check.PYTEST)) is None


@pytest.mark.parametrize("joiner", JOINERS)
def test_must_classify_a_pytest_run_joined_after_a_pip_install_as_a_gate_step(joiner: str) -> None:
    install = line(check.PIP, check.INSTALL_WORD, check.PYTEST)
    run = line(check.PYTHON, python_args.MODULE_OPTION, check.PYTEST, word())
    assert classified(install + joiner + run) == check.INLINE


def test_control_a_ruff_format_rewriting_files_is_an_edit() -> None:
    assert (
        classified(
            line(
                check.PYTHON,
                python_args.MODULE_OPTION,
                command_history.RUFF,
                command_history.FORMAT_WORD,
                word(),
                word(),
            )
        )
        is None
    )


@pytest.mark.parametrize("format_report_option", command_history.FORMAT_REPORT_OPTIONS)
def test_must_classify_a_ruff_format_that_only_reports_as_a_gate_step(format_report_option: str) -> None:
    report = format_report_option
    assert classified(line(command_history.RUFF, command_history.FORMAT_WORD, report, word())) == check.INLINE


def test_must_classify_a_ruff_fix_selecting_a_reported_rule_as_a_gate_step() -> None:
    rules = command_history.IMPORT_SORT_RULE + command_history.RULE_SEPARATOR + generated.uppercase_token()
    command = line(
        command_history.RUFF,
        command_history.CHECK_WORD,
        command_history.FIX_OPTION,
        command_history.SELECT_OPTION,
        rules,
    )
    assert classified(command) == check.INLINE


def test_control_a_jb_option_alone_is_no_gate_step() -> None:
    assert classified(line(command_history.JB, LONG_OPTION + word())) is None


def test_control_a_blank_command_is_no_gate_step() -> None:
    assert classified(generated.blank()) is None


def test_control_a_plain_dotnet_build_of_a_path_is_the_proof_a_gate_needs() -> None:
    assert (
        classified(line(command_history.DOTNET, command_history.BUILD_WORD, path(), LONG_OPTION + word(), word()))
        is None
    )


@pytest.mark.parametrize("member", tuple(check.OPTION_LEADS))
@pytest.mark.parametrize("target_option", check.TARGET_OPTIONS)
def test_must_classify_a_dotnet_build_naming_a_target_as_a_gate_step(member: str, target_option: str) -> None:
    lead = member
    target = lead + target_option + COLON + word()
    assert classified(line(command_history.DOTNET, command_history.BUILD_WORD, path(), target)) == check.INLINE


@pytest.mark.parametrize("joiner", JOINERS)
def test_must_classify_a_dotnet_build_joined_to_a_test_run_as_a_gate_step(joiner: str) -> None:
    build = line(command_history.DOTNET, command_history.BUILD_WORD, path())
    assert classified(build + joiner + line(command_history.DOTNET, check.TEST_WORD)) == check.INLINE


def test_must_classify_a_dotnet_build_naming_no_path_as_a_gate_step() -> None:
    assert classified(line(command_history.DOTNET, command_history.BUILD_WORD)) == check.INLINE


@pytest.mark.parametrize("dotnet_step_verb", check.DOTNET_STEP_VERBS)
def test_must_classify_each_dotnet_step_verb_as_a_gate_step(dotnet_step_verb: str) -> None:
    assert classified(line(command_history.DOTNET, dotnet_step_verb, word())) == check.INLINE


def test_must_classify_a_coverage_collection_as_a_gate_step() -> None:
    assert classified(line(check.DOTNET_COVERAGE, check.COLLECT_WORD, word())) == check.INLINE


@pytest.mark.parametrize("npm_test_word", check.NPM_TEST_WORDS)
def test_must_classify_an_npm_test_as_a_gate_step(npm_test_word: str) -> None:
    assert classified(line(command_history.NPM, npm_test_word)) == check.INLINE


@pytest.mark.parametrize("npm_step_script", check.NPM_STEP_SCRIPTS)
@pytest.mark.parametrize("run", spellings(command_history.RUN_WORD, command_history.RUN_SCRIPT_SUFFIX))
def test_must_classify_an_npm_step_script_as_a_gate_step(npm_step_script: str, run: str) -> None:
    assert classified(line(command_history.NPM, run, npm_step_script)) == check.INLINE


@pytest.mark.parametrize("npm_step_script", check.NPM_STEP_SCRIPTS)
@pytest.mark.parametrize("run", spellings(command_history.RUN_WORD, command_history.RUN_SCRIPT_SUFFIX))
def test_must_classify_an_npm_step_scripts_suffixed_form_as_a_gate_step(npm_step_script: str, run: str) -> None:
    assert classified(line(command_history.NPM, run, npm_step_script + COLON + word())) == check.INLINE


@pytest.mark.parametrize("npx_step", check.NPX_STEPS)
def test_must_classify_each_npx_step_as_a_gate_step(npx_step: tuple[str, ...]) -> None:
    assert classified(line(check.NPX, *npx_step, word())) == check.INLINE


@pytest.mark.parametrize("vitest", spellings(check.VITEST, check.CMD_SUFFIX))
def test_must_classify_a_vitest_run_as_a_gate_step(vitest: str) -> None:
    assert classified(line(vitest, command_history.RUN_WORD)) == check.INLINE


@pytest.mark.parametrize("ng_step", check.NG_STEPS)
def test_must_classify_an_angular_step_as_a_gate_step(ng_step: str) -> None:
    assert classified(line(check.NG, ng_step)) == check.INLINE


@pytest.mark.parametrize("py_test_spelling", check.PY_TEST_SPELLINGS)
def test_must_classify_pytest_run_as_a_module_as_a_gate_step(py_test_spelling: str) -> None:
    spelling = py_test_spelling
    assert classified(line(check.PYTHON, python_args.MODULE_OPTION, spelling, word())) == check.INLINE


def test_must_classify_pytest_started_as_a_process_as_a_gate_step() -> None:
    command = line(check.START_PROCESS, check.FILE_PATH_OPTION, check.PYTEST + check.EXE_SUFFIX)
    assert classified(command) == check.INLINE


def test_must_classify_a_pytest_main_call_as_a_gate_step() -> None:
    assert classified(call(check.PYTEST_MAIN, word())) == check.INLINE


def test_must_classify_a_pester_run_as_a_gate_step() -> None:
    assert classified(line(picks.first(check.PESTER_RUNS), word())) == check.INLINE


def test_must_classify_a_ruff_check_as_a_gate_step() -> None:
    assert classified(line(command_history.RUFF, command_history.CHECK_WORD, word())) == check.INLINE


def test_must_classify_poetry_check_as_a_gate_step() -> None:
    assert classified(line(check.POETRY, command_history.CHECK_WORD)) == check.INLINE


def test_must_classify_mypy_over_paths_as_a_gate_step() -> None:
    assert classified(line(check.MYPY, word(), word())) == check.INLINE


@pytest.mark.parametrize("mypy_version_option", check.MYPY_VERSION_OPTIONS)
def test_control_mypy_asked_its_version_is_no_gate_step(mypy_version_option: str) -> None:
    assert classified(line(check.MYPY, mypy_version_option)) is None


def test_must_classify_a_test_executable_as_a_gate_step() -> None:
    executable = word() + check.TESTS_SUFFIX + DOT + word() + check.EXE_SUFFIX
    assert classified(line(executable, word())) == check.INLINE


@pytest.mark.parametrize("jb", spellings(command_history.JB, check.EXE_SUFFIX))
def test_must_classify_the_resharper_inspection_as_a_gate_step(jb: str) -> None:
    assert classified(line(jb, check.INSPECTCODE, path(), LONG_OPTION + word())) == check.INLINE


@pytest.mark.parametrize("scanner", spellings(check.SONAR_SCANNER, check.BATCH_SUFFIX))
def test_must_classify_the_sonar_scanner_by_either_name_as_a_gate_step(scanner: str) -> None:
    assert classified(line(scanner, word())) == check.INLINE


def test_must_classify_the_sonar_scanner_by_its_full_path_as_a_gate_step() -> None:
    install = folder(
        word(), check.SONAR_SCANNER + HYPHEN + word(), check.BIN_FOLDER, check.SONAR_SCANNER + check.BATCH_SUFFIX
    )
    assert classified(line(check.CALL_OPERATOR, quoted(install), word())) == check.INLINE


def test_control_another_program_in_the_sonar_scanner_install_is_not_the_scanner() -> None:
    program = folder(word(), check.SONAR_SCANNER + HYPHEN + word(), word(), check.BIN_FOLDER, word() + check.EXE_SUFFIX)
    assert classified(line(check.CALL_OPERATOR, quoted(program), HYPHEN + word())) is None
