import argparse
import json
import os
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

from harness.shared import claude_code_protocol, claude_temp, exit_codes, json_fields, session_home, text_lines
from harness.skills.session_audit import session_audit as audit
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import FakeFiles, FakeGit
from tests.transcripts import transcript_fixtures
from tests.words import drive

HUMAN = {claude_code_protocol.ORIGIN_KIND: claude_code_protocol.HUMAN}
PEER = {claude_code_protocol.ORIGIN_KIND: claude_code_protocol.PEER}


def uid() -> str:
    return generated.session_id()


def words() -> str:
    return generated.text()


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def stamp() -> str:
    return moment().isoformat()


def folder(*parts: str) -> str:
    return os.path.join(drive(), *parts, generated.lowercase_token())


def missing_git(checkout: str | None, arguments: tuple[str, ...]) -> tuple[int, str]:
    return exit_codes.FAILED, generated.text()


class Bench:
    def __init__(
        self,
        answer: Callable[[str | None, tuple[str, ...]], tuple[int, str]] = missing_git,
        workspace: bool = True,
    ) -> None:
        self.files = FakeFiles()
        self.git = FakeGit(answer)
        self.home = folder()
        self.cache_root = folder(generated.lowercase_token())
        self.workspace = folder() if workspace else None
        self.work_products = folder()
        self.project = os.path.join(
            self.home, claude_temp.CLAUDE_FOLDER, claude_code_protocol.PROJECTS_FOLDER, generated.lowercase_token()
        )
        self.session = uid()
        self.environ: dict[str, str] = {}
        self.views: dict[str, dict[str, Any] | None] = {}
        self.moment = moment()
        self.scratch_folder = folder()
        self.made: list[str] = []
        self.report_head = generated.text()
        self.audit = audit.Audit(
            files=self.files,
            git=self.git,
            environ=self.environ,
            home=self.home,
            cache_root=self.cache_root,
            workspace=self.workspace,
            work_products=self.work_products,
            read_view=self.read_view,
            clock=lambda: self.moment,
            scratch=self.scratch,
            report_head=lambda: self.report_head,
        )

    def read_view(self, path: str) -> dict[str, Any] | None:
        return self.views.get(path)

    def scratch(self) -> str:
        self.files.make_dirs(self.scratch_folder)
        self.made.append(self.scratch_folder)
        return self.scratch_folder

    def transcript(self, name: str | None = None) -> handle.Session:
        return transcript_fixtures.placed(self.project, name or self.session)

    def write(self, transcript: handle.Session, *records: bytes) -> handle.Session:
        return transcript_fixtures.write_bytes(self.files, transcript, b"".join(records))

    def append(self, transcript: handle.Session, *records: bytes) -> None:
        transcript_fixtures.append_text(self.files, transcript, b"".join(records).decode(text_lines.UTF8))

    def cache(self, session: str | None = None, root: handle.Session | None = None) -> audit.Cache:
        owner = session or self.session
        held = self.transcript(owner) if root is None else root
        return audit.Cache(os.path.join(self.cache_root, owner), self.audit, held)

    def synced(self, *records: bytes) -> tuple[audit.Cache, dict[str, Any]]:
        self.write(self.transcript(), *records)
        cache = self.cache()
        return cache, audit.sync(cache)

    def options(self, *arguments: str) -> argparse.Namespace:
        return audit.parser().parse_args(list(arguments))

    def run(self, *arguments: str) -> audit.Outcome:
        return audit.run(self.options(*arguments), self.audit)

    def session_options(self, command: str, *arguments: str) -> audit.Outcome:
        return self.run(command, audit.SESSION, self.session, audit.CACHE_ROOT, self.cache_root, *arguments)

    def repo(self, name: str | None = None) -> str:
        assert self.workspace is not None
        found = os.path.join(self.workspace, name or generated.repo_name())
        self.files.make_dirs(os.path.join(found, session_home.DOT_GIT))
        return found

    def cited(self, repo: str, lines: list[str]) -> str:
        path = os.path.join(repo, generated.file_name(generated.extension()))
        self.files.write_text(path, "".join(text + text_lines.LINE_END for text in lines))
        return path


def line(record: dict[str, Any]) -> bytes:
    return (json.dumps(record, separators=json_fields.COMPACT_SEPARATORS) + text_lines.LINE_END).encode(text_lines.UTF8)


def user(
    record_id: str,
    content: str | list[dict[str, Any]],
    origin: dict[str, str] | None = None,
    source: str | None = None,
    **extra: Any,
) -> bytes:
    record: dict[str, Any] = {
        claude_code_protocol.PARENT_UUID: None,
        claude_code_protocol.TYPE: claude_code_protocol.USER,
        claude_code_protocol.UUID: record_id,
        claude_code_protocol.TIMESTAMP: stamp(),
        claude_code_protocol.MESSAGE: {
            claude_code_protocol.ROLE: claude_code_protocol.USER,
            claude_code_protocol.CONTENT: content,
        },
    }
    if origin is not None:
        record[claude_code_protocol.ORIGIN] = origin
    if source is not None:
        record[claude_code_protocol.PROMPT_SOURCE] = source
    record.update(extra)
    return line(record)


def typed(record_id: str, text: str) -> bytes:
    return user(record_id, text, HUMAN, claude_code_protocol.TYPED_SOURCE)


def assistant(record_id: str, *blocks: dict[str, Any]) -> bytes:
    message = {claude_code_protocol.ROLE: claude_code_protocol.ASSISTANT, claude_code_protocol.CONTENT: list(blocks)}
    return line(
        {
            claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
            claude_code_protocol.UUID: record_id,
            claude_code_protocol.TIMESTAMP: stamp(),
            claude_code_protocol.MESSAGE: message,
        }
    )


def said(record_id: str, text: str) -> bytes:
    return assistant(record_id, text_block(text))


def text_block(text: str) -> dict[str, str]:
    return {claude_code_protocol.TYPE: claude_code_protocol.TEXT, claude_code_protocol.TEXT: text}


def tool_use(tool_id: str, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE,
        claude_code_protocol.BLOCK_ID: tool_id,
        claude_code_protocol.TOOL_NAME_FIELD: name,
        claude_code_protocol.TOOL_INPUT_FIELD: arguments,
    }


def tool_result(tool_id: str, body: str, error: bool = False) -> dict[str, Any]:
    block: dict[str, Any] = {
        claude_code_protocol.TYPE: claude_code_protocol.TOOL_RESULT,
        claude_code_protocol.TOOL_USE_ID: tool_id,
        claude_code_protocol.CONTENT: body,
    }
    if error:
        block[claude_code_protocol.IS_ERROR] = True
    return block


def queued(record_id: str, prompt: str, origin: dict[str, str] | None) -> bytes:
    attachment: dict[str, Any] = {
        claude_code_protocol.TYPE: claude_code_protocol.QUEUED_COMMAND,
        claude_code_protocol.PROMPT: prompt,
    }
    if origin is not None:
        attachment[claude_code_protocol.ORIGIN] = origin
    return line(
        {
            claude_code_protocol.TYPE: claude_code_protocol.ATTACHMENT,
            claude_code_protocol.UUID: record_id,
            claude_code_protocol.TIMESTAMP: stamp(),
            claude_code_protocol.ATTACHMENT: attachment,
        }
    )


def rejection_body(feedback: str) -> str:
    lead = f"{claude_code_protocol.REJECTION_SENTENCE} {words()} {claude_code_protocol.REJECTION_SAID}"
    return f"{lead}{text_lines.LINE_END}{feedback}{claude_code_protocol.REJECTION_NOTE} {words()}"


def rejection(record_id: str, tool_id: str, feedback: str) -> bytes:
    body = rejection_body(feedback)
    result = claude_code_protocol.REJECTION_RESULT + body
    return user(record_id, [tool_result(tool_id, body, error=True)], toolUseResult=result)


def refused_stop() -> bytes:
    return user(uid(), f"{claude_code_protocol.STOP_FEEDBACK_PREFIX}{text_lines.LINE_END}{words()}", isMeta=True)


def answer(record_id: str, tool_id: str, body: str) -> bytes:
    return user(record_id, [tool_result(tool_id, body)])


def blob(*texts: str) -> bytes:
    return line(
        {
            claude_code_protocol.TYPE: claude_code_protocol.API_REQUEST_BLOB,
            claude_code_protocol.REGISTRY_SESSION_ID: uid(),
            claude_code_protocol.RECORD_HASH: generated.hex_token(),
            claude_code_protocol.MESSAGE: {
                claude_code_protocol.ROLE: claude_code_protocol.USER,
                claude_code_protocol.CONTENT: [text_block(t) for t in texts],
            },
        }
    )


def last_prompt(text: str) -> bytes:
    return line(
        {
            claude_code_protocol.TYPE: claude_code_protocol.LAST_PROMPT_RECORD,
            claude_code_protocol.LAST_PROMPT: text,
            claude_code_protocol.LEAF_UUID: uid(),
        }
    )


def compact_boundary(record_id: str, parent: str) -> bytes:
    return line(
        {
            claude_code_protocol.TYPE: claude_code_protocol.SYSTEM,
            claude_code_protocol.SUBTYPE: claude_code_protocol.COMPACT_BOUNDARY,
            claude_code_protocol.UUID: record_id,
            claude_code_protocol.LOGICAL_PARENT_UUID: parent,
            claude_code_protocol.TIMESTAMP: stamp(),
        }
    )


def wrapped(tag: str, text: str) -> str:
    return claude_code_protocol.opening(tag) + text + claude_code_protocol.closing(tag)


def slash(name: str, arguments: str) -> str:
    return text_lines.LINE_END.join(
        (
            wrapped(claude_code_protocol.COMMAND_NAME_TAG, claude_code_protocol.COMMAND_SLASH + name),
            wrapped(claude_code_protocol.COMMAND_MESSAGE_TAG, name),
            wrapped(claude_code_protocol.COMMAND_ARGS_TAG, arguments),
        )
    )
