import os
from collections.abc import Iterator
from typing import NamedTuple

from harness.hooks import reviewed_code
from harness.shared import exit_codes, session_home, text_lines, workspace_names
from harness.testing import generated
from tests.fakes import FakeFiles, FakeRun
from tests.words import drive


def token() -> str:
    return generated.lowercase_token()


def drive_folder() -> str:
    return os.path.join(drive(), token())


class Runner:
    def __init__(self, *answers: tuple[int | None, str | None]) -> None:
        self.answers: Iterator[tuple[int | None, str | None]] = iter(answers)
        self.calls: list[list[str]] = []

    def __call__(self, arguments: list[str]) -> FakeRun:
        self.calls.append(list(arguments))
        return FakeRun(*next(self.answers))

    def commands(self) -> list[str]:
        command_at = len(reviewed_code.git_in(drive_folder()))
        return [call[command_at] for call in self.calls]


class UnreadableGitFile(FakeFiles):
    def read_first_line(self, path: str) -> str:
        raise OSError(path)


class Worktree(NamedTuple):
    tree: str
    admin: str
    script: str


class Workspace:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = files or FakeFiles()
        self.root = drive_folder()
        self.repo = os.path.join(self.root, generated.repo_name())
        self.files.make_dirs(os.path.join(self.repo, session_home.DOT_GIT))
        self.folder, self.name = token(), generated.file_name(workspace_names.POWERSHELL_SUFFIX)
        self.script = self.write(os.path.join(self.repo, self.folder, self.name))

    def write(self, path: str) -> str:
        self.files.write_text(path, generated.text())
        return path

    def worktree(self, back: str | None = None) -> Worktree:
        name = token()
        admin = os.path.join(self.repo, session_home.DOT_GIT, session_home.WORKTREES, name)
        tree = os.path.join(self.root, session_home.WORKTREES, name)
        self.files.write_text(os.path.join(tree, session_home.DOT_GIT), reviewed_code.GITDIR_LINE + " " + admin)
        pointed = back or os.path.join(tree, session_home.DOT_GIT)
        self.files.write_text(os.path.join(admin, reviewed_code.GITDIR), pointed + "\n")
        return Worktree(
            tree, admin, self.write(os.path.join(tree, generated.file_name(workspace_names.POWERSHELL_SUFFIX)))
        )

    def inside(self) -> str:
        return self.folder + "/" + self.name


def test_control_a_clean_tracked_file_is_reviewed_code() -> None:
    workspace, blob = Workspace(), token()
    runner = Runner((exit_codes.SUCCEEDED, blob + text_lines.LINE_END), (exit_codes.SUCCEEDED, blob))
    assert reviewed_code.tracked_unmodified(workspace.repo, workspace.script, run=runner)


def test_must_read_head_never_the_index_in_the_checkout_with_fsmonitor_off() -> None:
    workspace, blob = Workspace(), token()
    runner = Runner((exit_codes.SUCCEEDED, blob), (exit_codes.SUCCEEDED, blob))
    reviewed_code.tracked_unmodified(workspace.repo, workspace.script, run=runner)
    assert runner.calls == [
        reviewed_code.git_in(
            workspace.repo,
            reviewed_code.REV_PARSE,
            reviewed_code.VERIFY,
            reviewed_code.QUIET,
            reviewed_code.HEAD_PREFIX + workspace.inside(),
        ),
        reviewed_code.git_in(
            workspace.repo, reviewed_code.HASH_OBJECT, reviewed_code.END_OF_OPTIONS, workspace.inside()
        ),
    ]


def test_must_make_a_file_head_does_not_hold_the_sessions_own_without_hashing_it() -> None:
    workspace = Workspace()
    runner = Runner((exit_codes.FAILED, token()))
    assert not reviewed_code.tracked_unmodified(workspace.repo, workspace.script, run=runner)
    assert runner.commands() == [reviewed_code.REV_PARSE]


def test_must_make_a_modified_file_the_sessions_own() -> None:
    workspace = Workspace()
    runner = Runner((exit_codes.SUCCEEDED, token()), (exit_codes.SUCCEEDED, token()))
    assert not reviewed_code.tracked_unmodified(workspace.repo, workspace.script, run=runner)


def test_must_make_a_file_that_cannot_be_hashed_the_sessions_own() -> None:
    workspace, blob = Workspace(), token()
    runner = Runner((exit_codes.SUCCEEDED, blob), (generated.number(), blob))
    assert not reviewed_code.tracked_unmodified(workspace.repo, workspace.script, run=runner)


def test_must_make_a_file_the_sessions_own_when_git_cannot_start() -> None:
    workspace = Workspace()
    assert not reviewed_code.tracked_unmodified(workspace.repo, workspace.script, run=Runner((None, None)))


def test_must_ask_git_again_on_a_second_check() -> None:
    workspace, blob = Workspace(), token()
    answers = (
        (exit_codes.SUCCEEDED, blob),
        (exit_codes.SUCCEEDED, blob),
        (exit_codes.SUCCEEDED, blob),
        (exit_codes.SUCCEEDED, token()),
    )
    runner = Runner(*answers)
    first = reviewed_code.tracked_unmodified(workspace.repo, workspace.script, run=runner)
    second = reviewed_code.tracked_unmodified(workspace.repo, workspace.script, run=runner)
    assert (first, second, len(runner.calls)) == (True, False, len(answers))


def test_control_a_repository_directly_under_the_workspace_is_the_checkout() -> None:
    workspace = Workspace()
    assert reviewed_code.reviewed_checkout(workspace.script, workspace.root, workspace.files) == workspace.repo


def test_must_refuse_a_scratch_git_init_deeper_in_the_workspace() -> None:
    workspace = Workspace()
    scratch = os.path.join(workspace.root, token(), token())
    workspace.files.make_dirs(os.path.join(scratch, session_home.DOT_GIT))
    script = workspace.write(os.path.join(scratch, generated.file_name(workspace_names.POWERSHELL_SUFFIX)))
    assert reviewed_code.reviewed_checkout(script, workspace.root, workspace.files) is None


def test_must_refuse_a_file_under_no_checkout() -> None:
    workspace = Workspace()
    loose = workspace.write(os.path.join(drive_folder(), generated.file_name(workspace_names.POWERSHELL_SUFFIX)))
    assert reviewed_code.reviewed_checkout(loose, workspace.root, workspace.files) is None


def test_must_refuse_a_checkout_when_no_workspace_is_named() -> None:
    workspace = Workspace()
    assert reviewed_code.reviewed_checkout(workspace.script, None, workspace.files) is None


def test_control_a_linked_worktree_whose_link_holds_both_ways_is_the_checkout() -> None:
    workspace = Workspace()
    found = workspace.worktree()
    tree, script = found.tree, found.script
    assert reviewed_code.reviewed_checkout(script, workspace.root, workspace.files) == tree


def test_control_a_relative_back_pointer_resolves_from_the_admin_folder() -> None:
    workspace = Workspace()
    tree, admin, script = workspace.worktree()
    relative = os.path.relpath(os.path.join(tree, session_home.DOT_GIT), admin)
    workspace.files.write_text(os.path.join(admin, reviewed_code.GITDIR), relative)
    assert reviewed_code.reviewed_checkout(script, workspace.root, workspace.files) == tree


def test_must_refuse_a_forged_git_file_pointing_at_a_real_worktree() -> None:
    workspace = Workspace()
    admin = workspace.worktree().admin
    forged = os.path.join(workspace.root, token())
    workspace.files.write_text(os.path.join(forged, session_home.DOT_GIT), reviewed_code.GITDIR_LINE + admin)
    script = workspace.write(os.path.join(forged, generated.file_name(workspace_names.POWERSHELL_SUFFIX)))
    assert reviewed_code.reviewed_checkout(script, workspace.root, workspace.files) is None


def test_must_refuse_a_worktree_whose_back_pointer_names_another_checkout() -> None:
    workspace = Workspace()
    script = workspace.worktree(back=os.path.join(drive_folder(), session_home.DOT_GIT)).script
    assert reviewed_code.reviewed_checkout(script, workspace.root, workspace.files) is None


def test_must_refuse_a_git_file_that_is_no_gitdir_line() -> None:
    workspace = Workspace()
    tree = os.path.join(workspace.root, token())
    workspace.files.write_text(os.path.join(tree, session_home.DOT_GIT), generated.text())
    script = workspace.write(os.path.join(tree, generated.file_name(workspace_names.POWERSHELL_SUFFIX)))
    assert reviewed_code.reviewed_checkout(script, workspace.root, workspace.files) is None


def test_must_refuse_a_git_file_that_cannot_be_read() -> None:
    workspace = Workspace(UnreadableGitFile())
    script = workspace.worktree().script
    assert reviewed_code.reviewed_checkout(script, workspace.root, workspace.files) is None


def test_must_make_a_script_under_no_checkout_the_sessions_own_without_asking_git() -> None:
    workspace, runner = Workspace(), Runner()
    loose = workspace.write(os.path.join(drive_folder(), generated.file_name(workspace_names.POWERSHELL_SUFFIX)))
    assert not reviewed_code.reviewed(loose, workspace.root, workspace.files, runner)
    assert runner.calls == []


def test_control_a_committed_unchanged_script_in_a_worktree_is_reviewed() -> None:
    workspace, blob = Workspace(), token()
    script = workspace.worktree().script
    assert reviewed_code.reviewed(
        script, workspace.root, workspace.files, Runner((exit_codes.SUCCEEDED, blob), (exit_codes.SUCCEEDED, blob))
    )


def test_must_hold_a_committed_file_tracked_however_it_changed_since() -> None:
    workspace, runner = Workspace(), Runner((exit_codes.SUCCEEDED, token()))
    assert reviewed_code.tracked(workspace.script, workspace.root, workspace.files, runner)
    assert runner.commands() == [reviewed_code.REV_PARSE]


def test_must_hold_a_file_head_lacks_untracked() -> None:
    workspace = Workspace()
    assert not reviewed_code.tracked(
        workspace.script, workspace.root, workspace.files, Runner((exit_codes.FAILED, token()))
    )


def test_must_read_a_files_text_at_head() -> None:
    workspace, text = Workspace(), generated.text()
    runner = Runner((exit_codes.SUCCEEDED, text))
    assert reviewed_code.committed_text(workspace.script, workspace.root, workspace.files, runner) == text
    assert runner.calls == [
        reviewed_code.git_in(workspace.repo, reviewed_code.SHOW, reviewed_code.HEAD_PREFIX + workspace.inside())
    ]


def test_must_read_no_text_when_show_fails() -> None:
    workspace = Workspace()
    runner = Runner((generated.number(), generated.text()))
    assert reviewed_code.committed_text(workspace.script, workspace.root, workspace.files, runner) is None


def test_must_find_the_nearest_folder_holding_git() -> None:
    workspace = Workspace()
    nested = os.path.join(workspace.repo, workspace.folder)
    workspace.files.make_dirs(os.path.join(nested, session_home.DOT_GIT))
    assert reviewed_code.repo_root(workspace.script, workspace.files) == nested
