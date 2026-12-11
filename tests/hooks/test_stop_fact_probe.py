import os

from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol
from tests.fakes import FakeFiles, fake_adapters
from tests.words import word


def transcript(files: FakeFiles, text: str) -> str:
    path = os.path.join(word(), word() + claude_code_protocol.TRANSCRIPT_SUFFIX)
    files.write_text(path, text)
    return path


def test_must_read_a_transcript_ending_in_a_line_feed_as_complete() -> None:
    files = FakeFiles()
    path = transcript(files, word() + gate.LINE_FEED.decode())
    assert gate.ends_on_a_line(path, files.size(path), files) is True


def test_must_read_a_transcript_cut_mid_record_as_incomplete() -> None:
    files = FakeFiles()
    path = transcript(files, gate.LINE_FEED.decode() + word())
    assert gate.ends_on_a_line(path, files.size(path), files) is False


def test_must_leave_the_line_end_unread_for_an_empty_transcript() -> None:
    files = FakeFiles()
    path = os.path.join(word(), word() + claude_code_protocol.TRANSCRIPT_SUFFIX)
    files.write_bytes(path, b"")
    assert gate.ends_on_a_line(path, files.size(path), files) is None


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
