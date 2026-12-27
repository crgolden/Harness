import os
from pathlib import Path

import pytest

from harness.adapters import file_io, process_io
from harness.shared import checkout_status, exit_codes, git_args, git_files, plain_words
from harness.testing import generated
from tests.words import word


def git_in(checkout: str, *arguments: str) -> str | None:
    done = process_io.git(checkout, *arguments)
    assert done.returncode == exit_codes.SUCCEEDED, done.stderr
    return done.stdout


def head_of(checkout: str, name: str) -> str:
    return str(git_in(checkout, git_args.REV_PARSE, name)).strip()


@pytest.fixture
def clone(tmp_path: Path) -> str:
    source, copied = str(tmp_path / generated.repo_name()), str(tmp_path / generated.repo_name())
    file_io.make_dirs(source)
    git_in(source, git_args.INIT, git_args.QUIET)
    git_in(source, git_args.CONFIG, git_args.USER_NAME, word())
    git_in(source, git_args.CONFIG, git_args.USER_EMAIL, generated.email())
    file_io.write_text(os.path.join(source, generated.file_name(generated.extension())), generated.text())
    git_in(source, git_args.ADD, git_args.ALL)
    git_in(source, git_args.COMMIT, git_args.QUIET, git_args.MESSAGE_OPTION, word())
    git_in(source, git_args.CLONE, git_args.QUIET, source, copied)
    return copied


@pytest.mark.parametrize("name", [git_args.HEAD, git_args.ORIGIN_HEAD])
def test_must_read_from_git_s_files_the_commit_git_itself_names(clone: str, name: str) -> None:
    assert git_files.commit_of(clone, name, file_io) == head_of(clone, name)


def test_must_list_a_changed_path_holding_a_space_as_git_wrote_it(clone: str) -> None:
    name = plain_words.SPACE.join((word(), generated.file_name(generated.extension())))
    file_io.write_text(os.path.join(clone, name), generated.text())
    assert checkout_status.changed_paths(process_io.git(clone, *checkout_status.ARGUMENTS)) == [name]
