import os

import pytest

from harness.hooks import transcript_scan as scan
from harness.shared import claude_code_protocol
from harness.testing import generated
from tests.words import folder, line, quoted, word

EQUALS = "="
LONG_OPTION = "--"
COLON = ":"


def path() -> str:
    return folder(word(), word())


def reported_rule() -> str:
    return generated.uppercase_token() + str(generated.number())


def import_rules() -> str:
    return scan.IMPORT_SORT_RULE + scan.RULE_SEPARATOR + scan.UNUSED_IMPORT_RULE


def fix_selecting(rules: str, *rest: str) -> str:
    return line(scan.RUFF, scan.CHECK_WORD, scan.FIX_OPTION, scan.SELECT_OPTION, rules, *rest)


def test_must_read_a_cleanup_run_as_an_edit() -> None:
    assert scan.is_editing_command(line(scan.JB, scan.CLEANUP_WORD, quoted(path())))


def test_must_read_a_cleanup_run_through_the_executable_as_an_edit() -> None:
    assert scan.is_editing_command(line(scan.JB + scan.EXE_SUFFIX, scan.CLEANUP_WORD, path()))


def test_must_read_a_format_run_as_an_edit() -> None:
    assert scan.is_editing_command(line(scan.RUFF, scan.FORMAT_WORD, word(), word()))


@pytest.mark.parametrize("format_report_option", scan.FORMAT_REPORT_OPTIONS)
def test_control_a_format_run_that_only_reports_is_no_edit(format_report_option: str) -> None:
    command = line(scan.RUFF, scan.FORMAT_WORD, format_report_option, word())
    assert not scan.is_editing_command(command)


def test_must_read_a_fix_selecting_only_the_import_rules_as_an_edit() -> None:
    assert scan.is_editing_command(fix_selecting(import_rules(), quoted(path())))


def test_must_read_a_selection_joined_by_an_equals_sign_as_an_edit() -> None:
    command = line(scan.RUFF, scan.CHECK_WORD, scan.FIX_OPTION, scan.SELECT_OPTION + EQUALS + scan.IMPORT_SORT_RULE)
    assert scan.is_editing_command(command)


def test_must_read_a_numbered_import_sort_rule_as_one_of_the_import_rules() -> None:
    assert scan.is_editing_command(fix_selecting(scan.IMPORT_SORT_RULE + str(generated.number()), word()))


def test_control_a_fix_with_no_selection_still_lints() -> None:
    assert not scan.is_editing_command(line(scan.RUFF, scan.CHECK_WORD, scan.FIX_OPTION, word()))


def test_control_a_fix_selecting_a_rule_it_only_reports_still_lints() -> None:
    rules = scan.IMPORT_SORT_RULE + scan.RULE_SEPARATOR + reported_rule()
    assert not scan.is_editing_command(fix_selecting(rules, word()))


@pytest.mark.parametrize("fix_report_option", scan.FIX_REPORT_OPTIONS)
def test_control_a_fix_widened_by_a_reporting_option_still_lints(fix_report_option: str) -> None:
    command = fix_selecting(scan.IMPORT_SORT_RULE, fix_report_option, word())
    assert not scan.is_editing_command(command)


def test_control_a_fix_with_a_second_selection_still_lints() -> None:
    command = fix_selecting(scan.IMPORT_SORT_RULE, scan.SELECT_OPTION, reported_rule(), word())
    assert not scan.is_editing_command(command)


def test_control_an_import_selection_with_no_fix_still_lints() -> None:
    command = line(scan.RUFF, scan.CHECK_WORD, scan.SELECT_OPTION, scan.IMPORT_SORT_RULE, word())
    assert not scan.is_editing_command(command)


def test_must_name_the_path_a_plain_dotnet_build_builds() -> None:
    built = path()
    command = line(scan.DOTNET, scan.BUILD_WORD, quoted(built), LONG_OPTION + word(), word())
    assert scan.plain_build_target(command) == os.path.abspath(built)


@pytest.mark.parametrize("target_option", scan.TARGET_OPTIONS)
def test_control_a_dotnet_build_naming_a_target_is_no_plain_build(target_option: str) -> None:
    target = target_option + COLON + word()
    assert scan.plain_build_target(line(scan.DOTNET, scan.BUILD_WORD, quoted(path()), target)) is None


def test_must_name_the_prefix_a_plain_npm_build_names_after_its_script() -> None:
    built = path()
    command = line(scan.NPM, scan.RUN_WORD, scan.BUILD_WORD, scan.PREFIX_OPTION, quoted(built))
    assert scan.plain_build_target(command) == os.path.abspath(built)


def test_must_name_the_prefix_a_plain_npm_build_names_before_its_script() -> None:
    built = path()
    command = line(scan.NPM, scan.PREFIX_OPTION, built, scan.RUN_WORD + scan.RUN_SCRIPT_SUFFIX, scan.BUILD_WORD)
    assert scan.plain_build_target(command) == os.path.abspath(built)


def test_control_an_npm_build_naming_no_prefix_is_no_plain_build() -> None:
    assert scan.plain_build_target(line(scan.NPM, scan.RUN_WORD, scan.BUILD_WORD)) is None


def test_control_a_command_that_builds_nothing_is_no_plain_build() -> None:
    assert scan.plain_build_target(line(word(), word())) is None


def test_control_no_command_is_no_plain_build() -> None:
    assert scan.plain_build_target(None) is None


def shell_scan(command: str, moment: int) -> dict[str, object]:
    found = scan.empty_scan()
    scan.absorb_shell(found, {claude_code_protocol.COMMAND: command}, word(), moment)
    return found


def test_must_count_a_format_run_only_against_the_paths_it_names() -> None:
    named, moment = path(), generated.number()
    found = shell_scan(line(scan.RUFF, scan.FORMAT_WORD, quoted(named)), moment)
    assert found[scan.EDITS] == [[moment, named]]


def test_must_count_a_cleanup_run_against_the_solution_it_names() -> None:
    solution, moment = path(), generated.number()
    found = shell_scan(line(scan.JB, scan.CLEANUP_WORD, solution), moment)
    assert found[scan.EDITS] == [[moment, solution]]


def test_control_a_format_run_naming_no_absolute_path_counts_against_every_checkout() -> None:
    moment = generated.number()
    found = shell_scan(line(scan.RUFF, scan.FORMAT_WORD, word()), moment)
    assert found[scan.EDITS] == [[moment, None]]


def test_must_track_a_shell_command_that_edits_nothing_as_a_gate_candidate() -> None:
    found, command, call = scan.empty_scan(), line(word(), word()), word()
    scan.absorb_shell(found, {claude_code_protocol.COMMAND: command}, call, generated.number())
    assert found[scan.GATES][call][claude_code_protocol.COMMAND] == command


def test_control_an_editing_command_is_no_gate_candidate() -> None:
    found = scan.empty_scan()
    scan.absorb_shell(found, {claude_code_protocol.COMMAND: line(scan.RUFF, scan.FORMAT_WORD)}, word(), None)
    assert found[scan.GATES] == {}
