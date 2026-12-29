import annotationlib
from collections.abc import Callable
from typing import Any

WRAPPED = "__wrapped__"


def innermost(function: Callable[..., Any]) -> Any:
    found: Any = function
    while (held := getattr(found, WRAPPED, None)) is not None:
        found = held
    return found


def parameters(function: Callable[..., Any]) -> tuple[str, ...]:
    code = innermost(function).__code__
    names: tuple[str, ...] = code.co_varnames[: code.co_argcount + code.co_kwonlyargcount]
    return names


def keyword_only_naming(function: Callable[..., Any], kind: str) -> tuple[str, ...]:
    found = innermost(function)
    annotations = annotationlib.get_annotations(found, format=annotationlib.Format.STRING)
    keywords = parameters(found)[found.__code__.co_argcount :]
    return tuple(name for name in keywords if name in annotations and kind in annotations[name])
