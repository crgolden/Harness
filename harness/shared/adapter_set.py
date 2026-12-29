import types
from collections.abc import Callable, Mapping
from typing import Any, NamedTuple

from harness.ports import ErrorRecorder


class Adapters(NamedTuple):
    files: Any
    git: Any
    run: Callable[..., Any]
    process_status: Callable[..., Any]
    load: Callable[[str, str], types.ModuleType]
    record: ErrorRecorder
    environ: Mapping[str, str]
    resolve: Callable[[str, None], list[Any]]
    pid: int
    stores: Any


def built[B](given: B | Adapters, build: Callable[[Adapters], B]) -> B:
    return build(given) if isinstance(given, Adapters) else given
