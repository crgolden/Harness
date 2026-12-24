import functools
from collections.abc import Callable
from typing import Any

QUALIFIED_JOIN = "."
BOUND_FUNCTION = "__func__"
MODULE_NAME = "__module__"
QUALIFIED_NAME = "__qualname__"


def judge_target(judge: Callable[..., Any]) -> Any:
    target: Any = judge
    while isinstance(target, functools.partial):
        target = target.func
    return getattr(target, BOUND_FUNCTION, target)


def judge_name(judge: Callable[..., Any]) -> str:
    target = judge_target(judge)
    module = getattr(target, MODULE_NAME, None) or type(target).__module__
    qualified = getattr(target, QUALIFIED_NAME, None) or type(target).__qualname__
    return module + QUALIFIED_JOIN + qualified
