import os
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Self

from harness.hooks import declaration, declaration_fields, parking_lot_fields
from harness.shared import cli_paths, exit_codes, plain_words, workspace_names
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles
from tests.transcripts import transcript_fixtures


def span() -> timedelta:
    return timedelta(seconds=generated.number())


def words(count: int) -> str:
    return plain_words.SPACE.join(generated.lowercase_token() for _ in range(count))


def sentence() -> str:
    return plain_words.SPACE.join(
        [generated.lowercase_token(), words(declaration.SLUG_WORDS), generated.lowercase_token()]
    )


def extended(text: str) -> str:
    return plain_words.SPACE.join((text, generated.text()))


def quote_of(said: str) -> str:
    _, *quoted, _ = said.split(plain_words.SPACE)
    return plain_words.SPACE.join(quoted)


def question_id() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def parked_id() -> str:
    return question_id() + declaration.ID_JOIN + generated.lowercase_token()


def repo_file() -> str:
    return (
        generated.lowercase_token() + declaration.PATH_SEPARATOR + generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    )


def approval_of(said: str) -> declaration.Approval:
    return {
        declaration_fields.WORDS: said,
        declaration.MESSAGEID: generated.lowercase_token(),
        declaration_fields.EVENT_AT: moment(),
    }


def moment() -> str:
    return datetime.now(UTC).isoformat()


@dataclass
class Bench:
    files: FakeFiles = field(default_factory=FakeFiles)
    now: datetime = field(default_factory=lambda: datetime.now(UTC))
    said: list[declaration.OperatorRecord] = field(default_factory=list)
    answers: list[declaration.Answer] = field(default_factory=list)
    goals: list[declaration.OperatorRecord] = field(default_factory=list)
    parked: set[str] = field(default_factory=set)
    refusal: str | None = None
    refused: set[str] = field(default_factory=set)
    shape: str | None = None
    shapes: list[tuple[str, list[str], set[str]]] = field(default_factory=list)
    landed: set[str] = field(default_factory=set)
    environ: dict[str, str] = field(default_factory=dict)
    cleared: list[str] = field(default_factory=list)
    registered: list[tuple[str, str, list[str]]] = field(default_factory=list)
    allowed: list[str] = field(default_factory=list)
    session_paths: dict[str, str] = field(default_factory=dict)
    consulted: list[handle.Session] = field(default_factory=list)
    keys: list[str] = field(default_factory=list)
    windows: list[tuple[handle.Session, datetime]] = field(default_factory=list)
    judged: list[str] = field(default_factory=list)
    adding: list[bool] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.folder = os.path.join(self.files.temp, generated.lowercase_token())
        self.path = os.path.join(self.folder, generated.lowercase_token())
        self.transcript = transcript_fixtures.placed(self.folder)
        self.home = os.path.join(self.files.working, generated.lowercase_token())
        self.store = declaration.Store(self.files, lambda: self.now, parsed={}, views={})

    def later(self) -> str:
        return (self.now + span()).isoformat()

    def earlier(self) -> str:
        return (self.now - span()).isoformat()

    def says(self, text: str, at: str | None = None) -> str:
        message_id = generated.lowercase_token()
        self.said.append((message_id, self.later() if at is None else at, text))
        return message_id

    def records(self, transcript: handle.Session, approval: str) -> list[declaration.OperatorRecord]:
        self.consulted.append(transcript)
        self.keys.append(approval)
        return list(self.said)

    def records_since(self, transcript: handle.Session, at: datetime) -> list[declaration.OperatorRecord]:
        self.windows.append((transcript, at))
        return list(self.said)

    def judge(self, text: str, approval: str, message: str, adding: bool) -> str | None:
        self.judged.append(text)
        self.adding.append(adding)
        return self.refusal

    def shape_problem(self, repo: str, named: list[str], new_files: set[str]) -> str | None:
        self.shapes.append((repo, named, new_files))
        return self.shape

    def cli(self) -> declaration.Cli:
        return declaration.Cli(
            store=self.store,
            environ=self.environ,
            home=self.home,
            declaration_path=self.session_paths.__getitem__,
            allowed=lambda: self.allowed,
            records_for=self.records,
            records_since=self.records_since,
            answers_for=lambda transcript: list(self.answers),
            goals_for=lambda transcript, approval: list(self.goals),
            parked_for=lambda transcript: set(self.parked),
            judge_for=lambda transcript: self.judge,
            declines_for=lambda: lambda answer, options: answer in self.refused,
            shape_for=lambda: self.shape_problem,
            landed_for=lambda: self.landed.__contains__,
            clear_wait=self.cleared.append,
            register_wait=lambda waiter, peer, named: self.registered.append((waiter, peer, named)),
            exclusive=self.files.exclusive,
        )

    def run(self, *arguments: str) -> tuple[int, str]:
        given = [
            declaration.PATH,
            self.path,
            cli_paths.TRANSCRIPT_FLAG,
            transcript_fixtures.cli_path(self.transcript),
            *arguments,
        ]
        return declaration.run(given, self.cli())

    def bare(self, *arguments: str) -> tuple[int, str]:
        return declaration.run(list(arguments), self.cli())

    def ok(self, *arguments: str) -> str:
        code, text = self.run(*arguments)
        assert code == exit_codes.SUCCEEDED, text
        return picks.second(text.split(plain_words.SPACE))

    def declared(self) -> Self:
        self.ok(declaration.DECLARE)
        return self

    def added(self, repo: str, text: str, *extra: str) -> str:
        return self.ok(declaration_fields.ADD, repo, text, *extra)

    def doc(self) -> declaration.Doc:
        found = declaration.load(self.path, self.store)
        assert found is not None
        return found

    def item(self, item_id: str) -> dict[str, Any]:
        found: dict[str, Any] = self.doc()[declaration_fields.ITEMS][item_id]
        return found

    def view(self) -> dict[str, Any]:
        shown = declaration.read_view(self.path, self.store)
        assert shown is not None
        return shown


def bench() -> Bench:
    return Bench()


def refusal(text: str) -> tuple[int, str]:
    return exit_codes.FAILED, declaration.REFUSED.format(text)
