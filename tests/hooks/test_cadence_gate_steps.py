from harness.hooks import gate_cadence_check as gate
from harness.hooks import transcript_scan
from harness.shared import git_args, pytest_args, python_args, workspace_names
from harness.testing import generated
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


def suffixed_or_not(name: str, suffix: str) -> str:
    return generated.one_of((name, name + suffix))


def test_control_a_read_only_git_command_is_no_gate_step() -> None:
    assert classified(line(git_args.GIT, generated.one_of(gate.READ_ONLY_GIT_VERBS), word())) is None


def test_must_classify_a_read_only_head_that_pipes_into_an_evaluator_by_what_it_runs() -> None:
    reader = line(generated.one_of(gate.READ_ONLY_READERS), word())
    command = reader + generated.one_of(JOINERS) + line(transcript_scan.DOTNET, gate.TEST_WORD)
    assert classified(command) == gate.INLINE


def catalog() -> str:
    return folder(word(), generated.one_of(gate.CATALOG_SCRIPTS))


def test_control_a_reader_naming_a_harness_reads_it() -> None:
    harness = folder(word(), pytest_args.TEST_PREFIX + word() + workspace_names.PYTHON_SUFFIX)
    assert classified(line(generated.one_of(gate.READ_ONLY_READERS), quoted(harness))) is None


def test_control_a_git_read_naming_a_catalog_script_reads_it() -> None:
    directory = line(gate.GIT_DIRECTORY_OPTION, path())
    read = line(git_args.GIT, directory, generated.one_of(gate.READ_ONLY_GIT_VERBS), LONG_OPTION, catalog())
    assert classified(read) is None


def test_control_a_reader_naming_a_catalog_script_reads_it() -> None:
    assert classified(line(generated.one_of(gate.READ_ONLY_READERS), quoted(catalog()))) is None


def test_must_classify_a_reader_piped_into_an_evaluator_by_the_catalog_it_names() -> None:
    reader = line(generated.one_of(gate.READ_ONLY_READERS), quoted(catalog()))
    assert classified(reader + JOINERS[1] + generated.one_of(gate.EVALUATORS)) == gate.INLINE


def test_must_classify_a_git_read_joined_to_a_gate_step_by_the_step() -> None:
    read = line(git_args.GIT, gate.GIT_DIRECTORY_OPTION, path(), generated.one_of(gate.READ_ONLY_GIT_VERBS))
    step = line(transcript_scan.NPM, transcript_scan.RUN_WORD, generated.one_of(gate.NPM_STEP_SCRIPTS))
    assert classified(read + generated.one_of(JOINERS) + step) == gate.INLINE


def test_must_classify_a_catalog_script_run_by_the_call_operator_as_a_gate_step() -> None:
    assert classified(line(gate.CALL_OPERATOR, quoted(catalog()), HYPHEN + word(), word())) == gate.INLINE


def test_must_classify_a_catalog_script_on_disk_as_a_gate_step_whatever_its_body_names() -> None:
    bench = Bench()
    path_on_disk = bench.script(generated.one_of(gate.CATALOG_SCRIPTS), line(word(), word()))
    command = line(gate.PWSH, gate.FILE_OPTION, quoted(path_on_disk), HYPHEN + word(), word())
    assert gate.classify(command, cadence=bench.cadence) == gate.INLINE


def test_control_a_dotnet_verb_no_step_names_is_no_gate_step() -> None:
    assert classified(line(transcript_scan.DOTNET, word(), word())) is None


def test_control_a_dotnet_option_alone_is_no_gate_step() -> None:
    assert classified(line(transcript_scan.DOTNET, LONG_OPTION + word())) is None


def test_control_a_hyphenated_build_tool_is_no_build() -> None:
    assert classified(line(transcript_scan.DOTNET, transcript_scan.BUILD_WORD + HYPHEN + word(), word())) is None


def test_control_an_npm_command_no_step_names_is_setup() -> None:
    assert classified(line(transcript_scan.NPM, word())) is None


def test_control_the_synthetic_walker_is_no_gate_step() -> None:
    assert classified(line(transcript_scan.NPM, transcript_scan.RUN_WORD, gate.SYNTHETIC_SCRIPT)) is None


def test_control_an_npm_script_no_step_names_is_no_gate_step() -> None:
    assert classified(line(transcript_scan.NPM, transcript_scan.RUN_WORD, word() + COLON + word())) is None


def test_control_a_module_pip_install_naming_pytest_is_setup() -> None:
    launcher = generated.one_of(gate.PYTHON_LAUNCHERS)
    command = line(launcher, python_args.MODULE_OPTION, gate.PIP, gate.INSTALL_WORD, gate.PYTEST, word())
    assert classified(command) is None


def test_control_a_bare_pip_install_naming_pytest_is_setup() -> None:
    assert classified(line(gate.PIP + gate.VERSION_THREE, gate.INSTALL_WORD, gate.PYTEST)) is None


def test_must_classify_a_pytest_run_joined_after_a_pip_install_as_a_gate_step() -> None:
    install = line(gate.PIP, gate.INSTALL_WORD, gate.PYTEST)
    run = line(gate.PYTHON, python_args.MODULE_OPTION, gate.PYTEST, word())
    assert classified(install + generated.one_of(JOINERS) + run) == gate.INLINE


def test_control_a_ruff_format_rewriting_files_is_an_edit() -> None:
    assert (
        classified(
            line(
                gate.PYTHON,
                python_args.MODULE_OPTION,
                transcript_scan.RUFF,
                transcript_scan.FORMAT_WORD,
                word(),
                word(),
            )
        )
        is None
    )


def test_must_classify_a_ruff_format_that_only_reports_as_a_gate_step() -> None:
    report = generated.one_of(transcript_scan.FORMAT_REPORT_OPTIONS)
    assert classified(line(transcript_scan.RUFF, transcript_scan.FORMAT_WORD, report, word())) == gate.INLINE


def test_must_classify_a_ruff_fix_selecting_a_reported_rule_as_a_gate_step() -> None:
    rules = transcript_scan.IMPORT_SORT_RULE + transcript_scan.RULE_SEPARATOR + generated.uppercase_token()
    command = line(
        transcript_scan.RUFF,
        transcript_scan.CHECK_WORD,
        transcript_scan.FIX_OPTION,
        transcript_scan.SELECT_OPTION,
        rules,
    )
    assert classified(command) == gate.INLINE


def test_control_a_jb_option_alone_is_no_gate_step() -> None:
    assert classified(line(transcript_scan.JB, LONG_OPTION + word())) is None


def test_control_a_blank_command_is_no_gate_step() -> None:
    assert classified(generated.blank()) is None


def test_control_a_plain_dotnet_build_of_a_path_is_the_proof_a_gate_needs() -> None:
    assert (
        classified(line(transcript_scan.DOTNET, transcript_scan.BUILD_WORD, path(), LONG_OPTION + word(), word()))
        is None
    )


def test_must_classify_a_dotnet_build_naming_a_target_as_a_gate_step() -> None:
    lead = generated.one_of(tuple(gate.OPTION_LEADS))
    target = lead + generated.one_of(gate.TARGET_OPTIONS) + COLON + word()
    assert classified(line(transcript_scan.DOTNET, transcript_scan.BUILD_WORD, path(), target)) == gate.INLINE


def test_must_classify_a_dotnet_build_joined_to_a_test_run_as_a_gate_step() -> None:
    build = line(transcript_scan.DOTNET, transcript_scan.BUILD_WORD, path())
    assert classified(build + generated.one_of(JOINERS) + line(transcript_scan.DOTNET, gate.TEST_WORD)) == gate.INLINE


def test_must_classify_a_dotnet_build_naming_no_path_as_a_gate_step() -> None:
    assert classified(line(transcript_scan.DOTNET, transcript_scan.BUILD_WORD)) == gate.INLINE


def test_must_classify_each_dotnet_step_verb_as_a_gate_step() -> None:
    assert classified(line(transcript_scan.DOTNET, generated.one_of(gate.DOTNET_STEP_VERBS), word())) == gate.INLINE


def test_must_classify_a_coverage_collection_as_a_gate_step() -> None:
    assert classified(line(gate.DOTNET_COVERAGE, gate.COLLECT_WORD, word())) == gate.INLINE


def test_must_classify_an_npm_test_as_a_gate_step() -> None:
    assert classified(line(transcript_scan.NPM, generated.one_of(gate.NPM_TEST_WORDS))) == gate.INLINE


def test_must_classify_an_npm_step_script_and_its_suffixed_forms_as_a_gate_step() -> None:
    script = suffixed_or_not(generated.one_of(gate.NPM_STEP_SCRIPTS), COLON + word())
    run = generated.one_of((transcript_scan.RUN_WORD, transcript_scan.RUN_WORD + transcript_scan.RUN_SCRIPT_SUFFIX))
    assert classified(line(transcript_scan.NPM, run, script)) == gate.INLINE


def test_must_classify_each_npx_step_as_a_gate_step() -> None:
    assert classified(line(gate.NPX, *generated.one_of(gate.NPX_STEPS), word())) == gate.INLINE


def test_must_classify_a_vitest_run_as_a_gate_step() -> None:
    vitest = suffixed_or_not(gate.VITEST, gate.CMD_SUFFIX)
    assert classified(line(vitest, transcript_scan.RUN_WORD)) == gate.INLINE


def test_must_classify_an_angular_step_as_a_gate_step() -> None:
    assert classified(line(gate.NG, generated.one_of(gate.NG_STEPS))) == gate.INLINE


def test_must_classify_pytest_run_as_a_module_as_a_gate_step() -> None:
    spelling = generated.one_of(gate.PY_TEST_SPELLINGS)
    assert classified(line(gate.PYTHON, python_args.MODULE_OPTION, spelling, word())) == gate.INLINE


def test_must_classify_pytest_started_as_a_process_as_a_gate_step() -> None:
    command = line(gate.START_PROCESS, gate.FILE_PATH_OPTION, gate.PYTEST + gate.EXE_SUFFIX)
    assert classified(command) == gate.INLINE


def test_must_classify_a_pytest_main_call_as_a_gate_step() -> None:
    assert classified(call(gate.PYTEST_MAIN, word())) == gate.INLINE


def test_must_classify_a_pester_run_as_a_gate_step() -> None:
    assert classified(line(gate.PESTER_RUNS[0], word())) == gate.INLINE


def test_must_classify_a_ruff_check_as_a_gate_step() -> None:
    assert classified(line(transcript_scan.RUFF, transcript_scan.CHECK_WORD, word())) == gate.INLINE


def test_must_classify_poetry_check_as_a_gate_step() -> None:
    assert classified(line(gate.POETRY, transcript_scan.CHECK_WORD)) == gate.INLINE


def test_must_classify_mypy_over_paths_as_a_gate_step() -> None:
    assert classified(line(gate.MYPY, word(), word())) == gate.INLINE


def test_control_mypy_asked_its_version_is_no_gate_step() -> None:
    assert classified(line(gate.MYPY, generated.one_of(gate.MYPY_VERSION_OPTIONS))) is None


def test_must_classify_a_test_executable_as_a_gate_step() -> None:
    executable = word() + gate.TESTS_SUFFIX + DOT + word() + gate.EXE_SUFFIX
    assert classified(line(executable, word())) == gate.INLINE


def test_must_classify_the_resharper_inspection_as_a_gate_step() -> None:
    jb = suffixed_or_not(transcript_scan.JB, gate.EXE_SUFFIX)
    assert classified(line(jb, gate.INSPECTCODE, path(), LONG_OPTION + word())) == gate.INLINE


def test_must_classify_the_sonar_scanner_by_either_name_as_a_gate_step() -> None:
    scanner = suffixed_or_not(gate.SONAR_SCANNER, gate.BATCH_SUFFIX)
    assert classified(line(scanner, word())) == gate.INLINE


def test_must_classify_the_sonar_scanner_by_its_full_path_as_a_gate_step() -> None:
    install = folder(
        word(), gate.SONAR_SCANNER + HYPHEN + word(), gate.BIN_FOLDER, gate.SONAR_SCANNER + gate.BATCH_SUFFIX
    )
    assert classified(line(gate.CALL_OPERATOR, quoted(install), word())) == gate.INLINE


def test_control_another_program_in_the_sonar_scanner_install_is_not_the_scanner() -> None:
    program = folder(word(), gate.SONAR_SCANNER + HYPHEN + word(), word(), gate.BIN_FOLDER, word() + gate.EXE_SUFFIX)
    assert classified(line(gate.CALL_OPERATOR, quoted(program), HYPHEN + word())) is None
