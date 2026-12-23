import dataclasses
from typing import Any

from harness.hooks import declaration_fields
from harness.hooks import stop_check as gate
from harness.shared import claude_temp, plain_words, text_lines
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.hooks.stop_bench import FakeCadence, Raising, Recorder
from tests.transcripts import transcript_fixtures
from tests.words import folder, word


class Cadence(FakeCadence):
    def __init__(self, live: object = None, holder: object = None) -> None:
        super().__init__(live, holder)
        self.peer_reads: list[tuple[handle.Session, str | None]] = []

    def live_peer_gate(self, transcript: handle.Session, temp_root: str | None = None) -> object:
        self.peer_reads.append((transcript, temp_root))
        return self.live


class RefusingSlot(Cadence):
    def gate_slot_holder(self, directory: str | None = None) -> object:
        raise RuntimeError(directory)


class RefusingPeer(Cadence):
    def live_peer_gate(self, transcript: handle.Session, temp_root: str | None = None) -> object:
        raise RuntimeError(transcript)


class Bench:
    def __init__(self) -> None:
        self.transcript = transcript_fixtures.placed(folder(word()), generated.session_id())
        self.cadence: Any = Cadence()
        self.declaration: Any = Recorder(None)
        self.errors: list[BaseException] = []

    @property
    def readings(self) -> gate.Readings:
        return gate.Readings(
            cadence_module=lambda: self.cadence,
            read_declaration=self.declaration,
            record=self.errors.append,
        )

    def read(self, temp_root: str | None = None, slot: str | None = None, peer_gate: bool = True) -> str:
        return gate.wait_readings(self.transcript, temp_root, slot, peer_gate, readings=self.readings)


def readings(unparked: str, slot: str, peer: str) -> str:
    return gate.READING_JOIN.join(
        (
            gate.reading(gate.UNPARKED_READING, unparked),
            gate.reading(gate.SLOT_READING, slot),
            gate.reading(gate.PEER_READING, peer),
        )
    )


NONE_UNPARKED = str(gate.NO_COUNT)


def standing(done: bool = False, **fields: str) -> dict[str, Any]:
    return {declaration_fields.ITEM: word(), declaration_fields.DONE: done, **fields}


def test_control_no_cadence_hook_reads_every_reading_as_an_error() -> None:
    bench = Bench()
    bench.cadence = None
    assert bench.read() == gate.UNPARKED_ERROR_SLOT_ERROR_PEER_ERROR


def test_must_record_a_cadence_load_that_raised_and_read_every_reading_as_an_error() -> None:
    bench, loader = Bench(), Raising()
    found = gate.wait_readings(bench.transcript, readings=dataclasses.replace(bench.readings, cadence_module=loader))
    assert (found, str(picks.first(bench.errors))) == (gate.UNPARKED_ERROR_SLOT_ERROR_PEER_ERROR, loader.message)


def test_must_read_nothing_unparked_no_slot_holder_and_no_peer_gate() -> None:
    assert Bench().read() == readings(NONE_UNPARKED, gate.READING_NONE, gate.READING_NONE)


def test_must_count_only_the_standing_items_open_and_pending_nothing() -> None:
    bench = Bench()
    pending, unparked = {**standing(), declaration_fields.PENDING: word()}, [standing()]
    bench.declaration.answer = {declaration_fields.STANDING: [*unparked, pending, standing(done=True)]}
    assert bench.read() == readings(str(len(unparked)), gate.READING_NONE, gate.READING_NONE)


def test_must_read_the_declaration_at_the_cadence_hook_path() -> None:
    bench = Bench()
    bench.read()
    assert bench.declaration.args == (bench.cadence.declaration,)


def test_must_record_a_declaration_read_that_raised_and_read_it_as_an_error() -> None:
    bench, raising = Bench(), Raising()
    found = gate.wait_readings(bench.transcript, readings=dataclasses.replace(bench.readings, read_declaration=raising))
    assert (found, str(picks.first(bench.errors))) == (
        readings(gate.READING_ERROR, gate.READING_NONE, gate.READING_NONE),
        raising.message,
    )


def test_must_name_the_slot_owner() -> None:
    bench, owner = Bench(), generated.session_id()
    bench.cadence.holder = {claude_temp.GATE_SLOT_OWNER: owner}
    assert bench.read() == readings(NONE_UNPARKED, owner, gate.READING_NONE)


def test_must_turn_a_run_of_line_breaks_and_joins_in_the_owner_into_one_space() -> None:
    bench, first, second = Bench(), word(), word()
    bench.cadence.holder = {claude_temp.GATE_SLOT_OWNER: first + gate.READING_JOIN + text_lines.LINE_END + second}
    assert bench.read() == readings(NONE_UNPARKED, first + plain_words.SPACE + second, gate.READING_NONE)


def test_must_ask_the_slot_read_for_the_named_folder() -> None:
    bench, slot = Bench(), folder(word())
    bench.read(slot=slot)
    assert bench.cadence.slot_reads == [slot]


def test_must_record_a_slot_read_that_raised_and_read_it_as_an_error() -> None:
    bench = Bench()
    bench.cadence = RefusingSlot()
    found = bench.read()
    expected = readings(NONE_UNPARKED, gate.READING_ERROR, gate.READING_NONE)
    assert (found, [type(error) for error in bench.errors]) == (expected, [RuntimeError])


def test_must_skip_the_peer_gate_read_when_told_to() -> None:
    bench = Bench()
    found = bench.read(peer_gate=False)
    assert (found, bench.cadence.peer_reads) == (readings(NONE_UNPARKED, gate.READING_NONE, gate.READING_SKIPPED), [])


def test_must_name_a_live_peer_gate_by_its_session_id() -> None:
    bench, peer = Bench(), generated.session_id()
    bench.cadence.live = (word(), transcript_fixtures.placed(folder(word()), peer))
    assert bench.read() == readings(NONE_UNPARKED, gate.READING_NONE, peer)


def test_must_hand_the_peer_gate_read_the_transcript_and_the_named_root() -> None:
    bench, root = Bench(), folder(word())
    bench.read(temp_root=root)
    assert bench.cadence.peer_reads == [(bench.transcript, root)]


def test_must_hand_the_peer_gate_read_the_cadence_hook_root_when_none_is_named() -> None:
    bench = Bench()
    bench.read()
    assert bench.cadence.peer_reads == [(bench.transcript, bench.cadence.state_root)]


def test_must_record_a_peer_gate_read_that_raised_and_read_it_as_an_error() -> None:
    bench = Bench()
    bench.cadence = RefusingPeer()
    found = bench.read()
    assert (found, picks.first(bench.errors).args) == (
        readings(NONE_UNPARKED, gate.READING_NONE, gate.READING_ERROR),
        (bench.transcript,),
    )
