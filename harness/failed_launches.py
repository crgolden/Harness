import json
import os
from collections.abc import Callable, Mapping
from datetime import datetime
from typing import Any

UTF8 = "utf-8"
REPLACING_DECODE = "replace"
EMPTY_PAYLOAD = "{}"
HOOK_EVENT_NAME = "hook_event_name"
SESSION_ID = "session_id"
TOOL_NAME = "tool_name"
HOOK_SPECIFIC_OUTPUT = "hookSpecificOutput"
PERMISSION_DECISION = "permissionDecision"
DECISION = "decision"

CLAUDE_CODE_TMPDIR = "CLAUDE_CODE_TMPDIR"
TEMP = "TEMP"
LOCALAPPDATA = "LOCALAPPDATA"
TEMP_FOLDER = "Temp"
CLAUDE = "claude"
PATH_ENDS = "\\/"

FOLDER = "hook-timings"
LOG_NAME = "{hook}-{day}.log"
DAY = "%Y-%m-%d"
FIELD = "{key}={value}"
FIELD_JOIN = "\t"
LINE_END = "\n"
EVENT_FIELD = "event"
SESSION_FIELD = "session"
TOOL_FIELD = "tool"
STAGE = "stage"
LOAD_FAILED = "load-failed"
DECISION_FIELD = "decision"
FAILED = "failed"
REASON_FIELD = "reason"
REASON = "{error}: {detail}"
REASON_WIDTH = 4096
SHORT_ID_LENGTH = 8


def mapping_in(text: str) -> dict[str, Any]:
    try:
        found = json.loads(text)
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def account_root(environ: Mapping[str, str], temp_dir: str, same: Callable[[str, str], bool]) -> str:
    temp = environ.get(CLAUDE_CODE_TMPDIR) or environ.get(TEMP) or temp_dir
    local = environ.get(LOCALAPPDATA)
    own = os.path.join(local, TEMP_FOLDER) if local else temp
    parent, name = os.path.split(temp.rstrip(PATH_ENDS))
    held = same(temp, own) or (name.isdigit() and same(parent, own))
    return os.path.join(own if held else temp, CLAUDE)


def log_path(hook: str, root: str, now: datetime) -> str:
    return os.path.join(root, FOLDER, LOG_NAME.format(hook=hook, day=now.strftime(DAY)))


def printed_decision(response: str | None) -> str:
    printed = mapping_in(response or EMPTY_PAYLOAD)
    permission = printed.get(HOOK_SPECIFIC_OUTPUT, {}).get(PERMISSION_DECISION)
    return str(permission or printed.get(DECISION) or FAILED)


def line(raw: bytes, failure: BaseException, response: str | None, now: datetime) -> str:
    given = mapping_in(raw.decode(UTF8, REPLACING_DECODE))
    session = given.get(SESSION_ID)
    reason = REASON.format(error=type(failure).__name__, detail=failure)[:REASON_WIDTH]
    fields = (
        (EVENT_FIELD, given.get(HOOK_EVENT_NAME)),
        (SESSION_FIELD, session[:SHORT_ID_LENGTH] if isinstance(session, str) and session else None),
        (TOOL_FIELD, given.get(TOOL_NAME)),
        (STAGE, LOAD_FAILED),
        (DECISION_FIELD, printed_decision(response)),
        (REASON_FIELD, json.dumps(reason)),
    )
    shown = [FIELD.format(key=key, value=value) for key, value in fields]
    return FIELD_JOIN.join([now.isoformat(), *shown]) + LINE_END
