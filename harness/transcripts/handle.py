import os
from collections.abc import Mapping
from typing import Any

_TRANSCRIPT_PATH = "transcript_path"


class Session:
    _path: str | None

    def __init__(self, path: str | None) -> None:
        self._path = path

    def __eq__(self, other: object) -> bool:
        return isinstance(other, Session) and self._path == other._path

    def __hash__(self) -> int:
        return hash(self._path)

    def __bool__(self) -> bool:
        return bool(self._path)


EMPTY = Session(None)


def named(path: str | None) -> Session:
    return Session(os.path.normpath(path)) if path else EMPTY


def of(payload: Mapping[str, object]) -> Session:
    found = payload.get(_TRANSCRIPT_PATH)
    return named(found) if isinstance(found, str) else EMPTY


def split(payload: Mapping[str, Any]) -> tuple[Session, dict[str, Any]]:
    return of(payload), {key: value for key, value in payload.items() if key != _TRANSCRIPT_PATH}
