import json
from typing import Any

from harness.hooks import card_owed, gate_handover
from harness.shared import claude_code_protocol as protocol
from harness.shared import gate_status, json_fields, plain_words, tool_work
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

RECIPIENT = "to"
DELIVERED = "success"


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
    return delivered, plain_words.SPACE.join(parts) if parts else None


def record_told(payload: dict[str, Any], transcript: handle.Session, cards: card_owed.Cards) -> None:
    session_id = payload.get(protocol.SESSION_ID)
    delivered, target = sent_to(payload)
    if not isinstance(session_id, str) or not transcript or not delivered or not target:
        return
    newest = card_owed.newest_own_verdict(session_id, cards)
    if newest is not None:
        completed = str(newest.get(gate_status.COMPLETEDAT))
        card_owed.stamp_told(session_id, target, transcript, completed, cards)


def record_handover(payload: dict[str, Any], transcript: handle.Session, cards: card_owed.Cards) -> None:
    delivered, target = sent_to(payload)
    registry = session.registry_folder(transcript) if transcript else None
    if delivered and target is not None:
        gate_handover.mark_delivered(cards.gate_slot_root, target, registry, cards.files)


def record(payload: dict[str, Any], transcript: handle.Session, *, cards: card_owed.Cards | Adapters) -> None:
    tool = payload.get(protocol.TOOL_NAME)
    if tool not in (protocol.SEND_MESSAGE, *tool_work.SHELL_TOOLS):
        return
    cards = built(cards, card_owed.process_cards)
    if tool in tool_work.SHELL_TOOLS:
        card_owed.record_launch(payload, cards)
        return
    record_handover(payload, transcript, cards)
    record_told(payload, transcript, cards)
