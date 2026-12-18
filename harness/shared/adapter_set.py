import dataclasses
import types
from collections.abc import Callable, Mapping
from typing import Any

from harness.ports import ErrorRecorder


@dataclasses.dataclass(frozen=True)
class Adapters:
    files: Any
    git: Any
    run: Callable[..., Any]
    process_status: Callable[..., Any]
    load: Callable[[str, str], types.ModuleType]
    record: ErrorRecorder
    environ: Mapping[str, str]
    resolve: Callable[[str, None], list[Any]]
    pid: int
    module_digest: Callable[[str], str]


def built[B](given: B | Adapters, build: Callable[[Adapters], B]) -> B:
    return build(given) if isinstance(given, Adapters) else given
