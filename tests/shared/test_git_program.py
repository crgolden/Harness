import os

import pytest

from harness.shared import git_args, git_program, os_names
from tests.fakes import FakeFiles
from tests.words import folder, word


def installed(root: str, wrapper: str, *programs: str) -> FakeFiles:
    held = [os.path.join(root, wrapper), *(os.path.join(root, each, git_program.BIN) for each in programs)]
    return FakeFiles({os.path.join(place, git_program.PROGRAM_FILE): word() for place in held})


def searched(*folders: str) -> str:
    return os.pathsep.join(folders)


@pytest.mark.parametrize("wrapper", git_program.WRAPPER_FOLDERS)
@pytest.mark.parametrize("program", git_program.PROGRAM_ROOTS)
def test_must_start_the_program_behind_the_wrapper_on_the_path(wrapper: str, program: str) -> None:
    root = folder(word())
    files = installed(root, wrapper, program)
    found = git_program.resolved(searched(folder(word()), os.path.join(root, wrapper)), files.is_file, os_names.WINDOWS)
    assert found == os.path.join(root, program, git_program.BIN, git_program.PROGRAM_FILE)


def test_control_a_git_on_the_path_that_is_no_wrapper_is_started_by_name() -> None:
    root, other = folder(word()), word()
    files = installed(root, other, *git_program.PROGRAM_ROOTS)
    found = git_program.resolved(os.path.join(root, other), files.is_file, os_names.WINDOWS)
    assert found == git_args.GIT


@pytest.mark.parametrize("wrapper", git_program.WRAPPER_FOLDERS)
def test_control_a_wrapper_with_no_program_behind_it_is_started_by_name(wrapper: str) -> None:
    root = folder(word())
    files = installed(root, wrapper)
    assert git_program.resolved(os.path.join(root, wrapper), files.is_file, os_names.WINDOWS) == git_args.GIT


def test_control_a_path_with_no_git_starts_it_by_name() -> None:
    assert git_program.resolved(folder(word()), FakeFiles().is_file, os_names.WINDOWS) == git_args.GIT


@pytest.mark.parametrize("wrapper", git_program.WRAPPER_FOLDERS)
def test_control_another_platform_starts_git_by_name(wrapper: str) -> None:
    root, files = folder(word()), FakeFiles()
    assert git_program.resolved(os.path.join(root, wrapper), files.is_file, word()) == git_args.GIT


def test_must_put_the_folders_the_wrapper_adds_ahead_of_the_path() -> None:
    root, name, path = folder(word()), word(), folder(word())
    program = os.path.join(root, name, git_program.BIN, git_program.PROGRAM_FILE)
    expected = searched(os.path.dirname(program), os.path.join(root, git_program.BIN), path)
    assert git_program.search_path_for(program, path) == expected


def test_control_a_git_started_by_name_keeps_the_path() -> None:
    path = folder(word())
    assert git_program.search_path_for(git_args.GIT, path) == path
