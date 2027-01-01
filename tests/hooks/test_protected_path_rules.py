import os

import pytest

from harness.hooks import master_session
from harness.hooks import protected_path_check as check
from harness.shared import claude_code_protocol, claude_temp, messages, session_home, workspace_names
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles
from tests.transcripts import transcript_fixtures
from tests.words import folder, word

MASTER = {master_session.MASTER_SESSION_VARIABLE: master_session.SET}
OTHER_SESSION: dict[str, str] = {}


CODE_FOLDERS = tuple(name for name in check.PROTECTED_FOLDERS if name != claude_temp.CLAUDE_FOLDER)


def code_folder() -> str:
    return picks.first(CODE_FOLDERS)


def project() -> str:
    return folder(word(), claude_temp.CLAUDE_FOLDER, claude_code_protocol.PROJECTS_FOLDER, word())


def note() -> str:
    return word() + workspace_names.MARKDOWN_SUFFIX


def claude_worktree() -> str:
    return folder(word(), claude_temp.CLAUDE_FOLDER, session_home.WORKTREES, word())


def decide(
    path: str,
    tool: str = claude_code_protocol.WRITE,
    environ: dict[str, str] = MASTER,
    transcript: handle.Session = handle.EMPTY,
    key: str = claude_code_protocol.FILE_PATH,
) -> tuple[str, messages.Text | None]:
    tool_input = {key: path, claude_code_protocol.CONTENT: word()}
    return check.evaluate(tool, tool_input, environ, transcript=transcript, files=FakeFiles())


@pytest.mark.parametrize("name", CODE_FOLDERS)
def test_must_deny_a_write_inside_a_protected_code_folder_offering_no_route(name: str) -> None:
    path = folder(word(), name, word())
    assert decide(path) == (check.DENY, check.CODE_FOLDER_REASON.format(path=path, folder=name))


def test_must_deny_a_write_inside_a_claude_folder_naming_the_script_route() -> None:
    path = folder(word(), claude_temp.CLAUDE_FOLDER, word())
    assert decide(path) == (check.DENY, check.REASON.format(path=path, folder=claude_temp.CLAUDE_FOLDER))


def test_must_deny_a_protected_write_in_a_caretaker_run() -> None:
    environ = {master_session.CARETAKER_RUN_VARIABLE: master_session.SET}
    assert picks.first(decide(folder(word(), code_folder(), word()), environ=environ)) == check.DENY


@pytest.mark.parametrize("write_tool", check.WRITE_TOOLS)
def test_must_deny_every_write_tool(write_tool: str) -> None:
    assert picks.first(decide(folder(word(), code_folder(), word()), write_tool)) == check.DENY


@pytest.mark.parametrize("protected_folder_pair", check.PROTECTED_FOLDER_PAIRS)
def test_must_deny_a_write_inside_a_protected_folder_pair(protected_folder_pair: tuple[str, ...]) -> None:
    pair = protected_folder_pair
    path = folder(word(), *pair, word())
    assert decide(path) == (check.DENY, check.CODE_FOLDER_REASON.format(path=path, folder=check.PAIR_JOIN.join(pair)))


@pytest.mark.parametrize("protected_file", check.PROTECTED_FILES)
def test_must_deny_a_write_of_a_protected_file_naming_it(protected_file: str) -> None:
    name = protected_file
    path = folder(word(), name)
    assert decide(path) == (check.DENY, check.CODE_FOLDER_REASON.format(path=path, folder=name))


def test_must_deny_a_protected_folder_spelled_in_another_case() -> None:
    assert picks.first(decide(folder(word(), claude_temp.CLAUDE_FOLDER.upper(), word()))) == check.DENY


def test_must_judge_a_notebook_edit_by_its_notebook_path() -> None:
    path = folder(word(), code_folder(), word())
    assert (
        picks.first(decide(path, claude_code_protocol.NOTEBOOK_EDIT, key=claude_code_protocol.NOTEBOOK_PATH))
        == check.DENY
    )


def test_control_another_sessions_write_to_a_protected_folder_defers() -> None:
    assert decide(folder(word(), code_folder(), word()), environ=OTHER_SESSION) == (check.DEFER, None)


def test_control_a_read_of_a_protected_folder_defers() -> None:
    assert decide(folder(word(), code_folder(), word()), claude_code_protocol.READ) == (check.DEFER, None)


def test_control_an_ordinary_file_defers() -> None:
    assert decide(folder(word(), word(), word())) == (check.DEFER, None)


def test_control_a_folder_only_ending_in_a_protected_name_defers() -> None:
    assert decide(folder(word(), word() + claude_temp.CLAUDE_FOLDER, word())) == (check.DEFER, None)


def test_control_a_file_named_like_a_protected_folder_defers() -> None:
    assert decide(folder(word(), word(), claude_temp.CLAUDE_FOLDER)) == (check.DEFER, None)


@pytest.mark.parametrize("protected_folder_pair", check.PROTECTED_FOLDER_PAIRS)
def test_control_the_first_folder_of_a_pair_alone_defers(protected_folder_pair: tuple[str, ...]) -> None:
    first = picks.first(protected_folder_pair)
    assert decide(folder(word(), first, word(), word())) == (check.DEFER, None)


@pytest.mark.parametrize("protected_file", check.PROTECTED_FILES)
def test_control_a_file_ending_in_a_protected_name_defers(protected_file: str) -> None:
    assert decide(folder(word(), word() + protected_file)) == (check.DEFER, None)


def test_control_a_blank_target_defers() -> None:
    assert decide(generated.blank()) == (check.DEFER, None)


def test_control_an_input_that_is_no_mapping_defers() -> None:
    judged = check.evaluate(claude_code_protocol.WRITE, word(), MASTER, transcript=handle.EMPTY, files=FakeFiles())
    assert judged == (check.DEFER, None)


def test_control_markdown_in_the_sessions_own_memory_folder_defers() -> None:
    own = project()
    path = os.path.join(own, claude_code_protocol.MEMORY_FOLDER, note())
    assert decide(path, transcript=transcript_fixtures.placed(own)) == (check.DEFER, None)


def test_must_deny_the_same_memory_note_from_another_project() -> None:
    path = os.path.join(project(), claude_code_protocol.MEMORY_FOLDER, note())
    assert picks.first(decide(path, transcript=transcript_fixtures.placed(project()))) == check.DENY


def test_must_deny_a_file_in_its_own_memory_folder_that_is_no_markdown() -> None:
    own = project()
    path = os.path.join(own, claude_code_protocol.MEMORY_FOLDER, word())
    assert picks.first(decide(path, transcript=transcript_fixtures.placed(own))) == check.DENY


def test_must_deny_markdown_one_folder_below_its_own_memory_folder() -> None:
    own = project()
    path = os.path.join(own, claude_code_protocol.MEMORY_FOLDER, word(), note())
    assert picks.first(decide(path, transcript=transcript_fixtures.placed(own))) == check.DENY


def test_control_a_file_in_claude_codes_own_worktree_defers() -> None:
    assert decide(os.path.join(claude_worktree(), word())) == (check.DEFER, None)


def test_must_deny_a_write_naming_the_worktrees_folder_itself() -> None:
    assert picks.first(decide(folder(word(), claude_temp.CLAUDE_FOLDER, session_home.WORKTREES))) == check.DENY


def test_must_deny_a_protected_folder_inside_claude_codes_own_worktree() -> None:
    name = code_folder()
    path = os.path.join(claude_worktree(), name, word())
    assert decide(path) == (check.DENY, check.CODE_FOLDER_REASON.format(path=path, folder=name))
