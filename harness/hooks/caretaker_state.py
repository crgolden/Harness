import json
import os
from collections.abc import Callable
from typing import Any

from harness.hooks import (
    declaration,
    declaration_fields,
    parking_lot_fields,
    recorded_questions,
    signed_words,
)
from harness.shared import atomic_write, claude_temp, process_liveness, session_home
from harness.shared.adapter_set import Adapters

CARETAKER_FOLDER = "caretaker"
EVENTS_FOLDER = "events"
EVENT_FILE = "event-{id}.txt"
PID = "pid"
CREATED = "created"
DEFERRED = "deferred"
TRY_LATER = "tryLater"
FOLLOW_UPS = "followUps"
LATEST = "latest"
WORKS_EVENTS = "worksEvents"
JSON_INDENT = 1

type Doc = dict[str, Any]


def folder_of(adapters: Adapters) -> str:
    return os.path.join(recorded_questions.records_folder(claude_temp.account_root_of(adapters)), CARETAKER_FOLDER)


def state_path(session_id: str, adapters: Adapters) -> str:
    return recorded_questions.record_path(folder_of(adapters), session_id)


def events_folder(session_id: str, adapters: Adapters) -> str:
    return os.path.join(folder_of(adapters), EVENTS_FOLDER, session_id)


def event_path(session_id: str, event_id: object, adapters: Adapters) -> str:
    return os.path.join(events_folder(session_id, adapters), EVENT_FILE.format(id=event_id))


def read(session_id: str, adapters: Adapters) -> Doc:
    return recorded_questions.read_doc(state_path(session_id, adapters), adapters.files) or {}


def run_lives(session_id: str, adapters: Adapters) -> bool:
    state = read(session_id, adapters)
    pid = state.get(PID)
    return pid is not None and process_liveness.runs(adapters.process_status(pid), state[CREATED])


def change(session_id: str, adapters: Adapters, changed: Callable[[Doc], Doc]) -> None:
    path = state_path(session_id, adapters)
    with adapters.files.exclusive(path):
        doc = changed(read(session_id, adapters))
        atomic_write.write(path, json.dumps(doc, indent=JSON_INDENT).encode(), adapters.files)


def questions(session_id: str, adapters: Adapters) -> dict[str, Doc]:
    folder = recorded_questions.records_folder(claude_temp.account_root_of(adapters))
    key = signed_words.public_key(adapters.environ)
    found = recorded_questions.documents(folder, session_id, adapters.files, key) or []
    return {doc[parking_lot_fields.ROW_ID]: doc for doc in found}


def open_items(session_id: str, adapters: Adapters) -> dict[str, Doc]:
    path = session_home.declaration_path(session_id, adapters=adapters)
    doc = declaration.load(path, adapters) or declaration.empty()
    return {
        item_id: found
        for item_id, found in doc[declaration_fields.ITEMS].items()
        if not found.get(declaration_fields.DONE) and found.get(declaration_fields.PEER) is None
    }


def awaited(session_id: str, adapters: Adapters) -> dict[str, str]:
    waiting = recorded_questions.ids_with(parking_lot_fields.OPEN, [*questions(session_id, adapters).values()])
    return {
        item_id: found[declaration_fields.PENDING]
        for item_id, found in open_items(session_id, adapters).items()
        if found.get(declaration_fields.PENDING) in waiting
    }


def workable(session_id: str, adapters: Adapters) -> list[str]:
    waiting = awaited(session_id, adapters)
    return [item_id for item_id in open_items(session_id, adapters) if item_id not in waiting]
