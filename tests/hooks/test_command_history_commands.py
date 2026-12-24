import os
from datetime import UTC, datetime

import pytest

from harness.hooks import command_history as scan
from harness.shared import claude_code_protocol, workspace_names
from harness.testing import generated
from harness.transcripts import session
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


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def shell_call(command: str, at: datetime | None, call: str | None = None) -> session.ToolCall:
    return session.ToolCall(
        call or word(),
        claude_code_protocol.POWERSHELL,
        {claude_code_protocol.COMMAND: command},
        at,
        None,
        session.TranscriptOrder(generated.number()),
    )


def shell_launches(command: str, at: datetime | None, call: str | None = None) -> scan.Launches:
    launches: scan.Launches = {}
    scan.absorb_launch(shell_call(command, at, call), launches)
    return launches


def shell_targets(command: str) -> list[str | None] | None:
    return scan.shell_edit_targets(shell_call(command, moment()))


def test_must_count_a_format_run_only_against_the_paths_it_names() -> None:
    named = path()
    assert shell_targets(line(scan.RUFF, scan.FORMAT_WORD, quoted(named))) == [named]


def test_must_count_a_cleanup_run_against_the_solution_it_names() -> None:
    solution = path()
    assert shell_targets(line(scan.JB, scan.CLEANUP_WORD, solution)) == [solution]


def test_control_a_format_run_naming_no_absolute_path_counts_against_every_checkout() -> None:
    assert shell_targets(line(scan.RUFF, scan.FORMAT_WORD, word())) == [None]


def test_control_a_command_that_edits_nothing_names_no_edit_target() -> None:
    assert shell_targets(line(word(), word())) is None


def test_must_track_a_shell_command_that_edits_nothing_as_a_gate_candidate() -> None:
    command, call = line(word(), word()), word()
    launches = shell_launches(command, moment(), call)
    assert [(found.id, given) for found, given in launches.values()] == [(call, command)]


def test_control_an_editing_command_is_no_gate_candidate() -> None:
    assert shell_launches(line(scan.RUFF, scan.FORMAT_WORD), None) == {}


def test_must_stamp_each_kept_edit_with_its_recorded_time() -> None:
    at, target = moment(), path()
    assert scan.kept_edits([session.FileEdit(at, target, False)]) == [(at.timestamp(), target)]


def test_must_drop_an_edit_whose_time_cannot_be_read() -> None:
    assert scan.kept_edits([session.FileEdit(None, path(), False)]) == []


def test_must_drop_a_markdown_edit_made_by_an_edit_tool() -> None:
    markdown = path() + workspace_names.MARKDOWN_SUFFIX
    assert scan.kept_edits([session.FileEdit(moment(), markdown, False)]) == []


def test_control_a_markdown_target_of_a_shell_edit_is_kept() -> None:
    at, markdown = moment(), path() + workspace_names.MARKDOWN_SUFFIX
    assert scan.kept_edits([session.FileEdit(at, markdown, True)]) == [(at.timestamp(), markdown)]
