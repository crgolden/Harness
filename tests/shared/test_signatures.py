import functools
import inspect
from collections.abc import Callable
from typing import Any

from harness.shared import signatures


class Wanted:
    pass


class Other:
    pass


def plain(place: Wanted, *, named: Wanted, joined: Other | Wanted, other: Other, bare: Any = None) -> None:
    del place, named, joined, other, bare


def wrapped(function: Callable[..., None]) -> Callable[..., None]:
    @functools.wraps(function)
    def run(*args: Any, **kwargs: Any) -> None:
        function(*args, **kwargs)

    return run


PARAMETERS = tuple(inspect.signature(plain).parameters)
_, *KEYWORDS = PARAMETERS
NAMED = tuple(name for name in KEYWORDS if plain.__annotations__[name] in (Wanted, Other | Wanted))


def test_must_name_every_parameter_and_no_local() -> None:
    assert signatures.parameters(plain) == PARAMETERS


def test_must_read_a_wrapped_function_s_own_parameters() -> None:
    assert signatures.parameters(wrapped(wrapped(plain))) == PARAMETERS


def test_must_name_the_keyword_only_parameters_of_the_kind_alone() -> None:
    assert NAMED
    assert signatures.keyword_only_naming(plain, Wanted.__name__) == NAMED


def test_must_name_a_wrapped_function_s_parameters_of_the_kind() -> None:
    assert NAMED
    assert signatures.keyword_only_naming(wrapped(plain), Wanted.__name__) == NAMED


def test_control_a_function_with_no_parameter_names_none() -> None:
    assert signatures.keyword_only_naming(lambda: None, Wanted.__name__) == ()
