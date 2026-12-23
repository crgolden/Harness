from collections.abc import Callable
from typing import NoReturn, overload

USAGE_EXIT = 2
TRANSCRIPT_FLAG = "--transcript"

type Confine = Callable[[str], str]
type Refuse = Callable[[str], NoReturn]


@overload
def cli_path(value: str, *, confine: Confine, refuse: Refuse) -> str: ...


@overload
def cli_path(value: None, *, confine: Confine, refuse: Refuse) -> None: ...


def cli_path(value: str | None, *, confine: Confine, refuse: Refuse) -> str | None:
    if value is None:
        return None
    try:
        return confine(value)
    except ValueError as refusal:
        refuse(str(refusal))
