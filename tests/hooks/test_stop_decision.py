import dataclasses
import os
import types
from collections.abc import Sequence

from harness.hooks import commit_blocks
from harness.hooks import stop_check as check
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from tests.fakes import FakeByteRun, FakeFiles, FakeRun, fake_adapters
from tests.hooks.test_stop_closure_vetoes import Bench as ClosureBench
from tests.words import folder, word


class FolderAsks(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.asked_folders: list[str] = []

    def is_dir(self, path: str) -> bool:
        self.asked_folders.append(path)
        return super().is_dir(path)


class StatusAsks:
    def __init__(self) -> None:
        self.asked: list[tuple[str | None, tuple[str, ...]]] = []

    def git(self, checkout: str | None, *arguments: str) -> FakeRun:
        self.asked.append((checkout, arguments))
        return FakeRun(generated.number(), generated.blank())

    def git_bytes(self, checkout: str, arguments: Sequence[str], input_bytes: bytes) -> FakeByteRun:
        self.asked.append((checkout, tuple(arguments)))
        return FakeByteRun(generated.number(), generated.blank().encode())


def judged(decision: check.Decision, adapters: Adapters | None = None, **fields: object) -> types.SimpleNamespace:
    return types.SimpleNamespace(decision=decision, adapters=adapters or fake_adapters(), **fields)


def test_must_probe_the_workspace_through_the_decisions_files() -> None:
    files, workspace = FolderAsks(), folder(word())
    check.workspace_missing(judged(check.Decision(files=files), workspace=workspace), False)
    assert files.asked_folders == [workspace]


def test_must_probe_the_workspace_through_the_stops_files_when_the_decision_holds_none() -> None:
    files, workspace = FolderAsks(), folder(word())
    check.workspace_missing(judged(check.Decision(), fake_adapters(files), workspace=workspace), False)
    assert files.asked_folders == [workspace]


def test_must_read_a_missing_workspace_as_missing() -> None:
    assert check.workspace_missing(judged(check.Decision(files=FakeFiles()), workspace=folder(word())), False) is True


def test_control_a_carved_out_stop_probes_no_workspace() -> None:
    files = FolderAsks()
    missing = check.workspace_missing(judged(check.Decision(files=files), workspace=folder(word())), True)
    assert (missing, files.asked_folders) == (False, [])


def test_must_read_the_dirty_repos_through_the_decisions_git() -> None:
    git, workspace, repo = StatusAsks(), folder(word()), generated.repo_name()
    stop = judged(
        check.Decision(files=FakeFiles(), git=git),
        workspace=workspace,
        session_paths={repo: {word()}},
        written={},
        state_root=folder(word()),
        safe_id=word(),
    )
    check.dirty_and_landed(stop)
    assert git.asked == [(os.path.join(workspace, repo), commit_blocks.STATUS)]


def test_must_read_the_dirty_repos_through_the_stops_git_when_the_decision_holds_none() -> None:
    git, workspace, repo = StatusAsks(), folder(word()), generated.repo_name()
    adapters = dataclasses.replace(fake_adapters(), git=git)
    stop = judged(
        check.Decision(),
        adapters,
        workspace=workspace,
        session_paths={repo: {word()}},
        written={},
        state_root=folder(word()),
        safe_id=word(),
    )
    check.dirty_and_landed(stop)
    assert git.asked == [(os.path.join(workspace, repo), commit_blocks.STATUS)]


def test_must_keep_a_refused_stops_state_in_the_decisions_refused_store() -> None:
    store = check.process_refused(fake_adapters())
    assert check.refused_store(judged(check.Decision(refused=store))) is store


def test_must_keep_a_refused_stops_state_in_the_stops_files_when_the_decision_holds_no_store() -> None:
    adapters = fake_adapters()
    assert check.refused_store(judged(check.Decision(), adapters)).files is adapters.files


def test_must_judge_the_closure_through_the_decisions_closure_vetoes() -> None:
    bench = ClosureBench()
    stop = judged(
        check.Decision(items=bench.items, closure=bench.vetoes),
        facts={check.ASSISTANT_TEXT: bench.text},
        claimed=check.BLOCKER_SIGNAL,
        transcript=bench.transcript,
        workspace=bench.workspace,
        hook_workspace=bench.hook_workspace,
        temp_root=bench.temp_root,
        waiting=False,
        goal_ask=False,
        settled=bench.settled,
        acceptance_runner=bench.runner,
        home=bench.home,
        goal=None,
    )
    check.closure_state(stop)
    assert bench.claim.args == (bench.text, bench.transcript)
