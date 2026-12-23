import pytest

from harness.hooks import command_history
from harness.hooks import gate_cadence_check as gate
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
    return gate.classify(command, cadence=Bench().cadence)


def path() -> str:
    return quoted(folder(word(), word()))


def spellings(name: str, suffix: str) -> tuple[str, str]:
    return name, name + suffix


@pytest.mark.parametrize("read_only_git_verb", gate.READ_ONLY_GIT_VERBS)
def test_control_a_read_only_git_command_is_no_gate_step(read_only_git_verb: str) -> None:
    assert classified(line(git_args.GIT, read_only_git_verb, word())) is None


@pytest.mark.parametrize("read_only_reader", gate.READ_ONLY_READERS)
@pytest.mark.parametrize("joiner", JOINERS)
def test_must_classify_a_read_only_head_that_pipes_into_an_evaluator_by_what_it_runs(
    read_only_reader: str, joiner: str
) -> None:
    reader = line(read_only_reader, word())
    command = reader + joiner + line(command_history.DOTNET, gate.TEST_WORD)
    assert classified(command) == gate.INLINE


def catalog(catalog_script: str = picks.first(gate.CATALOG_SCRIPTS)) -> str:
    return folder(word(), catalog_script)


@pytest.mark.parametrize("read_only_reader", gate.READ_ONLY_READERS)
def test_control_a_reader_naming_a_harness_reads_it(read_only_reader: str) -> None:
    harness = folder(word(), pytest_args.TEST_PREFIX + word() + workspace_names.PYTHON_SUFFIX)
    assert classified(line(read_only_reader, quoted(harness))) is None


@pytest.mark.parametrize("read_only_git_verb", gate.READ_ONLY_GIT_VERBS)
def test_control_a_git_read_naming_a_catalog_script_reads_it(read_only_git_verb: str) -> None:
    directory = line(gate.GIT_DIRECTORY_OPTION, path())
    read = line(git_args.GIT, directory, read_only_git_verb, LONG_OPTION, catalog())
    assert classified(read) is None


@pytest.mark.parametrize("read_only_reader", gate.READ_ONLY_READERS)
def test_control_a_reader_naming_a_catalog_script_reads_it(read_only_reader: str) -> None:
    assert classified(line(read_only_reader, quoted(catalog()))) is None


@pytest.mark.parametrize("read_only_reader", gate.READ_ONLY_READERS)
@pytest.mark.parametrize("evaluator", gate.EVALUATORS)
def test_must_classify_a_reader_piped_into_an_evaluator_by_the_catalog_it_names(
    read_only_reader: str, evaluator: str
) -> None:
    reader = line(read_only_reader, quoted(catalog()))
    assert classified(reader + picks.second(JOINERS) + evaluator) == gate.INLINE


@pytest.mark.parametrize("read_only_git_verb", gate.READ_ONLY_GIT_VERBS)
@pytest.mark.parametrize("npm_step_script", gate.NPM_STEP_SCRIPTS)
@pytest.mark.parametrize("joiner", JOINERS)
def test_must_classify_a_git_read_joined_to_a_gate_step_by_the_step(
    read_only_git_verb: str, npm_step_script: str, joiner: str
) -> None:
    read = line(git_args.GIT, gate.GIT_DIRECTORY_OPTION, path(), read_only_git_verb)
    step = line(command_history.NPM, command_history.RUN_WORD, npm_step_script)
    assert classified(read + joiner + step) == gate.INLINE


@pytest.mark.parametrize("catalog_script", gate.CATALOG_SCRIPTS)
def test_must_classify_a_catalog_script_run_by_the_call_operator_as_a_gate_step(catalog_script: str) -> None:
    assert (
        classified(line(gate.CALL_OPERATOR, quoted(catalog(catalog_script=catalog_script)), HYPHEN + word(), word()))
        == gate.INLINE
    )


@pytest.mark.parametrize("catalog_script", gate.CATALOG_SCRIPTS)
def test_must_classify_a_catalog_script_on_disk_as_a_gate_step_whatever_its_body_names(catalog_script: str) -> None:
    bench = Bench()
    path_on_disk = bench.script(catalog_script, line(word(), word()))
    command = line(gate.PWSH, gate.FILE_OPTION, quoted(path_on_disk), HYPHEN + word(), word())
    assert gate.classify(command, cadence=bench.cadence) == gate.INLINE


def test_control_a_dotnet_verb_no_step_names_is_no_gate_step() -> None:
    assert classified(line(command_history.DOTNET, word(), word())) is None


def test_control_a_dotnet_option_alone_is_no_gate_step() -> None:
    assert classified(line(command_history.DOTNET, LONG_OPTION + word())) is None


def test_control_a_hyphenated_build_tool_is_no_build() -> None:
    assert classified(line(command_history.DOTNET, command_history.BUILD_WORD + HYPHEN + word(), word())) is None


def test_control_an_npm_command_no_step_names_is_setup() -> None:
    assert classified(line(command_history.NPM, word())) is None


def test_control_the_synthetic_walker_is_no_gate_step() -> None:
    assert classified(line(command_history.NPM, command_history.RUN_WORD, gate.SYNTHETIC_SCRIPT)) is None


def test_control_an_npm_script_no_step_names_is_no_gate_step() -> None:
    assert classified(line(command_history.NPM, command_history.RUN_WORD, word() + COLON + word())) is None


@pytest.mark.parametrize("python_launcher", gate.PYTHON_LAUNCHERS)
def test_control_a_module_pip_install_naming_pytest_is_setup(python_launcher: str) -> None:
    launcher = python_launcher
    command = line(launcher, python_args.MODULE_OPTION, gate.PIP, gate.INSTALL_WORD, gate.PYTEST, word())
    assert classified(command) is None


def test_control_a_bare_pip_install_naming_pytest_is_setup() -> None:
    assert classified(line(gate.PIP + gate.VERSION_THREE, gate.INSTALL_WORD, gate.PYTEST)) is None


@pytest.mark.parametrize("joiner", JOINERS)
def test_must_classify_a_pytest_run_joined_after_a_pip_install_as_a_gate_step(joiner: str) -> None:
    install = line(gate.PIP, gate.INSTALL_WORD, gate.PYTEST)
    run = line(gate.PYTHON, python_args.MODULE_OPTION, gate.PYTEST, word())
    assert classified(install + joiner + run) == gate.INLINE


def test_control_a_ruff_format_rewriting_files_is_an_edit() -> None:
    assert (
        classified(
            line(
                gate.PYTHON,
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
    assert classified(line(command_history.RUFF, command_history.FORMAT_WORD, report, word())) == gate.INLINE


def test_must_classify_a_ruff_fix_selecting_a_reported_rule_as_a_gate_step() -> None:
    rules = command_history.IMPORT_SORT_RULE + command_history.RULE_SEPARATOR + generated.uppercase_token()
    command = line(
        command_history.RUFF,
        command_history.CHECK_WORD,
        command_history.FIX_OPTION,
        command_history.SELECT_OPTION,
        rules,
    )
    assert classified(command) == gate.INLINE


def test_control_a_jb_option_alone_is_no_gate_step() -> None:
    assert classified(line(command_history.JB, LONG_OPTION + word())) is None


def test_control_a_blank_command_is_no_gate_step() -> None:
    assert classified(generated.blank()) is None


def test_control_a_plain_dotnet_build_of_a_path_is_the_proof_a_gate_needs() -> None:
    assert (
        classified(line(command_history.DOTNET, command_history.BUILD_WORD, path(), LONG_OPTION + word(), word()))
        is None
    )


@pytest.mark.parametrize("member", tuple(gate.OPTION_LEADS))
@pytest.mark.parametrize("target_option", gate.TARGET_OPTIONS)
def test_must_classify_a_dotnet_build_naming_a_target_as_a_gate_step(member: str, target_option: str) -> None:
    lead = member
    target = lead + target_option + COLON + word()
    assert classified(line(command_history.DOTNET, command_history.BUILD_WORD, path(), target)) == gate.INLINE


@pytest.mark.parametrize("joiner", JOINERS)
def test_must_classify_a_dotnet_build_joined_to_a_test_run_as_a_gate_step(joiner: str) -> None:
    build = line(command_history.DOTNET, command_history.BUILD_WORD, path())
    assert classified(build + joiner + line(command_history.DOTNET, gate.TEST_WORD)) == gate.INLINE


def test_must_classify_a_dotnet_build_naming_no_path_as_a_gate_step() -> None:
    assert classified(line(command_history.DOTNET, command_history.BUILD_WORD)) == gate.INLINE


@pytest.mark.parametrize("dotnet_step_verb", gate.DOTNET_STEP_VERBS)
def test_must_classify_each_dotnet_step_verb_as_a_gate_step(dotnet_step_verb: str) -> None:
    assert classified(line(command_history.DOTNET, dotnet_step_verb, word())) == gate.INLINE


def test_must_classify_a_coverage_collection_as_a_gate_step() -> None:
    assert classified(line(gate.DOTNET_COVERAGE, gate.COLLECT_WORD, word())) == gate.INLINE


@pytest.mark.parametrize("npm_test_word", gate.NPM_TEST_WORDS)
def test_must_classify_an_npm_test_as_a_gate_step(npm_test_word: str) -> None:
    assert classified(line(command_history.NPM, npm_test_word)) == gate.INLINE


@pytest.mark.parametrize("npm_step_script", gate.NPM_STEP_SCRIPTS)
@pytest.mark.parametrize("run", spellings(command_history.RUN_WORD, command_history.RUN_SCRIPT_SUFFIX))
def test_must_classify_an_npm_step_script_as_a_gate_step(npm_step_script: str, run: str) -> None:
    assert classified(line(command_history.NPM, run, npm_step_script)) == gate.INLINE


@pytest.mark.parametrize("npm_step_script", gate.NPM_STEP_SCRIPTS)
@pytest.mark.parametrize("run", spellings(command_history.RUN_WORD, command_history.RUN_SCRIPT_SUFFIX))
def test_must_classify_an_npm_step_scripts_suffixed_form_as_a_gate_step(npm_step_script: str, run: str) -> None:
    assert classified(line(command_history.NPM, run, npm_step_script + COLON + word())) == gate.INLINE


@pytest.mark.parametrize("npx_step", gate.NPX_STEPS)
def test_must_classify_each_npx_step_as_a_gate_step(npx_step: tuple[str, ...]) -> None:
    assert classified(line(gate.NPX, *npx_step, word())) == gate.INLINE


@pytest.mark.parametrize("vitest", spellings(gate.VITEST, gate.CMD_SUFFIX))
def test_must_classify_a_vitest_run_as_a_gate_step(vitest: str) -> None:
    assert classified(line(vitest, command_history.RUN_WORD)) == gate.INLINE


@pytest.mark.parametrize("ng_step", gate.NG_STEPS)
def test_must_classify_an_angular_step_as_a_gate_step(ng_step: str) -> None:
    assert classified(line(gate.NG, ng_step)) == gate.INLINE


@pytest.mark.parametrize("py_test_spelling", gate.PY_TEST_SPELLINGS)
def test_must_classify_pytest_run_as_a_module_as_a_gate_step(py_test_spelling: str) -> None:
    spelling = py_test_spelling
    assert classified(line(gate.PYTHON, python_args.MODULE_OPTION, spelling, word())) == gate.INLINE


def test_must_classify_pytest_started_as_a_process_as_a_gate_step() -> None:
    command = line(gate.START_PROCESS, gate.FILE_PATH_OPTION, gate.PYTEST + gate.EXE_SUFFIX)
    assert classified(command) == gate.INLINE


def test_must_classify_a_pytest_main_call_as_a_gate_step() -> None:
    assert classified(call(gate.PYTEST_MAIN, word())) == gate.INLINE


def test_must_classify_a_pester_run_as_a_gate_step() -> None:
    assert classified(line(picks.first(gate.PESTER_RUNS), word())) == gate.INLINE


def test_must_classify_a_ruff_check_as_a_gate_step() -> None:
    assert classified(line(command_history.RUFF, command_history.CHECK_WORD, word())) == gate.INLINE


def test_must_classify_poetry_check_as_a_gate_step() -> None:
    assert classified(line(gate.POETRY, command_history.CHECK_WORD)) == gate.INLINE


def test_must_classify_mypy_over_paths_as_a_gate_step() -> None:
    assert classified(line(gate.MYPY, word(), word())) == gate.INLINE


@pytest.mark.parametrize("mypy_version_option", gate.MYPY_VERSION_OPTIONS)
def test_control_mypy_asked_its_version_is_no_gate_step(mypy_version_option: str) -> None:
    assert classified(line(gate.MYPY, mypy_version_option)) is None


def test_must_classify_a_test_executable_as_a_gate_step() -> None:
    executable = word() + gate.TESTS_SUFFIX + DOT + word() + gate.EXE_SUFFIX
    assert classified(line(executable, word())) == gate.INLINE


@pytest.mark.parametrize("jb", spellings(command_history.JB, gate.EXE_SUFFIX))
def test_must_classify_the_resharper_inspection_as_a_gate_step(jb: str) -> None:
    assert classified(line(jb, gate.INSPECTCODE, path(), LONG_OPTION + word())) == gate.INLINE


@pytest.mark.parametrize("scanner", spellings(gate.SONAR_SCANNER, gate.BATCH_SUFFIX))
def test_must_classify_the_sonar_scanner_by_either_name_as_a_gate_step(scanner: str) -> None:
    assert classified(line(scanner, word())) == gate.INLINE


def test_must_classify_the_sonar_scanner_by_its_full_path_as_a_gate_step() -> None:
    install = folder(
        word(), gate.SONAR_SCANNER + HYPHEN + word(), gate.BIN_FOLDER, gate.SONAR_SCANNER + gate.BATCH_SUFFIX
    )
    assert classified(line(gate.CALL_OPERATOR, quoted(install), word())) == gate.INLINE


def test_control_another_program_in_the_sonar_scanner_install_is_not_the_scanner() -> None:
    program = folder(word(), gate.SONAR_SCANNER + HYPHEN + word(), word(), gate.BIN_FOLDER, word() + gate.EXE_SUFFIX)
    assert classified(line(gate.CALL_OPERATOR, quoted(program), HYPHEN + word())) is None
