import contextlib
import io
import json
import os
import runpy
import sys
from collections.abc import Callable
from typing import Any

RUN_NAME = "__main__"
TIMINGS_HOOK = "dispatcher"
POSTTOOLUSE = "PostToolUse"
PRETOOLUSE = "PreToolUse"
FIRST_SEARCH_PATH = 0

sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

REPLY_TOOLS = ("SendMessage", "ListAgents", "ToolSearch")
ERROR_WIDTH = 300
REPAIR_CHECKOUT = 'git -C "{tools}" checkout main'
REPAIR_PULL = 'git -C "{tools}" pull --ff-only'
UTF8 = "utf-8"
REPLACING_DECODE = "replace"
EMPTY_PAYLOAD = "{}"
CLEAN_EXITS = (0, None)
EXITED_WITH = "the dispatcher exited with code "
HOOK_EVENT_NAME = "hook_event_name"
TOOL_NAME = "tool_name"
HOOK_SPECIFIC_OUTPUT = "hookSpecificOutput"
HOOK_EVENT_NAME_OUTPUT = "hookEventName"
PERMISSION_DECISION = "permissionDecision"
PERMISSION_DECISION_REASON = "permissionDecisionReason"
DENY = "deny"
SYSTEM_MESSAGE = "systemMessage"
ENTRIES_FOLDER = "entries"
DISPATCHER_FILE = "hook_dispatcher.py"
FAILURE_LOG = os.path.join("adapters", "launch_failure_io.py")
RECORD = "record"
STARTED_VERSION = os.path.join("adapters", "started_version_io.py")
HOLD = "hold"
LOAD_FAILED_REASON = (
    "Blocked: the hook dispatcher in the Harness checkout could not load ({error}: {detail}), and a check that cannot "
    "run never lets a call through, so every tool call is denied until the operator repairs it. Do not retry and do "
    "not work around it: end the turn with a NEEDED: line asking the operator to run, outside Claude Code: "
    "{checkout}, then {pull}."
)
UNCHECKED_EDIT = "The PostToolUse hook dispatcher could not load ({error}), so this edit was not checked."


def run(
    raw: bytes, path: str, load: Callable[..., object] = runpy.run_path, streams: Any = None
) -> BaseException | None:
    streams = sys if streams is None else streams
    try:
        streams.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding=UTF8)
        load(path, run_name=RUN_NAME)
    except SystemExit as stop:
        if stop.code not in CLEAN_EXITS:
            return RuntimeError(EXITED_WITH + str(stop.code))
        raise
    except BaseException as error:
        return error
    return None


def failure_response(raw: bytes, failure: BaseException, tools: str) -> str | None:
    try:
        payload = json.loads(raw.decode(UTF8, REPLACING_DECODE) or EMPTY_PAYLOAD)
    except ValueError:
        payload = {}
    payload = payload if isinstance(payload, dict) else {}
    if payload.get(HOOK_EVENT_NAME) == PRETOOLUSE and payload.get(TOOL_NAME) not in REPLY_TOOLS:
        reason = LOAD_FAILED_REASON.format(
            error=type(failure).__name__,
            detail=str(failure)[:ERROR_WIDTH],
            checkout=REPAIR_CHECKOUT.format(tools=tools),
            pull=REPAIR_PULL.format(tools=tools),
        )
        return json.dumps(
            {
                HOOK_SPECIFIC_OUTPUT: {
                    HOOK_EVENT_NAME_OUTPUT: PRETOOLUSE,
                    PERMISSION_DECISION: DENY,
                    PERMISSION_DECISION_REASON: reason,
                }
            }
        )
    if payload.get(HOOK_EVENT_NAME) == POSTTOOLUSE:
        return json.dumps({SYSTEM_MESSAGE: UNCHECKED_EDIT.format(error=type(failure).__name__)})
    return None


def main() -> None:
    raw = sys.stdin.buffer.read()
    here = os.path.dirname(os.path.abspath(__file__))
    load: Callable[..., object] = runpy.run_path
    with contextlib.suppress(Exception):
        load = runpy.run_path(os.path.join(here, STARTED_VERSION))[HOLD](os.path.dirname(here))
    failure = run(raw, os.path.join(here, ENTRIES_FOLDER, DISPATCHER_FILE), load)
    if failure is not None:
        response = failure_response(raw, failure, os.path.dirname(here))
        if response:
            sys.stdout.write(response)
        with contextlib.suppress(Exception):
            runpy.run_path(os.path.join(here, FAILURE_LOG))[RECORD](TIMINGS_HOOK, raw, failure, response)


if __name__ == RUN_NAME:
    main()
