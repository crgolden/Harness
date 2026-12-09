import json
import os
from typing import Any

from harness.ports import RecordFolders
from harness.shared import atomic_write, json_fields, plain_words
from harness.shared import claude_code_protocol as protocol

HANDOVER_FILE = "gate-handover.json"
DELIVERED = "delivered"
FROM = "from"
TO = "to"
SINCE = "since"
INDENT = 2


def read_record(path: str, files: RecordFolders) -> dict[str, Any] | None:
    try:
        record = json.loads(files.read_text(path).removeprefix(plain_words.BYTE_ORDER_MARK))
    except OSError, ValueError:
        return None
    return record if isinstance(record, dict) else None


def read(directory: str, files: RecordFolders) -> dict[str, Any] | None:
    return read_record(os.path.join(directory, HANDOVER_FILE), files)


def head_sockets(registry: str | None, head: str | None, files: RecordFolders) -> list[str]:
    if not registry or not head or not files.is_dir(registry):
        return []
    sockets: list[str] = []
    for name in files.list_dir(registry):
        entry = read_record(os.path.join(registry, name), files)
        if not json_fields.same_text(entry, protocol.REGISTRY_SESSION_ID, head):
            continue
        socket = json_fields.text(entry, protocol.REGISTRY_SOCKET)
        if socket:
            sockets.append(socket.lower())
    return sockets


def reaches_head(record: dict[str, Any], sent_to: str, sockets: list[str]) -> bool:
    text = sent_to.lower()
    head = json_fields.text(record, TO)
    return bool(head and head.lower() in text) or any(socket in text for socket in sockets)


def mark_delivered(directory: str, sent_to: str, registry: str | None, files: RecordFolders) -> bool:
    record = read(directory, files)
    if record is None or record.get(DELIVERED):
        return False
    if not reaches_head(record, sent_to, head_sockets(registry, json_fields.text(record, TO), files)):
        return False
    record[DELIVERED] = True
    try:
        atomic_write.write(os.path.join(directory, HANDOVER_FILE), json.dumps(record, indent=INDENT).encode(), files)
    except OSError:
        return False
    return True
