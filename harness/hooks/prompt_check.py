import functools
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from harness.ports import ErrorRecorder
from harness.shared import allowed_paths, hook_errors, messages
from harness.shared import claude_code_protocol as protocol
from harness.shared.adapter_set import Adapters, built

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
    sweep: Callable[[object, object], object]
    reminder: Callable[[dict[str, Any]], messages.Text | None]
    record: ErrorRecorder
    catalog: Callable[[], Mapping[str, object]]


def process_prompts(adapters: Adapters) -> Prompts:
    def sweep(session: object, transcript: object) -> object:
        from harness.hooks import goal_clear

        return goal_clear.sweep(
            session if isinstance(session, str) else None,
            transcript if isinstance(transcript, str) else None,
            adapters,
        )

    def reminder(payload: dict[str, Any]) -> messages.Text | None:
        from harness.hooks import invoke_page_read_reminder

        return invoke_page_read_reminder.reminder(payload, notices=adapters)

    return Prompts(
        sweep=sweep,
        reminder=reminder,
        record=adapters.record,
        catalog=functools.cache(functools.partial(messages.process_catalog, adapters)),
    )


def sweep_cleared_goal(payload: dict[str, Any], *, prompts: Prompts | Adapters) -> None:
    try:
        place = built(prompts, process_prompts)
        place.sweep(payload.get(protocol.SESSION_ID), payload.get(protocol.TRANSCRIPT_PATH))
    except Exception as hook_error:
        hook_errors.record_through(prompts, hook_error)


def page_read_notice(payload: dict[str, Any], *, prompts: Prompts | Adapters) -> messages.Text | None:
    try:
        place = built(prompts, process_prompts)
        return place.reminder(payload)
    except Exception as hook_error:
        hook_errors.record_through(prompts, hook_error)
        return None


def read_payload(text: str | None) -> dict[str, Any]:
    try:
        payload = json.loads(text or json.dumps({}))
    except ValueError:
        return {}
    return payload if isinstance(payload, dict) else {}


def respond(text: str | None, prompts: Prompts, confine: Callable[[object], str | None]) -> str | None:
    payload = read_payload(text)
    payload[protocol.TRANSCRIPT_PATH] = confine(payload.get(protocol.TRANSCRIPT_PATH))
    sweep_cleared_goal(payload, prompts=prompts)
    notice = page_read_notice(payload, prompts=prompts)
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
    shown = session[: dispatcher.SHORT_SESSION] if isinstance(session, str) and session else None
    return [(dispatcher.EVENT_FIELD, protocol.USER_PROMPT_SUBMIT), (dispatcher.SESSION_FIELD, shown)]


def timing_fields(text: str | None, output: str | None) -> list[tuple[str, object]]:
    return [*session_fields(text), (protocol.DECISION, prompt_decision(output))]


def prompt_decision(output: str | None) -> str:
    from harness.hooks import invoke_hook_dispatcher as dispatcher

    if output is None:
        return dispatcher.DEFER
    decided = read_payload(output).get(protocol.DECISION)
    return decided if isinstance(decided, str) and decided else protocol.HOOK_SPECIFIC_OUTPUT


def confiner(adapters: Adapters) -> Callable[[object], str | None]:
    allowed = allowed_paths.roots_of(adapters)
    return lambda value: allowed_paths.payload_path_in(value, allowed, adapters.files)
