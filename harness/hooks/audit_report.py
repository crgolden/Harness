import os
import re
from collections.abc import Callable, Collection, Sequence
from typing import Any

from harness.hooks import parking_lot_fields
from harness.shared import artifact_db_calls, json_fields
from harness.shared import claude_code_protocol as protocol

type Record = dict[str, Any]
type Needles = Sequence[bytes | tuple[bytes, ...]]
type RecordReader = Callable[[str, Needles], list[Record]]
type ResultReader = Callable[[str, Collection[str]], list[Record]]

AUDIT_STEMS = ("audit", "review", "measure", "assess")
RE_AUDIT_GOAL = re.compile(r"\b(?:" + "|".join(AUDIT_STEMS) + r")\w*", re.IGNORECASE)
QUOTE = b'"'
CANDIDATE_NEEDLES: Needles = (
    QUOTE + protocol.GOAL_STATUS.encode() + QUOTE,
    (QUOTE + protocol.TOOL_USE.encode() + QUOTE, QUOTE + protocol.ARTIFACT.encode() + QUOTE),
    (QUOTE + protocol.TOOL_USE.encode() + QUOTE, protocol.ARTIFACTS_SERVER_NEEDLE),
)


def audit_goal(goal: str | None) -> bool:
    return bool(goal and RE_AUDIT_GOAL.search(goal))


def goal_pinned(record: Record, goal: str) -> bool:
    attachment = record.get(protocol.ATTACHMENT)
    condition = json_fields.text(attachment, protocol.GOAL_CONDITION)
    return (
        record.get(protocol.TYPE) == protocol.ATTACHMENT
        and isinstance(attachment, dict)
        and attachment.get(protocol.TYPE) == protocol.GOAL_STATUS
        and condition is not None
        and condition.strip() == goal.strip()
    )


def report_publish(block: Record, parking_url: str | None) -> bool:
    given = block.get(protocol.TOOL_INPUT_FIELD)
    tool_input: Record = given if isinstance(given, dict) else {}
    page = json_fields.text(tool_input, protocol.FILE_PATH)
    return (
        block.get(protocol.TYPE) == protocol.TOOL_USE
        and block.get(protocol.TOOL_NAME_FIELD) == protocol.ARTIFACT
        and (tool_input.get(protocol.ACTION) or protocol.PUBLISH_ACTION) == protocol.PUBLISH_ACTION
        and not tool_input.get(protocol.ARTIFACT_ASSET)
        and bool(page or tool_input.get(protocol.ARTIFACT_TYPE_URL) or tool_input.get(protocol.CONTENT))
        and not (page and os.path.basename(page) == parking_lot_fields.PAGE_FILE)
        and not (parking_url and tool_input.get(protocol.ARTIFACT_URL) == parking_url)
    )


def blocks(record: Record) -> list[Record]:
    message = record.get(protocol.MESSAGE)
    content = message.get(protocol.CONTENT) if isinstance(message, dict) else None
    if not isinstance(content, list):
        return []
    return [artifact_db_calls.translated_part(block) for block in content if isinstance(block, dict)]


def publishes_after_pin(records: list[Record], goal: str, parking_url: str | None) -> list[str]:
    pinned, publishes = False, []
    for record in records:
        if not pinned:
            pinned = goal_pinned(record, goal)
            continue
        publishes += [
            str(block.get(protocol.BLOCK_ID)) for block in blocks(record) if report_publish(block, parking_url)
        ]
    return publishes


def landed(results: list[Record], publishes: Collection[str]) -> bool:
    return any(
        block.get(protocol.TYPE) == protocol.TOOL_RESULT
        and block.get(protocol.TOOL_USE_ID) in publishes
        and not block.get(protocol.IS_ERROR)
        for record in results
        for block in blocks(record)
    )


def published_report(
    transcript_path: str, goal: str, parking_url: str | None, *, records: RecordReader, results: ResultReader
) -> bool:
    publishes = publishes_after_pin(records(transcript_path, CANDIDATE_NEEDLES), goal, parking_url)
    return bool(publishes) and landed(results(transcript_path, publishes), publishes)
