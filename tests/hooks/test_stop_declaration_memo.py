import dataclasses
from typing import Any

from harness.hooks import stop_check as check
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.transcripts import transcript_fixtures
from tests.words import word


@dataclasses.dataclass
class Cadence:
    problem: tuple[str, str] | None = None
    calls: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    declaration: str = dataclasses.field(default_factory=word)

    def work_product_path(self, transcript: handle.Session) -> str:
        return self.declaration

    def work_product_problem(
        self, transcript: handle.Session, workspace: str, **options: Any
    ) -> tuple[str, str] | None:
        self.calls.append(dict(transcript=transcript, workspace=workspace, **options))
        return self.problem


@dataclasses.dataclass
class Stamps:
    values: dict[object, object] = dataclasses.field(default_factory=dict)
    raises: bool = False

    def __call__(self, key: object) -> object:
        if self.raises:
            raise OSError(word())
        return self.values.setdefault(key, generated.number())

    def declaration(self) -> check.DeclarationStamps:
        return check.DeclarationStamps(transcript=self, file=self)


def transcript() -> handle.Session:
    return transcript_fixtures.placed(word())


OPTION_SETS: tuple[dict[str, bool], ...] = (dict(), dict(allow_open=True), dict(allow_pending_approval=True))


def judged_again(cadence: Cadence, opened: handle.Session, stamps: Stamps, changed: bool = False) -> bool:
    workspace = word()
    check.declaration_problem(cadence, opened, workspace, stamp=stamps.declaration())
    if changed and opened:
        stamps.values[opened] = generated.number() + generated.number()
    check.declaration_problem(cadence, opened, workspace, stamp=stamps.declaration())
    _, *again = cadence.calls
    return bool(again)


def judged_with_each_option(cadence: Cadence) -> int:
    opened, workspace, stamps = transcript(), word(), Stamps()
    for options in OPTION_SETS:
        check.declaration_problem(cadence, opened, workspace, stamp=stamps.declaration(), **options)
    return len(cadence.calls)


def asked_pending(cadence: Cadence) -> list[bool]:
    return [check.ALLOW_PENDING_APPROVAL in call for call in cadence.calls]


def test_must_judge_an_unchanged_declaration_once() -> None:
    cadence, stamps, opened, workspace = Cadence((word(), word())), Stamps(), transcript(), word()
    first = check.declaration_problem(cadence, opened, workspace, stamp=stamps.declaration())
    second = check.declaration_problem(cadence, opened, workspace, stamp=stamps.declaration())
    assert (first, second, cadence.calls) == (cadence.problem, cadence.problem, [picks.first(cadence.calls)])


def test_must_judge_again_once_the_transcript_changes() -> None:
    assert judged_again(Cadence(), transcript(), Stamps(), changed=True)


def test_must_judge_every_time_when_no_stamp_can_be_read() -> None:
    assert judged_again(Cadence(), transcript(), Stamps(raises=True))


def test_must_keep_each_option_apart_in_the_memo() -> None:
    assert judged_with_each_option(Cadence()) == len(OPTION_SETS)


def test_must_hand_the_judge_the_pending_approval_only_when_asked() -> None:
    cadence, opened, workspace = Cadence(), transcript(), word()
    check.declaration_problem(cadence, opened, workspace, stamp=Stamps().declaration())
    check.declaration_problem(cadence, opened, workspace, allow_pending_approval=True, stamp=Stamps().declaration())
    assert asked_pending(cadence) == [False, True]


def test_must_judge_a_stop_with_no_transcript_every_time() -> None:
    assert judged_again(Cadence(), handle.EMPTY, Stamps())
