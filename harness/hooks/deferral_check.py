import functools
from collections.abc import Callable

from harness.hooks import deferral
from harness.shared import messages
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle

DENY = "deny"
DEFER = "defer"

type Shown = Callable[[handle.Session, str | None], str]


def shown_since_last_call(transcript: handle.Session, current_call: str | None, *, adapters: Adapters) -> str:
    from harness.transcripts import session

    return session.known(session.shown_since_last_call(transcript, current_call, transcripts=adapters))


def process_shown(adapters: Adapters) -> Shown:
    return functools.partial(shown_since_last_call, adapters=adapters)


def evaluate(
    transcript: handle.Session,
    session_id: str | None,
    tool_use_id: str | None = None,
    agent_id: str | None = None,
    *,
    adapters: deferral.Session | Adapters,
    shown: Shown | Adapters,
) -> tuple[str, messages.Text | None]:
    if not transcript or not session_id or (agent_id is not None and agent_id.strip()):
        return DEFER, None
    text = built(shown, process_shown)(transcript, tool_use_id)
    problem = deferral.session_problem(text, transcript, session_id, adapters)
    return (DENY, problem) if problem else (DEFER, None)
