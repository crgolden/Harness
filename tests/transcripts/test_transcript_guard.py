import os

import pytest

from harness.hooks import goal_clear, stop_check, triage_check
from harness.shared import claude_temp, plugin_hooks
from harness.testing import generated
from harness.transcripts import handle, session
from tests import conftest, fakes
from tests.words import folder, word


def written() -> tuple[fakes.FakeFiles, str]:
    path = os.path.join(folder(word()), word())
    return fakes.FakeFiles({path: word()}), path


def digested(path: str, files: fakes.FakeFiles) -> None:
    stop_check.file_digest(path, files, list[BaseException]().append)


def test_must_name_a_read_outside_the_handler_of_a_transcript_the_handler_reads() -> None:
    files, path = written()
    session.end_mark(handle.named(path), files=files)
    digested(path, files)
    outside = fakes.reads_outside_handler(fakes.FILE_READS)
    fakes.FILE_READS.clear()
    assert outside == [
        fakes.FileRead(
            os.path.normcase(os.path.normpath(path)), os.path.normcase(os.path.normpath(stop_check.__file__))
        )
    ]


def test_must_name_a_probe_outside_the_handler_of_a_transcript_the_handler_reads() -> None:
    files, path = fakes.FakeFiles(), os.path.join(folder(word()), word())
    session.end_mark(handle.named(path), files=files)
    plugin_hooks.hooks_problems(path, files)
    outside = fakes.reads_outside_handler(fakes.FILE_READS)
    fakes.FILE_READS.clear()
    assert outside == [
        fakes.FileRead(
            os.path.normcase(os.path.normpath(path)), os.path.normcase(os.path.normpath(plugin_hooks.__file__))
        )
    ]


def test_must_name_a_resolve_outside_the_handler_of_a_transcript_the_handler_reads() -> None:
    files, path = written()
    session.end_mark(handle.named(path), files=files)
    triage_check.resolved(path, files)
    outside = fakes.reads_outside_handler(fakes.FILE_READS)
    fakes.FILE_READS.clear()
    assert outside == [
        fakes.FileRead(
            os.path.normcase(os.path.normpath(path)), os.path.normcase(os.path.normpath(triage_check.__file__))
        )
    ]


def test_must_name_a_write_outside_the_handler_of_a_transcript_the_handler_reads() -> None:
    files, path = written()
    session.end_mark(handle.named(path), files=files)
    goal_clear.write_json(path, word(), files)
    outside = fakes.reads_outside_handler(fakes.FILE_READS)
    fakes.FILE_READS.clear()
    assert outside == [
        fakes.FileRead(
            os.path.normcase(os.path.normpath(path)), os.path.normcase(os.path.normpath(goal_clear.__file__))
        )
    ]


def test_must_name_a_removal_outside_the_handler_of_a_transcript_the_handler_reads() -> None:
    files, path = written()
    session.end_mark(handle.named(path), files=files)
    goal_clear.remove(path, goal_clear.process_sweep(fakes.fake_adapters(files)))
    outside = fakes.reads_outside_handler(fakes.FILE_READS)
    fakes.FILE_READS.clear()
    probe_then_removal = fakes.FileRead(
        os.path.normcase(os.path.normpath(path)), os.path.normcase(os.path.normpath(goal_clear.__file__))
    )
    assert outside == [probe_then_removal, probe_then_removal]


def test_control_harness_code_writing_a_file_the_handler_never_reads_names_nothing() -> None:
    files, path = written()
    goal_clear.write_json(path, word(), files)
    assert fakes.reads_outside_handler(fakes.FILE_READS) == []


def test_must_hold_every_test_to_the_handler_without_asking(request: pytest.FixtureRequest) -> None:
    assert conftest.transcripts_read_only_through_the_handler.__name__ in request.fixturenames


def test_control_the_handler_reading_a_transcript_alone_names_nothing() -> None:
    files, path = written()
    session.end_mark(handle.named(path), files=files)
    assert fakes.reads_outside_handler(fakes.FILE_READS) == []


def test_control_a_test_reading_a_transcript_the_handler_reads_names_nothing() -> None:
    files, path = written()
    session.end_mark(handle.named(path), files=files)
    files.read_bytes(path)
    assert fakes.reads_outside_handler(fakes.FILE_READS) == []


def test_control_a_test_fake_harness_code_calls_writing_a_transcript_the_handler_reads_names_nothing() -> None:
    files, path = written()
    transcript = handle.named(path)
    session.end_mark(transcript, files=files)

    def since(asked: handle.Session) -> list[str]:
        files.write_text(path, word())
        return []

    stop_check.quoted_sources(transcript, since=since)
    assert fakes.reads_outside_handler(fakes.FILE_READS) == []


def test_control_a_folder_the_handler_lists_and_harness_code_resolves_names_nothing() -> None:
    files, path = written()
    place = os.path.dirname(path)
    session.transcripts_in(place, files=files)
    triage_check.resolved(place, files)
    assert fakes.reads_outside_handler(fakes.FILE_READS) == []


def tree_removed(folder_path: str, files: fakes.FakeFiles) -> None:
    claude_temp.remove_tree_with(folder_path, files, generated.lowercase_token())


class OverridingFiles(fakes.FakeFiles):
    def read_bytes(self, path: str) -> bytes:
        return super().read_bytes(path)


def test_must_name_a_read_outside_the_handler_through_a_fake_overridden_in_a_test() -> None:
    path = os.path.join(folder(word()), word())
    files = OverridingFiles({path: word()})
    session.end_mark(handle.named(path), files=files)
    digested(path, files)
    outside = fakes.reads_outside_handler(fakes.FILE_READS)
    fakes.FILE_READS.clear()
    assert outside == [
        fakes.FileRead(
            os.path.normcase(os.path.normpath(path)), os.path.normcase(os.path.normpath(stop_check.__file__))
        )
    ]


def test_must_name_a_tree_removal_outside_the_handler_of_a_transcript_the_handler_reads() -> None:
    files, path = written()
    session.end_mark(handle.named(path), files=files)
    tree_removed(os.path.dirname(path), files)
    outside = fakes.reads_outside_handler(fakes.FILE_READS)
    fakes.FILE_READS.clear()
    assert outside == [
        fakes.FileRead(
            os.path.normcase(os.path.normpath(path)), os.path.normcase(os.path.normpath(claude_temp.__file__))
        )
    ]


def test_control_harness_code_removing_a_tree_the_handler_never_read_names_nothing() -> None:
    files, path = written()
    tree_removed(os.path.dirname(path), files)
    assert fakes.reads_outside_handler(fakes.FILE_READS) == []


def read_inside_and_outside(path: str, files: fakes.FakeFiles) -> None:
    session.end_mark(handle.named(path), files=files)
    digested(path, files)


def test_must_fail_a_test_that_reads_a_transcript_outside_the_handler() -> None:
    files, path = written()
    with pytest.raises(AssertionError), fakes.reads_held_to_the_handler():
        read_inside_and_outside(path, files)


def test_control_a_test_whose_transcript_reads_stay_in_the_handler_passes() -> None:
    files, path = written()
    with fakes.reads_held_to_the_handler():
        session.end_mark(handle.named(path), files=files)


def test_control_harness_code_reading_a_file_the_handler_never_reads_names_nothing() -> None:
    files, path = written()
    digested(path, files)
    assert fakes.reads_outside_handler(fakes.FILE_READS) == []
