import functools
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from harness.ports import ErrorRecorder
from harness.shared import allowed_paths, hook_errors, messages, safe_names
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


@dataclass(frozen=True)
class Prompts:
    sweep: Callable[[object, handle.Session], object]
    reminder: Callable[[dict[str, Any], handle.Session], messages.Text | None]
    prompted: Callable[[dict[str, Any], handle.Session], None]
    record: ErrorRecorder
    catalog: Callable[[], Mapping[str, object]]


def process_prompts(adapters: Adapters) -> Prompts:
    def sweep(session_id: object, transcript: handle.Session) -> object:
        from harness.hooks import goal_clear

        return goal_clear.sweep(session_id if isinstance(session_id, str) else None, transcript, adapters)

    def reminder(payload: dict[str, Any], transcript: handle.Session) -> messages.Text | None:
        from harness.hooks import invoke_page_read_reminder

        return invoke_page_read_reminder.reminder(payload, transcript, notices=adapters)

    def prompted(payload: dict[str, Any], transcript: handle.Session) -> None:
        from harness.hooks import answer_owed

        answer_owed.mark_prompted(transcript, payload.get(protocol.SESSION_ID), payload.get(protocol.PROMPT), adapters)

    return Prompts(
        sweep=sweep,
        reminder=reminder,
        prompted=prompted,
        record=adapters.record,
        catalog=functools.cache(functools.partial(messages.process_catalog, adapters)),
    )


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


def page_read_notice(
    payload: dict[str, Any], transcript: handle.Session, *, prompts: Prompts | Adapters
) -> messages.Text | None:
    try:
        place = built(prompts, process_prompts)
        return place.reminder(payload, transcript)
    except Exception as hook_error:
        hook_errors.record_through(prompts, hook_error)
        return None


def read_payload(text: str | None) -> dict[str, Any]:
    try:
        payload = json.loads(text or json.dumps({}))
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def respond(text: str | None, prompts: Prompts, confine: Callable[[handle.Session], handle.Session]) -> str | None:
    carried, payload = handle.split(read_payload(text))
    transcript = confine(carried)
    with session.one_read():
        sweep_cleared_goal(payload, transcript, prompts=prompts)
        mark_prompted(payload, transcript, prompts=prompts)
        notice = page_read_notice(payload, transcript, prompts=prompts)
    if not notice:
        return None
    output = {
        protocol.HOOK_EVENT_NAME_OUTPUT: protocol.USER_PROMPT_SUBMIT,
        protocol.ADDITIONAL_CONTEXT: messages.render(notice, prompts.catalog()),
    }
    return json.dumps({protocol.HOOK_SPECIFIC_OUTPUT: output})


TIMINGS_HOOK = "prompt"
RESPOND_SPAN = "respond"


def session_fields(text: str | None) -> list[tuple[str, object]]:
    from harness.hooks import invoke_hook_dispatcher as dispatcher

    session = read_payload(text).get(protocol.SESSION_ID)
    shown = session[: safe_names.SHORT_ID_LENGTH] if isinstance(session, str) and session else None
    return [(dispatcher.EVENT_FIELD, protocol.USER_PROMPT_SUBMIT), (dispatcher.SESSION_FIELD, shown)]


def timing_fields(text: str | None, output: str | None) -> list[tuple[str, object]]:
    return [*session_fields(text), (protocol.DECISION, prompt_decision(output))]


def prompt_decision(output: str | None) -> str:
    from harness.hooks import invoke_hook_dispatcher as dispatcher

    if output is None:
        return dispatcher.DEFER
    decided = read_payload(output).get(protocol.DECISION)
    return decided if isinstance(decided, str) and decided else protocol.HOOK_SPECIFIC_OUTPUT


def confiner(adapters: Adapters) -> Callable[[handle.Session], handle.Session]:
    allowed = allowed_paths.roots_of(adapters)
    return lambda transcript: session.confined(transcript, allowed, files=adapters.files)
