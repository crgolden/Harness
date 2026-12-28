import contextlib
import io
import json
import os
import runpy
import sys
from collections.abc import Callable
from typing import Any

FIRST_SEARCH_PATH = 0

sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

RUN_NAME = "__main__"
TIMINGS_HOOK = "session-start"
HOOK = os.path.join("adapters", "session_start_io.py")
FAILURE_LOG = os.path.join("adapters", "launch_failure_io.py")
RECORD = "record"
STARTED_VERSION = os.path.join("adapters", "started_version_io.py")
HOLD = "hold"
RULES_CARD_LABEL = "harness/hooks/stop-hook-rules.txt"
ERROR_WIDTH = 200
UTF8 = "utf-8"
CLEAN_EXITS = (0, None)
EXITED_WITH = "the session start hook exited with code "
SYSTEM_MESSAGE = "systemMessage"
HOOK_SPECIFIC_OUTPUT = "hookSpecificOutput"
HOOK_EVENT_NAME = "hookEventName"
SESSION_START = "SessionStart"
ADDITIONAL_CONTEXT = "additionalContext"
FAILURE_WHY = "{error}: {detail}"
STARTED_WITHOUT_CONTEXT = (
    "The SessionStart hook could not run ({why}), so this session started without its context. Put the checkout "
    "back on its default branch and pull it."
)
RULES_NOT_IN_CONTEXT = (
    "WARNING: the SessionStart hook did not run, so the Stop-hook rules are not in context. Read {rules} in full "
    "before ending any turn, and tell the operator the checkout needs to be on its default branch and pulled."
)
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
        streams.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding=UTF8)
        load(path, run_name=RUN_NAME)
    except SystemExit as stop:
        if stop.code not in CLEAN_EXITS:
            return RuntimeError(EXITED_WITH + str(stop.code))
        raise
    except BaseException as error:
        return error
    return None


def failure_response(failure: BaseException) -> str:
    why = FAILURE_WHY.format(error=type(failure).__name__, detail=str(failure)[:ERROR_WIDTH])
    return json.dumps(
        {
            SYSTEM_MESSAGE: STARTED_WITHOUT_CONTEXT.format(why=why),
            HOOK_SPECIFIC_OUTPUT: {
                HOOK_EVENT_NAME: SESSION_START,
                ADDITIONAL_CONTEXT: RULES_NOT_IN_CONTEXT.format(rules=RULES_CARD_LABEL),
            },
        }
    )


def main() -> None:
    raw = sys.stdin.buffer.read()
    here = os.path.dirname(os.path.abspath(__file__))
    load: Callable[..., object] = runpy.run_path
    with contextlib.suppress(Exception):
        load = runpy.run_path(os.path.join(here, STARTED_VERSION))[HOLD](os.path.dirname(here))
    failure = run(raw, os.path.join(here, HOOK), load)
    if failure is not None:
        response = failure_response(failure)
        sys.stdout.write(response)
        with contextlib.suppress(Exception):
            runpy.run_path(os.path.join(here, FAILURE_LOG))[RECORD](TIMINGS_HOOK, raw, failure, response)


if __name__ == RUN_NAME:
    main()
