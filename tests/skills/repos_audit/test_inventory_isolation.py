import os

import pytest

from harness.shared import text_lines, workspace_names
from harness.skills.repos_audit import inventory
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import drive

SLASH = "/"
AT = "@"
STATE_FOLDER = picks.first(inventory.AGENT_FOLDERS)
QUOTE = "'"
VARIABLE = "$"
CLOSE = ")"
UNDERSCORE = "_"


def judged(
    texts: dict[str, str],
    workspace: str,
    siblings: list[str] | None = None,
    private: inventory.PrivateDocs | None = None,
) -> tuple[inventory.Findings, list[str]]:
    root = os.path.join(drive(), generated.lowercase_token())
    files = FakeFiles()
    for rel, text in texts.items():
        files.write_text(os.path.join(root, rel), text)
    tree = inventory.Tree(root, sorted(texts), files)
    found = inventory.Findings(inventory.scrubber([]), tree)
    unchecked = inventory.isolation(tree, workspace, siblings or [], found, private)
    return found, unchecked


def kinds_of(
    line: str, workspace: str, siblings: list[str] | None = None, private: inventory.PrivateDocs | None = None
) -> set[str]:
    found, _ = judged(
        {generated.file_name(workspace_names.PYTHON_SUFFIX): line + text_lines.LINE_END}, workspace, siblings, private
    )
    return {kind for kind, _ in found.rows}


def test_must_report_a_relative_path_into_a_sibling_repo() -> None:
    sibling = generated.repo_name()
    line = generated.text() + " " + inventory.PARENT + inventory.BACKSLASH + sibling + inventory.BACKSLASH
    assert inventory.CONSUMER_PATH in kinds_of(line, generated.lowercase_token(), [sibling])


def test_must_report_an_absolute_path_into_a_sibling_repo() -> None:
    sibling = generated.repo_name()
    line = generated.text() + " " + SLASH + sibling + SLASH + generated.file_name(workspace_names.PYTHON_SUFFIX)
    assert inventory.CONSUMER_PATH in kinds_of(line, generated.lowercase_token(), [sibling])


def test_control_a_sibling_spelled_in_another_case_is_no_path_into_it() -> None:
    sibling = generated.repo_name()
    line = generated.text() + " " + SLASH + sibling.lower() + SLASH
    assert inventory.CONSUMER_PATH not in kinds_of(line, generated.lowercase_token(), [sibling])


def test_control_a_sibling_named_like_the_repos_own_folder_is_left_unchecked() -> None:
    sibling = generated.repo_name()
    own = sibling + SLASH + generated.file_name(workspace_names.PYTHON_SUFFIX)
    line = inventory.PARENT + inventory.BACKSLASH + sibling + inventory.BACKSLASH
    found, unchecked = judged({own: line + text_lines.LINE_END}, generated.lowercase_token(), [sibling])
    assert (found.rows, unchecked) == ({}, [sibling])


def test_must_report_a_path_into_the_workspace_state_folder() -> None:
    workspace = generated.lowercase_token()
    line = generated.text() + " " + workspace + SLASH + STATE_FOLDER
    assert inventory.CONSUMER_PATH in kinds_of(line, workspace)


def holder_word(workspace_variable_word: str = picks.first(inventory.WORKSPACE_VARIABLE_WORDS)) -> str:
    return workspace_variable_word


def agent_file(workspace_agent_file: str = picks.first(inventory.WORKSPACE_AGENT_FILES)) -> str:
    return workspace_agent_file


def private_docs() -> inventory.PrivateDocs:
    return inventory.PrivateDocs(generated.repo_name(), None)


def powershell_join(holder: str, joined: str) -> str:
    return " ".join((inventory.JOIN_PATH_COMMAND, VARIABLE + holder, QUOTE + joined + QUOTE))


def test_must_report_an_agent_file_joined_onto_a_workspace_variable_in_powershell() -> None:
    holder = generated.lowercase_token() + UNDERSCORE + holder_word()
    assert inventory.CONSUMER_PATH in kinds_of(powershell_join(holder, agent_file()), generated.lowercase_token())


def test_must_report_an_agent_file_joined_onto_a_camel_case_workspace_variable() -> None:
    holder = generated.lowercase_token() + holder_word().capitalize() + generated.uppercase_token()
    assert inventory.CONSUMER_PATH in kinds_of(powershell_join(holder, agent_file()), generated.lowercase_token())


@pytest.mark.parametrize("workspace_agent_file", inventory.WORKSPACE_AGENT_FILES)
@pytest.mark.parametrize("workspace_variable_word", inventory.WORKSPACE_VARIABLE_WORDS)
def test_must_report_an_agent_file_joined_onto_a_workspace_variable_in_python(
    workspace_agent_file: str, workspace_variable_word: str
) -> None:
    holder = holder_word(workspace_variable_word=workspace_variable_word) + UNDERSCORE + generated.lowercase_token()
    line = (
        inventory.PYTHON_PATH_JOIN
        + holder
        + ", "
        + QUOTE
        + agent_file(workspace_agent_file=workspace_agent_file)
        + QUOTE
        + CLOSE
    )
    assert inventory.CONSUMER_PATH in kinds_of(line, generated.lowercase_token())


def test_must_report_a_path_under_the_configured_docs_folder_joined_onto_a_workspace_variable() -> None:
    private = private_docs()
    joined = private.folder + inventory.BACKSLASH + generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    line = powershell_join(holder_word(), joined)
    assert inventory.CONSUMER_PATH in kinds_of(line, generated.lowercase_token(), private=private)


def test_control_with_no_docs_folder_configured_a_folder_joined_onto_the_workspace_is_unjudged() -> None:
    joined = generated.repo_name() + inventory.BACKSLASH + generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    assert inventory.CONSUMER_PATH not in kinds_of(powershell_join(holder_word(), joined), generated.lowercase_token())


def test_control_another_literal_joined_onto_a_workspace_variable_is_no_workspace_path() -> None:
    line = powershell_join(holder_word(), generated.lowercase_token())
    assert inventory.CONSUMER_PATH not in kinds_of(line, generated.lowercase_token(), private=private_docs())


def test_control_a_variable_only_containing_a_workspace_word_is_no_workspace_path() -> None:
    holder = generated.lowercase_token() + holder_word() + generated.lowercase_token()
    assert inventory.CONSUMER_PATH not in kinds_of(powershell_join(holder, agent_file()), generated.lowercase_token())


def test_control_an_agent_file_joined_onto_another_variable_is_no_workspace_path() -> None:
    line = powershell_join(str(generated.number()), agent_file())
    assert inventory.CONSUMER_PATH not in kinds_of(line, generated.lowercase_token())


def test_must_report_the_workspace_named_in_prose() -> None:
    workspace = generated.lowercase_token()
    assert kinds_of(generated.text() + " " + workspace, workspace) == {inventory.CONSUMER_NAME}


def test_control_the_workspace_word_inside_a_longer_word_is_no_name() -> None:
    workspace = generated.lowercase_token()
    assert kinds_of(generated.text() + " " + workspace + generated.lowercase_token(), workspace) == set()


def test_control_the_word_naming_the_owners_account_is_no_workspace_name() -> None:
    workspace = generated.lowercase_token()
    assert kinds_of(workspace + AT + generated.host(), workspace) == set()


def test_must_report_one_row_per_file_with_every_line_it_names_the_workspace() -> None:
    workspace = generated.lowercase_token()
    rel = generated.file_name(workspace_names.PYTHON_SUFFIX)
    lines = [generated.text() + " " + workspace, generated.text(), workspace + " " + generated.text()]
    found, _ = judged({rel: text_lines.LINE_END.join(lines) + text_lines.LINE_END}, workspace)
    assert found.rows[(inventory.CONSUMER_NAME, rel)][inventory.LINES_KEY] == [text_lines.FIRST_LINE, len(lines)]


def test_control_a_vendored_file_is_never_judged_for_isolation() -> None:
    workspace = generated.lowercase_token()
    rel = workspace_names.NODE_MODULES + SLASH + generated.file_name(workspace_names.PYTHON_SUFFIX)
    found, _ = judged({rel: workspace + SLASH + STATE_FOLDER + text_lines.LINE_END}, workspace)
    assert found.rows == {}


def test_must_take_the_workspace_name_from_the_last_folder_of_a_windows_path() -> None:
    name = generated.lowercase_token()
    path = drive() + generated.lowercase_token() + inventory.BACKSLASH + name + inventory.BACKSLASH
    assert inventory.workspace_name(path) == name
