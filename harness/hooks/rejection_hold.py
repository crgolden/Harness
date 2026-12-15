import functools
import hashlib
import json
from collections.abc import Callable
from typing import Any

from harness.hooks import goal_pin, operator_words, stop_feedback
from harness.shared import claude_code_protocol as protocol
from harness.shared import json_fields, messages, text_lines
from harness.shared.adapter_set import Adapters, built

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
OPEN_CALLS_KEPT = 64
COSMETIC_INPUTS = frozenset({protocol.DESCRIPTION, protocol.HOOK_TIMEOUT, protocol.RUN_IN_BACKGROUND})

type HoldReader = Callable[[str], dict[str, Any]]


def initial() -> dict[str, Any]:
    return {OPEN: [], SPOKEN: [], REFUSED: []}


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


def fold_record(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    open_calls = [list(each) for each in state.get(OPEN) or []]
    spoken = list(state.get(SPOKEN) or [])
    refused = list(state.get(REFUSED) or [])
    if operator_wrote(record):
        return {OPEN: open_calls, SPOKEN: [call for call, _ in open_calls], REFUSED: []}
    open_calls = (open_calls + calls(record))[-OPEN_CALLS_KEPT:]
    for block in result_blocks(record):
        call = json_fields.text(block, protocol.TOOL_USE_ID)
        if call is None:
            continue
        made = next((sig for each, sig in open_calls if each == call), None)
        silent = made and is_rejection(block) and call not in spoken
        if silent and said_nothing(block) and made not in refused:
            refused.append(made)
        open_calls = [[each, sig] for each, sig in open_calls if each != call]
        spoken = [each for each in spoken if each != call]
    return {OPEN: open_calls, SPOKEN: spoken, REFUSED: refused}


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


def hold_state(transcript_path: str, *, adapters: Adapters) -> dict[str, Any]:
    from harness.hooks import transcript_fold

    return dict(
        transcript_fold.fold_lines(
            transcript_path,
            FOLD_KIND,
            initial,
            fold_line,
            transcript_fold.reader_digest(
                hold_state,
                fold_line,
                fold_record,
                operator_wrote,
                restarts,
                is_rejection,
                said_nothing,
                calls,
                goal_pin.block_text,
            ),
            folds=adapters,
            groups=tuple((needle,) for needle in NEEDLES),
            restart=transcript_fold.Restart(tuple((needle,) for needle in RESTART_NEEDLES), restarts),
        )
    )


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
