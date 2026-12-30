import dataclasses
import os
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

from harness.hooks import work_product_closure as closure
from harness.shared import checkout_status, exit_codes, git_args, session_home, text_lines, workspace_names
from harness.testing import generated
from harness.transcripts import handle, session
from tests.fakes import FakeFiles, FakeGit
from tests.words import status_printed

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
    return {(checkout, checkout_status.ARGUMENTS): answer}


def status_output(*paths: str) -> str:
    return status_printed(*paths)


CLEAN: Answer = (exit_codes.SUCCEEDED, status_output())


def level_with_origin(files: FakeFiles, checkout: str) -> None:
    git_folder, sha = os.path.join(checkout, session_home.DOT_GIT), generated.commit_sha()
    files.make_dirs(git_folder)
    files.write_text(os.path.join(git_folder, git_args.HEAD), sha)
    files.write_text(os.path.join(git_folder, git_args.REMOTES_PREFIX + git_args.ORIGIN_HEAD), sha)


@dataclasses.dataclass
class FakeCadence:
    state_root: str = dataclasses.field(default_factory=folder)
    declaration: str = dataclasses.field(default_factory=folder)
    checkouts: list[tuple[str, str]] = dataclasses.field(default_factory=list)
    edit_times: dict[str, float] = dataclasses.field(default_factory=dict)
    repo_edits: list[tuple[str, str]] = dataclasses.field(default_factory=list)
    commanded: set[str] = dataclasses.field(default_factory=set)
    failed: set[str] = dataclasses.field(default_factory=set)
    unanswered: set[str] = dataclasses.field(default_factory=set)
    edit_asks: list[handle.Session] = dataclasses.field(default_factory=list)

    def hook_state_root(self) -> str:
        return self.state_root

    def workspace_checkouts(self, workspace: str) -> list[tuple[str, str]]:
        return list(self.checkouts)

    def edited(self, path: str) -> session.EditedFile:
        since = self.edit_times.get(closure.checkout_key(path))
        at = None if since is None else datetime.fromtimestamp(since, UTC)
        return session.EditedFile(path, at, session.TranscriptOrder(len(self.repo_edits)))

    def session_edits_past(
        self, transcript: handle.Session, marks: Mapping[str, session.EditMark]
    ) -> session.EditsPast:
        self.edit_asks.append(transcript)
        name = session.session_id(transcript)
        mark = marks.get(name, session.EditMark(text_lines.FILE_START, name))
        asked = [*mark.waiting, *(path for _, path in self.repo_edits[mark.at :])]
        landed = [path for path in asked if path not in self.failed | self.unanswered]
        waiting = [path for path in asked if path in self.unanswered]
        return session.EditsPast(
            {closure.checkout_key(path): self.edited(path) for path in landed},
            {closure.checkout_key(path): self.edited(path) for path in waiting},
            {**marks, name: session.EditMark(len(self.repo_edits), name, tuple(waiting))},
        )

    def session_command_checkouts(self, transcript: handle.Session, workspace: str) -> set[str]:
        return set(self.commanded)

    def work_product_path(self, transcript: handle.Session) -> str:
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
    session_written: dict[tuple[str, str, str], set[str]] = dataclasses.field(default_factory=dict)
    audit: FakeAudits = dataclasses.field(default_factory=FakeAudits)
    master: bool = False
    worktrees: str = dataclasses.field(default_factory=folder)
    ledger_root: str | None = dataclasses.field(default_factory=folder)
    kept: dict[tuple[str, str, int], closure.KeptTimes] = dataclasses.field(default_factory=dict)
    revision: str = git_args.HEAD
    line: closure.GateLine = dataclasses.field(default_factory=closure.GateLine)

    def kept_since(
        self, checkout: str, name: str, since: int, read: Callable[[str], closure.KeptTimes]
    ) -> closure.KeptTimes:
        if (checkout, name, since) not in self.kept:
            self.kept[(checkout, name, since)] = read(self.revision)
        return self.kept[(checkout, name, since)]

    def closure(self) -> closure.Closure:
        return closure.Closure(
            files=self.files,
            git=self.git,
            read_view=self.views.get,
            written=lambda session: self.written.get(session, {}),
            session_written=lambda session, repo, checkout: self.session_written.get((session, repo, checkout), set()),
            audit=self.audit,
            master=self.master,
            worktrees=self.worktrees,
            kept_since=self.kept_since,
            gate_line=lambda _transcript: self.line,
            ledger_root=self.ledger_root,
        )
