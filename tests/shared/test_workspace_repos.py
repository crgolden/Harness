import os

import pytest

from harness.shared import workspace_names, workspace_repos
from harness.testing import generated
from tests.fakes import FakeFiles, exactly
from tests.words import drive

CELL_OPEN, CELL_JOIN, CELL_CLOSE = "| ", " | ", " |\n"
RULE = "|---|---|\n"


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def header() -> str:
    return CELL_OPEN + CELL_JOIN.join((generated.text(), generated.text())) + CELL_CLOSE + RULE


def row(name: str) -> str:
    return f"| `{name}/` | {generated.text()} |\n"


def workspace(files: FakeFiles, names: list[str]) -> str:
    root = drive_folder()
    files.write_text(os.path.join(root, workspace_names.AGENTS_MD), header() + "".join(row(name) for name in names))
    return root


def test_must_read_every_repo_the_table_lists_in_order() -> None:
    files, repos = FakeFiles(), [generated.repo_name() for _ in range(generated.count())]
    assert workspace_repos.names_in(workspace(files, repos), files) == repos


def test_must_refuse_a_workspace_with_no_agents_md() -> None:
    given = drive_folder()
    given_2 = FakeFiles()
    with pytest.raises(FileNotFoundError):
        workspace_repos.names_in(given, given_2)


def test_must_refuse_a_table_that_lists_nothing() -> None:
    files = FakeFiles()
    root = workspace(files, [])
    with pytest.raises(
        ValueError, match=exactly(workspace_repos.NO_ROWS.format(path=os.path.join(root, workspace_names.AGENTS_MD)))
    ):
        workspace_repos.names_in(root, files)


def test_must_match_a_whole_name_and_not_a_longer_word() -> None:
    name, longer = generated.repo_name(), generated.lowercase_token()
    text = f"{name} {generated.lowercase_token()} {name}{longer}"
    assert workspace_repos.pattern([name]).findall(text) == [name]
