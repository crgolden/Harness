import dataclasses
import os
from typing import Any

from harness.hooks import stop_check as gate
from harness.testing import generated
from tests import picks
from tests.words import word


@dataclasses.dataclass
class Cadence:
    problem: tuple[str, str] | None = None
    calls: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    suffix: str = dataclasses.field(default_factory=word)

    def work_product_path(self, transcript_path: str) -> str:
        return transcript_path + self.suffix

    def work_product_problem(self, transcript_path: str, workspace: str, **options: Any) -> tuple[str, str] | None:
        self.calls.append(dict(transcript=transcript_path, workspace=workspace, **options))
        return self.problem


@dataclasses.dataclass
class Stamps:
    values: dict[str, object] = dataclasses.field(default_factory=dict)
    raises: bool = False

    def __call__(self, path: str) -> object:
        if self.raises:
            raise OSError(path)
        return self.values.setdefault(path, generated.number())


def transcript() -> str:
    return os.path.join(word(), word())


OPTION_SETS: tuple[dict[str, bool], ...] = (dict(), dict(allow_open=True), dict(allow_pending_approval=True))


def judged_again(cadence: Cadence, path: str | None, stamps: Stamps, changed: bool = False) -> bool:
    workspace = word()
    gate.declaration_problem(cadence, path, workspace, stamp=stamps)
    if changed and path is not None:
        stamps.values[path] = generated.number() + generated.number()
    gate.declaration_problem(cadence, path, workspace, stamp=stamps)
    _, *again = cadence.calls
    return bool(again)


def judged_with_each_option(cadence: Cadence) -> int:
    path, workspace, stamps = transcript(), word(), Stamps()
    for options in OPTION_SETS:
        gate.declaration_problem(cadence, path, workspace, stamp=stamps, **options)
    return len(cadence.calls)


def asked_pending(cadence: Cadence) -> list[bool]:
    return [gate.ALLOW_PENDING_APPROVAL in call for call in cadence.calls]


def test_must_judge_an_unchanged_declaration_once() -> None:
    cadence, stamps, path, workspace = Cadence((word(), word())), Stamps(), transcript(), word()
    first = gate.declaration_problem(cadence, path, workspace, stamp=stamps)
    second = gate.declaration_problem(cadence, path, workspace, stamp=stamps)
    assert (first, second, cadence.calls) == (cadence.problem, cadence.problem, [picks.first(cadence.calls)])


def test_must_judge_again_once_the_transcript_changes() -> None:
    assert judged_again(Cadence(), transcript(), Stamps(), changed=True)


def test_must_judge_every_time_when_no_stamp_can_be_read() -> None:
    assert judged_again(Cadence(), transcript(), Stamps(raises=True))


def test_must_keep_each_option_apart_in_the_memo() -> None:
    assert judged_with_each_option(Cadence()) == len(OPTION_SETS)


def test_must_hand_the_judge_the_pending_approval_only_when_asked() -> None:
    cadence, path, workspace = Cadence(), transcript(), word()
    gate.declaration_problem(cadence, path, workspace, stamp=Stamps())
    gate.declaration_problem(cadence, path, workspace, allow_pending_approval=True, stamp=Stamps())
    assert asked_pending(cadence) == [False, True]


def test_must_judge_a_stop_with_no_transcript_every_time() -> None:
    assert judged_again(Cadence(), None, Stamps())
