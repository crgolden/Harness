from typing import Any

from harness.hooks import invoke_write_record as recorder
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from tests.words import folder, word


class Writes:
    def __init__(self) -> None:
        self.made: list[tuple[str, str]] = []

    def __call__(self, session_id: str, target: str) -> None:
        self.made.append((session_id, target))


def payload(tool: str, tool_input: dict[str, Any], session: object) -> dict[str, Any]:
    return {protocol.TOOL_NAME: tool, protocol.SESSION_ID: session, protocol.TOOL_INPUT: tool_input}


def test_must_record_an_edits_file_for_its_session() -> None:
    writes, session, target = Writes(), generated.session_id(), folder(word(), word())
    recorder.record(payload(protocol.EDIT, {protocol.FILE_PATH: target}, session), write=writes)
    assert writes.made == [(session, target)]


def test_must_record_a_writes_file() -> None:
    writes, session, target = Writes(), generated.session_id(), folder(word(), word())
    recorder.record(payload(protocol.WRITE, {protocol.FILE_PATH: target}, session), write=writes)
    assert writes.made == [(session, target)]


def test_must_record_a_notebook_edits_notebook() -> None:
    writes, session, target = Writes(), generated.session_id(), folder(word(), word())
    recorder.record(payload(protocol.NOTEBOOK_EDIT, {protocol.NOTEBOOK_PATH: target}, session), write=writes)
    assert writes.made == [(session, target)]


def test_control_a_read_records_nothing() -> None:
    writes = Writes()
    recorder.record(payload(protocol.READ, {protocol.FILE_PATH: folder(word())}, generated.session_id()), write=writes)
    assert writes.made == []


def test_control_a_write_with_no_session_records_nothing() -> None:
    writes = Writes()
    recorder.record(payload(protocol.WRITE, {protocol.FILE_PATH: folder(word())}, None), write=writes)
    assert writes.made == []


def test_control_a_write_naming_no_file_records_nothing() -> None:
    writes = Writes()
    recorder.record(payload(protocol.WRITE, {}, generated.session_id()), write=writes)
    assert writes.made == []


def test_control_a_tool_input_that_is_no_mapping_records_nothing() -> None:
    writes = Writes()
    recorder.record(
        {protocol.TOOL_NAME: protocol.WRITE, protocol.SESSION_ID: generated.session_id(), protocol.TOOL_INPUT: word()},
        write=writes,
    )
    assert writes.made == []
