import copy
import dataclasses
import json
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from harness.adapters import file_io, process_io
from harness.entries import live_adapters
from harness.shared import checkout_status, exit_codes, gate_status, git_args
from harness.testing import generated
from tests.words import word


@dataclasses.dataclass(frozen=True)
class Scene:
    checkout: str
    tracked: str
    settings: str
    specs: list[str]
    statuses: gate_status.Statuses
    calls: list[list[str]]

    def tree(self) -> str:
        return gate_status.tree_id(self.checkout, self.settings, statuses=self.statuses)

    def written(self) -> str:
        return gate_status.written_tree(self.checkout, self.specs, self.statuses)


def git_in(checkout: str, *arguments: str) -> None:
    done = process_io.git(checkout, *arguments)
    assert done.returncode == exit_codes.SUCCEEDED, done.stderr


def write_new_file(made: Scene) -> None:
    file_io.write_text(os.path.join(made.checkout, generated.file_name(generated.extension())), generated.text())


def rewrite_tracked_file(made: Scene) -> None:
    file_io.write_text(made.tracked, generated.text())


def remove_tracked_file(made: Scene) -> None:
    file_io.remove(made.tracked)


def commit_all(checkout: str) -> None:
    git_in(checkout, git_args.ADD, git_args.ALL)
    git_in(checkout, git_args.COMMIT, git_args.QUIET, git_args.MESSAGE_OPTION, word())


def commit_new_file(made: Scene) -> None:
    write_new_file(made)
    commit_all(made.checkout)


@pytest.fixture
def scene(tmp_path: Path) -> Scene:
    checkout = str(tmp_path / generated.repo_name())
    file_io.make_dirs(checkout)
    git_in(checkout, git_args.INIT, git_args.QUIET)
    git_in(checkout, git_args.CONFIG, git_args.FSMONITOR, git_args.OFF)
    git_in(checkout, git_args.CONFIG, git_args.USER_NAME, word())
    git_in(checkout, git_args.CONFIG, git_args.USER_EMAIL, generated.email())
    tracked = os.path.join(checkout, generated.file_name(generated.extension()))
    file_io.write_text(tracked, generated.text())
    commit_all(checkout)
    specs = [gate_status.MAGIC_OPEN + gate_status.GLOB_MAGIC + gate_status.MAGIC_CLOSE + word()]
    settings = str(tmp_path / generated.file_name(generated.extension()))
    file_io.write_text(settings, json.dumps({gate_status.TREE_EXCLUDED_PATHSPECS: specs}))
    live = gate_status.process_statuses(live_adapters.live())
    calls: list[list[str]] = []

    def counted(arguments: list[str], **options: Any) -> Any:
        calls.append(arguments)
        return live.run(arguments, **options)

    return Scene(checkout, tracked, settings, specs, copy.replace(live, run=counted), calls)


def test_must_ask_git_once_for_the_tree_of_an_unchanged_dirty_checkout(scene: Scene) -> None:
    write_new_file(scene)
    first = scene.tree()
    asked = len(scene.calls)
    again = scene.tree()
    assert (again, scene.calls[asked:]) == (
        first,
        [gate_status.git_command(scene.checkout, checkout_status.ARGUMENTS)],
    )


@pytest.mark.parametrize("change", [write_new_file, rewrite_tracked_file, remove_tracked_file, commit_new_file])
def test_must_answer_the_tree_git_writes_after_every_kind_of_change(
    scene: Scene, change: Callable[[Scene], None]
) -> None:
    before = scene.tree()
    change(scene)
    after = scene.tree()
    assert (after, after == before) == (scene.written(), False)
