import os
from datetime import datetime, timedelta
from typing import Protocol

from harness.hooks import answered_questions, recorded_questions
from harness.shared import messages, session_home

SYNC_FOLDER = "sync"
STATUS_NAME = "status"
CHECKED_AT = "checkedAt"
FAILURE = "failure"
EXPECTED_WITHIN = timedelta(minutes=5)

NEVER_RAN = messages.Message(
    "record_sync.NEVER_RAN",
    "WARNING: no session record sync has run on this machine, so the operator sees no question parked in a record and "
    "no answer reaches it.",
)
FAILING = messages.Message(
    "record_sync.FAILING",
    "WARNING: the session record sync is failing on this machine, so parked questions and their answers may be late: "
    "{failure}",
)
STOPPED = messages.Message(
    "record_sync.STOPPED",
    "WARNING: the session record sync last ran on this machine at {at}, so parked questions and their answers may be "
    "late.",
)


class SyncFiles(recorded_questions.RecordText, Protocol):
    def is_dir(self, path: str) -> bool: ...

    def list_dir(self, path: str) -> list[str]: ...


def status_path(folder: str) -> str:
    return os.path.join(folder, SYNC_FOLDER, STATUS_NAME + session_home.JSON_SUFFIX)


def holds_records(folder: str, files: SyncFiles) -> bool:
    return files.is_dir(folder) and any(name.endswith(session_home.JSON_SUFFIX) for name in files.list_dir(folder))


def problem(folder: str, files: SyncFiles, now: datetime) -> messages.Text | None:
    status = recorded_questions.read_doc(status_path(folder), files)
    if status is None:
        return messages.text(NEVER_RAN)
    if status.get(FAILURE):
        return messages.text(FAILING, failure=answered_questions.one_line(status[FAILURE]))
    if now - datetime.fromisoformat(status[CHECKED_AT]) > EXPECTED_WITHIN:
        return messages.text(STOPPED, at=status[CHECKED_AT])
    return None


def warning(folder: str, files: SyncFiles, now: datetime) -> messages.Text | None:
    unread = recorded_questions.read_doc(status_path(folder), files) is None
    return None if unread and not holds_records(folder, files) else problem(folder, files, now)
