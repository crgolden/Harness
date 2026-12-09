import io
import json
import os
import re
import runpy
import sys
from collections.abc import Callable
from typing import Any

RUN_NAME = "__main__"
PROMPT = "prompt"
GOAL_TOKEN = "GOAL"
GOAL_LINE = GOAL_TOKEN + ":"
GOAL_COMMAND = "/goal"
BOLD = "*"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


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
        streams.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8")
        load(path, run_name=RUN_NAME)
    except SystemExit as stop:
        if stop.code not in (0, None):
            return RuntimeError("the prompt gate exited with code " + str(stop.code))
        raise
    except BaseException as error:
        return error
    return None


def given_prompt(raw: bytes) -> str | None:
    try:
        payload = json.loads(raw.decode("utf-8", errors="replace"))
    except ValueError:
        return None
    prompt = payload.get(PROMPT) if isinstance(payload, dict) else None
    return prompt if isinstance(prompt, str) else None


def main() -> None:
    raw = sys.stdin.buffer.read()
    here = os.path.dirname(os.path.abspath(__file__))
    failure = run(raw, os.path.join(here, "entries", "prompt_hook.py"))
    prompt = given_prompt(raw)
    if failure is None or prompt is None:
        return
    parts = [
        "The prompt gate in the Harness checkout could not load (",
        type(failure).__name__,
        ": ",
        str(failure)[:200],
        ")",
    ]
    try:
        from harness.hooks import stop_tokens

        pins = token_pins(prompt, stop_tokens.token_line)
    except Exception as error:
        pins = fallback_pins(prompt)
        parts += ["; stop_tokens could not load either (", type(error).__name__, ": ", str(error)[:200], ")"]
    if holds_back(prompt, pins):
        parts.append(
            ", so no goal can be accepted until the checkout is put back on main and pulled. "
            "Other messages still reach the session."
        )
        sys.stdout.write(json.dumps({"decision": "block", "reason": "".join(parts)}))


if __name__ == "__main__":
    main()
