import functools
import hashlib
import json
import os
from collections.abc import Callable
from typing import Any

from harness.shared import claude_code_protocol as protocol
from harness.shared import json_fields, messages, plain_words, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

DENY = "deny"
DEFER = "defer"
REASON = messages.Message(
    "rejection_hold.REASON",
    "Blocked: the operator rejected this same call without a word and has written nothing since, so it is not made "
    "again until they do. Every other call still runs: go on with the turn's other work.",
)
SIGNED_NAME = "name"
SIGNED_INPUT = "input"
QUOTES = "\"'"
SCRIPT_SUFFIXES = (".py", ".ps1")
SCRIPT_HEAD_WORDS = 3
COSMETIC_INPUTS = frozenset({protocol.DESCRIPTION, protocol.HOOK_TIMEOUT, protocol.RUN_IN_BACKGROUND})

type HoldReader = Callable[[handle.Session], list[session.CalledWith]]


def script_call(tool_input: object) -> str | None:
    command = json_fields.text(tool_input, protocol.COMMAND) if isinstance(tool_input, dict) else None
    if not command:
        return None
    words = [os.path.basename(word.strip(QUOTES)) for word in command.split()]
    start = next((index for index, word in enumerate(words) if word.endswith(SCRIPT_SUFFIXES)), None)
    return None if start is None else plain_words.SPACE.join(words[start : start + SCRIPT_HEAD_WORDS])


def signature(tool_name: object, tool_input: object) -> str:
    acting = (
        {key: value for key, value in tool_input.items() if key not in COSMETIC_INPUTS}
        if isinstance(tool_input, dict)
        else tool_input
    )
    text = json.dumps({SIGNED_NAME: str(tool_name), SIGNED_INPUT: acting}, sort_keys=True, default=str)
    return hashlib.sha256(text.encode(text_lines.UTF8)).hexdigest()


def rejected_calls(transcript: handle.Session, *, adapters: Adapters) -> list[session.CalledWith]:
    return session.otherwise(session.silently_rejected(transcript, transcripts=adapters), [])


def process_held(adapters: Adapters) -> HoldReader:
    return functools.partial(rejected_calls, adapters=adapters)


def refused_scripts(transcript: handle.Session, *, adapters: Adapters) -> list[str]:
    if not transcript:
        return []
    named = (script_call(dict(call.input)) for call in rejected_calls(transcript, adapters=adapters))
    return list(dict.fromkeys(script for script in named if script is not None))


def problem(rejected: list[session.CalledWith], call: str) -> messages.Text | None:
    refused = {signature(found.name, dict(found.input)) for found in rejected}
    return messages.text(REASON) if call in refused else None


def evaluate(
    tool_name: object, tool_input: dict[str, Any], transcript: handle.Session, *, held: HoldReader | Adapters
) -> tuple[str, messages.Text | None]:
    if not transcript:
        return DEFER, None
    found = problem(built(held, process_held)(transcript), signature(tool_name, tool_input))
    return (DENY, found) if found else (DEFER, None)
