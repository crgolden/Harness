import dataclasses
import os
from collections.abc import Mapping
from typing import Any

_TRANSCRIPT_PATH = "transcript_path"


@dataclasses.dataclass(frozen=True)
class Session:
    _path: str | None = dataclasses.field(repr=False)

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
