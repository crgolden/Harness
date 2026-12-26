import functools
import re
from collections.abc import Callable
from typing import Any, cast


class DeferredPattern:
    def __init__(self, build: Callable[[], re.Pattern[str]]) -> None:
        self.build = build

    @functools.cached_property
    def compiled(self) -> re.Pattern[str]:
        return self.build()

    def __getattr__(self, name: str) -> Any:
        return getattr(self.compiled, name)


def deferred(build: Callable[[], re.Pattern[str]]) -> re.Pattern[str]:
    return cast(re.Pattern[str], DeferredPattern(build))
