import os

from harness.hooks import master_session
from harness.hooks import protected_path_check as check
from harness.shared import claude_code_protocol, claude_temp, workspace_names
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import FakeFiles
from tests.words import drive

MASTER = {master_session.MASTER_SESSION_VARIABLE: master_session.SET}
OTHER_SESSION: dict[str, str] = {}


def memory_note() -> str:
    profile = os.path.join(drive(), generated.lowercase_token())
    project = os.path.join(
        profile, claude_temp.CLAUDE_FOLDER, claude_code_protocol.PROJECTS_FOLDER, generated.repo_name()
    )
    return os.path.join(
        project, claude_code_protocol.MEMORY_FOLDER, generated.file_name(workspace_names.MARKDOWN_SUFFIX)
    )


def decided(environ: dict[str, str]) -> str:
    tool_input = {claude_code_protocol.FILE_PATH: memory_note(), claude_code_protocol.CONTENT: generated.text()}
    decision, _ = check.evaluate(
        claude_code_protocol.WRITE, tool_input, environ, transcript=handle.EMPTY, files=FakeFiles()
    )
    return decision


def test_must_block_the_masters_write_to_its_own_memory_folder() -> None:
    assert decided(MASTER) == check.DENY


def test_control_another_sessions_write_to_the_same_memory_folder_defers() -> None:
    assert decided(OTHER_SESSION) == check.DEFER
