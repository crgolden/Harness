import os
from typing import Any

from harness.hooks import recorded_questions
from harness.shared import claude_code_protocol, claude_temp, json_fields, messages, session_home, text_lines
from harness.shared.adapter_set import Adapters

NOTICE = messages.Message(
    "invoke_session_activity.NOTICE",
    "New for this session from the operator's app:\n{lines}\nTake it with session_record_cli.py answers, which also "
    "frees each item an answer decides, then act on it.",
)
TOLD_FOLDER = "told"
TOLD = "told"
STAMP = "stamp"


def told_path(folder: str, session_id: str) -> str:
    return recorded_questions.record_path(os.path.join(folder, TOLD_FOLDER), session_id)


def fresh_lines(folder: str, session_id: str, stamp: list[int], adapters: Adapters) -> list[str]:
    from harness.hooks import session_record

    path = told_path(folder, session_id)
    with adapters.files.exclusive(path):
        told = recorded_questions.read_doc(path, adapters.files)
        records = session_record.records_of(session_id, adapters)
        unread = {} if records is None else session_record.unread(records)
        before = json_fields.sequence(told, TOLD)
        session_record.write_doc(path, {STAMP: stamp, TOLD: list(unread)}, adapters.files)
    return [line for key, line in unread.items() if key not in before]


def after_tool(payload: dict[str, Any], *, adapters: Adapters) -> messages.Text | None:
    session_id = json_fields.text(payload, claude_code_protocol.SESSION_ID)
    if payload.get(claude_code_protocol.AGENT_ID) or session_id is None:
        return None
    if not session_home.RE_SESSION_ID.fullmatch(session_id):
        return None
    folder = recorded_questions.records_folder(claude_temp.account_root_of(adapters))
    stamp = adapters.files.stamp(recorded_questions.operator_path(folder, session_id))
    if stamp is None or not adapters.files.is_file(recorded_questions.record_path(folder, session_id)):
        return None
    told = recorded_questions.read_doc(told_path(folder, session_id), adapters.files)
    if json_fields.sequence(told, STAMP) == [*stamp]:
        return None
    lines = fresh_lines(folder, session_id, [*stamp], adapters)
    return messages.text(NOTICE, lines=text_lines.LINE_END.join(lines)) if lines else None
