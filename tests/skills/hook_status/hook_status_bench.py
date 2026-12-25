import json
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, hook_marks, os_names, session_home, stop_tokens, text_lines, workspace_names
from harness.skills.hook_status import hook_status
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import FakeFiles
from tests.transcripts import transcript_fixtures
from tests.words import drive

type Record = dict[str, Any]

TAB = "\t"


def place() -> str:
    return os.path.join(drive(), generated.lowercase_token(), generated.lowercase_token())


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def before(now: datetime, seconds: int) -> datetime:
    return now - timedelta(seconds=seconds)


def after(now: datetime, seconds: int) -> datetime:
    return now + timedelta(seconds=seconds)


def stamp(at: datetime) -> str:
    return at.isoformat()


@dataclass(frozen=True)
class Process:
    opened: bool
    access_denied: bool
    created: int | None
    active: bool
    began: float | None = None


UNOPENED = Process(opened=False, access_denied=False, created=None, active=False)
REFUSED = Process(opened=False, access_denied=True, created=None, active=False)


def running(created: int | None = None) -> Process:
    return Process(opened=True, access_denied=False, created=created, active=True)


def exited(created: int | None = None) -> Process:
    return Process(opened=True, access_denied=False, created=created, active=False)


def assistant_text(at: datetime, text: str) -> Record:
    return {
        protocol.TYPE: protocol.ASSISTANT,
        protocol.TIMESTAMP: stamp(at),
        protocol.MESSAGE: {
            protocol.ROLE: protocol.ASSISTANT,
            protocol.CONTENT: [{protocol.TYPE: protocol.TEXT, protocol.TEXT: text}],
        },
    }


def tool_use(at: datetime, tool_id: str, tool: str) -> Record:
    return {
        protocol.TYPE: protocol.ASSISTANT,
        protocol.TIMESTAMP: stamp(at),
        protocol.MESSAGE: {
            protocol.ROLE: protocol.ASSISTANT,
            protocol.CONTENT: [
                {
                    protocol.TYPE: protocol.TOOL_USE,
                    protocol.BLOCK_ID: tool_id,
                    protocol.TOOL_NAME_FIELD: tool,
                    protocol.TOOL_INPUT_FIELD: {},
                }
            ],
        },
    }


def tool_result(at: datetime, tool_id: str, text: object, error: bool = False) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.TIMESTAMP: stamp(at),
        protocol.MESSAGE: {
            protocol.ROLE: protocol.USER,
            protocol.CONTENT: [
                {
                    protocol.TYPE: protocol.TOOL_RESULT,
                    protocol.TOOL_USE_ID: tool_id,
                    protocol.CONTENT: text,
                    protocol.IS_ERROR: error,
                }
            ],
        },
    }


def rejected(at: datetime, tool_id: str) -> Record:
    return {**tool_result(at, tool_id, generated.text()), protocol.TOOL_DENIAL_KIND: protocol.USER_REJECTED}


def denial_text(tool: str, reason: str) -> str:
    return protocol.PRE_TOOL_USE + protocol.EVENT_SEPARATOR + tool + protocol.HOOK_ERROR + generated.blank() + reason


def denied(at: datetime, tool_id: str, tool: str, reason: str) -> Record:
    return tool_result(at, tool_id, denial_text(tool, reason), error=True)


def operator(at: datetime, text: str) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.TIMESTAMP: stamp(at),
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.HUMAN},
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: text},
    }


def goal_line(goal: str) -> str:
    return stop_tokens.GOAL_TOKEN + stop_tokens.TOKEN_COLON + generated.blank() + goal


def user_text(at: datetime, text: str) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.TIMESTAMP: stamp(at),
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: text},
    }


def image(at: datetime) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.TIMESTAMP: stamp(at),
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: [{protocol.TYPE: protocol.IMAGE}]},
    }


def stop_feedback_record(at: datetime, text: str) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.TIMESTAMP: stamp(at),
        protocol.IS_META: True,
        protocol.MESSAGE: {
            protocol.ROLE: protocol.USER,
            protocol.CONTENT: protocol.STOP_FEEDBACK_PREFIX + text_lines.LINE_END + text,
        },
    }


def stop_context(at: datetime, text: str) -> Record:
    return attachment(
        at,
        {
            protocol.TYPE: protocol.HOOK_ADDITIONAL_CONTEXT,
            protocol.HOOK_EVENT: protocol.STOP_EVENT,
            protocol.CONTENT: [text],
        },
    )


def stop_hook_text() -> str:
    return hook_marks.STOP_HOOK_MARK + generated.blank() + generated.text()


def attachment(at: datetime | None, body: Record) -> Record:
    record: Record = {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: body}
    return record if at is None else {**record, protocol.TIMESTAMP: stamp(at)}


def goal_status(at: datetime, condition: str, met: bool = False) -> Record:
    return attachment(
        at, {protocol.TYPE: protocol.GOAL_STATUS, protocol.GOAL_MET: met, protocol.GOAL_CONDITION: condition}
    )


def hook_cancelled(at: datetime, hook: str, timed_out: bool) -> Record:
    return attachment(
        at, {protocol.TYPE: protocol.HOOK_CANCELLED, protocol.HOOK_NAME: hook, protocol.TIMED_OUT: timed_out}
    )


def queued(at: datetime, kind: str, prompt: str) -> Record:
    return attachment(
        at,
        {
            protocol.TYPE: protocol.QUEUED_COMMAND,
            protocol.ORIGIN: {protocol.ORIGIN_KIND: kind},
            protocol.PROMPT: prompt,
        },
    )


def peer_tag(name: str, body: str) -> str:
    return (
        f'<{protocol.PEER_MESSAGE_TAG} {protocol.PEER_FROM_ATTRIBUTE}="{protocol.UDS_SCHEME}'
        f'{generated.lowercase_token()}" {protocol.PEER_NAME_ATTRIBUTE}="{name}">{body}</{protocol.PEER_MESSAGE_TAG}>'
    )


def peer(at: datetime, name: str, body: str) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.TIMESTAMP: stamp(at),
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.PEER},
        protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: peer_tag(name, body)},
    }


def notification(at: datetime) -> Record:
    return user_text(at, protocol.NOTIFICATION_OPEN + generated.text())


def turn_end(at: datetime) -> Record:
    return {
        protocol.TYPE: protocol.SYSTEM,
        protocol.SUBTYPE: protocol.TURN_END_SUBTYPE,
        protocol.TIMESTAMP: stamp(at),
    }


def stop_summary(at: datetime, errors: list[str] | None, count: int) -> Record:
    return {
        protocol.TYPE: protocol.SYSTEM,
        protocol.SUBTYPE: protocol.STOP_SUMMARY_SUBTYPE,
        protocol.TIMESTAMP: stamp(at),
        protocol.HOOK_ERRORS: errors,
        protocol.HOOK_COUNT: count,
    }


def jsonl(records: list[Record]) -> str:
    return text_lines.LINE_END.join(json.dumps(record) for record in records) + text_lines.LINE_END


def decision_line(at: datetime, session_id: str, signal: str) -> str:
    return TAB.join((stamp(at), session_id, signal)) + text_lines.LINE_END


class Bench:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.transcripts: dict[str, handle.Session] = {}
        profile = place()
        config = os.path.join(profile, claude_temp.CLAUDE_FOLDER)
        self.places = hook_status.Places(
            profile=profile,
            machine=generated.uppercase_token(),
            registry=os.path.join(config, protocol.SESSIONS_FOLDER),
            projects=os.path.join(config, protocol.PROJECTS_FOLDER),
            workspace=place(),
            stop_state=place(),
            slot=place(),
            quarantine=place(),
        )
        self.platform = os_names.WINDOWS
        self.processes: dict[int, Process] = {}
        self.signatures: hook_status.Signatures = []
        self.records: dict[str, tuple[str, Record | None]] = {}
        self.unreadable: dict[str, Exception] = {}
        self.progress: Record = {}
        self.declarations = place()
        self.views: dict[str, Record | None] = {}
        self.broken_views: dict[str, Exception] = {}
        self.urls: dict[str, str] = {}
        self.ejections: dict[str, str] = {}
        self.decision: tuple[str, str] = (protocol.ALLOW, generated.text())
        self.peer_failure: Exception | None = None
        self.peer_transcripts: list[handle.Session] = []
        self.errors: list[BaseException] = []
        self.now = moment()
        self.own_session: str | None = None

    def process_status(self, pid: int) -> Process:
        return self.processes.get(pid, UNOPENED)

    def latest_checkout(self, repo: str, workspace: str) -> tuple[str, Record | None]:
        if repo in self.unreadable:
            raise self.unreadable[repo]
        return self.records.get(repo, (os.path.join(workspace, repo), None))

    def progress_of(self, record: Record) -> Record:
        return self.progress

    def declaration_path(self, session_id: str) -> str:
        return os.path.join(self.declarations, session_id)

    def read_view(self, path: str) -> Record | None:
        if path in self.broken_views:
            raise self.broken_views[path]
        return self.views.get(path)

    def peer_decision(self, transcript: handle.Session) -> tuple[str, str]:
        self.peer_transcripts.append(transcript)
        if self.peer_failure is not None:
            raise self.peer_failure
        return self.decision

    def status(self) -> hook_status.Status:
        return hook_status.Status(
            places=self.places,
            files=self.files,
            platform=self.platform,
            process_status=self.process_status,
            signatures=self.signatures,
            latest_checkout=self.latest_checkout,
            progress=self.progress_of,
            declaration_path=self.declaration_path,
            read_view=self.read_view,
            parking_url=self.urls.get,
            ejected=lambda session_id, transcript: self.ejections.get(session_id),
            peer_decision=self.peer_decision,
            transcript_by_id=self.transcript_by_id,
            record_error=self.errors.append,
            now=self.now,
            own_session=self.own_session,
        )

    def register(self, session_id: str, pid: int, machine: str | None = None, **fields: object) -> Record:
        entry: Record = {
            protocol.REGISTRY_SESSION_ID: session_id,
            protocol.REGISTRY_PID: pid,
            protocol.PID_DOMAIN: protocol.PID_DOMAIN_WIN32 + (machine or self.places.machine).lower(),
            **fields,
        }
        name = generated.lowercase_token() + session_home.JSON_SUFFIX
        self.files.write_text(os.path.join(self.places.registry, name), json.dumps(entry))
        return entry

    def transcript(self, session_id: str, records: list[Record]) -> handle.Session:
        project = os.path.join(self.places.projects, generated.lowercase_token())
        self.transcripts[session_id] = transcript_fixtures.written(self.files, project, jsonl(records), session_id)
        return self.transcripts[session_id]

    def transcript_by_id(self, session_id: str) -> handle.Session:
        return self.transcripts.get(session_id, handle.EMPTY)

    def decisions(self, lines: list[str]) -> None:
        self.files.write_text(os.path.join(self.places.stop_state, claude_temp.DECISIONS_LOG), "".join(lines))

    def stop_state(self, session_id: str, suffix: str, record: object) -> None:
        self.files.write_text(os.path.join(self.places.stop_state, session_id + suffix), json.dumps(record))

    def blocks(self, session_id: str, count: int) -> None:
        self.stop_state(session_id, session_home.JSON_SUFFIX, {hook_status.STATE_BLOCKS: count})

    def asks(self, session_id: str, asks: list[object]) -> None:
        self.stop_state(session_id, session_home.QUESTION_SUFFIX, {hook_status.STATE_ASKS: asks})

    def slot_record(self, owner: str, pid: int) -> None:
        self.files.write_text(
            os.path.join(self.places.slot, claude_temp.GATE_SLOT_RECORD),
            json.dumps(
                {
                    claude_temp.GATE_SLOT_OWNER: owner,
                    hook_status.PID: pid,
                    claude_temp.GATE_SLOT_ACQUIRED_AT: stamp(self.now),
                }
            ),
        )

    def slot_lock(self, held: bool) -> str:
        lock = os.path.join(self.places.slot, claude_temp.GATE_SLOT_LOCK)
        self.files.write_bytes(lock, generated.text().encode())
        if held:
            self.files.held.add(os.path.normpath(lock))
        return lock

    def gated(self, repo: str) -> None:
        self.files.write_bytes(
            os.path.join(self.places.workspace, repo, workspace_names.GATE_PS1), generated.text().encode()
        )

    def record(self, repo: str, record: Record) -> str:
        self.gated(repo)
        checkout = place()
        self.records[repo] = (checkout, record)
        return checkout
