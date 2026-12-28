import json
import os
from collections.abc import Iterator
from pathlib import Path

import pytest

from harness.adapters import file_io, process_io
from harness.entries import stop_statuses
from harness.shared import (
    checkout_status,
    claude_temp,
    env_names,
    exit_codes,
    git_args,
    git_files,
    plain_words,
    read_checkouts,
    stop_tokens,
)
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from tests.words import word


class Checkout:
    def __init__(self, path: str) -> None:
        self.path, self.untracked = path, generated.file_name(generated.extension())
        file_io.make_dirs(path)
        self.git(git_args.INIT, git_args.QUIET)
        self.git(git_args.CONFIG, git_args.USER_NAME, word())
        self.git(git_args.CONFIG, git_args.USER_EMAIL, generated.email())
        self.write(generated.file_name(generated.extension()))
        self.git(git_args.ADD, git_args.ALL)
        self.git(git_args.COMMIT, git_args.QUIET, git_args.MESSAGE_OPTION, word())
        self.write(self.untracked)

    def git(self, *arguments: str) -> None:
        done = process_io.git(self.path, *arguments)
        assert done.returncode == exit_codes.SUCCEEDED, done.stderr

    def write(self, name: str) -> None:
        file_io.write_text(os.path.join(self.path, name), generated.text())


def refused(checkout: str) -> process_io.ProcessRun:
    raise AssertionError(checkout)


def keep(checkout: str, session: str) -> None:
    root = claude_temp.stop_hook_state_under(claude_temp.account_root_in(os.environ, file_io))
    file_io.make_dirs(root)
    file_io.write_text(read_checkouts.kept_path(root, session), json.dumps([checkout]))


def stopped(session: str, text: str) -> bytes:
    return json.dumps({protocol.SESSION_ID: session, protocol.LAST_ASSISTANT_MESSAGE: text}).encode()


@pytest.fixture
def checkout(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Checkout]:
    monkeypatch.setenv(env_names.LOCALAPPDATA, str(tmp_path))
    monkeypatch.setenv(env_names.TEMP, str(tmp_path))
    monkeypatch.setenv(env_names.CLAUDE_CODE_TMPDIR, str(tmp_path / claude_temp.CLAUDE))
    checkout_status.end_decision()
    yield Checkout(str(tmp_path / generated.repo_name()))
    checkout_status.end_decision()


def test_must_have_the_status_of_a_kept_checkout_ready_when_the_decision_opens(checkout: Checkout) -> None:
    session = generated.session_id()
    keep(checkout.path, session)
    stop_statuses.start(stopped(session, stop_tokens.DONE + stop_tokens.TOKEN_COLON + plain_words.SPACE + word()))
    checkout_status.begin_decision()
    status = checkout_status.read(checkout.path, refused)
    assert (checkout_status.changed_paths(status), checkout_status.stamp_ahead(checkout.path)) == (
        [checkout.untracked],
        git_files.checkout_stamp(checkout.path, file_io),
    )


def test_control_a_stop_with_no_token_starts_no_status(checkout: Checkout) -> None:
    session = generated.session_id()
    keep(checkout.path, session)
    stop_statuses.start(stopped(session, generated.text()))
    checkout_status.begin_decision()
    assert not checkout_status.is_ahead(checkout.path)
