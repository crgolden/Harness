import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

import harness
from harness import (
    adapters,
    launch_dispatcher,
    launch_prompt,
    launch_session_start,
    launch_stop,
    started_version,
)
from harness.adapters import file_io, process_io, started_version_io
from harness.hooks import declaration, landing_words, main_checkout_check
from harness.shared import exit_codes, git_args, harness_root, text_lines
from harness.testing import generated
from integration.entry_runs import entry_environment
from tests.words import word

LAUNCHERS = [
    (launch_dispatcher, os.path.join(launch_dispatcher.ENTRIES_FOLDER, launch_dispatcher.DISPATCHER_FILE)),
    (launch_prompt, os.path.join(launch_prompt.ENTRIES_FOLDER, launch_prompt.PROMPT_HOOK_FILE)),
    (launch_session_start, launch_session_start.HOOK),
    (launch_stop, os.path.join(launch_stop.ENTRIES_FOLDER, launch_stop.STOP_HOOK_FILE)),
]
MODULE = """\
SAID = {said!r}
"""
PULLING_HOOK = """\
import subprocess
import sys
subprocess.run({pull!r}, check=True, capture_output=True)
from harness import {late}, {removed}
sys.stdout.write({late}.SAID + {removed}.SAID)
"""
LOADING_HOOK = """\
import sys
from harness import {late}
sys.stdout.write({late}.SAID)
"""
SAYING_HOOK = """\
import sys
sys.stdout.write({said!r})
"""
PULLING_STATUSES = """\
import subprocess
def {start}(raw):
    subprocess.run({pull!r}, check=True, capture_output=True)
"""


class Clone:
    def __init__(self, root: Path) -> None:
        self.root, self.state = root / generated.repo_name(), root / generated.uppercase_token()
        self.package = self.root / started_version.PACKAGE
        self.old, self.gone, self.new = word(), word(), word()
        self.next = generated.lowercase_token()
        self.late, self.removed = generated.lowercase_token(), generated.lowercase_token()

    def git(self, *arguments: str) -> None:
        done = process_io.git(str(self.root), *arguments)
        assert done.returncode == exit_codes.SUCCEEDED, done.stderr

    def copy(self, module: ModuleType) -> str:
        source = str(module.__file__)
        target = self.root / os.path.relpath(source, harness_root.ROOT)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(source, target)
        return str(target)

    def source(self, name: str) -> str:
        return str(self.package / (name + started_version.SOURCE_SUFFIX))

    def commit(self) -> None:
        self.git(git_args.ADD, git_args.ALL)
        self.git(git_args.COMMIT, git_args.QUIET, git_args.MESSAGE_OPTION, word())

    def made(self, launcher: ModuleType, hook: str, program: str) -> str:
        path = self.copy(launcher)
        self.copy(harness)
        self.copy(adapters)
        self.copy(started_version)
        self.copy(started_version_io)
        self.git(git_args.INIT, git_args.QUIET)
        self.git(git_args.CONFIG, git_args.USER_NAME, word())
        self.git(git_args.CONFIG, git_args.USER_EMAIL, generated.email())
        file_io.make_dirs(os.path.dirname(str(self.package / hook)))
        file_io.write_text(str(self.package / hook), program)
        file_io.write_text(self.source(self.late), MODULE.format(said=self.old))
        file_io.write_text(self.source(self.removed), MODULE.format(said=self.gone))
        self.commit()
        self.git(git_args.BRANCH, self.next)
        return path

    def next_checkout(self) -> Clone:
        written = str(self.root.parent / generated.lowercase_token())
        self.git(declaration.WORKTREE, git_args.ADD, git_args.QUIET, written, self.next)
        ahead = Clone(self.root.parent)
        ahead.root, ahead.package = Path(written), Path(written) / started_version.PACKAGE
        return ahead

    def publish_next(self) -> None:
        ahead = self.next_checkout()
        file_io.write_text(ahead.source(self.late), MODULE.format(said=self.new))
        file_io.remove(ahead.source(self.removed))
        ahead.commit()

    def launched(self, launcher: str) -> tuple[int, str]:
        done = subprocess.run(
            [sys.executable, launcher],
            input=json.dumps({}).encode(text_lines.UTF8),
            capture_output=True,
            env=entry_environment(str(self.state)),
        )
        return done.returncode, done.stdout.decode(text_lines.UTF8)


def pulled(clone: Clone) -> list[str]:
    return process_io.git_command(
        str(clone.root), [landing_words.MERGE, main_checkout_check.FAST_FORWARD_OPTION, clone.next]
    )


@pytest.mark.parametrize(("launcher", "hook"), LAUNCHERS)
def test_must_finish_on_the_version_it_started_when_a_pull_changes_the_checkout(
    launcher: ModuleType, hook: str, tmp_path: Path
) -> None:
    clone = Clone(tmp_path)
    program = PULLING_HOOK.format(pull=pulled(clone), late=clone.late, removed=clone.removed)
    path = clone.made(launcher, hook, program)
    clone.publish_next()
    answered = clone.launched(path)
    assert (
        answered,
        clone.new in file_io.read_text(clone.source(clone.late)),
        file_io.is_file(clone.source(clone.removed)),
    ) == (
        (exit_codes.SUCCEEDED, clone.old + clone.gone),
        True,
        False,
    )


def test_must_run_the_stop_hook_it_started_on_when_a_pull_lands_while_its_statuses_start(tmp_path: Path) -> None:
    clone = Clone(tmp_path)
    hook = os.path.join(launch_stop.ENTRIES_FOLDER, launch_stop.STOP_HOOK_FILE)
    file_io.make_dirs(str(clone.package / launch_stop.ENTRIES_FOLDER))
    statuses = PULLING_STATUSES.format(start=launch_stop.START, pull=pulled(clone))
    file_io.write_text(str(clone.package / launch_stop.STOP_STATUSES), statuses)
    path = clone.made(launch_stop, hook, SAYING_HOOK.format(said=clone.old))
    ahead = clone.next_checkout()
    file_io.write_text(str(ahead.package / hook), SAYING_HOOK.format(said=clone.new))
    ahead.commit()
    answered = clone.launched(path)
    assert (answered, clone.new in file_io.read_text(str(clone.package / hook))) == (
        (exit_codes.SUCCEEDED, clone.old),
        True,
    )


@pytest.mark.parametrize(("launcher", "hook"), LAUNCHERS)
def test_control_a_hook_started_after_the_pull_runs_the_new_version(
    launcher: ModuleType, hook: str, tmp_path: Path
) -> None:
    clone = Clone(tmp_path)
    path = clone.made(launcher, hook, LOADING_HOOK.format(late=clone.late))
    clone.publish_next()
    clone.git(landing_words.MERGE, main_checkout_check.FAST_FORWARD_OPTION, clone.next)
    assert clone.launched(path) == (exit_codes.SUCCEEDED, clone.new)
