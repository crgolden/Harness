import os

import pytest

from harness.shared import env_names, session_home, workspace_repos
from harness.testing import generated
from tests.fakes import FakeFiles, exactly
from tests.fleet import fleet_manifest
from tests.words import drive


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def manifest_file(files: FakeFiles, text: str) -> str:
    path = os.path.join(drive_folder(), generated.file_name(session_home.JSON_SUFFIX))
    files.write_text(path, text)
    return path


def test_must_read_every_repo_the_manifest_lists_in_order() -> None:
    files, repos = FakeFiles(), [generated.repo_name() for _ in range(generated.count())]
    assert workspace_repos.names_in(manifest_file(files, fleet_manifest(*repos)), files) == repos


def test_must_refuse_when_no_manifest_is_configured() -> None:
    message = workspace_repos.NOT_CONFIGURED.format(variable=env_names.HARNESS_FLEET_MANIFEST)
    with pytest.raises(FileNotFoundError, match=exactly(message)):
        workspace_repos.names_in(None, FakeFiles())


def test_must_refuse_a_manifest_that_lists_nothing() -> None:
    files = FakeFiles()
    path = manifest_file(files, fleet_manifest())
    message = workspace_repos.NO_ROWS.format(path=path, key=workspace_repos.REPOS_KEY)
    with pytest.raises(ValueError, match=exactly(message)):
        workspace_repos.names_in(path, files)


def test_must_join_the_configured_manifest_to_the_workspace() -> None:
    workspace, relative = drive_folder(), generated.file_name(session_home.JSON_SUFFIX)
    environ = {env_names.HARNESS_FLEET_MANIFEST: relative}
    assert workspace_repos.manifest_path(environ, workspace) == os.path.join(workspace, relative)


def test_control_no_setting_names_no_manifest() -> None:
    assert workspace_repos.manifest_path({}, drive_folder()) is None


def test_must_match_a_whole_name_and_not_a_longer_word() -> None:
    name, longer = generated.repo_name(), generated.lowercase_token()
    text = f"{name} {generated.lowercase_token()} {name}{longer}"
    assert workspace_repos.pattern([name]).findall(text) == [name]
