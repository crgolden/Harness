import contextlib
import functools
import io
import json
import os
import runpy
import sys
import time
from collections.abc import Callable
from typing import Any

RUN_NAME = "__main__"
TIMINGS_HOOK = "stop"
LOAD_STARTED = "--load-started"
ERROR_WIDTH = 200
FIRST_SEARCH_PATH = 0

sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

UTF8 = "utf-8"
CLEAN_EXITS = (0, None)
EXITED_WITH = "the stop hook exited with code "
ENTRIES_FOLDER = "entries"
STOP_HOOK_FILE = "stop_hook.py"
FAILURE_LOG = os.path.join("adapters", "launch_failure_io.py")
RECORD = "record"
STARTED_VERSION = os.path.join("adapters", "started_version_io.py")
HOLD = "hold"
STOP_STATUSES = os.path.join(ENTRIES_FOLDER, "stop_statuses.py")
START = "start"
DECISION = "decision"
BLOCK = "block"
REASON = "reason"
LOAD_FAILED_REASON = (
    "STOP HOOK: the stop hook in the Harness checkout could not load ({error}: {detail}), so no stop can be judged "
    "and every stop is blocked until the operator puts the checkout back on main and pulls it. Tell the operator in "
    "plain prose; Claude Code ends the turn after its block limit."
)


def started_nothing(raw: bytes) -> None:
    return None


def start_statuses(load: Callable[..., Any], raw: bytes) -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    with contextlib.suppress(Exception):
        load(os.path.join(here, STOP_STATUSES), run_name=START)[START](raw)


def run(
    raw: bytes,
    path: str,
    load: Callable[..., object] = runpy.run_path,
    clock: Callable[[], float] = time.perf_counter,
    streams: Any = None,
    ahead: Callable[[bytes], None] = started_nothing,
) -> BaseException | None:
    streams = sys if streams is None else streams
    try:
        streams.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding=UTF8)
        streams.argv = [path, LOAD_STARTED, repr(clock())]
        ahead(raw)
        load(path, run_name=RUN_NAME)
    except SystemExit as stop:
        if stop.code not in CLEAN_EXITS:
            return RuntimeError(EXITED_WITH + str(stop.code))
        raise
    except BaseException as error:
        return error
    return None


def failure_response(failure: BaseException) -> str:
    reason = LOAD_FAILED_REASON.format(error=type(failure).__name__, detail=str(failure)[:ERROR_WIDTH])
    return json.dumps({DECISION: BLOCK, REASON: reason})


def main() -> None:
    raw = sys.stdin.buffer.read()
    here = os.path.dirname(os.path.abspath(__file__))
    load: Callable[..., Any] = runpy.run_path
    with contextlib.suppress(Exception):
        load = runpy.run_path(os.path.join(here, STARTED_VERSION))[HOLD](os.path.dirname(here))
    ahead = functools.partial(start_statuses, load)
    failure = run(raw, os.path.join(here, ENTRIES_FOLDER, STOP_HOOK_FILE), load, ahead=ahead)
    if failure is not None:
        response = failure_response(failure)
        sys.stdout.write(response)
        with contextlib.suppress(Exception):
            runpy.run_path(os.path.join(here, FAILURE_LOG))[RECORD](TIMINGS_HOOK, raw, failure, response)


if __name__ == RUN_NAME:
    main()
