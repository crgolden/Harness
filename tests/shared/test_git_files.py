import os

import pytest

from harness.shared import git_args, git_files, plain_words, session_home, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import FakeFiles
from tests.words import folder, line, word


class UndecodableFiles(FakeFiles):
    def read_text(self, path: str, errors: str = text_lines.STRICT) -> str:
        raise UnicodeDecodeError(word(), b"", generated.count(), generated.count(), word())


class Checkout:
    def __init__(self) -> None:
        self.files, self.root = FakeFiles(), folder(word())
        self.git = os.path.join(self.root, session_home.DOT_GIT)
        self.files.make_dirs(self.git)

    def holds(self, ref: str, text: str) -> None:
        self.files.write_text(os.path.join(self.git, ref), text + text_lines.LINE_END)

    def commit(self, name: str) -> str | None:
        return git_files.commit_of(self.root, name, self.files)


def test_must_read_the_commit_a_branch_head_points_at() -> None:
    checkout, branch, sha = Checkout(), git_args.HEADS_PREFIX + word(), generated.commit_sha()
    checkout.holds(git_args.HEAD, line(git_args.SYMREF_PREFIX, branch))
    checkout.holds(branch, sha)
    assert checkout.commit(git_args.HEAD) == sha


def test_must_read_a_detached_head() -> None:
    checkout, sha = Checkout(), generated.commit_sha()
    checkout.holds(git_args.HEAD, sha)
    assert checkout.commit(git_args.HEAD) == sha


def test_must_read_origin_s_head_through_its_packed_branch() -> None:
    checkout, sha = Checkout(), generated.commit_sha()
    branch = git_args.REMOTES_PREFIX + git_args.ORIGIN_MAIN
    checkout.holds(git_args.REMOTES_PREFIX + git_args.ORIGIN_HEAD, line(git_args.SYMREF_PREFIX, branch))
    checkout.holds(git_files.PACKED_REFS, plain_words.SPACE.join((sha, branch)))
    assert checkout.commit(git_args.ORIGIN_HEAD) == sha


@pytest.mark.parametrize("name", [git_args.HEAD, git_args.ORIGIN_HEAD])
def test_control_a_checkout_whose_files_name_no_commit_has_none(name: str) -> None:
    assert Checkout().commit(name) is None


def test_control_a_head_naming_a_branch_no_file_holds_has_no_commit() -> None:
    checkout = Checkout()
    checkout.holds(git_args.HEAD, line(git_args.SYMREF_PREFIX, git_args.HEADS_PREFIX + word()))
    assert checkout.commit(git_args.HEAD) is None


def test_control_a_head_holding_no_commit_id_has_no_commit() -> None:
    checkout, sha = Checkout(), generated.commit_sha()
    checkout.holds(git_args.HEAD, sha.replace(picks.last(sha), git_files.REF_SEPARATOR))
    assert checkout.commit(git_args.HEAD) is None


def test_control_a_shortened_commit_id_is_no_commit() -> None:
    checkout = Checkout()
    checkout.holds(git_args.HEAD, generated.hex_token())
    assert checkout.commit(git_args.HEAD) is None


def test_control_a_folder_with_no_git_has_no_commit() -> None:
    assert git_files.commit_of(folder(word()), git_args.HEAD, FakeFiles()) is None


def level(head: str, origin: str) -> bool:
    checkout = Checkout()
    checkout.holds(git_args.HEAD, head)
    checkout.holds(git_args.REMOTES_PREFIX + git_args.ORIGIN_HEAD, origin)
    return git_files.level_with(checkout.root, git_args.ORIGIN_HEAD, checkout.files)


def test_must_read_a_head_at_origin_s_commit_as_level() -> None:
    sha = generated.commit_sha()
    assert level(sha, sha) is True


def test_control_a_head_at_another_commit_is_not_level() -> None:
    assert level(generated.commit_sha(), generated.commit_sha()) is False


def test_control_a_checkout_whose_files_name_no_commit_is_not_level() -> None:
    checkout = Checkout()
    assert git_files.level_with(checkout.root, git_args.ORIGIN_HEAD, checkout.files) is False


def test_control_a_git_file_holding_no_text_reads_as_none() -> None:
    assert git_files.git_text(folder(word()), UndecodableFiles()) is None
