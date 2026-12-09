from typing import NoReturn

import pytest

from harness.shared import cli_paths
from tests.words import folder, word


class Confine:
    def __init__(self, refusal: str | None = None) -> None:
        self.refusal, self.asked = refusal, list[str]()
        self.resolved = folder(word())

    def __call__(self, value: str) -> str:
        self.asked.append(value)
        if self.refusal is not None:
            raise ValueError(self.refusal)
        return self.resolved


def refuse(message: str) -> NoReturn:
    raise LookupError(message)


def test_must_hand_back_the_confined_path() -> None:
    confine, value = Confine(), folder(word())
    assert (cli_paths.cli_path(value, confine=confine, refuse=refuse), confine.asked) == (confine.resolved, [value])


def test_must_hand_a_refused_path_to_the_refusal() -> None:
    confine = Confine(word())
    with pytest.raises(LookupError) as stop:
        cli_paths.cli_path(folder(word()), confine=confine, refuse=refuse)
    assert str(stop.value) == confine.refusal


def test_control_no_path_confines_nothing() -> None:
    confine = Confine()
    assert (cli_paths.cli_path(None, confine=confine, refuse=refuse), confine.asked) == (None, [])
