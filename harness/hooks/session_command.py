import json
from collections.abc import Callable
from typing import Any, NamedTuple, Protocol

from harness.hooks import caretaker_run, caretaker_state, session_states
from harness.shared import session_home, text_lines
from harness.shared.adapter_set import Adapters
from harness.transcripts import session

ID = "id"
SESSION_ID = "sessionId"
ACTION = "action"
MESSAGE = "message"
START = "start"
RESUME = "resume"
STOP = "stop"
OUTCOME = "outcome"
DETAIL = "detail"
DONE = "done"
REFUSED = "refused"
UNDER_WAY = (caretaker_run.COMPLETED, caretaker_run.WAITING)

NO_SESSION = "{} is no session id"
NO_ACTION = "{} is no action"
STILL_OPEN = "the session is still open on this machine: send it a message instead"
ALREADY_RAN = "a session with this id has already run on this machine"
NEVER_RAN = "this machine holds no transcript of the session"
NOT_RUNNING = "the session is not running on this machine"
STILL_RUNS = "the session's process could not be ended"
NOT_STARTED = "the run could not be started"
ENDED_AT_ONCE = "the run ended before the session opened"

type Doc = dict[str, Any]


class Worker(Protocol):
    def poll(self) -> int | None: ...


class Desk(NamedTuple):
    adapters: Adapters
    start: Callable[[str], Worker | None]
    end: Callable[[int], str | None]
    pause: Callable[[], None]


def ended(outcome: str, detail: str | None = None) -> Doc:
    return {OUTCOME: outcome, DETAIL: detail}


def stopped(session_id: str, desk: Desk) -> Doc:
    running = session_states.running_pids(session_id, desk.adapters)
    if not running:
        return ended(REFUSED, NOT_RUNNING)
    failures = [failure for failure in map(desk.end, running) if failure is not None]
    if session_states.running_pids(session_id, desk.adapters):
        return ended(REFUSED, text_lines.LINE_END.join([STILL_RUNS, *failures]))
    return ended(DONE)


def opened(request: Doc, desk: Desk) -> Doc:
    session_id = request[SESSION_ID]
    event = {
        caretaker_run.EVENT_ID: request[ID],
        caretaker_run.SESSION_ID: session_id,
        caretaker_run.SOURCE: caretaker_run.OPERATOR,
        caretaker_run.BODY: request[MESSAGE],
        caretaker_run.COMMANDED: True,
    }
    worker = desk.start(json.dumps(event))
    if worker is None:
        return ended(REFUSED, NOT_STARTED)
    while worker.poll() is None:
        if session_id in session_states.running_sessions(desk.adapters):
            return ended(DONE)
        desk.pause()
    latest = caretaker_state.read(session_id, desk.adapters).get(caretaker_state.LATEST) or {}
    if latest.get(caretaker_run.EVENT_ID) != request[ID]:
        return ended(REFUSED, ENDED_AT_ONCE)
    if latest[caretaker_run.KIND] in UNDER_WAY:
        return ended(DONE)
    return ended(REFUSED, latest.get(caretaker_run.FAILURE))


def carried_out(request: Doc, desk: Desk) -> Doc:
    session_id, action = request[SESSION_ID], request[ACTION]
    if session_home.RE_SESSION_ID.fullmatch(session_id) is None:
        return ended(REFUSED, NO_SESSION.format(session_id))
    if action == STOP:
        return stopped(session_id, desk)
    if action not in (START, RESUME):
        return ended(REFUSED, NO_ACTION.format(action))
    if caretaker_run.running(session_id, desk.adapters):
        return ended(REFUSED, STILL_OPEN)
    known = bool(session.by_id(session_id, desk.adapters.environ, files=desk.adapters.files))
    if known and action == START:
        return ended(REFUSED, ALREADY_RAN)
    if not known and action == RESUME:
        return ended(REFUSED, NEVER_RAN)
    return opened(request, desk)
