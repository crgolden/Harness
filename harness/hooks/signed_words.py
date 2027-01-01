import base64
import json
from collections.abc import Mapping
from typing import Any

from harness.hooks import parking_lot_fields
from harness.shared import env_names, json_fields, rsa_pss

SIGNATURE = "signature"
SIGNED = "signed"
VALUE = "value"
KIND = "kind"
SESSION_ID = "sessionId"
TEXT = "text"
AT = "at"
ABOUT = "about"
ANSWER_KIND = "answer"
ASK_KIND = "ask"
PERMISSION_KIND = "permission"
PERMISSION = "permission"
DECIDED = "decided"
TOOL = "tool"
DETAIL = "detail"
ABOUT_FIELDS = (
    parking_lot_fields.QUESTION,
    parking_lot_fields.CONTEXT,
    parking_lot_fields.RECOMMENDATION,
    parking_lot_fields.OPTIONS,
)

type Doc = dict[str, Any]


def public_key(environ: Mapping[str, str]) -> int | None:
    held = environ.get(env_names.HARNESS_OPERATOR_PUBLIC_KEY)
    if not held:
        return None
    try:
        return int.from_bytes(base64.b64decode(held, validate=True))
    except ValueError:
        return None


def verified(signed: str, value: str, key: int) -> bool:
    try:
        return rsa_pss.verifies(signed.encode(), base64.b64decode(value, validate=True), key)
    except ValueError:
        return False


def words_of(row: Doc, kind: str, session_id: str, key: int | None) -> Doc | None:
    signature = row.get(SIGNATURE)
    signed, value = json_fields.text(signature, SIGNED), json_fields.text(signature, VALUE)
    if key is None or signed is None or value is None or not verified(signed, value, key):
        return None
    words: Doc = json.loads(signed)
    named = (words[KIND], words[SESSION_ID], words[parking_lot_fields.ROW_ID])
    return words if named == (kind, session_id, row.get(parking_lot_fields.ROW_ID)) else None


def decision(operator: Doc | None, session_id: str, request: Doc, key: int) -> str | None:
    asked = {TOOL: request[TOOL], DETAIL: request[DETAIL]}
    for row in json_fields.sequence(operator, DECIDED):
        if row.get(parking_lot_fields.ROW_ID) != request[parking_lot_fields.ROW_ID]:
            continue
        words = words_of(row, PERMISSION_KIND, session_id, key)
        if words is not None and words.get(PERMISSION) == asked:
            return str(words[TEXT])
    return None


def answers(operator: Doc | None, session_id: str, key: int | None) -> list[Doc]:
    found = (
        words_of(row, ANSWER_KIND, session_id, key)
        for row in json_fields.sequence(operator, parking_lot_fields.ANSWERED)
    )
    return [
        {
            parking_lot_fields.ROW_ID: words[parking_lot_fields.ROW_ID],
            **{name: words[ABOUT][name] for name in ABOUT_FIELDS},
            parking_lot_fields.ANSWER: words[TEXT],
            parking_lot_fields.ANSWERED_AT: words[AT],
        }
        for words in found
        if words is not None
    ]
