from typing import Any

from harness.shared import claude_code_protocol, json_fields, plain_words

ABSORBED_MID_TURN = "absorbed_mid_turn"
REASON = "reason"
ABSORBED_NEEDLES = (b'"absorbed_mid_turn"',)
MID_TURN_PREFIX = "The user sent a new message while you were working:\n"
MID_TURN_SUFFIX = "\n\nThis is how Claude Code surfaces messages the user sends mid-turn"
MID_TURN_NEEDLES = (MID_TURN_PREFIX.strip().encode(),)
HARNESS_TAG = "<"


def absorbed_content(record: dict[str, Any]) -> str | None:
    if (
        record.get(claude_code_protocol.TYPE) != claude_code_protocol.QUEUE_OPERATION
        or record.get(claude_code_protocol.OPERATION) != claude_code_protocol.REMOVE
    ):
        return None
    content = record.get(claude_code_protocol.CONTENT)
    if record.get(REASON) != ABSORBED_MID_TURN or not isinstance(content, str):
        return None
    return content


def absorbed_text(record: dict[str, Any]) -> str | None:
    content = absorbed_content(record)
    return None if content is None or content.startswith(HARNESS_TAG) else content


def surfaced_texts(record: dict[str, Any]) -> list[str]:
    message = json_fields.mapping(record, claude_code_protocol.MESSAGE)
    content = message.get(claude_code_protocol.CONTENT)
    if message.get(claude_code_protocol.ROLE) != claude_code_protocol.USER or not isinstance(content, list):
        return []
    texts: list[str] = []
    for block in content:
        is_text = isinstance(block, dict) and block.get(claude_code_protocol.TYPE) == claude_code_protocol.TEXT
        text = block.get(claude_code_protocol.TEXT) if is_text else None
        if isinstance(text, str) and text.startswith(MID_TURN_PREFIX):
            said = plain_words.before(text.removeprefix(MID_TURN_PREFIX), MID_TURN_SUFFIX).strip()
            if said and not said.startswith(HARNESS_TAG):
                texts.append(said)
    return texts
