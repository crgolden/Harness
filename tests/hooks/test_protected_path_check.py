import os

import pytest

from harness.hooks import master_session, recorded_questions
from harness.hooks import protected_path_check as check
from harness.shared import claude_code_protocol, claude_temp, session_home, workspace_names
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


def records_folder() -> str:
    return recorded_questions.records_folder(os.path.join(drive(), generated.lowercase_token()))


def judged(environ: dict[str, str], path: str) -> tuple[str, str | None]:
    tool_input = {claude_code_protocol.FILE_PATH: path, claude_code_protocol.CONTENT: generated.text()}
    decision, reason = check.evaluate(
        claude_code_protocol.WRITE, tool_input, environ, transcript=handle.EMPTY, files=FakeFiles()
    )
    return decision, None if reason is None else str(reason)


def decided(environ: dict[str, str], path: str) -> str:
    decision, _ = judged(environ, path)
    return decision


def test_must_block_the_masters_write_to_its_own_memory_folder() -> None:
    assert decided(MASTER, memory_note()) == check.DENY


def test_control_another_sessions_write_to_the_same_memory_folder_defers() -> None:
    assert decided(OTHER_SESSION, memory_note()) == check.DEFER


@pytest.mark.parametrize("environ", [MASTER, OTHER_SESSION])
def test_must_block_every_sessions_write_to_what_the_operator_answered(environ: dict[str, str]) -> None:
    path = recorded_questions.operator_path(records_folder(), generated.session_id())
    assert judged(environ, path) == (check.DENY, check.OPERATOR_RECORD_REASON.format(path=path))


def test_must_block_the_operators_record_spelled_through_a_parent_folder() -> None:
    folder = records_folder()
    path = os.path.join(
        folder,
        generated.lowercase_token(),
        os.pardir,
        recorded_questions.OPERATOR_FOLDER,
        generated.file_name(session_home.JSON_SUFFIX),
    )
    assert decided(OTHER_SESSION, path) == check.DENY


def test_control_a_write_beside_the_operators_folder_defers() -> None:
    path = recorded_questions.record_path(records_folder(), generated.session_id())
    assert decided(OTHER_SESSION, path) == check.DEFER


def test_control_a_folder_of_the_same_name_elsewhere_defers() -> None:
    folder = os.path.join(drive(), generated.lowercase_token(), recorded_questions.OPERATOR_FOLDER)
    assert decided(OTHER_SESSION, os.path.join(folder, generated.file_name(session_home.JSON_SUFFIX))) == check.DEFER
