import io
import json
import os
import runpy
import sys
from collections.abc import Callable
from typing import Any

RUN_NAME = "__main__"
POSTTOOLUSE = "PostToolUse"
PRETOOLUSE = "PreToolUse"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

REPLY_TOOLS = ("SendMessage", "ListAgents", "ToolSearch")
ERROR_WIDTH = 300
REPAIR_CHECKOUT = 'git -C "{tools}" checkout main'
REPAIR_PULL = 'git -C "{tools}" pull --ff-only'


def run(
    raw: bytes, path: str, load: Callable[..., object] = runpy.run_path, streams: Any = None
) -> BaseException | None:
    streams = sys if streams is None else streams
    try:
        streams.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8")
        load(path, run_name=RUN_NAME)
    except SystemExit as stop:
        if stop.code not in (0, None):
            return RuntimeError("the dispatcher exited with code " + str(stop.code))
        raise
    except BaseException as error:
        return error
    return None


def failure_response(raw: bytes, failure: BaseException, tools: str) -> str | None:
    try:
        payload = json.loads(raw.decode("utf-8", "replace") or "{}")
    except ValueError:
        payload = {}
    payload = payload if isinstance(payload, dict) else {}
    if payload.get("hook_event_name") == PRETOOLUSE and payload.get("tool_name") not in REPLY_TOOLS:
        reason = (
            "Blocked: the hook dispatcher in the Harness checkout could not load ("
            + type(failure).__name__
            + ": "
            + str(failure)[:ERROR_WIDTH]
            + "), and a gate that cannot run never lets a call through, so every tool call is "
            "denied until the operator repairs it. Do not retry and do not work around it: end the turn with a NEEDED: "
            "line asking the operator to run, outside Claude Code: "
            + REPAIR_CHECKOUT.format(tools=tools)
            + ", then "
            + REPAIR_PULL.format(tools=tools)
            + "."
        )
        return json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": PRETOOLUSE,
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        )
    if payload.get("hook_event_name") == POSTTOOLUSE:
        return json.dumps(
            {
                "systemMessage": "The PostToolUse hook dispatcher could not load ("
                + type(failure).__name__
                + "), so this edit was not checked."
            }
        )
    return None


def main() -> None:
    raw = sys.stdin.buffer.read()
    here = os.path.dirname(os.path.abspath(__file__))
    failure = run(raw, os.path.join(here, "entries", "hook_dispatcher.py"))
    if failure is not None:
        response = failure_response(raw, failure, os.path.dirname(here))
        if response:
            sys.stdout.write(response)


if __name__ == "__main__":
    main()
