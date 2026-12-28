import contextlib
import io
import json
import os
import re
import runpy
import sys
from collections.abc import Callable
from typing import Any

RUN_NAME = "__main__"
TIMINGS_HOOK = "prompt"
PROMPT = "prompt"
GOAL_TOKEN = "GOAL"
GOAL_LINE = GOAL_TOKEN + ":"
GOAL_COMMAND = "/goal"
BOLD = "*"
FIRST_SEARCH_PATH = 0

sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

UTF8 = "utf-8"
REPLACING_DECODE = "replace"
CLEAN_EXITS = (0, None)
ERROR_WIDTH = 200
EXITED_WITH = "the prompt check exited with code "
ENTRIES_FOLDER = "entries"
PROMPT_HOOK_FILE = "prompt_hook.py"
FAILURE_LOG = os.path.join("adapters", "launch_failure_io.py")
RECORD = "record"
STARTED_VERSION = os.path.join("adapters", "started_version_io.py")
HOLD = "hold"
LOAD_FAILED = "The prompt check in the Harness checkout could not load ({error}: {detail})"
TOKENS_FAILED = "; stop_tokens could not load either ({error}: {detail})"
GOAL_HELD_BACK = (
    ", so no goal can be accepted until the checkout is put back on main and pulled. "
    "Other messages still reach the session."
)
DECISION = "decision"
BLOCK = "block"
REASON = "reason"


def fallback_pins(prompt: str) -> bool:
    return any(line.lstrip().lstrip(BOLD).startswith(GOAL_LINE) for line in prompt.splitlines())


def token_pins(prompt: str, token_line: Callable[[str], re.Pattern[str]]) -> bool:
    return bool(token_line(GOAL_TOKEN).search(prompt))


def holds_back(prompt: str, pins: bool) -> bool:
    return prompt.lstrip().startswith(GOAL_COMMAND) or pins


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


def given_prompt(raw: bytes) -> str | None:
    try:
        payload = json.loads(raw.decode(UTF8, errors=REPLACING_DECODE))
    except ValueError:
        return None
    prompt = payload.get(PROMPT) if isinstance(payload, dict) else None
    return prompt if isinstance(prompt, str) else None


def failure_response(raw: bytes, failure: BaseException) -> str | None:
    prompt = given_prompt(raw)
    if prompt is None:
        return None
    reason = LOAD_FAILED.format(error=type(failure).__name__, detail=str(failure)[:ERROR_WIDTH])
    try:
        from harness.shared import stop_tokens

        pins = token_pins(prompt, stop_tokens.token_line)
    except Exception as error:
        pins = fallback_pins(prompt)
        reason += TOKENS_FAILED.format(error=type(error).__name__, detail=str(error)[:ERROR_WIDTH])
    return json.dumps({DECISION: BLOCK, REASON: reason + GOAL_HELD_BACK}) if holds_back(prompt, pins) else None


def main() -> None:
    raw = sys.stdin.buffer.read()
    here = os.path.dirname(os.path.abspath(__file__))
    load: Callable[..., object] = runpy.run_path
    with contextlib.suppress(Exception):
        load = runpy.run_path(os.path.join(here, STARTED_VERSION))[HOLD](os.path.dirname(here))
    failure = run(raw, os.path.join(here, ENTRIES_FOLDER, PROMPT_HOOK_FILE), load)
    if failure is not None:
        response = failure_response(raw, failure)
        if response:
            sys.stdout.write(response)
        with contextlib.suppress(Exception):
            runpy.run_path(os.path.join(here, FAILURE_LOG))[RECORD](TIMINGS_HOOK, raw, failure, response)


if __name__ == RUN_NAME:
    main()
