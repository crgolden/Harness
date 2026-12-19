import os

from harness.hooks import stop_check as gate
from harness.testing import generated
from tests.fakes import FakeFiles, fake_adapters
from tests.words import word


def test_must_read_a_turn_whose_last_line_ends_in_a_line_feed_as_complete() -> None:
    lines = [word().encode() + gate.LINE_FEED]
    assert gate.ends_on_a_line(generated.number(), lines) is True


def test_must_read_a_turn_cut_mid_record_as_incomplete() -> None:
    lines = [word().encode() + gate.LINE_FEED, word().encode()]
    assert gate.ends_on_a_line(generated.number(), lines) is False


def test_control_a_turn_holding_no_line_ends_on_one() -> None:
    assert gate.ends_on_a_line(generated.number(), []) is True


def test_must_leave_the_line_end_unread_for_an_empty_transcript() -> None:
    assert gate.ends_on_a_line(gate.NO_COUNT, []) is None


def test_must_read_no_size_for_a_missing_transcript() -> None:
    facts = gate.read_facts(
        os.path.join(word(), word()),
        files=FakeFiles(),
        lines=fake_adapters(),
        held=fake_adapters(),
        record=list[BaseException]().append,
    )
    assert (facts[gate.FACT_SIZE], facts[gate.ENDS_ON_LINE]) == (None, None)


def test_must_read_no_size_for_no_transcript() -> None:
    adapters = fake_adapters()
    facts = gate.read_facts(None, files=FakeFiles(), lines=adapters, held=adapters, record=list[BaseException]().append)
    assert facts[gate.FACT_SIZE] is None
