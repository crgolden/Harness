import dataclasses
import os
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import Any

from harness.hooks import work_product_closure as closure
from harness.shared import exit_codes, workspace_names
from harness.testing import generated
from tests.fakes import FakeFiles, FakeGit
from tests.words import status_code

type Record = dict[str, Any]
type Route = tuple[str | None, tuple[str, ...]]
type Answer = tuple[int | None, str | None]


def folder() -> str:
    return os.path.normcase(os.path.abspath(os.path.join(os.sep, generated.lowercase_token())))


def relative() -> str:
    return closure.SLASH.join((generated.lowercase_token(), generated.file_name(workspace_names.PYTHON_SUFFIX)))


def absolute(checkout: str, relative_path: str) -> str:
    return os.path.join(checkout, *relative_path.split(closure.SLASH))


def status_routes(checkout: str, answer: Answer) -> dict[Route, Answer]:
    return {(checkout, closure.STATUS_ARGUMENTS): answer}


def status_output(*paths: str) -> str:
    return "".join(status_code() + path + closure.COMMIT_MARK for path in paths)


CLEAN: Answer = (exit_codes.SUCCEEDED, status_output())


@dataclasses.dataclass
class FakeCadence:
    state_root: str = dataclasses.field(default_factory=folder)
    SCAN_CACHE_DIRECTORY: str = dataclasses.field(default_factory=generated.lowercase_token)
    declaration: str = dataclasses.field(default_factory=folder)
    checkouts: list[tuple[str, str]] = dataclasses.field(default_factory=list)
    edit_times: dict[str, float] = dataclasses.field(default_factory=dict)
    repo_edits: list[tuple[str, str]] = dataclasses.field(default_factory=list)
    commanded: set[str] = dataclasses.field(default_factory=set)

    def hook_state_root(self) -> str:
        return self.state_root

    def workspace_checkouts(self, workspace: str) -> list[tuple[str, str]]:
        return list(self.checkouts)

    def session_file_edit_times(self, transcript_path: str) -> Mapping[str, float]:
        return dict(self.edit_times)

    def session_repo_edits(self, transcript_path: str, workspace: str) -> list[tuple[str, str]]:
        return list(self.repo_edits)

    def session_command_checkouts(self, transcript_path: str, workspace: str) -> set[str]:
        return set(self.commanded)

    def work_product_path(self, transcript_path: str) -> str:
        return self.declaration


@dataclasses.dataclass
class FakeAudits:
    unrecorded_ids: list[str] = dataclasses.field(default_factory=list)
    rows: list[tuple[str, Any]] = dataclasses.field(default_factory=list)
    stale_at: datetime | None = None
    asked: list[str] = dataclasses.field(default_factory=list)

    def unrecorded(self, session_id: str) -> list[str]:
        self.asked.append(session_id)
        return list(self.unrecorded_ids)

    def open_rows(self, data: Record, session_id: str) -> list[tuple[str, Any]]:
        return list(self.rows)

    def stale(self, session_id: str) -> datetime | None:
        return self.stale_at


class ReplayFold:
    def __init__(self, records: Mapping[str, Sequence[Record]] | None = None) -> None:
        self.records = dict(records or {})
        self.calls: list[tuple[str, str, tuple[bytes, ...], str]] = []

    def __call__(
        self,
        transcript: str,
        kind: str,
        needles: tuple[bytes, ...],
        fresh: Callable[[], Record],
        step: Callable[[Record, Record], Record],
        digest: str,
    ) -> Record:
        self.calls.append((transcript, kind, needles, digest))
        state = fresh()
        for record in self.records.get(transcript, ()):
            state = step(state, record)
        return state


class RoutedGit(FakeGit):
    def __init__(self, routes: Mapping[Route, Answer] | None = None) -> None:
        self.routes = dict(routes or {})
        super().__init__(lambda checkout, arguments: self.routes.get((checkout, arguments), CLEAN))


@dataclasses.dataclass
class Bench:
    files: FakeFiles = dataclasses.field(default_factory=FakeFiles)
    git: RoutedGit = dataclasses.field(default_factory=RoutedGit)
    views: dict[str, Record] = dataclasses.field(default_factory=dict)
    written: dict[str, dict[str, set[str]]] = dataclasses.field(default_factory=dict)
    audit: FakeAudits = dataclasses.field(default_factory=FakeAudits)
    master: bool = False
    worktrees: str = dataclasses.field(default_factory=folder)
    ledger_root: str | None = dataclasses.field(default_factory=folder)

    def closure(self) -> closure.Closure:
        return closure.Closure(
            files=self.files,
            git=self.git,
            read_view=self.views.get,
            written=lambda session: self.written.get(session, {}),
            audit=self.audit,
            master=self.master,
            worktrees=self.worktrees,
            ledger_root=self.ledger_root,
        )
