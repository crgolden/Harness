import functools
import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from harness import ports
from harness.hooks import coordination
from harness.ports import ErrorRecorder
from harness.shared import allowed_paths, claude_temp, hook_errors, messages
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

REASON = messages.Message(
    "prompt_check.REASON",
    "This session has not registered on the coordination board, so it takes no goal yet. Send it one plain message "
    "first (any text, such as: register). The session registers while replying, and in the turn its Stop hook "
    "starts next Claude Code asks you once to allow its artifact writes for the session; approve that. Then make "
    "your very next message the /goal: the session takes its goal only from your first two messages.",
)


@dataclass(frozen=True)
class Prompts:
    files: ports.FileChecks
    registered: Callable[[list[str], str | None], bool]
    rule_in_force: bool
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

    board = coordination.process_board(adapters)
    latches = claude_temp.stop_gate_state_root_of(adapters)
    return Prompts(
        files=adapters.files,
        registered=lambda paths, session: coordination.registered_latched(
            next(iter(paths), None), session if isinstance(session, str) else None, latches, board
        ),
        rule_in_force=coordination.in_force(board),
        sweep=sweep,
        reminder=reminder,
        record=adapters.record,
        catalog=functools.cache(functools.partial(messages.process_catalog, adapters)),
    )


def evaluate(payload: object, *, prompts: Prompts | Adapters) -> messages.Text | None:
    if not isinstance(payload, dict) or not coordination.is_goal_prompt(payload.get(protocol.PROMPT)):
        return None
    place = built(prompts, process_prompts)
    if not place.rule_in_force:
        return None
    transcript_path = payload.get(protocol.TRANSCRIPT_PATH)
    paths = [transcript_path] if isinstance(transcript_path, str) and place.files.is_file(transcript_path) else []
    if place.registered(paths, payload.get(protocol.SESSION_ID)):
        return None
    return messages.text(REASON)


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
    reason = evaluate(payload, prompts=prompts)
    if reason:
        rendered = messages.render(reason, prompts.catalog())
        return json.dumps({protocol.DECISION: protocol.DECISION_BLOCK, protocol.DECISION_REASON: rendered})
    notice = page_read_notice(payload, prompts=prompts)
    if not notice:
        return None
    output = {
        protocol.HOOK_EVENT_NAME_OUTPUT: protocol.USER_PROMPT_SUBMIT,
        protocol.ADDITIONAL_CONTEXT: messages.render(notice, prompts.catalog()),
    }
    return json.dumps({protocol.HOOK_SPECIFIC_OUTPUT: output})


def confiner(adapters: Adapters) -> Callable[[object], str | None]:
    allowed = allowed_paths.roots_of(adapters)
    return lambda value: allowed_paths.payload_path_in(value, allowed, adapters.files)
