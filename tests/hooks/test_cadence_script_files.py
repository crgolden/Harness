import os

import pytest

from harness.hooks import gate_cadence_check as check
from harness.shared import git_args, session_home, text_lines, workspace_names
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.hooks.cadence_bench import (
    DOT,
    Bench,
    CountingFiles,
    call,
    import_line,
    powershell_command,
    powershell_harness,
    powershell_script,
    python_command,
    python_harness,
    python_script,
    single_quoted,
    source,
)
from tests.words import folder, line, word


class UnreadableFiles(FakeFiles):
    def read_text(self, path: str, errors: str = text_lines.STRICT) -> str:
        raise PermissionError(path)


def argument_runner() -> str:
    return call(check.SUBPROCESS + DOT + word(), check.SYS_ARGV)


def tools_import(module: str) -> tuple[str, str]:
    mutation = call(check.SYS_PATH + DOT + picks.first(check.PATH_MUTATIONS), single_quoted(folder(word(), word())))
    return mutation, import_line(DOT.join((check.PACKAGE_NAME, module)))


def test_must_classify_a_python_script_that_runs_the_harness_it_is_handed_as_a_gate() -> None:
    bench = Bench()
    path = bench.script(python_script(), import_line(check.SUBPROCESS), argument_runner())
    command = python_command(path, folder(word(), python_harness()))
    assert check.classify(command, cadence=bench.cadence) == check.SCRIPT


def test_must_classify_a_powershell_script_that_runs_the_harness_it_is_handed_as_a_gate() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), line(check.CALL_OPERATOR, check.PWSH, check.FILE_OPTION, check.PS_ARGS))
    command = powershell_command(path, folder(word(), powershell_harness()))
    assert check.classify(command, cadence=bench.cadence) == check.SCRIPT


def test_control_a_python_script_that_only_reads_the_harness_paths_it_is_handed_is_no_gate() -> None:
    bench = Bench()
    path = bench.script(python_script(), call(word(), check.SYS_ARGV))
    command = python_command(path, folder(word(), python_harness()), folder(word(), python_harness()))
    assert check.classify(command, cadence=bench.cadence) is None


def test_control_a_launching_script_handed_no_harness_is_judged_by_its_code_alone() -> None:
    bench = Bench()
    path = bench.script(python_script(), import_line(check.SUBPROCESS), argument_runner())
    assert check.classify(python_command(path, folder(word(), python_script())), cadence=bench.cadence) is None


def test_control_a_missing_scratch_script_handed_gate_step_words_is_no_gate() -> None:
    arguments = line(check.MYPY, word())
    command = powershell_command(folder(word(), powershell_script()), arguments)
    assert (check.is_gate_step(arguments), check.classify(command, cadence=Bench().cadence)) == (True, None)


@pytest.mark.parametrize("catalog_script", check.CATALOG_SCRIPTS)
def test_must_classify_a_missing_script_named_as_a_gate_step_as_one(catalog_script: str) -> None:
    command = powershell_command(folder(word(), catalog_script))
    assert check.classify(command, cadence=Bench().cadence) == check.INLINE


def test_must_classify_a_harness_as_a_gate_whether_or_not_it_is_there() -> None:
    assert check.classify(python_command(folder(word(), python_harness())), cadence=Bench().cadence) == check.SCRIPT


def test_must_judge_a_script_once_per_name_and_text_so_a_gate_ps1_and_its_copy_differ() -> None:
    bench = Bench()
    body = line(word(), word())
    named = folder(word(), workspace_names.GATE_PS1)
    copy = folder(word(), powershell_script())
    bench.files.write_text(named, body)
    bench.files.write_text(copy, body)
    judged = (
        picks.last(check.script_entry(named, cadence=bench.cadence)),
        picks.last(check.script_entry(copy, cadence=bench.cadence)),
    )
    assert judged == (True, False)


def test_must_judge_a_script_rewritten_in_place_by_its_new_text() -> None:
    bench = Bench()
    path = bench.script(powershell_script(), line(word(), word()))
    command = powershell_command(path)
    before = check.classify(command, cadence=bench.cadence)
    bench.files.write_text(path, source(line(check.MYPY, word())))
    assert (before, check.classify(command, cadence=bench.cadence)) == (None, check.SCRIPT)


def test_must_record_a_script_that_cannot_be_read_and_judge_it_unread() -> None:
    bench = Bench(files=UnreadableFiles())
    path = folder(word(), powershell_script())
    entry = check.script_entry(path, cadence=bench.cadence)
    assert (entry, [error.args for error in bench.errors]) == (check.UNREAD_SCRIPT, [(path,)])


def test_must_resolve_a_path_once_however_often_it_is_compared() -> None:
    files = CountingFiles()
    bench = Bench(files=files)
    path = folder(word(), python_script())
    check.same_path(path, path, cadence=bench.cadence)
    check.same_path(path, path, cadence=bench.cadence)
    assert files.resolutions == [path]


def test_control_two_distinct_paths_are_each_resolved() -> None:
    files = CountingFiles()
    bench = Bench(files=files)
    first, second = folder(word(), python_script()), folder(word(), python_script())
    assert (check.same_path(first, second, cadence=bench.cadence), files.resolutions) == (False, [first, second])


def test_control_script_abuse_lets_an_edited_tracked_program_import_its_sibling() -> None:
    bench = Bench()
    body = source(*tools_import(word()))
    path = bench.script(python_script(), body)
    bench.committed[path] = body
    assert check.script_abuse(python_command(path), bench.workspace, cadence=bench.cadence) is None


def test_must_refuse_an_untracked_script_importing_a_module_after_a_path_change() -> None:
    bench = Bench()
    mutation, statement = tools_import(word())
    path = bench.script(python_script(), mutation, statement)
    reason = check.script_abuse(python_command(path), bench.workspace, cadence=bench.cadence)
    assert reason == check.GATE_PROTOCOL_HEAD + check.TEST_SCRIPT_REASON.format(
        script=os.path.basename(path), call=statement
    )


def test_must_refuse_a_load_the_session_added_to_a_tracked_program() -> None:
    bench = Bench()
    mutation, statement = tools_import(word())
    added = import_line(DOT.join((check.PACKAGE_NAME, word())))
    path = bench.script(python_script(), mutation, statement, added)
    bench.committed[path] = source(mutation, statement)
    reason = check.script_abuse(python_command(path), bench.workspace, cadence=bench.cadence)
    assert reason == check.GATE_PROTOCOL_HEAD + check.TEST_SCRIPT_REASON.format(
        script=os.path.basename(path), call=added
    )


def test_control_script_abuse_passes_a_reviewed_script_whatever_it_runs() -> None:
    mutation, statement = tools_import(word())
    bench = Bench()
    path = bench.script(python_script(), mutation, statement)
    bench.reviewed_paths.add(path)
    assert check.script_abuse(python_command(path), bench.workspace, cadence=bench.cadence) is None


def test_must_ask_reviewed_code_about_the_real_path_in_the_workspace_handed_in() -> None:
    bench = Bench()
    path = bench.script(python_script(), line(word()))
    check.script_abuse(python_command(path), bench.workspace, cadence=bench.cadence)
    assert bench.asked == [(path, bench.workspace)]


def worktree_of(bench: Bench, main: str) -> str:
    checkout = folder(word(), word())
    admin = os.path.join(main, session_home.DOT_GIT, session_home.WORKTREES, word())
    bench.files.write_text(
        os.path.join(checkout, session_home.DOT_GIT), line(git_args.GITDIR_PREFIX, admin) + text_lines.LINE_END
    )
    return checkout


def test_must_name_the_repo_whose_main_checkout_check_a_command_runs() -> None:
    bench = Bench()
    repo = generated.repo_name()
    checkout = os.path.join(bench.workspace, repo)
    command = powershell_command(os.path.join(checkout, workspace_names.GATE_PS1))
    assert check.gate_checkout(command, bench.workspace, cadence=bench.cadence) == (repo, checkout)


def test_must_name_the_repo_whose_worktree_gate_a_command_runs() -> None:
    bench = Bench()
    repo = generated.repo_name()
    checkout = worktree_of(bench, os.path.join(bench.workspace, repo))
    command = powershell_command(os.path.join(checkout, workspace_names.GATE_PS1))
    assert check.gate_checkout(command, bench.workspace, cadence=bench.cadence) == (repo, checkout)


def test_must_match_a_workspace_spelled_another_way_by_the_path_the_files_resolve() -> None:
    bench = Bench()
    repo = generated.repo_name()
    checkout = worktree_of(bench, os.path.join(bench.workspace, repo))
    spelled = os.path.join(bench.workspace, word(), os.pardir)
    command = powershell_command(os.path.join(checkout, workspace_names.GATE_PS1))
    assert check.gate_checkout(command, spelled, cadence=bench.cadence) == (repo, checkout)


def test_control_a_worktree_of_a_repo_in_another_workspace_names_no_repo() -> None:
    bench = Bench()
    checkout = worktree_of(bench, folder(word(), generated.repo_name()))
    command = powershell_command(os.path.join(checkout, workspace_names.GATE_PS1))
    assert check.gate_checkout(command, bench.workspace, cadence=bench.cadence) is None


def test_control_a_gate_outside_every_checkout_names_no_repo() -> None:
    bench = Bench()
    command = powershell_command(os.path.join(folder(word(), word()), workspace_names.GATE_PS1))
    assert check.gate_checkout(command, bench.workspace, cadence=bench.cadence) is None


def test_must_list_every_workflow_file_in_either_case_and_nothing_else() -> None:
    bench = Bench()
    workflows = folder(word())
    lower = os.path.join(workflows, word() + picks.first(check.WORKFLOW_SUFFIXES))
    upper = os.path.join(workflows, word() + picks.last(check.WORKFLOW_SUFFIXES).upper())
    bench.files.write_text(lower, word())
    bench.files.write_text(upper, word())
    bench.files.write_text(os.path.join(workflows, python_script()), word())
    bench.files.make_dirs(os.path.join(workflows, word() + picks.first(check.WORKFLOW_SUFFIXES)))
    assert check.workflow_files(workflows, cadence=bench.cadence) == sorted([lower, upper])


def test_must_list_no_workflow_file_for_a_folder_that_is_not_there() -> None:
    assert check.workflow_files(folder(word()), cadence=Bench().cadence) == []
