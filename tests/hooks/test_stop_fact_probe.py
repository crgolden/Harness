from typing import Any

from harness.hooks import stop_check as check
from harness.transcripts import handle
from tests.fakes import FakeFiles, fake_adapters
from tests.transcript_records import assistant, compact_line, user
from tests.transcripts import transcript_fixtures
from tests.words import word


def facts(data: bytes) -> dict[str, Any]:
    files = FakeFiles()
    path = transcript_fixtures.placed(files.temp)
    transcript_fixtures.write_bytes(files, path, data)
    adapters = fake_adapters(files)
    return check.read_facts(path, files=files, lines=adapters, held=adapters, record=list[BaseException]().append)


def test_must_read_a_turn_whose_last_line_ends_in_a_line_feed_as_complete() -> None:
    found = facts(compact_line(user(word())) + compact_line(assistant(word())))
    assert found[check.ENDS_ON_LINE] is True


def test_must_read_a_turn_cut_mid_record_as_incomplete() -> None:
    found = facts(compact_line(user(word())) + compact_line(assistant(word())).rstrip())
    assert found[check.ENDS_ON_LINE] is False


def test_must_read_a_transcript_holding_no_turn_ending_line_cut_mid_record_as_incomplete() -> None:
    found = facts(compact_line(assistant(word())) + compact_line(assistant(word())).rstrip())
    assert found[check.ENDS_ON_LINE] is False


def test_control_a_transcript_holding_no_turn_ending_line_reads_its_assistant_text() -> None:
    said = word()
    assert facts(compact_line(assistant(said)))[check.ASSISTANT_TEXT] == said


def test_must_leave_the_line_end_unread_for_an_empty_transcript() -> None:
    assert facts(b"")[check.ENDS_ON_LINE] is None


def test_must_read_no_size_for_a_missing_transcript() -> None:
    facts = check.read_facts(
        transcript_fixtures.placed(word()),
        files=FakeFiles(),
        lines=fake_adapters(),
        held=fake_adapters(),
        record=list[BaseException]().append,
    )
    assert (facts[check.FACT_SIZE], facts[check.ENDS_ON_LINE]) == (None, None)


def test_must_read_no_size_for_no_transcript() -> None:
    adapters = fake_adapters()
    record = list[BaseException]().append
    facts = check.read_facts(handle.EMPTY, files=FakeFiles(), lines=adapters, held=adapters, record=record)
    assert facts[check.FACT_SIZE] is None
