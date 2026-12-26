import os

import pytest

from harness.shared import env_names, session_home, workspace_names
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles, exactly
from tests.words import drive


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def guide(workspace: str, docs: str) -> tuple[str, str]:
    inner, name = generated.uppercase_token(), generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    return session_home.SLASH.join((docs, inner, name)), os.path.join(workspace, docs, inner, name)


def worktree(files: FakeFiles, gitdir_line: str) -> str:
    checkout = os.path.join(drive_folder(), generated.lowercase_token())
    files.write_text(os.path.join(checkout, session_home.DOT_GIT), gitdir_line)
    return checkout


def main_gitdir(main: str) -> str:
    return os.path.join(main, session_home.DOT_GIT, session_home.WORKTREES, generated.lowercase_token())


def test_must_find_the_session_worktrees_under_the_profile_named() -> None:
    profile = drive_folder()
    found = session_home.worktrees_in({env_names.USERPROFILE: profile})
    assert found == os.path.join(profile, workspace_names.SOURCE_FOLDER, session_home.WORKTREES)


def test_must_name_the_workspace_variable_ahead_of_the_project_directory() -> None:
    chosen = drive_folder()
    environ = {session_home.WORKSPACE_VARIABLE: chosen, env_names.CLAUDE_PROJECT_DIR: drive_folder()}
    assert session_home.workspace_root(environ) == chosen


def test_control_with_no_workspace_variable_the_project_directory_names_it() -> None:
    project = drive_folder()
    assert session_home.workspace_root({env_names.CLAUDE_PROJECT_DIR: project}) == project


def test_must_resolve_a_relative_workspace_variable_from_the_project_directory() -> None:
    project, relative = drive_folder(), generated.lowercase_token()
    environ = {session_home.WORKSPACE_VARIABLE: relative, env_names.CLAUDE_PROJECT_DIR: project}
    assert session_home.workspace_root(environ) == os.path.join(project, relative)


def test_must_find_the_project_directory_when_the_workspace_variable_is_the_current_folder() -> None:
    project = drive_folder()
    environ = {session_home.WORKSPACE_VARIABLE: os.curdir, env_names.CLAUDE_PROJECT_DIR: project}
    assert session_home.workspace_root(environ) == project


def test_control_with_no_project_directory_a_relative_workspace_variable_starts_at_the_working_folder() -> None:
    relative = generated.lowercase_token()
    found = session_home.workspace_root({session_home.WORKSPACE_VARIABLE: relative})
    assert (found, os.path.isabs(found)) == (os.path.abspath(relative), True)


def test_must_refuse_a_workspace_neither_variable_names() -> None:
    with pytest.raises(session_home.WorkspaceUnknown):
        session_home.workspace_root({})


def test_must_resolve_a_doc_under_the_configured_docs_folder_that_exists() -> None:
    files, workspace, docs = FakeFiles(), drive_folder(), generated.uppercase_token()
    relative, path = guide(workspace, docs)
    files.write_text(path, generated.text())
    assert session_home.workspace_doc(relative, workspace, files=files, docs_folder=docs) == path


def test_control_a_workspace_doc_that_does_not_exist_resolves_to_nothing() -> None:
    workspace, docs = drive_folder(), generated.uppercase_token()
    relative = picks.first(guide(workspace, docs))
    assert session_home.workspace_doc(relative, workspace, files=FakeFiles(), docs_folder=docs) is None


def test_must_refuse_a_path_under_a_docs_folder_when_none_is_configured() -> None:
    workspace = drive_folder()
    relative = picks.first(guide(workspace, generated.uppercase_token()))
    with pytest.raises(ValueError, match=exactly(session_home.NOT_A_WORKSPACE_DOC.format(relative=relative))):
        session_home.workspace_doc(relative, workspace, files=FakeFiles())


def test_must_resolve_a_doc_under_a_docs_folder_of_several_parts() -> None:
    files, workspace = FakeFiles(), drive_folder()
    outer, inner, name = (
        generated.lowercase_token(),
        generated.lowercase_token(),
        generated.file_name(workspace_names.MARKDOWN_SUFFIX),
    )
    docs = session_home.SLASH.join((outer, inner))
    path = os.path.join(workspace, outer, inner, name)
    files.write_text(path, generated.text())
    relative = session_home.SLASH.join((docs, name))
    assert session_home.workspace_doc(relative, workspace, files=files, docs_folder=docs) == path


def test_must_resolve_a_doc_a_writer_creates_though_it_does_not_exist() -> None:
    workspace = drive_folder()
    found = session_home.workspace_doc(workspace_names.AGENTS_MD, workspace, must_exist=False)
    assert found == os.path.join(workspace, workspace_names.AGENTS_MD)


def test_must_refuse_an_existence_check_with_no_files_port() -> None:
    workspace, docs = drive_folder(), generated.uppercase_token()
    given = picks.first(guide(workspace, docs))
    with pytest.raises(TypeError, match=session_home.EXISTENCE_NEEDS_FILES):
        session_home.workspace_doc(given, workspace, docs_folder=docs)


def test_must_refuse_a_parent_step_out_of_the_docs_folder() -> None:
    docs = generated.uppercase_token()
    relative = session_home.SLASH.join((docs, os.pardir, generated.file_name(workspace_names.MARKDOWN_SUFFIX)))
    given = drive_folder()
    given_2 = FakeFiles()
    with pytest.raises(ValueError, match=exactly(session_home.NOT_A_WORKSPACE_DOC.format(relative=relative))):
        session_home.workspace_doc(relative, given, files=given_2, docs_folder=docs)


def test_must_refuse_a_path_that_is_no_workspace_doc() -> None:
    relative = session_home.SLASH.join(
        (generated.lowercase_token(), generated.file_name(workspace_names.MARKDOWN_SUFFIX))
    )
    given = drive_folder()
    given_2 = FakeFiles()
    given_3 = generated.uppercase_token()
    with pytest.raises(ValueError, match=exactly(session_home.NOT_A_WORKSPACE_DOC.format(relative=relative))):
        session_home.workspace_doc(relative, given, files=given_2, docs_folder=given_3)


def test_must_refuse_a_path_below_the_agents_md_file() -> None:
    relative = f"{workspace_names.AGENTS_MD}/{generated.file_name(workspace_names.MARKDOWN_SUFFIX)}"
    given = drive_folder()
    given_2 = FakeFiles()
    with pytest.raises(ValueError, match=exactly(session_home.NOT_A_WORKSPACE_DOC.format(relative=relative))):
        session_home.workspace_doc(relative, given, files=given_2)


def test_must_read_the_configured_docs_folder_with_its_separators_made_one() -> None:
    outer, inner = generated.lowercase_token(), generated.lowercase_token()
    configured = session_home.BACKSLASH.join((outer, inner)) + session_home.SLASH
    found = session_home.docs_folder_in({env_names.HARNESS_DOCS_FOLDER: configured})
    assert found == session_home.SLASH.join((outer, inner))


def test_control_no_configured_docs_folder_names_none() -> None:
    assert session_home.docs_folder_in({}) is None


def test_control_a_blank_docs_folder_names_none() -> None:
    assert session_home.docs_folder_in({env_names.HARNESS_DOCS_FOLDER: generated.blank()}) is None


def test_control_a_docs_folder_climbing_out_of_the_workspace_names_none() -> None:
    configured = session_home.SLASH.join((os.pardir, generated.lowercase_token()))
    assert session_home.docs_folder_in({env_names.HARNESS_DOCS_FOLDER: configured}) is None


def test_must_read_the_guide_folder_from_the_repo_guide_templates_folder() -> None:
    outer, inner = generated.lowercase_token(), generated.lowercase_token()
    template = session_home.SLASH.join((outer, inner, generated.file_name(workspace_names.MARKDOWN_SUFFIX)))
    found = session_home.guide_folder_in({env_names.HARNESS_REPO_GUIDE: template})
    assert found == session_home.SLASH.join((outer, inner))


def test_control_a_guide_template_in_the_workspace_root_names_no_guide_folder() -> None:
    assert (
        session_home.guide_folder_in(
            {env_names.HARNESS_REPO_GUIDE: generated.file_name(workspace_names.MARKDOWN_SUFFIX)}
        )
        is None
    )


def test_control_no_repo_guide_names_no_guide_folder() -> None:
    assert session_home.guide_folder_in({}) is None


def test_must_join_a_configured_path_of_any_folder_under_the_workspace() -> None:
    folder, name = generated.lowercase_token(), generated.lowercase_token()
    workspace = drive_folder()
    relative = session_home.BACKSLASH.join((folder, name))
    assert session_home.workspace_path(relative, workspace) == os.path.join(workspace, folder, name)


def test_control_a_configured_path_climbing_out_of_the_workspace_names_none() -> None:
    relative = session_home.SLASH.join((generated.lowercase_token(), os.pardir, generated.lowercase_token()))
    assert session_home.workspace_path(relative, drive_folder()) is None


def test_control_a_configured_path_with_an_empty_part_names_none() -> None:
    relative = (session_home.SLASH + session_home.SLASH).join(
        (generated.lowercase_token(), generated.lowercase_token())
    )
    assert session_home.workspace_path(relative, drive_folder()) is None


def test_must_resolve_a_worktree_to_the_main_checkout_its_absolute_gitdir_names() -> None:
    files, main = FakeFiles(), drive_folder()
    checkout = worktree(files, f"{session_home.GITDIR} {main_gitdir(main)}\n")
    assert session_home.main_checkout_with(checkout, files) == main


def test_must_resolve_a_relative_gitdir_the_same_way() -> None:
    files, main = FakeFiles(), drive_folder()
    checkout = os.path.join(os.path.dirname(main), generated.lowercase_token())
    relative = os.path.relpath(main_gitdir(main), checkout)
    files.write_text(os.path.join(checkout, session_home.DOT_GIT), f"{session_home.GITDIR} {relative}")
    assert session_home.main_checkout_with(checkout, files) == main


def test_control_a_submodules_gitdir_is_no_worktree_so_the_checkout_stands() -> None:
    files = FakeFiles()
    modules = os.path.join(os.pardir, session_home.DOT_GIT, generated.lowercase_token(), generated.lowercase_token())
    checkout = worktree(files, f"{session_home.GITDIR} {modules}\n")
    assert session_home.main_checkout_with(checkout, files) == checkout


def test_control_a_checkout_with_no_git_file_is_its_own_main_checkout() -> None:
    checkout = drive_folder()
    assert session_home.main_checkout_with(checkout, FakeFiles()) == checkout


def parked_sessions(files: FakeFiles, root: str) -> list[str]:
    sessions = sorted(generated.session_id() for _ in range(generated.count()))
    for session in sessions:
        files.make_dirs(session_home.parking_dir(root, session))
    return sessions


def test_must_list_every_sessions_parking_lot_folder() -> None:
    files, root = FakeFiles(), drive_folder()
    sessions = parked_sessions(files, root)
    files.write_text(
        os.path.join(session_home.parking_root(root), generated.file_name(workspace_names.MARKDOWN_SUFFIX)),
        generated.text(),
    )
    assert session_home.parking_dirs_under(root, files) == [session_home.parking_dir(root, s) for s in sessions]


def test_control_no_parking_root_lists_nothing() -> None:
    assert session_home.parking_dirs_under(drive_folder(), FakeFiles()) == []


def test_must_know_a_sessions_own_worktree() -> None:
    session = generated.session_id()
    checkout = os.path.join(drive_folder(), session_home.WORKTREES, session, generated.lowercase_token())
    assert session_home.own_worktree(checkout, session) is True


def test_control_another_sessions_worktree_is_not_its_own() -> None:
    checkout = os.path.join(drive_folder(), session_home.WORKTREES, generated.session_id(), generated.lowercase_token())
    assert session_home.own_worktree(checkout, generated.session_id()) is False
