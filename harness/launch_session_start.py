import io
import json
import os
import runpy
import sys
from collections.abc import Callable
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RUN_NAME = "__main__"
HOOK = os.path.join("adapters", "session_start_io.py")
RULES_CARD_LABEL = "harness/hooks/stop-hook-rules.txt"
ERROR_WIDTH = 200
SESSION_START_LAUNCHER = (
    r"""import os,runpy,sys
p=os.path.join(os.environ.get('CLAUDE_PROJECT_DIR',''),os.environ.get('HARNESS_ROOT') or '?','harness',"""
    r"""'launch_session_start.py')
try:runpy.run_path(p,run_name='__main__')
except OSError:sys.stdout.write('{"systemMessage":"The SessionStart hook launcher is missing under """
    r"""HARNESS_ROOT, so this session started without its context. Set it or pull the checkout.",'"""
    r"""'"hookSpecificOutput":{"hookEventName":"SessionStart","additionalContext":"WARNING: the SessionStart hook """
    r"""did not run, so the Stop-hook rules are not in context. """
    r"""Read harness/hooks/stop-hook-rules.txt in full before """
    r"""ending any turn, and tell the operator the checkout needs to be pulled."}}')
"""
)


def run(
    raw: bytes, path: str, load: Callable[..., object] = runpy.run_path, streams: Any = None
) -> BaseException | None:
    streams = sys if streams is None else streams
    try:
        streams.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8")
        load(path, run_name=RUN_NAME)
    except SystemExit as stop:
        if stop.code not in (0, None):
            return RuntimeError("the session start hook exited with code " + str(stop.code))
        raise
    except BaseException as error:
        return error
    return None


def failure_response(failure: BaseException) -> str:
    why = type(failure).__name__ + ": " + str(failure)[:ERROR_WIDTH]
    return json.dumps(
        {
            "systemMessage": f"The SessionStart hook could not run ({why}), so this session started without its "
            "context. Put the checkout back on its default branch and pull it.",
            "hookSpecificOutput": {
                "hookEventName": "SessionStart",
                "additionalContext": "WARNING: the SessionStart hook did not run, so the Stop-hook rules are not in "
                f"context. Read {RULES_CARD_LABEL} in full before ending any turn, and tell the operator the "
                "checkout needs to be on its default branch and pulled.",
            },
        }
    )


def main() -> None:
    raw = sys.stdin.buffer.read()
    failure = run(raw, os.path.join(os.path.dirname(os.path.abspath(__file__)), HOOK))
    if failure is not None:
        sys.stdout.write(failure_response(failure))


if __name__ == "__main__":
    main()
