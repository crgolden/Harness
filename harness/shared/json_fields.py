from typing import Any

SCHEMA_KEY = "$schema"

COMPACT_SEPARATORS = (",", ":")


def mapping(record: object, key: str) -> dict[str, Any]:
    value = record.get(key) if isinstance(record, dict) else None
    return value if isinstance(value, dict) else {}


def sequence(record: object, key: str) -> list[Any]:
    value = record.get(key) if isinstance(record, dict) else None
    return value if isinstance(value, list) else []


def text(record: object, key: str) -> str | None:
    value = record.get(key) if isinstance(record, dict) else None
    return value if isinstance(value, str) else None


def same_text(record: object, key: str, wanted: str | None) -> bool:
    value = text(record, key)
    return value is not None and wanted is not None and value.lower() == wanted.lower()
