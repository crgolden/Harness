import re
from collections.abc import Callable
from typing import Any

import pytest

from harness.hooks import declaration_fields
from harness.hooks import stop_check as check
from harness.shared import exit_codes, plain_words
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeRun, bound, fake_adapters
from tests.hooks.stop_bench import FakeCadence, Recorder
from tests.transcripts import transcript_fixtures
from tests.words import folder, line, phrase, word


class Cadence(FakeCadence):
    def __init__(self) -> None:
        super().__init__()
        self.said = [phrase(declaration_fields.ACCEPTANCE_APPROVAL_MIN_WORDS)]
        self.texts_read: list[tuple[handle.Session, float | None, str]] = []
        self.approves = True
        self.judged: list[tuple[str, list[str]]] = []

    def said_since(self, transcript: handle.Session, since: float | None, key: str) -> list[str]:
        self.texts_read.append((transcript, since, key))
        return self.said

    def operator_approved(self, approval: str, said: Callable[[str], list[str]]) -> bool:
        self.judged.append((approval, said(approval)))
        return self.approves


class Unreadable:
    def __init__(self, error: type[Exception]) -> None:
        self.error = error

    def __call__(self, path: str) -> Any:
        raise self.error(path)


class Bench:
    def __init__(self) -> None:
        self.transcript = transcript_fixtures.placed(folder(word()), generated.session_id())
        self.cadence: Any = Cadence()
        self.said_since = self.cadence.said_since
        self.declaration: Any = Recorder({})
        self.expected = word()
        self.runner: Any = Recorder(FakeRun(exit_codes.SUCCEEDED, line(word(), self.expected)))

    @property
    def acceptance(self) -> check.Acceptance:
        return check.Acceptance(
            cadence_module=lambda: self.cadence,
            declaration_data=self.declaration,
            said_since=self.said_since,
            run=self.runner,
        )

    def declare(self, *checks: object) -> None:
        self.declaration.answer = {declaration_fields.ACCEPTANCE: list(checks)}

    def entry(self, **changes: object) -> dict[str, Any]:
        declared: dict[str, Any] = {
            declaration_fields.CHECK: word(),
            declaration_fields.EVENT_COMMAND: [word(), word()],
            declaration_fields.EXPECT: self.expected,
            declaration_fields.APPROVAL: picks.first(self.cadence.said),
        }
        declared.update(changes)
        return declared

    def judge(self, runner: Any = None) -> str | None:
        return check.acceptance_problem(self.transcript, runner, acceptance=self.acceptance)


def test_must_build_the_live_bundle_from_the_module_readers() -> None:
    adapters = fake_adapters()
    reads = check.process_acceptance(adapters)
    loader, said = reads.cadence_module, reads.said_since
    assert [*bound(loader), *bound(reads.declaration_data), reads.run, *bound(said)] == [
        check.cadence_module,
        dict(adapters=adapters),
        check.declaration_data,
        dict(adapters=adapters),
        adapters.run,
        check.said_since,
        dict(adapters=adapters),
    ]


def test_control_no_transcript_owes_nothing_and_loads_no_cadence() -> None:
    bench = Bench()
    found = check.acceptance_problem(handle.EMPTY, acceptance=bench.acceptance)
    assert (found, bench.declaration.asked) == (None, False)


def test_control_no_cadence_hook_owes_nothing() -> None:
    bench = Bench()
    bench.cadence = None
    assert (bench.judge(), bench.declaration.asked) == (None, False)


def test_must_read_the_declaration_at_the_cadence_hook_path() -> None:
    bench = Bench()
    bench.judge()
    assert bench.declaration.args == (bench.cadence.declaration,)


def test_control_a_declaration_with_no_acceptance_list_runs_nothing() -> None:
    bench = Bench()
    assert (bench.judge(), bench.runner.asked) == (None, False)


def test_control_an_unreadable_declaration_owes_nothing() -> None:
    bench = Bench()
    bench.declaration = Unreadable(OSError)
    assert bench.judge() is None


def test_control_an_unparsable_declaration_owes_nothing() -> None:
    bench = Bench()
    bench.declaration = Unreadable(ValueError)
    assert bench.judge() is None


def test_control_a_declaration_that_is_no_mapping_owes_nothing() -> None:
    bench = Bench()
    bench.declaration.answer = [word()]
    assert bench.judge() is None


def test_must_refuse_an_acceptance_that_is_no_list() -> None:
    bench = Bench()
    bench.declaration.answer = {declaration_fields.ACCEPTANCE: word()}
    assert bench.judge() == check.said(check.ACCEPTANCE_NOT_A_LIST, count=check.ACCEPTANCE_MAX_CHECKS)


def test_must_refuse_checks_past_the_cap() -> None:
    bench = Bench()
    bench.declare(*([bench.entry()] * (check.ACCEPTANCE_MAX_CHECKS + generated.count())))
    assert bench.judge() == check.said(check.ACCEPTANCE_NOT_A_LIST, count=check.ACCEPTANCE_MAX_CHECKS)


def test_control_exactly_the_cap_of_passing_checks_owes_nothing() -> None:
    bench = Bench()
    bench.declare(*([bench.entry()] * check.ACCEPTANCE_MAX_CHECKS))
    assert (bench.judge(), len(bench.runner.calls)) == (None, check.ACCEPTANCE_MAX_CHECKS)


def test_must_refuse_an_entry_that_is_no_mapping() -> None:
    bench = Bench()
    bench.declare(word())
    assert bench.judge() == check.said(check.ACCEPTANCE_INCOMPLETE)


def test_must_refuse_an_entry_with_no_check_text() -> None:
    bench = Bench()
    bench.declare(bench.entry(**{declaration_fields.CHECK: None}))
    assert bench.judge() == check.said(check.ACCEPTANCE_INCOMPLETE)


def test_must_refuse_an_entry_whose_check_text_is_blank() -> None:
    bench = Bench()
    bench.declare(bench.entry(**{declaration_fields.CHECK: plain_words.SPACE}))
    assert bench.judge() == check.said(check.ACCEPTANCE_INCOMPLETE)


def test_must_refuse_an_entry_whose_pattern_is_blank() -> None:
    bench = Bench()
    bench.declare(bench.entry(**{declaration_fields.EXPECT: plain_words.SPACE}))
    assert bench.judge() == check.said(check.ACCEPTANCE_INCOMPLETE)


def test_must_refuse_an_entry_whose_command_is_no_list() -> None:
    bench = Bench()
    bench.declare(bench.entry(**{declaration_fields.EVENT_COMMAND: word()}))
    assert bench.judge() == check.said(check.ACCEPTANCE_INCOMPLETE)


def test_must_refuse_an_entry_whose_command_is_empty() -> None:
    bench = Bench()
    bench.declare(bench.entry(**{declaration_fields.EVENT_COMMAND: []}))
    assert bench.judge() == check.said(check.ACCEPTANCE_INCOMPLETE)


def test_must_refuse_an_entry_whose_command_holds_no_string() -> None:
    bench = Bench()
    bench.declare(bench.entry(**{declaration_fields.EVENT_COMMAND: [word(), generated.number()]}))
    assert bench.judge() == check.said(check.ACCEPTANCE_INCOMPLETE)


def test_must_refuse_an_approval_that_is_no_text() -> None:
    bench = Bench()
    entry = bench.entry(**{declaration_fields.APPROVAL: None})
    bench.declare(entry)
    assert bench.judge() == check.said(
        check.ACCEPTANCE_UNQUOTED,
        check=entry[declaration_fields.CHECK],
        count=declaration_fields.ACCEPTANCE_APPROVAL_MIN_WORDS,
    )


def test_must_refuse_an_approval_short_of_the_floor_without_asking_the_operator_judge() -> None:
    bench = Bench()
    short = generated.positive_below(declaration_fields.ACCEPTANCE_APPROVAL_MIN_WORDS)
    entry = bench.entry(**{declaration_fields.APPROVAL: phrase(short)})
    bench.declare(entry)
    found = bench.judge()
    expected = check.said(
        check.ACCEPTANCE_UNQUOTED,
        check=entry[declaration_fields.CHECK],
        count=declaration_fields.ACCEPTANCE_APPROVAL_MIN_WORDS,
    )
    assert (found, bench.cadence.judged) == (expected, [])


def test_must_refuse_an_approval_the_operator_never_wrote() -> None:
    bench = Bench()
    bench.cadence.approves = False
    entry = bench.entry()
    bench.declare(entry)
    assert bench.judge() == check.said(
        check.ACCEPTANCE_UNQUOTED,
        check=entry[declaration_fields.CHECK],
        count=declaration_fields.ACCEPTANCE_APPROVAL_MIN_WORDS,
    )


def test_must_hand_the_operator_judge_the_approval_and_the_operator_texts() -> None:
    bench = Bench()
    entry = bench.entry()
    bench.declare(entry)
    bench.judge()
    assert bench.cadence.judged == [(entry[declaration_fields.APPROVAL], bench.cadence.said)]


def test_must_read_the_operator_texts_once_for_every_approval() -> None:
    bench = Bench()
    entry = bench.entry()
    bench.declare(entry, bench.entry())
    bench.judge()
    assert bench.cadence.texts_read == [(bench.transcript, None, entry[declaration_fields.APPROVAL])]


@pytest.mark.parametrize("member", ["(", "[", "*"])
def test_must_refuse_a_pattern_that_does_not_compile(member: str) -> None:
    bench = Bench()
    pattern = member
    entry = bench.entry(**{declaration_fields.EXPECT: pattern})
    bench.declare(entry)
    with pytest.raises(re.error) as refused:
        re.compile(pattern)
    assert bench.judge() == check.said(
        check.ACCEPTANCE_BAD_PATTERN, check=entry[declaration_fields.CHECK], error=refused.value
    )


def test_must_run_the_declared_command_to_its_end_with_no_timeout() -> None:
    bench = Bench()
    entry = bench.entry()
    bench.declare(entry)
    bench.judge()
    assert (bench.runner.args, bench.runner.kwargs) == ((entry[declaration_fields.EVENT_COMMAND],), {})


def test_must_refuse_a_check_that_could_not_start_naming_its_error() -> None:
    bench = Bench()
    stderr = word()
    bench.runner.answer = FakeRun(None, None, stderr)
    entry = bench.entry()
    bench.declare(entry)
    assert bench.judge() == check.said(check.ACCEPTANCE_NOT_RUN, check=entry[declaration_fields.CHECK], stderr=stderr)


def test_must_refuse_a_check_that_exited_non_zero() -> None:
    bench = Bench()
    bench.runner.answer = FakeRun(exit_codes.FAILED, bench.expected)
    entry = bench.entry()
    bench.declare(entry)
    assert bench.judge() == check.said(
        check.ACCEPTANCE_EXITED, check=entry[declaration_fields.CHECK], code=exit_codes.FAILED
    )


def test_must_refuse_output_that_does_not_match() -> None:
    bench = Bench()
    bench.runner.answer = FakeRun(exit_codes.SUCCEEDED, word())
    entry = bench.entry()
    bench.declare(entry)
    assert bench.judge() == check.said(
        check.ACCEPTANCE_NO_MATCH, check=entry[declaration_fields.CHECK], expect=bench.expected
    )


def test_control_output_the_pattern_matches_owes_nothing() -> None:
    bench = Bench()
    bench.declare(bench.entry())
    assert bench.judge() is None


def test_must_run_a_handed_runner_in_place_of_the_bundle_s() -> None:
    bench = Bench()
    handed = Recorder(FakeRun(exit_codes.SUCCEEDED, bench.expected))
    bench.declare(bench.entry())
    bench.judge(handed)
    assert (handed.calls, bench.runner.asked) == ([handed.last_call], False)


def test_must_return_the_first_failing_check_and_run_none_after_it() -> None:
    bench = Bench()
    bench.runner.answer = FakeRun(exit_codes.FAILED, bench.expected)
    first = bench.entry()
    bench.declare(first, bench.entry())
    found = bench.judge()
    expected = check.said(check.ACCEPTANCE_EXITED, check=first[declaration_fields.CHECK], code=exit_codes.FAILED)
    assert (found, bench.runner.calls) == (expected, [bench.runner.last_call])
