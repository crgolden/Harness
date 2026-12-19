import json
from typing import Any

from harness.hooks import card_owed, gate_handover, parking_lot_commits, parking_lot_fields
from harness.shared import artifact_db_calls, gate_status, json_fields
from harness.shared import claude_code_protocol as protocol
from harness.shared.adapter_set import Adapters, built

WRITE_OPS = (protocol.ARTIFACT_SET, protocol.ARTIFACT_UPDATE)
SHELL_TOOLS = (protocol.POWERSHELL, protocol.BASH)
RECIPIENT = "to"
DELIVERED = "success"
WHERE_JOIN = " "


def delivery(response: object) -> tuple[bool, str | None]:
    if isinstance(response, str):
        try:
            response = json.loads(response)
        except ValueError:
            return False, None
    if not isinstance(response, dict):
        return False, None
    return response.get(DELIVERED) is True, json_fields.text(response, protocol.MESSAGE)


def sent_to(payload: dict[str, Any]) -> tuple[bool, str | None]:
    delivered, where = delivery(payload.get(protocol.TOOL_RESPONSE))
    recipient = json_fields.text(json_fields.mapping(payload, protocol.TOOL_INPUT), RECIPIENT)
    parts = [part for part in (recipient, where) if part]
    return delivered, WHERE_JOIN.join(parts) if parts else None


def record_told(payload: dict[str, Any], cards: card_owed.Cards) -> None:
    session_id = payload.get(protocol.SESSION_ID)
    transcript_path = payload.get(protocol.TRANSCRIPT_PATH)
    delivered, target = sent_to(payload)
    if not isinstance(session_id, str) or not isinstance(transcript_path, str) or not delivered or not target:
        return
    newest = card_owed.newest_own_verdict(session_id, cards)
    if newest is not None:
        completed = str(newest.get(gate_status.COMPLETEDAT))
        card_owed.stamp_told(session_id, target, transcript_path, completed, cards)


def writes(tool_input: dict[str, Any]) -> list[dict[str, Any]]:
    if tool_input.get(protocol.ACTION) == protocol.ARTIFACT_BATCH:
        entries = tool_input.get(protocol.WRITES)
        return [entry for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []
    return [{protocol.WRITE_OP: tool_input.get(protocol.ACTION), **tool_input}]


def record_handover(payload: dict[str, Any], cards: card_owed.Cards) -> None:
    delivered, target = sent_to(payload)
    transcript_path = payload.get(protocol.TRANSCRIPT_PATH)
    registry = (
        card_owed.registry_folder(transcript_path) if isinstance(transcript_path, str) and transcript_path else None
    )
    if delivered and target is not None:
        gate_handover.mark_delivered(cards.gate_slot_root, target, registry, cards.files)


def record_published(payload: dict[str, Any], cards: card_owed.Cards) -> None:
    session_id = payload.get(protocol.SESSION_ID)
    if not isinstance(session_id, str) or not session_id:
        return
    if not artifact_db_calls.committed(payload.get(protocol.TOOL_RESPONSE)):
        return
    for entry in writes(json_fields.mapping(payload, protocol.TOOL_INPUT)):
        data = entry.get(protocol.DOCUMENT_DATA)
        key = json_fields.text(entry, protocol.DOC_ID)
        if (
            entry.get(protocol.WRITE_OP) in WRITE_OPS
            and entry.get(protocol.COLLECTION) == parking_lot_fields.COMMITS
            and isinstance(data, dict)
            and key
        ):
            card_owed.stamp_published(session_id, key, data.get(parking_lot_commits.WRITTEN_AT), cards)


def record(payload: dict[str, Any], *, cards: card_owed.Cards | Adapters) -> None:
    tool = payload.get(protocol.TOOL_NAME)
    if tool not in (protocol.SEND_MESSAGE, protocol.ARTIFACT_DATA, *SHELL_TOOLS):
        return
    cards = built(cards, card_owed.process_cards)
    if tool in SHELL_TOOLS:
        card_owed.record_launch(payload, cards)
        return
    if tool == protocol.SEND_MESSAGE:
        record_handover(payload, cards)
        record_told(payload, cards)
        return
    record_published(payload, cards)
