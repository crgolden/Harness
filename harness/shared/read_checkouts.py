import json
import os
from typing import Any, Protocol

from harness.shared import claude_code_protocol, safe_names, stop_tokens, text_lines

READ_CHECKOUTS_SUFFIX = ".checkouts.json"


class KeptFiles(Protocol):
    def read_text(self, path: str) -> str: ...


def kept_path(state_root: str, session_id: str) -> str:
    return os.path.join(state_root, session_id + READ_CHECKOUTS_SUFFIX)


def kept(state_root: str, session_id: str, files: KeptFiles) -> list[str]:
    try:
        found = json.loads(files.read_text(kept_path(state_root, session_id)))
    except OSError, ValueError:
        return []
    return [str(checkout) for checkout in found] if isinstance(found, list) else []


def payload_in(raw: bytes) -> dict[str, Any]:
    try:
        found = json.loads(raw.decode(text_lines.UTF8, text_lines.REPLACE))
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def of_stop(raw: bytes, state_root: str, files: KeptFiles) -> list[str]:
    given = payload_in(raw)
    text, session = given.get(claude_code_protocol.LAST_ASSISTANT_MESSAGE), given.get(claude_code_protocol.SESSION_ID)
    if not isinstance(text, str) or not session or not stop_tokens.RE_WORK_ENDING.search(text):
        return []
    return kept(state_root, safe_names.safe_name(session), files)
