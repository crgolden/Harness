import os

import pytest

from harness.hooks import gate_cadence_check as gate
from harness.shared import exit_codes, git_args, plain_words, session_home
from harness.testing import generated
from tests.hooks.cadence_bench import Bench, python_script
from tests.words import folder, line, word


def status_line(path: str) -> str:
    return (
        generated.uppercase_token(git_args.STATUS_PATH_START - len(plain_words.SPACE))
        + plain_words.SPACE
        + path
        + gate.READING_SEPARATOR
    )


def changed(path: str) -> str:
    return word() + gate.SLASH + path


def test_must_answer_one_status_per_checkout_while_a_decision_is_open() -> None:
    bench = Bench()
    path = changed(python_script())
    bench.replies[git_args.STATUS] = (exit_codes.SUCCEEDED, status_line(path))
    gate.begin_decision(cadence=bench.cadence)
    first = gate.uncommitted_paths(bench.checkout, cadence=bench.cadence)
    again = gate.uncommitted_paths(bench.checkout, cadence=bench.cadence)
    assert (first, again, bench.git.calls) == (
        frozenset({path}),
        frozenset({path}),
        [(bench.checkout, gate.STATUS_ARGUMENTS)],
    )


def test_control_outside_a_decision_every_status_is_read_fresh() -> None:
    bench = Bench()
    reads = (
        gate.uncommitted_paths(bench.checkout, cadence=bench.cadence),
        gate.uncommitted_paths(bench.checkout, cadence=bench.cadence),
    )
    assert bench.git_calls() == len(reads)


def test_control_a_closed_decision_keeps_no_status() -> None:
    bench = Bench()
    gate.begin_decision(cadence=bench.cadence)
    first = gate.uncommitted_paths(bench.checkout, cadence=bench.cadence)
    gate.end_decision(cadence=bench.cadence)
    reads = (first, gate.uncommitted_paths(bench.checkout, cadence=bench.cadence))
    assert bench.git_calls() == len(reads)


def test_control_each_checkout_has_its_own_status_in_a_decision() -> None:
    bench = Bench()
    gate.begin_decision(cadence=bench.cadence)
    reads = (
        gate.uncommitted_paths(bench.checkout, cadence=bench.cadence),
        gate.uncommitted_paths(folder(word()), cadence=bench.cadence),
    )
    assert bench.git_calls() == len(reads)


def test_must_ask_git_for_the_status_in_the_checkout_with_the_status_arguments() -> None:
    bench = Bench()
    gate.uncommitted_paths(bench.checkout, cadence=bench.cadence)
    assert bench.git.calls == [(bench.checkout, gate.STATUS_ARGUMENTS)]


def test_must_read_every_path_of_a_status_and_skip_an_entry_too_short_to_hold_one() -> None:
    bench = Bench()
    first, second = changed(python_script()), changed(python_script())
    short = generated.uppercase_token(git_args.STATUS_PATH_START) + gate.READING_SEPARATOR
    bench.replies[git_args.STATUS] = (exit_codes.SUCCEEDED, status_line(first) + short + status_line(second))
    assert gate.uncommitted_paths(bench.checkout, cadence=bench.cadence) == {first, second}


def test_control_a_status_that_failed_names_no_path() -> None:
    bench = Bench()
    bench.replies[git_args.STATUS] = (exit_codes.FAILED, status_line(changed(python_script())))
    assert gate.uncommitted_paths(bench.checkout, cadence=bench.cadence) == frozenset()


@pytest.mark.parametrize("read_only_git", sorted(gate.READ_ONLY_GIT))
def test_must_answer_a_repeated_read_only_query_once_while_a_decision_is_open(read_only_git: str) -> None:
    bench = Bench()
    arguments = [read_only_git, word()]
    gate.begin_decision(cadence=bench.cadence)
    gate.run_git(bench.checkout, arguments, cadence=bench.cadence)
    gate.run_git(bench.checkout, arguments, cadence=bench.cadence)
    assert bench.git.calls == [(bench.checkout, tuple(arguments))]


def test_control_a_command_that_is_no_read_runs_every_time_in_a_decision() -> None:
    bench = Bench()
    arguments = [word(), word()]
    gate.begin_decision(cadence=bench.cadence)
    runs = (
        gate.run_git(bench.checkout, arguments, cadence=bench.cadence),
        gate.run_git(bench.checkout, arguments, cadence=bench.cadence),
    )
    assert bench.git_calls() == len(runs)


@pytest.mark.parametrize("read_only_git", sorted(gate.READ_ONLY_GIT))
def test_control_another_argument_list_is_its_own_query(read_only_git: str) -> None:
    bench = Bench()
    subcommand = read_only_git
    gate.begin_decision(cadence=bench.cadence)
    runs = (
        gate.run_git(bench.checkout, [subcommand, word()], cadence=bench.cadence),
        gate.run_git(bench.checkout, [subcommand, word()], cadence=bench.cadence),
    )
    assert bench.git_calls() == len(runs)


def test_must_find_the_subcommand_past_every_config_pair() -> None:
    subcommand = word()
    arguments = [git_args.CONFIG_OPTION, word(), git_args.CONFIG_OPTION, word(), subcommand, word()]
    assert gate.git_subcommand(arguments) == subcommand


def test_control_config_pairs_alone_run_no_subcommand() -> None:
    assert gate.git_subcommand([git_args.CONFIG_OPTION, word()]) is None


def test_must_ask_git_whether_head_holds_the_path() -> None:
    bench = Bench()
    path = changed(python_script())
    held = gate.tracked_at_head(bench.checkout, path, cadence=bench.cadence)
    revision = git_args.HEAD + gate.REVISION_PATH_SEPARATOR + path
    expected = (git_args.CONFIG_OPTION, git_args.NO_FSMONITOR, git_args.CAT_FILE, gate.EXISTS_OPTION, revision)
    assert (held, bench.git.calls) == (True, [(bench.checkout, expected)])


def test_control_a_path_head_lacks_is_not_tracked() -> None:
    bench = Bench()
    bench.replies[git_args.CAT_FILE] = (exit_codes.FAILED, word())
    assert gate.tracked_at_head(bench.checkout, changed(python_script()), cadence=bench.cadence) is False


def test_must_read_a_folder_holding_a_git_folder_under_the_workspace_as_a_repo() -> None:
    bench = Bench()
    name = generated.repo_name()
    bench.repo(os.path.join(bench.workspace, name))
    assert gate.workspace_repo(name, cadence=bench.cadence) is True


def test_must_read_a_repo_under_the_workspace_handed_in() -> None:
    bench = Bench()
    name, workspace = generated.repo_name(), folder(word())
    bench.repo(os.path.join(workspace, name))
    assert gate.workspace_repo(name, workspace, cadence=bench.cadence) is True


def test_control_a_worktree_whose_git_is_a_file_is_no_workspace_repo() -> None:
    bench = Bench()
    name = generated.repo_name()
    worktree_root = os.path.join(bench.workspace, name)
    bench.files.write_text(os.path.join(worktree_root, session_home.DOT_GIT), line(git_args.GITDIR_PREFIX, word()))
    assert gate.workspace_repo(name, cadence=bench.cadence) is False


def test_must_read_this_checkout_s_own_clone_as_a_repo_outside_the_workspace() -> None:
    bench = Bench()
    bench.repo(bench.checkout)
    assert gate.workspace_repo(os.path.basename(bench.checkout), cadence=bench.cadence) is True


def test_control_this_checkout_s_name_with_no_git_folder_is_no_repo() -> None:
    bench = Bench()
    assert gate.workspace_repo(os.path.basename(bench.checkout), cadence=bench.cadence) is False


def test_control_a_nested_name_is_no_workspace_repo() -> None:
    bench = Bench()
    name = os.path.join(word(), generated.repo_name())
    bench.repo(os.path.join(bench.workspace, name))
    assert gate.workspace_repo(name, cadence=bench.cadence) is False


def test_control_the_current_folder_is_no_workspace_repo() -> None:
    bench = Bench()
    bench.repo(bench.workspace)
    assert gate.workspace_repo(os.curdir, cadence=bench.cadence) is False


def test_control_the_parent_folder_is_no_workspace_repo() -> None:
    bench = Bench()
    bench.repo(os.path.dirname(bench.workspace))
    assert gate.workspace_repo(os.pardir, cadence=bench.cadence) is False


def test_control_a_blank_name_is_no_workspace_repo() -> None:
    bench = Bench()
    blank = generated.blank()
    bench.repo(os.path.join(bench.workspace, blank))
    assert gate.workspace_repo(blank, cadence=bench.cadence) is False


def test_control_a_name_that_is_no_string_is_no_workspace_repo() -> None:
    assert gate.workspace_repo(generated.number(), cadence=Bench().cadence) is False
