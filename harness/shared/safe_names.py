import re

from harness.shared import deferred_pattern

UNSAFE = deferred_pattern.deferred(lambda: re.compile(r"[^A-Za-z0-9._-]"))
SAFE_REPLACEMENT = "_"
UNKNOWN = "unknown"
SHORT_ID_LENGTH = 8


def safe_name(value: object) -> str:
    text = None if value is None else str(value)
    return UNSAFE.sub(SAFE_REPLACEMENT, text) if text is not None and text.strip() else UNKNOWN
