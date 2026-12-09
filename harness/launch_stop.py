import io
import json
import os
import runpy
import sys
import time
from collections.abc import Callable
from typing import Any

RUN_NAME = "__main__"
LOAD_STARTED = "--load-started"
ERROR_WIDTH = 200

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def run(
    raw: bytes,
    path: str,
    load: Callable[..., object] = runpy.run_path,
    clock: Callable[[], float] = time.perf_counter,
    streams: Any = None,
) -> BaseException | None:
    streams = sys if streams is None else streams
    try:
        streams.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8")
        streams.argv = [path, LOAD_STARTED, repr(clock())]
        load(path, run_name=RUN_NAME)
    except SystemExit as stop:
        if stop.code not in (0, None):
            return RuntimeError("the stop hook exited with code " + str(stop.code))
        raise
    except BaseException as error:
        return error
    return None


def failure_response(failure: BaseException) -> str:
    reason = (
        "STOP HOOK: the stop hook in the Harness checkout could not load ("
        + type(failure).__name__
        + ": "
        + str(failure)[:ERROR_WIDTH]
        + "), so no stop can be judged and every stop is blocked until the operator puts the "
        "checkout back on main and pulls it. Tell the operator in plain prose; Claude Code ends the turn after its "
        "block limit."
    )
    return json.dumps({"decision": "block", "reason": reason})


def main() -> None:
    raw = sys.stdin.buffer.read()
    failure = run(raw, os.path.join(os.path.dirname(os.path.abspath(__file__)), "entries", "stop_hook.py"))
    if failure is not None:
        sys.stdout.write(failure_response(failure))


if __name__ == "__main__":
    main()
