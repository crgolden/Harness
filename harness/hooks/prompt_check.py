import json
from collections.abc import Callable
from typing import Any, NamedTuple

from harness.hooks import hook_timings
from harness.ports import ErrorRecorder
from harness.shared import allowed_paths, hook_errors
from harness.shared import claude_code_protocol as protocol
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

PROMPT_LAUNCHER = (
    r"""import json,os,runpy,sys
p=os.path.join(os.environ.get('CLAUDE_PROJECT_DIR',''),"""
    r"""os.environ.get('HARNESS_ROOT') or '?','harness','launch_prompt.py')
try:runpy.run_path(p,run_name='__main__')
except OSError:
 t=str(json.loads(sys.stdin.read() or '{}').get('prompt') or '')
 if t.lstrip().startswith('/goal') or any(l.lstrip().lstrip('*').startswith('GOAL:') for l in t.splitlines()):"""
    r"""sys.stdout.write('{"decision":"block","reason":"The Harness prompt check launcher is missing, """
    r"""so no goal can be """
    r"""accepted until the Harness checkout is pulled on main. Other messages still reach the session."}')
"""
)


class Prompts(NamedTuple):
    sweep: Callable[[object, handle.Session], object]
    prompted: Callable[[dict[str, Any], handle.Session], None]
    record: ErrorRecorder


def process_prompts(adapters: Adapters) -> Prompts:
    def sweep(session_id: object, transcript: handle.Session) -> object:
        from harness.hooks import goal_clear

        return goal_clear.sweep(session_id if isinstance(session_id, str) else None, transcript, adapters)

    def prompted(payload: dict[str, Any], transcript: handle.Session) -> None:
        from harness.hooks import answer_owed

        answer_owed.mark_prompted(transcript, payload.get(protocol.SESSION_ID), payload.get(protocol.PROMPT), adapters)

    return Prompts(sweep=sweep, prompted=prompted, record=adapters.record)


def sweep_cleared_goal(payload: dict[str, Any], transcript: handle.Session, *, prompts: Prompts | Adapters) -> None:
    try:
        place = built(prompts, process_prompts)
        place.sweep(payload.get(protocol.SESSION_ID), transcript)
    except Exception as hook_error:
        hook_errors.record_through(prompts, hook_error)


def mark_prompted(payload: dict[str, Any], transcript: handle.Session, *, prompts: Prompts | Adapters) -> None:
    try:
        place = built(prompts, process_prompts)
        place.prompted(payload, transcript)
    except Exception as hook_error:
        hook_errors.record_through(prompts, hook_error)


def read_payload(text: str | None) -> dict[str, Any]:
    try:
        payload = json.loads(text or json.dumps({}))
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def respond(text: str | None, prompts: Prompts, confine: Callable[[handle.Session], handle.Session]) -> None:
    carried, payload = handle.split(read_payload(text))
    transcript = confine(carried)
    with session.one_read():
        sweep_cleared_goal(payload, transcript, prompts=prompts)
        mark_prompted(payload, transcript, prompts=prompts)


TIMINGS_HOOK = "prompt"


def session_fields(text: str | None) -> list[tuple[str, object]]:
    return hook_timings.run_fields(protocol.USER_PROMPT_SUBMIT, read_payload(text).get(protocol.SESSION_ID))


def confiner(adapters: Adapters) -> Callable[[handle.Session], handle.Session]:
    allowed = allowed_paths.roots_of(adapters)
    return lambda transcript: session.confined(transcript, allowed, files=adapters.files)
