import copy
import json
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.shared import (
    checkout_status,
    claude_temp,
    env_names,
    exit_codes,
    gate_status,
    gates_checkout,
    git_args,
    os_names,
    session_home,
    text_lines,
    utc_marks,
)
from harness.testing import generated
from tests.fakes import Answer, FakeFiles, FakeProcesses
from tests.words import folder, word


def printed(*lines: str) -> str:
    return "".join(text + text_lines.LINE_END for text in lines)


class RecordingFiles(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.copies: list[tuple[str, str]] = []
        self.removed: list[str] = []

    def copy_file(self, source: str, target: str) -> None:
        self.copies.append((source, target))
        super().copy_file(source, target)

    def remove_tree(self, path: str) -> None:
        self.removed.append(path)
        super().remove_tree(path)


@dataclass(frozen=True)
class Process:
    opened: bool
    access_denied: bool
    created: int | None
    active: bool
    began: float | None = None


RUNNING_PROCESS = Process(opened=True, access_denied=False, created=None, active=True)
ENDED_PROCESS = Process(opened=False, access_denied=False, created=None, active=False)


def running_since(created: int) -> Process:
    return Process(opened=True, access_denied=False, created=created, active=True)


def begun_at(created: int) -> Process:
    since = created // gate_status.TICKS_PER_MICROSECOND * gate_status.ONE_MICROSECOND
    return copy.replace(RUNNING_PROCESS, began=(gate_status.FILETIME_EPOCH + since).timestamp())


def process_start_ticks() -> int:
    since = timedelta(days=generated.number(), microseconds=generated.number())
    tick = generated.natural_below(gate_status.TICKS_PER_MICROSECOND)
    return since // gate_status.ONE_MICROSECOND * gate_status.TICKS_PER_MICROSECOND + tick


def round_trip_moment(created: int) -> str:
    whole = gate_status.FILETIME_EPOCH + created // gate_status.TICKS_PER_MICROSECOND * gate_status.ONE_MICROSECOND
    return f"{whole:%Y-%m-%dT%H:%M:%S.%f}{created % gate_status.TICKS_PER_MICROSECOND}" + utc_marks.ZULU


@dataclass
class Bench:
    files: FakeFiles = field(default_factory=RecordingFiles)
    machine: str = field(default_factory=generated.uppercase_token)
    workspace: str = field(default_factory=lambda: folder(word()))
    gates: str = field(default_factory=lambda: folder(word()))
    state_root: str = field(default_factory=lambda: folder(word()))
    moment: datetime = field(default_factory=lambda: datetime.now(UTC))
    routes: dict[tuple[str, ...], Answer] = field(default_factory=dict)
    states: dict[int, Process] = field(default_factory=dict)
    scratches: list[str] = field(default_factory=list)
    environ: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.processes = FakeProcesses(self.answer)
        self.environ.update(
            {
                env_names.COMPUTERNAME: self.machine,
                claude_temp.GATE_STATE_ROOT: self.state_root,
                gates_checkout.GATE_LIBRARY: os.path.join(self.gates, word()),
            }
        )
        self.statuses = gate_status.Statuses(
            files=self.files,
            run=self.processes.run,
            process_status=lambda pid: self.states.get(pid, ENDED_PROCESS),
            environ=self.environ,
            now=lambda: self.moment,
            make_scratch=self.scratch,
            workspace=lambda: self.workspace,
            parsed={},
            platform=os_names.WINDOWS,
        )

    def answer(self, arguments: list[str]) -> Answer:
        return self.routes.get(tuple(arguments), (exit_codes.SUCCEEDED, printed()))

    def route(self, checkout: str, arguments: tuple[str, ...], answer: Answer) -> None:
        self.routes[tuple(gate_status.git_command(checkout, arguments))] = answer

    def scratch(self, prefix: str) -> str:
        made = folder(prefix + word())
        self.scratches.append(made)
        return made

    def git_calls(self) -> list[list[str]]:
        return [arguments for arguments, _ in self.processes.calls]

    def checkout(self, path: str | None = None) -> str:
        made = path or os.path.join(self.workspace, generated.repo_name())
        self.files.make_dirs(made)
        return made

    def worktree(self, main: str, path: str | None = None) -> str:
        made = self.checkout(path or folder(word(), word()))
        gitdir = os.path.join(main, session_home.DOT_GIT, session_home.WORKTREES, word(), gate_status.GITDIR)
        self.files.write_text(gitdir, os.path.join(made, session_home.DOT_GIT))
        return made

    def record(self, repo: str, checkout: str, record: Any, machine: str | None = None) -> str:
        path = gate_status.record_path(
            repo, gate_status.checkout_state_dir(checkout, statuses=self.statuses), machine, statuses=self.statuses
        )
        self.files.write_text(path, json.dumps(record))
        return path

    def settings(self, specs: Any) -> str:
        path = os.path.join(self.gates, gate_status.GATE_SETTINGS_JSON)
        self.files.write_text(path, json.dumps({gate_status.TREE_EXCLUDED_PATHSPECS: specs}))
        return path

    def at(self, moment: datetime) -> str:
        return moment.isoformat()

    def clean_at_origin(self, checkout: str, head: str) -> None:
        self.route(checkout, checkout_status.ARGUMENTS, (exit_codes.SUCCEEDED, printed()))
        self.route(checkout, (gate_status.REV_PARSE, gate_status.HEAD), (exit_codes.SUCCEEDED, head))
        self.route(checkout, (gate_status.REV_PARSE, git_args.ORIGIN_HEAD), (exit_codes.SUCCEEDED, head))
