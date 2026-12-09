import json
import os
from typing import Any

from harness.hooks import gate_handover
from harness.shared import claude_code_protocol, plain_words, session_home
from harness.testing import generated
from tests.fakes import FakeFiles

SLOT = os.path.join(generated.lowercase_token(), generated.lowercase_token())
REGISTRY = os.path.join(generated.lowercase_token(), generated.lowercase_token())
RECORD = os.path.join(SLOT, gate_handover.HANDOVER_FILE)


def handover(files: FakeFiles, delivered: bool = False, mark: str | None = None) -> dict[str, Any]:
    record: dict[str, Any] = {generated.lowercase_token(): generated.text(), gate_handover.TO: generated.session_id()}
    record[gate_handover.DELIVERED] = delivered
    files.write_text(RECORD, "".join(part for part in (mark, json.dumps(record)) if part is not None))
    return record


def register(files: FakeFiles, session: str, socket: str) -> None:
    entry = {claude_code_protocol.REGISTRY_SESSION_ID: session, claude_code_protocol.REGISTRY_SOCKET: socket}
    files.write_text(os.path.join(REGISTRY, generated.file_name(session_home.JSON_SUFFIX)), json.dumps(entry))


def delivered(files: FakeFiles) -> bool:
    return bool((gate_handover.read(SLOT, files) or {}).get(gate_handover.DELIVERED))


def test_must_mark_the_handover_delivered_when_a_send_reaches_the_head_at_its_registered_socket() -> None:
    files, socket = FakeFiles(), generated.lowercase_token()
    register(files, handover(files)[gate_handover.TO], socket)
    assert gate_handover.mark_delivered(SLOT, generated.text() + " " + socket, REGISTRY, files)
    assert delivered(files)


def test_must_mark_the_handover_delivered_when_a_send_names_the_head_session() -> None:
    files = FakeFiles()
    head = handover(files)[gate_handover.TO]
    assert gate_handover.mark_delivered(SLOT, generated.text() + " " + head, None, files)
    assert delivered(files)


def test_must_read_a_handover_written_with_a_byte_order_mark() -> None:
    files = FakeFiles()
    record = handover(files, mark=plain_words.BYTE_ORDER_MARK)
    assert gate_handover.read(SLOT, files) == record


def test_control_a_send_to_a_socket_another_session_registered_leaves_the_handover_owed() -> None:
    files, socket = FakeFiles(), generated.lowercase_token()
    handover(files)
    register(files, generated.session_id(), socket)
    assert not gate_handover.mark_delivered(SLOT, generated.text() + " " + socket, REGISTRY, files)
    assert not delivered(files)


def test_control_a_delivered_handover_is_not_written_again() -> None:
    files = FakeFiles()
    head = handover(files, delivered=True)[gate_handover.TO]
    written = files.read_text(RECORD)
    assert not gate_handover.mark_delivered(SLOT, head, None, files)
    assert files.read_text(RECORD) == written


def test_control_no_handover_record_writes_nothing() -> None:
    files = FakeFiles()
    assert not gate_handover.mark_delivered(SLOT, generated.text(), REGISTRY, files)
    assert files.texts == {}
