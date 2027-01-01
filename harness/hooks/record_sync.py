import os
from datetime import datetime, timedelta
from typing import Protocol

from harness.hooks import answered_questions, recorded_questions
from harness.shared import messages, session_home

STATUS_NAME = "status"
CHECKED_AT = "checkedAt"
FAILURE = "failure"
PROBLEMS = "problems"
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
PARTLY_FAILING = messages.Message(
    "record_sync.PARTLY_FAILING",
    "WARNING: the session record sync runs on this machine but could not carry everything, so some of what is recorded "
    "or answered may be late: {problems}",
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
    return os.path.join(folder, recorded_questions.SYNC_FOLDER, STATUS_NAME + session_home.JSON_SUFFIX)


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
    status = recorded_questions.read_doc(status_path(folder), files)
    if status is None and not holds_records(folder, files):
        return None
    found = problem(folder, files, now)
    if found is None and status is not None and status.get(PROBLEMS):
        return messages.text(PARTLY_FAILING, problems=answered_questions.one_line(status[PROBLEMS]))
    return found
