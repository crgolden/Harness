import dataclasses
import functools
from collections.abc import Callable
from typing import Any

from harness.hooks import stop_check
from harness.shared import claude_code_protocol, messages
from harness.shared.adapter_set import Adapters, built

PREFIX = messages.Message(
    "invoke_deferred_refusal_reminder.PREFIX",
    "The Stop hook refused your last stop while /goal decided it: {notice}",
)


@dataclasses.dataclass(frozen=True)
class Deferred:
    files: stop_check.DeferredFiles
    marker: Callable[[str], str | None]
    state_root: Callable[[], str]


def process_deferred(adapters: Adapters) -> Deferred:
    return Deferred(
        files=adapters.files,
        marker=functools.partial(stop_check.last_operator_marker, adapters=adapters),
        state_root=functools.partial(stop_check.live_state_root, adapters),
    )


def after_tool(payload: dict[str, Any], *, deferred: Deferred | Adapters) -> messages.Text | None:
    transcript, session = (
        payload.get(claude_code_protocol.TRANSCRIPT_PATH),
        payload.get(claude_code_protocol.SESSION_ID),
    )
    if not isinstance(transcript, str) or not isinstance(session, str):
        return None
    reads = built(deferred, process_deferred)
    notice = stop_check.take_deferred_refusal(
        reads.state_root(),
        stop_check.safe_session_id(session, transcript),
        reads.marker(transcript),
        reads.files,
    )
    return messages.text(PREFIX, notice=notice) if notice else None
