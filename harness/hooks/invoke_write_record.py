import functools
from collections.abc import Callable
from typing import Any

from harness.shared import claude_code_protocol as protocol
from harness.shared import json_fields
from harness.shared.adapter_set import Adapters, built

WRITE_TOOLS = (protocol.EDIT, protocol.WRITE, protocol.NOTEBOOK_EDIT)

type Write = Callable[[str, str], None]


def live_write(session_id: str, target: str, *, adapters: Adapters) -> None:
    from harness.hooks import parking_lot_commits
    from harness.shared import session_home

    parking_lot_commits.record_write(
        session_id, target, session_home.workspace_root(adapters.environ), commits=adapters
    )


def live_writer(adapters: Adapters) -> Write:
    return functools.partial(live_write, adapters=adapters)


def record(payload: dict[str, Any], *, write: Write | Adapters) -> None:
    if payload.get(protocol.TOOL_NAME) not in WRITE_TOOLS:
        return
    session_id = payload.get(protocol.SESSION_ID)
    tool_input = json_fields.mapping(payload, protocol.TOOL_INPUT)
    target = tool_input.get(protocol.FILE_PATH) or tool_input.get(protocol.NOTEBOOK_PATH)
    if not isinstance(session_id, str) or not session_id or not isinstance(target, str) or not target:
        return
    built(write, live_writer)(session_id, target)
