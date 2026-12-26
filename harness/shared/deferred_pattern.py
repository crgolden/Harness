import functools
import re
from collections.abc import Callable
from typing import Any, cast


class DeferredPattern:
    def __init__(self, build: Callable[[], Any]) -> None:
        self.build = build

    @functools.cached_property
    def compiled(self) -> Any:
        return self.build()

    def __getattr__(self, name: str) -> Any:
        return getattr(self.compiled, name)


def deferred[Text: (str, bytes)](text: Text, flags: int = 0) -> re.Pattern[Text]:
    return cast(re.Pattern[Text], DeferredPattern(lambda: re.compile(text, flags)))
