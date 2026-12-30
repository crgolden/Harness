import json
import os
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.hooks import card_owed, declaration, declaration_fields, parking_lot_commits
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, gate_status, messages, plain_words, session_home
from harness.testing import generated
from harness.transcripts import handle, session
from tests import picks
from tests.fakes import FakeFiles, narrowed
from tests.transcripts import transcript_fixtures

type Record = dict[str, Any]


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def later(than: datetime) -> datetime:
    return than + timedelta(seconds=generated.number())


def place() -> str:
    return os.path.join(generated.lowercase_token(), generated.lowercase_token())


class Bench:
    def __init__(self, files: FakeFiles | None = None) -> None:
        self.files = files or FakeFiles()
        self.session = generated.session_id()
        self.repo = generated.repo_name()
        self.root = place()
        self.commits = os.path.join(self.root, generated.lowercase_token())
        self.slot_root = os.path.join(self.root, generated.lowercase_token())
        self.account_root = os.path.join(self.root, generated.lowercase_token())
        self.checkout = os.path.join(self.root, generated.lowercase_token())
        self.declaration = os.path.join(self.root, generated.lowercase_token())
        self.held: list[tuple[str, Record]] = []
        self.in_flight: dict[str, list[str]] = {}
        self.open_repos: set[str] = set()
        self.view: Record | None = None
        self.events: list[Record] = []
        self.gone = False
        self.launch: list[str] = []
        self.watch: list[str] = []
        self.budget: float | None = float(generated.number())
        self.now = float(generated.number())
        self.errors: list[BaseException] = []
        self.asked: list[tuple[Any, ...]] = []
        self.commit: str | None = generated.commit_sha()
        self.dirty: list[str] = [generated.lowercase_token()]
        self.stashed: set[tuple[str, str]] = set()
        self.running: dict[str, str] = {}

    def uncommitted(self, checkout: str) -> list[str]:
        self.asked.append((self.uncommitted.__name__, checkout))
        return list(self.dirty)

    def statuses(self) -> list[Any]:
        return [call for call in self.asked if picks.first(call) == self.uncommitted.__name__]

    def edited_file(self, at: float) -> str:
        name = generated.lowercase_token()
        path = os.path.join(self.checkout, name)
        self.files.write_text(path, generated.text())
        self.files.stamps[os.path.normpath(path)] = at
        self.dirty = [name]
        return path

    def set_aside(self, checkout: str, session: str) -> bool:
        return (checkout, session) in self.stashed

    def cards(self) -> card_owed.Cards:
        return card_owed.Cards(
            files=self.files,
            commits_dir=lambda session: self.commits,
            held_messages=self.held_messages,
            items_in_flight=lambda session: self.in_flight,
            repos_with_open_items=lambda session: self.open_repos,
            head=lambda checkout: self.commit,
            uncommitted=self.uncommitted,
            set_aside=self.set_aside,
            record_path=self.record_path,
            read_record=self.read_record,
            run_is_gone=lambda record: self.gone,
            declaration_path=lambda session: self.declaration,
            read_view=lambda path: self.view,
            events=lambda path: self.events,
            starting=self.starting,
            launch_watch=self.launch_watch,
            peer_wait_max=lambda: self.budget,
            addresses=self.addresses,
            gate_slot_root=self.slot_root,
            account_root=self.account_root,
            clock=lambda: self.now,
            record_error=self.errors.append,
        )

    def held_messages(self, session: str) -> list[tuple[str, Record]]:
        self.asked.append((self.held_messages.__name__, session))
        return list(self.held)

    def record_path(self, repo: str, checkout: str) -> str:
        return os.path.join(checkout, repo + gate_status.RECORD_SUFFIX)

    def read_record(self, repo: str, checkout: str) -> Record | None:
        self.asked.append((self.read_record.__name__, repo, checkout))
        try:
            record = json.loads(self.files.read_text(self.record_path(repo, checkout)))
        except OSError, ValueError:
            return None
        return record if isinstance(record, dict) else None

    def reads(self) -> list[Any]:
        return [call for call in self.asked if picks.first(call) == self.read_record.__name__]

    def seen(self, **fields: Any) -> str:
        path = self.card_path() + card_owed.SEEN_SUFFIX
        stamp = self.files.stamp(self.record_path(self.repo, self.checkout))
        self.files.write_text(path, json.dumps({card_owed.STAMP: list(stamp or ()), **fields}))
        return path

    def edited(self, at: datetime) -> None:
        self.files.write_text(self.card_path() + parking_lot_commits.EDITED_SUFFIX, at.isoformat())

    def starting(self, session: str, checkout: str) -> list[str]:
        self.asked.append((self.starting.__name__, session, checkout))
        return list(self.launch)

    def launch_watch(self, session: str) -> list[str]:
        self.asked.append((self.launch_watch.__name__, session))
        return list(self.watch)

    def record(
        self, verdict: str, completed: object, session: str | None = None, extra: Mapping[str, object] | None = None
    ) -> Record:
        record = {
            gate_status.FIELD_VERDICT: verdict,
            gate_status.COMPLETEDAT: completed,
            gate_status.SESSION: session or self.session,
            **(extra or {}),
        }
        self.files.write_text(self.record_path(self.repo, self.checkout), json.dumps(record))
        return record

    def card(
        self,
        verdict: str | None,
        completed: object,
        published: bool = True,
        pending: bool = True,
        extra: Mapping[str, object] | None = None,
    ) -> str:
        fields = dict(extra or {})
        written = str(fields.pop(parking_lot_commits.WRITTEN_AT, generated.lowercase_token()))
        entry = {
            parking_lot_commits.CARD_REPO: self.repo,
            parking_lot_commits.CHECKOUT: self.checkout,
            parking_lot_commits.GATE_VERDICT: verdict,
            parking_lot_commits.GATECOMPLETEDAT: completed,
            parking_lot_commits.WRITTEN_AT: written,
            **fields,
        }
        self.held = [(self.repo, entry)]
        if pending:
            self.files.write_text(self.card_path() + parking_lot_commits.PENDING_SUFFIX, written)
        if published:
            self.files.write_text(self.card_path() + card_owed.PUBLISHED_SUFFIX, written)
        return written

    def card_path(self) -> str:
        return os.path.join(self.commits, self.repo)

    def refresh(self) -> messages.Text:
        return messages.text(card_owed.REFRESH, repo=self.repo, checkout=self.checkout, key=self.repo)

    def waiter(self, at: float | None = None, peer: str | None = None) -> str:
        waiter = generated.session_id()
        rows = self.wait_rows()
        rows[waiter] = {
            card_owed.WAIT_PEER: peer or self.session,
            card_owed.WAIT_FILES: [generated.lowercase_token()],
            card_owed.WAIT_AT: self.now if at is None else at,
        }
        self.files.write_text(os.path.join(self.slot_root, card_owed.WAITERS_FILE), json.dumps(rows))
        return self.runs(waiter)

    def runs(self, waiter: str) -> str:
        self.running[waiter] = generated.lowercase_token()
        return waiter

    def addresses(self, session: str) -> dict[str, str]:
        self.asked.append((self.addresses.__name__, session))
        return dict(self.running)

    def queued(self, joined: datetime | None = None) -> str:
        waiter = generated.session_id()
        self.queue(waiter, generated.repo_name(), joined)
        return self.runs(waiter)

    def stopped(self, at: datetime, peer: str | None = None) -> str:
        return self.runs(self.stops(generated.session_id(), at, peer or self.session))

    def stops(self, waiter: str, at: datetime, *peers: str) -> str:
        self.now = at.timestamp()
        card_owed.note_stop(waiter, peers, self.cards())
        return waiter

    def verdict_line(self, waiter: str, completed: str) -> messages.Text:
        return messages.text(
            card_owed.VERDICT_OWED,
            waiter=waiter,
            verdict=gate_status.VERDICT_PASSED,
            at=completed,
            address=self.running[waiter],
        )

    def passed(self, completed: str) -> None:
        self.record(gate_status.VERDICT_PASSED, completed)
        self.card(gate_status.VERDICT_PASSED, completed)

    def wait_rows(self) -> Record:
        try:
            return narrowed(
                json.loads(self.files.read_text(os.path.join(self.slot_root, card_owed.WAITERS_FILE))), dict
            )
        except OSError:
            return {}

    def told(self, rows: Record) -> None:
        self.files.write_text(os.path.join(self.commits, card_owed.TOLD_FILE), json.dumps(rows))

    def told_rows(self) -> Record:
        return narrowed(json.loads(self.files.read_text(os.path.join(self.commits, card_owed.TOLD_FILE))), dict)

    def queue(self, session: str, repo: str, joined: datetime | None = None) -> None:
        entry = {
            card_owed.QUEUE_SESSION: session,
            card_owed.QUEUE_REPO: repo,
            claude_temp.GATE_QUEUE_JOINED_AT: joined.isoformat() if joined else None,
        }
        text = plain_words.BYTE_ORDER_MARK + json.dumps([entry])
        self.files.write_text(os.path.join(self.slot_root, card_owed.GATE_QUEUE_FILE), text)

    def finished_fix(self, at: datetime) -> None:
        item = generated.lowercase_token()
        entry = {declaration_fields.ID: item, declaration_fields.DONE: True}
        self.view = {declaration_fields.REPOS: {self.repo: [entry]}}
        self.events = [
            {
                declaration_fields.EVENT_COMMAND: declaration.DONE_COMMAND,
                declaration_fields.ID: item,
                declaration_fields.EVENT_AT: at.isoformat(),
            }
        ]

    def registry(self, transcript: handle.Session, owner: str, socket: str) -> None:
        entry = {protocol.REGISTRY_SESSION_ID: owner, protocol.REGISTRY_SOCKET: socket}
        path = os.path.join(session.registry_folder(transcript), generated.file_name(session_home.JSON_SUFFIX))
        self.files.write_text(path, json.dumps(entry))

    def transcript(self) -> handle.Session:
        project = os.path.join(self.root, protocol.PROJECTS_FOLDER, generated.lowercase_token())
        return transcript_fixtures.placed(project)

    def watched(self) -> str:
        return os.path.join(self.root, generated.lowercase_token())

    def owed(self) -> list[messages.Text]:
        return card_owed.owed(self.session, self.cards())

    def owed_now(self) -> list[messages.Text]:
        return card_owed.owed_now(self.session, [], self.cards())
