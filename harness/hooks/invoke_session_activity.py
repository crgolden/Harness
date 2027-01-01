import os
from collections.abc import Mapping
from typing import Any

from harness.hooks import hook_timings, recorded_questions
from harness.shared import claude_code_protocol, claude_temp, json_fields, messages, session_home, text_lines
from harness.shared.adapter_set import Adapters

NOTICE = messages.Message(
    "invoke_session_activity.NOTICE",
    "New for this session:\n{lines}\nTake it with session_record_cli.py answers, which also "
    "frees each item an answer decides, then act on it.",
)
TOLD_FOLDER = "told"
TOLD = "told"
STAMP = "stamp"
ABSENT = (None,)
TIMINGS_HOOK = "activity"
FILE_CHANGED_LAUNCHER = r"""import os,runpy,sys
r=os.path.join(os.environ.get('CLAUDE_PROJECT_DIR',''),os.environ.get('HARNESS_ROOT') or '?')
sys.path.insert(0,r)
p=os.path.join(r,'harness','entries','file_changed_hook.py')
try:runpy.run_path(p,run_name='__main__')
except OSError:pass
"""


def told_path(folder: str, session_id: str) -> str:
    return recorded_questions.record_path(os.path.join(folder, TOLD_FOLDER), session_id)


def watched_paths(folder: str, session_id: str) -> tuple[str, str]:
    return recorded_questions.operator_path(folder, session_id), recorded_questions.turn_path(folder)


def watched(session_id: str, adapters: Adapters) -> list[str]:
    if not session_home.RE_SESSION_ID.fullmatch(session_id):
        return []
    paths = watched_paths(recorded_questions.records_folder(claude_temp.account_root_of(adapters)), session_id)
    for path in paths:
        adapters.files.make_dirs(os.path.dirname(path))
    return [*paths]


def fresh_lines(folder: str, session_id: str, stamp: list[int | None], adapters: Adapters) -> list[str]:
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
    if session_id is None or not session_home.RE_SESSION_ID.fullmatch(session_id):
        return None
    folder = recorded_questions.records_folder(claude_temp.account_root_of(adapters))
    if adapters.files.is_file(recorded_questions.waiting_path(folder, session_id)):
        from harness.hooks import permission_requests

        permission_requests.close_answered(payload, adapters)
    if payload.get(claude_code_protocol.AGENT_ID):
        return None
    return news(folder, session_id, adapters)


def after_change(payload: Mapping[str, Any], adapters: Adapters, catalog: Mapping[str, object]) -> str | None:
    session_id = json_fields.text(payload, claude_code_protocol.SESSION_ID)
    if session_id is None or not session_home.RE_SESSION_ID.fullmatch(session_id):
        return None
    found = news(recorded_questions.records_folder(claude_temp.account_root_of(adapters)), session_id, adapters)
    return None if found is None else messages.render(found, catalog)


def timing_fields(payload: Mapping[str, Any]) -> list[tuple[str, object]]:
    return hook_timings.run_fields(claude_code_protocol.FILE_CHANGED, payload.get(claude_code_protocol.SESSION_ID))


def news(folder: str, session_id: str, adapters: Adapters) -> messages.Text | None:
    paths = watched_paths(folder, session_id)
    stamp = [part for path in paths for part in adapters.files.stamp(path) or ABSENT]
    if stamp == [*ABSENT, *ABSENT] or not adapters.files.is_file(recorded_questions.record_path(folder, session_id)):
        return None
    told = recorded_questions.read_doc(told_path(folder, session_id), adapters.files)
    if json_fields.sequence(told, STAMP) == stamp:
        return None
    lines = fresh_lines(folder, session_id, stamp, adapters)
    return messages.text(NOTICE, lines=text_lines.LINE_END.join(lines)) if lines else None
