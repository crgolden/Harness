import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from harness.hooks import parking_lot_fields
from harness.shared import claude_code_protocol as protocol
from harness.shared import json_fields
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

AUDIT_STEMS = ("audit", "review", "measure", "assess")
RE_AUDIT_GOAL = re.compile(r"\b(?:" + "|".join(AUDIT_STEMS) + r")\w*", re.IGNORECASE)
ARTIFACT_TOOLS = (protocol.ARTIFACT,)


@dataclass(frozen=True)
class Reports:
    first_pin: Callable[[handle.Session, str], session.TranscriptOrder | None]
    publishes: Callable[[handle.Session, session.TranscriptOrder], list[session.ToolCall]]


def audit_goal(goal: str | None) -> bool:
    return bool(goal and RE_AUDIT_GOAL.search(goal))


def publishing(tool_input: Mapping[str, Any]) -> bool:
    return (
        tool_input.get(protocol.ACTION) or protocol.PUBLISH_ACTION
    ) == protocol.PUBLISH_ACTION and not tool_input.get(protocol.ARTIFACT_ASSET)


def report_publish(tool_input: Mapping[str, Any], parking_url: str | None) -> bool:
    page = json_fields.text(tool_input, protocol.FILE_PATH)
    return (
        publishing(tool_input)
        and bool(page or tool_input.get(protocol.ARTIFACT_TYPE_URL) or tool_input.get(protocol.CONTENT))
        and not (page and os.path.basename(page) == parking_lot_fields.PAGE_FILE)
        and not (parking_url and tool_input.get(protocol.ARTIFACT_URL) == parking_url)
    )


def inline_publish(_name: str, given: Mapping[str, Any]) -> bool:
    return (
        publishing(given)
        and json_fields.text(given, protocol.FILE_PATH) is None
        and not given.get(protocol.ARTIFACT_TYPE_URL)
    )


def process_reports(adapters: Adapters) -> Reports:
    def first_pin(transcript: handle.Session, goal: str) -> session.TranscriptOrder | None:
        return session.known(session.first_goal_pin(transcript, goal, transcripts=adapters))

    def publishes(transcript: handle.Session, pin: session.TranscriptOrder) -> list[session.ToolCall]:
        window = session.CallsAfter(pin)
        return session.known(
            session.tool_calls(transcript, ARTIFACT_TOOLS, window, transcripts=adapters, whole=inline_publish)
        )

    return Reports(first_pin, publishes)


def published_report(
    transcript: handle.Session, goal: str, parking_url: str | None, *, reports: Reports | Adapters
) -> bool:
    reads = built(reports, process_reports)
    pin = reads.first_pin(transcript, goal)
    if pin is None:
        return False
    return any(
        report_publish(call.input, parking_url) and call.result is not None and not call.result.is_error
        for call in reads.publishes(transcript, pin)
    )
