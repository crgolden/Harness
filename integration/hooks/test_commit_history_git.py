import contextlib
import dataclasses
import inspect
import os
import subprocess
import time
import traceback
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

import harness
from harness.adapters import file_io, process_io
from harness.entries import live_adapters
from harness.hooks import commit_blocks
from harness.hooks import parking_lot_commits as commits
from harness.shared import claude_temp, env_names, exit_codes, git_args, safe_names, text_lines
from harness.testing import generated
from integration import checked_in
from tests import picks
from tests.words import word


@dataclasses.dataclass(frozen=True)
class Budget:
    files: int
    old_commits: int


BUDGET = Budget(**checked_in.module_data(__file__))
PACKAGE_ROOT = os.path.dirname(os.path.abspath(harness.__file__))
ADAPTERS = os.path.dirname(os.path.abspath(file_io.__file__))
LABEL_MARK = ":"


def frame_label(frame: traceback.FrameSummary) -> str:
    return os.path.basename(frame.filename) + LABEL_MARK + frame.name


def function_label(function: Callable[..., Any]) -> str:
    return os.path.basename(inspect.getfile(function)) + LABEL_MARK + function.__name__


HISTORY_READ = function_label(commit_blocks.history_records)


def caller(stack: list[traceback.FrameSummary]) -> str:
    inside = [
        frame
        for frame in stack
        if os.path.dirname(os.path.abspath(frame.filename)).startswith(PACKAGE_ROOT)
        and os.path.dirname(os.path.abspath(frame.filename)) != ADAPTERS
    ]
    return frame_label(picks.last(inside or stack))


@contextlib.contextmanager
def started_by(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    starts: list[str] = []
    real = subprocess.run

    def counted(*arguments: Any, **options: Any) -> Any:
        *callers, _ = traceback.extract_stack()
        starts.append(caller(callers))
        return real(*arguments, **options)

    with monkeypatch.context() as patched:
        patched.setattr(subprocess, subprocess.run.__name__, counted)
        yield starts


def raise_error(error: BaseException) -> None:
    raise error


def git_in(checkout: str, *arguments: str) -> None:
    done = process_io.git(checkout, *arguments)
    assert done.returncode == exit_codes.SUCCEEDED, done.stderr


def commit_all(checkout: str) -> None:
    git_in(checkout, git_args.ADD, git_args.ALL)
    git_in(
        checkout,
        git_args.CONFIG_OPTION,
        git_args.SETTING_JOIN.join((git_args.USER_NAME, word())),
        git_args.CONFIG_OPTION,
        git_args.SETTING_JOIN.join((git_args.USER_EMAIL, generated.email())),
        git_args.COMMIT,
        git_args.QUIET,
        git_args.MESSAGE_OPTION,
        word(),
    )


def write_all(checkout: str, names: list[str]) -> dict[str, bytes]:
    written = {name: (word() + text_lines.LINE_END).encode(text_lines.UTF8) for name in names}
    for name, data in written.items():
        file_io.write_bytes(os.path.join(checkout, name), data)
    return written


def before_the_session() -> str:
    moment = time.time() - commit_blocks.LANDED_SINCE_MARGIN_SECONDS - generated.number()
    return datetime.fromtimestamp(moment, UTC).isoformat()


@dataclasses.dataclass(frozen=True)
class Scene:
    workspace: str
    repo: str
    session: str
    state_root: str
    names: list[str]

    @property
    def checkout(self) -> str:
        return os.path.join(self.workspace, self.repo)


def scene(root: Path, monkeypatch: pytest.MonkeyPatch) -> Scene:
    made = Scene(
        str(root / word()),
        generated.repo_name(),
        generated.session_id(),
        str(root / word()),
        [generated.file_name(generated.extension()) for _ in range(BUDGET.files)],
    )
    file_io.make_dirs(made.checkout)
    file_io.make_dirs(made.state_root)
    git_in(made.checkout, git_args.INIT, git_args.QUIET)
    with monkeypatch.context() as dated:
        dated.setenv(env_names.GIT_COMMITTER_DATE, before_the_session())
        for _ in range(BUDGET.old_commits):
            write_all(made.checkout, made.names)
            commit_all(made.checkout)
    landed = write_all(made.checkout, made.names)
    safe = safe_names.safe_name(made.session)
    digests = {name: commit_blocks.content_digest(data) for name, data in landed.items()}
    commit_blocks.remember_edited_paths(
        made.state_root, safe, {made.repo: set(made.names)}, files=file_io, record=raise_error
    )
    commit_blocks.remember_written_digests(
        made.state_root, safe, {made.repo: dict(digests)}, files=file_io, record=raise_error
    )
    commit_all(made.checkout)
    write_all(made.checkout, made.names)
    return made


@pytest.fixture
def account(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(env_names.CLAUDE_CODE_TMPDIR, str(tmp_path / claude_temp.CLAUDE))
    return tmp_path


def test_must_answer_no_file_whose_landed_write_a_later_writer_changed(
    account: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    made = scene(account / word(), monkeypatch)
    bundle = commits.process_commits(live_adapters.live())
    with started_by(monkeypatch) as starts:
        found = commits.answered_files(
            made.checkout, made.repo, made.workspace, made.session, made.state_root, [], commits=bundle
        )
    assert (found, HISTORY_READ in starts) == ([], True)
