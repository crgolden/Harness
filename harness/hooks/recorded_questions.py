import json
import os
from typing import Any, Protocol

from harness.hooks import parking_lot_fields, signed_words
from harness.shared import claude_temp, json_fields, session_home
from harness.shared.adapter_set import Adapters
from harness.transcripts import handle, session

RECORDS_FOLDER = "agent-sessions"
OPERATOR_FOLDER = "operator"
WITHDRAWN_AT = "withdrawnAt"

type Doc = dict[str, Any]


class RecordText(Protocol):
    def read_text(self, path: str) -> str: ...


def records_folder(account_root: str) -> str:
    return os.path.join(account_root, RECORDS_FOLDER)


def record_path(folder: str, session_id: str) -> str:
    return os.path.join(folder, session_id + session_home.JSON_SUFFIX)


def operator_path(folder: str, session_id: str) -> str:
    return record_path(os.path.join(folder, OPERATOR_FOLDER), session_id)


def read_doc(path: str, files: RecordText) -> Doc | None:
    try:
        text = files.read_text(path)
    except FileNotFoundError:
        return None
    found = json.loads(text)
    return found if isinstance(found, dict) else None


def document(row: Doc, answer: Doc | None) -> Doc:
    if answer is not None:
        return {**row, **answer, parking_lot_fields.STATUS: parking_lot_fields.ANSWERED}
    status = parking_lot_fields.OPEN if row[WITHDRAWN_AT] is None else parking_lot_fields.WITHDRAWN
    return {**row, parking_lot_fields.STATUS: status}


def documents(folder: str, session_id: str, files: RecordText, key: int | None) -> list[Doc] | None:
    record = read_doc(record_path(folder, session_id), files)
    if record is None:
        return None
    operator = read_doc(operator_path(folder, session_id), files)
    answers = {row[parking_lot_fields.ROW_ID]: row for row in signed_words.answers(operator, session_id, key)}
    return [
        document(row, answers.get(row[parking_lot_fields.ROW_ID]))
        for row in json_fields.sequence(record, parking_lot_fields.QUESTIONS)
    ]


def of_transcript(transcript: handle.Session, *, adapters: Adapters) -> list[Doc] | None:
    if not transcript:
        return None
    folder = records_folder(claude_temp.account_root_of(adapters))
    key = signed_words.public_key(adapters.environ)
    return documents(folder, session.session_id(transcript), adapters.files, key)


def ids_with(status: str, found: list[Doc]) -> set[str]:
    return {doc[parking_lot_fields.ROW_ID] for doc in found if doc[parking_lot_fields.STATUS] == status}


def statuses(found: list[Doc]) -> dict[str, str]:
    return {doc[parking_lot_fields.ROW_ID].lower(): doc[parking_lot_fields.STATUS] for doc in found}


def recorded_place(session_id: str | None, *, adapters: Adapters) -> str | None:
    if not session_id:
        return None
    path = record_path(records_folder(claude_temp.account_root_of(adapters)), session_id)
    return path if adapters.files.is_file(path) else None
