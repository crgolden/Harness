import os
import re
from collections.abc import Callable, Collection, Sequence
from typing import Any

from harness.hooks import parking_lot_fields
from harness.shared import artifact_db_calls, json_fields
from harness.shared import claude_code_protocol as protocol
from harness.transcripts import queries, store

type Record = dict[str, Any]
type Needles = Sequence[bytes | tuple[bytes, ...]]
type Step = Callable[[Record, Record], Record]
type RecordFold = Callable[[str, str, store.Query, Needles, Callable[[], Record], Step], Record]
type ResultReader = Callable[[str, Collection[str]], list[Record]]

REPORTS_KIND = "audit report publishes"
SEEN = "seen"
FIRST_PINS = "pins"
PUBLISHES = "publishes"
NONE_SEEN = 0
NEXT_RECORD = 1

AUDIT_STEMS = ("audit", "review", "measure", "assess")
RE_AUDIT_GOAL = re.compile(r"\b(?:" + "|".join(AUDIT_STEMS) + r")\w*", re.IGNORECASE)
QUOTE = b'"'
CANDIDATE_NEEDLES: Needles = (
    QUOTE + protocol.GOAL_STATUS.encode() + QUOTE,
    (QUOTE + protocol.TOOL_USE.encode() + QUOTE, QUOTE + protocol.ARTIFACT.encode() + QUOTE),
    (QUOTE + protocol.TOOL_USE.encode() + QUOTE, protocol.ARTIFACTS_SERVER_NEEDLE),
)
REPORT_LINES = store.Query(either=(queries.GOAL_STATUS, queries.ARTIFACT_CALLS))


def audit_goal(goal: str | None) -> bool:
    return bool(goal and RE_AUDIT_GOAL.search(goal))


def pinned_condition(record: Record) -> str | None:
    attachment = record.get(protocol.ATTACHMENT)
    condition = json_fields.text(attachment, protocol.GOAL_CONDITION)
    if (
        record.get(protocol.TYPE) != protocol.ATTACHMENT
        or not isinstance(attachment, dict)
        or attachment.get(protocol.TYPE) != protocol.GOAL_STATUS
        or condition is None
    ):
        return None
    return condition.strip()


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


def artifact_url(block: Record) -> Any:
    given = block.get(protocol.TOOL_INPUT_FIELD)
    return given.get(protocol.ARTIFACT_URL) if isinstance(given, dict) else None


def no_reports() -> Record:
    return {SEEN: NONE_SEEN, FIRST_PINS: {}, PUBLISHES: []}


def kept_reports(state: Record, record: Record) -> Record:
    seen = state[SEEN] + NEXT_RECORD
    condition = pinned_condition(record)
    pins = state[FIRST_PINS]
    if condition is not None and condition not in pins:
        pins = {**pins, condition: seen}
    found = [
        [seen, str(block.get(protocol.BLOCK_ID)), artifact_url(block)]
        for block in blocks(record)
        if report_publish(block, None)
    ]
    return {SEEN: seen, FIRST_PINS: pins, PUBLISHES: [*state[PUBLISHES], *found]}


def publishes_after_pin(state: Record, goal: str, parking_url: str | None) -> list[str]:
    pin = state[FIRST_PINS].get(goal.strip())
    if pin is None:
        return []
    return [
        block_id for seen, block_id, url in state[PUBLISHES] if seen > pin and not (parking_url and url == parking_url)
    ]


def landed(results: list[Record], publishes: Collection[str]) -> bool:
    return any(
        block.get(protocol.TYPE) == protocol.TOOL_RESULT
        and block.get(protocol.TOOL_USE_ID) in publishes
        and not block.get(protocol.IS_ERROR)
        for record in results
        for block in blocks(record)
    )


def published_report(
    transcript_path: str, goal: str, parking_url: str | None, *, fold: RecordFold, results: ResultReader
) -> bool:
    folded = fold(transcript_path, REPORTS_KIND, REPORT_LINES, CANDIDATE_NEEDLES, no_reports, kept_reports)
    publishes = publishes_after_pin(folded, goal, parking_url)
    return bool(publishes) and landed(results(transcript_path, publishes), publishes)
