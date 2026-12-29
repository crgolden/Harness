import copy
from typing import Any

from harness.hooks import declaration_fields
from harness.hooks import stop_check as check
from harness.shared import claude_temp, plain_words, text_lines
from harness.testing import generated
from tests import picks
from tests.hooks.stop_bench import FakeCadence, Raising, Recorder
from tests.transcripts import transcript_fixtures
from tests.words import folder, word


class RefusingSlot(FakeCadence):
    def gate_slot_holder(self, directory: str | None = None) -> object:
        raise RuntimeError(directory)


class Bench:
    def __init__(self) -> None:
        self.transcript = transcript_fixtures.placed(folder(word()), generated.session_id())
        self.cadence: Any = FakeCadence()
        self.declaration: Any = Recorder(None)
        self.errors: list[BaseException] = []

    @property
    def readings(self) -> check.Readings:
        return check.Readings(
            cadence_module=lambda: self.cadence,
            read_declaration=self.declaration,
            record=self.errors.append,
        )

    def read(self, slot: str | None = None) -> str:
        return check.wait_readings(self.transcript, slot, readings=self.readings)


def readings(unparked: str, slot: str) -> str:
    return check.READING_JOIN.join(
        (
            check.reading(check.UNPARKED_READING, unparked),
            check.reading(check.SLOT_READING, slot),
        )
    )


NONE_UNPARKED = str(check.NO_COUNT)


def standing(done: bool = False, **fields: str) -> dict[str, Any]:
    return {declaration_fields.ITEM: word(), declaration_fields.DONE: done, **fields}


def test_control_no_cadence_hook_reads_every_reading_as_an_error() -> None:
    bench = Bench()
    bench.cadence = None
    assert bench.read() == check.UNPARKED_ERROR_SLOT_ERROR


def test_must_record_a_cadence_load_that_raised_and_read_every_reading_as_an_error() -> None:
    bench, loader = Bench(), Raising()
    found = check.wait_readings(bench.transcript, readings=copy.replace(bench.readings, cadence_module=loader))
    assert (found, str(picks.first(bench.errors))) == (check.UNPARKED_ERROR_SLOT_ERROR, loader.message)


def test_must_read_nothing_unparked_and_no_slot_holder() -> None:
    assert Bench().read() == readings(NONE_UNPARKED, check.READING_NONE)


def test_must_count_only_the_standing_items_open_and_pending_nothing() -> None:
    bench = Bench()
    pending, unparked = {**standing(), declaration_fields.PENDING: word()}, [standing()]
    bench.declaration.answer = {declaration_fields.STANDING: [*unparked, pending, standing(done=True)]}
    assert bench.read() == readings(str(len(unparked)), check.READING_NONE)


def test_must_read_the_declaration_at_the_cadence_hook_path() -> None:
    bench = Bench()
    bench.read()
    assert bench.declaration.args == (bench.cadence.declaration,)


def test_must_record_a_declaration_read_that_raised_and_read_it_as_an_error() -> None:
    bench, raising = Bench(), Raising()
    found = check.wait_readings(bench.transcript, readings=copy.replace(bench.readings, read_declaration=raising))
    assert (found, str(picks.first(bench.errors))) == (
        readings(check.READING_ERROR, check.READING_NONE),
        raising.message,
    )


def test_must_name_the_slot_owner() -> None:
    bench, owner = Bench(), generated.session_id()
    bench.cadence.holder = {claude_temp.GATE_SLOT_OWNER: owner}
    assert bench.read() == readings(NONE_UNPARKED, owner)


def test_must_turn_a_run_of_line_breaks_and_joins_in_the_owner_into_one_space() -> None:
    bench, first, second = Bench(), word(), word()
    bench.cadence.holder = {claude_temp.GATE_SLOT_OWNER: first + check.READING_JOIN + text_lines.LINE_END + second}
    assert bench.read() == readings(NONE_UNPARKED, first + plain_words.SPACE + second)


def test_must_ask_the_slot_read_for_the_named_folder() -> None:
    bench, slot = Bench(), folder(word())
    bench.read(slot=slot)
    assert bench.cadence.slot_reads == [slot]


def test_must_record_a_slot_read_that_raised_and_read_it_as_an_error() -> None:
    bench = Bench()
    bench.cadence = RefusingSlot()
    found = bench.read()
    expected = readings(NONE_UNPARKED, check.READING_ERROR)
    assert (found, [type(error) for error in bench.errors]) == (expected, [RuntimeError])
