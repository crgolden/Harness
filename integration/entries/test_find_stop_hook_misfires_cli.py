import contextlib
import io
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from harness.adapters import file_io
from harness.entries import find_stop_hook_misfires_cli as entry
from harness.hooks import declaration_fields, master_session
from harness.hooks import find_stop_hook_misfires as finder
from harness.shared import claude_code_protocol as protocol
from harness.shared import (
    claude_temp,
    env_names,
    exit_codes,
    json_fields,
    plain_words,
    session_home,
    stop_tokens,
    text_lines,
)
from harness.testing import generated
from tests import declaration_fixtures
from tests.transcripts import transcript_fixtures

STALE = generated.text()


def token_line(token: str) -> str:
    return token + stop_tokens.TOKEN_COLON + plain_words.SPACE + generated.text()


def earned() -> str:
    return text_lines.LINE_END.join([generated.text(), token_line(stop_tokens.DONE), token_line(stop_tokens.VERIFIED)])


def record_line(record: dict[str, object]) -> bytes:
    return (json.dumps(record, separators=json_fields.COMPACT_SEPARATORS) + text_lines.LINE_END).encode()


def assistant_text(text: str) -> dict[str, object]:
    return {
        protocol.TYPE: protocol.ASSISTANT,
        protocol.TIMESTAMP: datetime.fromtimestamp(generated.number(), tz=UTC).isoformat(),
        protocol.MESSAGE: {protocol.CONTENT: [{protocol.TYPE: protocol.TEXT, protocol.TEXT: text}]},
    }


def opening_records() -> list[dict[str, object]]:
    call = generated.lowercase_token()
    use = {protocol.TYPE: protocol.TOOL_USE, protocol.BLOCK_ID: call, protocol.TOOL_NAME_FIELD: protocol.POWERSHELL}
    result = {protocol.TYPE: protocol.TOOL_RESULT, protocol.TOOL_USE_ID: call, protocol.CONTENT: generated.text()}
    return [
        {
            protocol.TYPE: protocol.USER,
            protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: generated.text()},
        },
        {
            protocol.TYPE: protocol.ASSISTANT,
            protocol.MESSAGE: {protocol.CONTENT: [{**use, protocol.TOOL_INPUT_FIELD: {}}]},
        },
        {protocol.TYPE: protocol.USER, protocol.MESSAGE: {protocol.ROLE: protocol.USER, protocol.CONTENT: [result]}},
        assistant_text(STALE),
    ]


def build(root: Path) -> tuple[Path, str, int]:
    projects = root / protocol.PROJECTS_FOLDER
    projects.mkdir(parents=True)
    session_id = generated.session_id()
    data = b"".join(record_line(record) for record in [*opening_records(), assistant_text(earned())])
    transcript_fixtures.write_bytes(file_io, transcript_fixtures.placed(str(projects), session_id), data)
    return projects, session_id, len(data)


def facts_file(root: Path, size: int, session_id: str) -> Path:
    path = root / generated.lowercase_token()
    fields = [
        generated.lowercase_token(),
        generated.session_id(),
        finder.BLOCK_PREFIX + stop_tokens.TOKEN_COLON + generated.lowercase_token(),
        finder.SIZE_FIELD + finder.EQUALS + str(size),
        finder.FILE_FIELD + finder.EQUALS + session_id,
        finder.AHEAD_FIELD + finder.EQUALS + STALE[: finder.LINE_WIDTH],
    ]
    path.write_text(finder.TAB.join(fields) + text_lines.LINE_END, encoding=text_lines.UTF8)
    return path


def workspace_with(root: Path, session_id: str) -> Path:
    workspace = root / generated.lowercase_token()
    products = workspace / finder.TEMP_FOLDER / claude_temp.CLAUDE / claude_temp.WORK_PRODUCTS
    item = {declaration_fields.ITEM: generated.text(), declaration_fields.DONE: True}
    declaration = {declaration_fields.REPOS: {generated.repo_name(): [item]}}
    declaration_fixtures.write(str(products / (session_id + session_home.JSON_SUFFIX)), declaration, files=file_io)
    return workspace


def test_must_report_a_block_whose_replay_now_allows_and_whose_judged_text_drifted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(master_session.MASTER_SESSION_VARIABLE, raising=False)
    root = Path(os.environ[session_home.WORKSPACE_VARIABLE]) / generated.lowercase_token()
    projects, session_id, size = build(root)
    workspace = workspace_with(root, session_id)
    monkeypatch.setenv(env_names.CLAUDE_CODE_TMPDIR, str(workspace / finder.TEMP_FOLDER))
    arguments = [finder.FACTS, str(facts_file(root, size, session_id)), finder.PROJECTS_2, str(projects)]
    output = io.StringIO()
    with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
        code = entry.main([*arguments, finder.WORKSPACE, str(workspace)])
    shown = output.getvalue()
    replayed = [session_id]
    found = (
        finder.MISFIRES_LINE.format(misfires=len(replayed)) in shown,
        finder.DRIFTED_LINE.format(drifted=len(replayed)) in shown,
    )
    assert (code, found) == (exit_codes.SUCCEEDED, (True, True))
