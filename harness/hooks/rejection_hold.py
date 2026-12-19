import functools
import hashlib
import json
import os
from collections.abc import Callable
from typing import Any

from harness.hooks import goal_pin, operator_words, stop_feedback
from harness.shared import claude_code_protocol as protocol
from harness.shared import json_fields, messages, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import folding, queries, store

DENY = "deny"
DEFER = "defer"
ERROR_LEAD = "Error: "
REJECTION_SENTENCE = operator_words.REJECTION_PREFIX.removeprefix(ERROR_LEAD)
HUMAN_NEEDLE = json.dumps(protocol.HUMAN).encode()
GOAL_NEEDLE = protocol.GOAL_STATUS.encode()
RESTART_NEEDLES = (HUMAN_NEEDLE, GOAL_NEEDLE)
NEEDLES = (
    HUMAN_NEEDLE,
    json.dumps(protocol.TOOL_RESULT).encode(),
    json.dumps(protocol.TOOL_USE).encode(),
    GOAL_NEEDLE,
)
FOLD_KIND = "rejection hold"
REASON = messages.Message(
    "rejection_hold.REASON",
    "Blocked: the operator rejected this same call without a word and has written nothing since, so it is not made "
    "again until they do. Every other call still runs: go on with the turn's other work.",
)
OPEN = "open"
SPOKEN = "spoken"
REFUSED = "refused"
SIGNED_NAME = "name"
SIGNED_INPUT = "input"
REFUSED_SCRIPTS = "refusedScripts"
OPEN_SCRIPTS = "openScripts"
OPEN_CALLS_KEPT = 64
QUOTES = "\"'"
SCRIPT_SUFFIXES = (".py", ".ps1")
SCRIPT_HEAD_WORDS = 3
WORD_JOIN = " "
COSMETIC_INPUTS = frozenset({protocol.DESCRIPTION, protocol.HOOK_TIMEOUT, protocol.RUN_IN_BACKGROUND})

type HoldReader = Callable[[str], dict[str, Any]]


def initial() -> dict[str, Any]:
    return {OPEN: [], OPEN_SCRIPTS: [], SPOKEN: [], REFUSED: [], REFUSED_SCRIPTS: []}


def script_call(tool_input: object) -> str | None:
    command = json_fields.text(tool_input, protocol.COMMAND) if isinstance(tool_input, dict) else None
    if not command:
        return None
    words = [os.path.basename(word.strip(QUOTES)) for word in command.split()]
    start = next((index for index, word in enumerate(words) if word.endswith(SCRIPT_SUFFIXES)), None)
    return None if start is None else WORD_JOIN.join(words[start : start + SCRIPT_HEAD_WORDS])


def signature(tool_name: object, tool_input: object) -> str:
    acting = (
        {key: value for key, value in tool_input.items() if key not in COSMETIC_INPUTS}
        if isinstance(tool_input, dict)
        else tool_input
    )
    text = json.dumps({SIGNED_NAME: str(tool_name), SIGNED_INPUT: acting}, sort_keys=True, default=str)
    return hashlib.sha256(text.encode(text_lines.UTF8)).hexdigest()


def content_of(record: dict[str, Any], role: str) -> object:
    return (record.get(protocol.MESSAGE) or {}).get(protocol.CONTENT) if record.get(protocol.TYPE) == role else None


def calls(record: dict[str, Any]) -> list[list[str]]:
    content = content_of(record, protocol.ASSISTANT)
    if not isinstance(content, list):
        return []
    return [
        [
            str(block[protocol.BLOCK_ID]),
            signature(block.get(protocol.TOOL_NAME_FIELD), block.get(protocol.TOOL_INPUT_FIELD)),
        ]
        for block in content
        if isinstance(block, dict) and block.get(protocol.TYPE) == protocol.TOOL_USE and block.get(protocol.BLOCK_ID)
    ]


def result_blocks(record: dict[str, Any]) -> list[dict[str, Any]]:
    content = content_of(record, protocol.USER)
    if not isinstance(content, list):
        return []
    return [block for block in content if isinstance(block, dict) and block.get(protocol.TYPE) == protocol.TOOL_RESULT]


def is_rejection(block: dict[str, Any]) -> bool:
    text = goal_pin.block_text(block.get(protocol.CONTENT))
    return block.get(protocol.IS_ERROR) is True and text is not None and text.lstrip().startswith(REJECTION_SENTENCE)


def said_nothing(block: dict[str, Any]) -> bool:
    text = goal_pin.block_text(block.get(protocol.CONTENT))
    return text is None or protocol.REJECTION_SAID not in text


def operator_wrote(record: dict[str, Any]) -> bool:
    if stop_feedback.feedback_text(record) is not None:
        return False
    if operator_words.human_text(record) is not None:
        return True
    attachment = record.get(protocol.ATTACHMENT)
    return (
        isinstance(attachment, dict)
        and attachment.get(protocol.TYPE) == protocol.GOAL_STATUS
        and attachment.get(protocol.GOAL_SENTINEL) is True
    )


def scripts(record: dict[str, Any]) -> list[list[str]]:
    content = content_of(record, protocol.ASSISTANT)
    if not isinstance(content, list):
        return []
    found = [
        (str(block[protocol.BLOCK_ID]), script_call(block.get(protocol.TOOL_INPUT_FIELD)))
        for block in content
        if isinstance(block, dict) and block.get(protocol.TYPE) == protocol.TOOL_USE and block.get(protocol.BLOCK_ID)
    ]
    return [[call, script] for call, script in found if script is not None]


def held_list(state: dict[str, Any], key: str) -> list[Any]:
    return [list(each) if isinstance(each, list) else each for each in state.get(key) or []]


def silently_refused(
    block: dict[str, Any], call: str, open_calls: list[list[str]], open_scripts: list[list[str]], spoken: list[str]
) -> tuple[str | None, str | None]:
    made = next((sig for each, sig in open_calls if each == call), None)
    if not made or not is_rejection(block) or call in spoken or not said_nothing(block):
        return None, None
    return made, next((named for each, named in open_scripts if each == call), None)


def fold_record(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    open_calls = held_list(state, OPEN)
    open_scripts = held_list(state, OPEN_SCRIPTS)
    spoken = held_list(state, SPOKEN)
    refused = held_list(state, REFUSED)
    refused_scripts = held_list(state, REFUSED_SCRIPTS)
    if operator_wrote(record):
        return {
            OPEN: open_calls,
            OPEN_SCRIPTS: open_scripts,
            SPOKEN: [call for call, _ in open_calls],
            REFUSED: [],
            REFUSED_SCRIPTS: [],
        }
    open_calls = (open_calls + calls(record))[-OPEN_CALLS_KEPT:]
    open_scripts = (open_scripts + scripts(record))[-OPEN_CALLS_KEPT:]
    for block in result_blocks(record):
        call = json_fields.text(block, protocol.TOOL_USE_ID)
        if call is None:
            continue
        made, script = silently_refused(block, call, open_calls, open_scripts, spoken)
        if made is not None and made not in refused:
            refused.append(made)
        if script is not None and script not in refused_scripts:
            refused_scripts.append(script)
        open_calls = [[each, sig] for each, sig in open_calls if each != call]
        open_scripts = [[each, named] for each, named in open_scripts if each != call]
        spoken = [each for each in spoken if each != call]
    return {
        OPEN: open_calls,
        OPEN_SCRIPTS: open_scripts,
        SPOKEN: spoken,
        REFUSED: refused,
        REFUSED_SCRIPTS: refused_scripts,
    }


def refused_scripts(transcript_path: str | None, *, adapters: Adapters) -> list[str]:
    if not transcript_path:
        return []
    return [str(script) for script in hold_state(transcript_path, adapters=adapters).get(REFUSED_SCRIPTS) or []]


def fold_line(state: dict[str, Any], raw: bytes, offset: int) -> dict[str, Any]:
    try:
        record = json.loads(raw)
    except ValueError:
        return state
    return fold_record(state, record) if isinstance(record, dict) else state


def restarts(raw: bytes) -> bool:
    try:
        record = json.loads(raw)
    except ValueError:
        return False
    return isinstance(record, dict) and operator_wrote(record)


HOLD_LINES = store.Query(either=(queries.OPERATOR, queries.GOAL_STATUS, queries.ASSISTANT, queries.USERS))
RESTART_LINES = store.Query(either=(queries.OPERATOR, queries.GOAL_STATUS))
RESTART = folding.boundary_of(RESTART_LINES, RESTART_NEEDLES, restarts)


def hold_state(transcript_path: str, *, adapters: Adapters) -> dict[str, Any]:
    folded = folding.fold_lines(
        transcript_path,
        FOLD_KIND,
        HOLD_LINES,
        initial,
        fold_line,
        transcripts=adapters,
        groups=folding.as_groups(NEEDLES),
        boundary=RESTART,
    )
    return initial() if folded is None else dict(folded)


def process_held(adapters: Adapters) -> HoldReader:
    return functools.partial(hold_state, adapters=adapters)


def problem(state: dict[str, Any], call: str) -> messages.Text | None:
    return messages.text(REASON) if call in (state.get(REFUSED) or []) else None


def evaluate(
    tool_name: object, tool_input: dict[str, Any], transcript_path: str | None, *, held: HoldReader | Adapters
) -> tuple[str, messages.Text | None]:
    if not transcript_path:
        return DEFER, None
    found = problem(built(held, process_held)(transcript_path), signature(tool_name, tool_input))
    return (DENY, found) if found else (DEFER, None)
