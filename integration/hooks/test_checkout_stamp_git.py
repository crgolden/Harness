import os
from pathlib import Path

import pytest

from harness.adapters import file_io, process_io
from harness.entries import live_adapters
from harness.hooks import work_product_closure as closure
from harness.shared import checkout_status, claude_temp, env_names, exit_codes, git_args, git_files, session_home
from harness.testing import generated
from tests.words import word


class Checkout:
    def __init__(self, path: str) -> None:
        self.path = path
        self.file = os.path.join(path, generated.file_name(generated.extension()))
        file_io.make_dirs(path)
        self.git(git_args.INIT, git_args.QUIET)
        self.git(git_args.CONFIG, git_args.USER_NAME, word())
        self.git(git_args.CONFIG, git_args.USER_EMAIL, generated.email())
        self.commit()
        self.commit()

    def git(self, *arguments: str) -> None:
        done = process_io.git(self.path, *arguments)
        assert done.returncode == exit_codes.SUCCEEDED, done.stderr

    def edit(self) -> None:
        file_io.write_text(self.file, generated.text())

    def commit(self) -> None:
        self.edit()
        self.git(git_args.ADD, git_args.ALL)
        self.git(git_args.COMMIT, git_args.QUIET, git_args.MESSAGE_OPTION, word())

    def stamp(self) -> git_files.CheckoutStamp:
        found = closure.checkout_stamp(self.path, closure=closure.process_closure(live_adapters.live()))
        assert found is not None
        return found

    def age_the_index(self) -> None:
        moment = float(generated.number())
        os.utime(os.path.join(self.path, session_home.DOT_GIT, git_args.INDEX), (moment, moment))

    def touch(self) -> None:
        moment = float(generated.number())
        os.utime(self.file, (moment, moment))

    def stamps_around(self, *arguments: str) -> tuple[git_files.CheckoutStamp, git_files.CheckoutStamp]:
        before = self.stamp()
        self.git(*arguments)
        return before, self.stamp()


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Checkout:
    monkeypatch.setenv(env_names.CLAUDE_CODE_TMPDIR, str(tmp_path / claude_temp.CLAUDE))
    return Checkout(str(tmp_path / generated.repo_name()))


@pytest.mark.parametrize(
    "arguments",
    [
        (git_args.STASH, git_args.PUSH),
        (git_args.RESET, git_args.RESET_SOFT, git_args.PARENT_COMMIT),
        (git_args.RESET, git_args.RESET_MIXED, git_args.PARENT_COMMIT),
    ],
)
def test_must_move_the_stamp_when_git_changes_what_is_uncommitted(
    checkout: Checkout, arguments: tuple[str, ...]
) -> None:
    checkout.edit()
    checkout.age_the_index()
    before, after = checkout.stamps_around(*arguments)
    assert before != after


def test_must_move_the_stamp_when_a_stash_is_popped(checkout: Checkout) -> None:
    checkout.edit()
    checkout.git(git_args.STASH, git_args.PUSH)
    checkout.age_the_index()
    before, after = checkout.stamps_around(git_args.STASH, git_args.STASH_POP)
    assert before != after


def test_control_a_decision_s_own_status_leaves_the_stamp_of_an_unchanged_checkout(checkout: Checkout) -> None:
    checkout.age_the_index()
    checkout.touch()
    before, after = checkout.stamps_around(*checkout_status.ARGUMENTS)
    assert before == after
