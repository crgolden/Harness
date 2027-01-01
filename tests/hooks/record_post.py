import json
import os
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.hooks import (
    permission_requests,
    recorded_questions,
    redaction,
    session_board,
    session_record,
    signed_words,
)
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, env_names, session_home, utc_marks
from harness.testing import generated
from tests import operator_signer, picks
from tests.fakes import FakeFiles, fake_adapters
from tests.skills.hook_status.hook_status_bench import UNOPENED, Process, jsonl, running
from tests.transcripts import transcript_fixtures
from tests.words import folder, word

type Row = dict[str, Any]
type Step = Callable[[], None]


def credential_name() -> str:
    return generated.uppercase_token() + redaction.WORD_JOIN + picks.first(redaction.CREDENTIAL_NAMES)


class Post:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.session = generated.session_id()
        self.machine = generated.uppercase_token()
        self.config = folder(word())
        self.workspace = folder(word())
        self.credential = generated.lowercase_token()
        self.processes: dict[int, Process] = {}
        base = fake_adapters(self.files)
        environ = {
            **base.environ,
            protocol.CONFIG_DIR_ENV: self.config,
            env_names.COMPUTERNAME: self.machine,
            session_home.WORKSPACE_VARIABLE: self.workspace,
            credential_name(): self.credential,
        }
        self.adapters = base._replace(environ=environ, process_status=self.status)
        self.processes[self.adapters.pid] = running(generated.number())
        self.folder = recorded_questions.records_folder(claude_temp.account_root_of(self.adapters))

    def status(self, pid: int) -> Process:
        return self.processes.get(pid, UNOPENED)

    def start(self, seen: datetime | None = None) -> str:
        at = utc_marks.record_stamp(seen or datetime.now(UTC))
        path = recorded_questions.record_path(self.folder, self.session)
        self.files.write_text(path, json.dumps(session_record.new_record(at)))
        return at

    def record(self) -> Row:
        path = recorded_questions.record_path(self.folder, self.session)
        return dict(json.loads(self.files.read_text(path)))

    def requests(self) -> list[Row]:
        return list(self.record().get(permission_requests.PERMISSIONS, []))

    def request(self) -> Row:
        return picks.last(self.requests())

    def call(self, tool: str, text: str) -> Row:
        return {
            protocol.SESSION_ID: self.session,
            protocol.TOOL_NAME: tool,
            protocol.TOOL_INPUT: {protocol.COMMAND: text},
        }

    def operator_wrote(self, row: Row) -> None:
        path = recorded_questions.operator_path(self.folder, self.session)
        self.files.write_text(path, json.dumps({signed_words.DECIDED: [row]}))

    def decide(self, decision: str) -> None:
        self.operator_wrote(operator_signer.decided(self.session, self.request(), decision))

    def register(self, pid: int, machine: str) -> None:
        entry = {
            protocol.REGISTRY_SESSION_ID: self.session,
            protocol.REGISTRY_PID: pid,
            protocol.PID_DOMAIN: protocol.PID_DOMAIN_WIN32 + machine.lower(),
        }
        name = generated.lowercase_token() + session_home.JSON_SUFFIX
        self.files.write_text(os.path.join(self.config, protocol.SESSIONS_FOLDER, name), json.dumps(entry))

    def run_here(self) -> None:
        pid = generated.number()
        self.processes[pid] = running()
        self.register(pid, self.machine)

    def said(self, *records: Row) -> None:
        project = os.path.join(self.config, protocol.PROJECTS_FOLDER, word())
        transcript_fixtures.written(self.files, project, jsonl(list(records)), self.session)


def started() -> Post:
    post = Post()
    post.start()
    return post


def in_turn(*steps: Step) -> Step:
    left: Iterator[Step] = iter(steps)
    return lambda: next(left)()


def long_ago(span: timedelta) -> datetime:
    return datetime.now(UTC) - span - timedelta(seconds=generated.number())


def last_seen(post: Post) -> str:
    return str(post.record()[session_board.LAST_SEEN_AT])
