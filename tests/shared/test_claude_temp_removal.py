import os
import re

import pytest

from harness.shared import claude_temp, os_names
from harness.testing import generated
from tests.fakes import FakeFiles, fake_adapters
from tests.words import drive


def drive_folder() -> str:
    return os.path.join(drive(), generated.lowercase_token())


def spelled(path: str) -> str:
    return claude_temp.extended_length_path(path)


def tree(files: FakeFiles, top: str) -> tuple[str, str]:
    child = os.path.join(spelled(top), generated.lowercase_token())
    files.make_dirs(spelled(top))
    files.make_dirs(child)
    first, second = (
        os.path.join(spelled(top), generated.file_name(generated.extension())),
        os.path.join(child, generated.file_name(generated.extension())),
    )
    files.write_text(first, generated.text())
    files.write_text(second, generated.text())
    return first, second


def test_must_remove_every_entry_of_a_tree_and_report_nothing_left() -> None:
    files, top = FakeFiles(), drive_folder()
    tree(files, top)
    assert (claude_temp.remove_tree_with(top, files, os_names.WINDOWS), files.exists(spelled(top))) == ([], False)


def test_must_keep_going_past_a_held_file_and_report_it_with_the_folder() -> None:
    files, top = FakeFiles(), drive_folder()
    held, deleted = tree(files, top)
    files.held.add(held)
    assert (claude_temp.remove_tree_with(top, files, os_names.WINDOWS), files.exists(deleted)) == (
        [held, top],
        False,
    )


def test_must_unlink_a_junction_without_following_it() -> None:
    files, top, target = FakeFiles(), drive_folder(), drive_folder()
    kept = os.path.join(spelled(target), generated.file_name(generated.extension()))
    files.write_text(kept, generated.text())
    files.make_dirs(spelled(top))
    files.make_link(os.path.join(spelled(top), generated.lowercase_token()), generated.text().encode())
    assert (claude_temp.remove_tree_with(top, files, os_names.WINDOWS), files.exists(kept)) == ([], True)


def test_control_a_path_with_nothing_there_reports_nothing() -> None:
    assert claude_temp.remove_tree_with(drive_folder(), FakeFiles(), os_names.WINDOWS) == []


class KeptFiles(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.removed: list[str] = []

    def remove_tree(self, path: str) -> None:
        self.removed.append(path)


def test_must_remove_a_fixture_tree_that_exists() -> None:
    files, top = FakeFiles(), drive_folder()
    files.write_text(os.path.join(top, generated.file_name(generated.extension())), generated.text())
    claude_temp.remove_fixture_tree_with(top, files)
    assert files.exists(top) is False


def test_must_refuse_a_fixture_tree_still_there_after_its_removal() -> None:
    files, top = KeptFiles(), drive_folder()
    files.make_dirs(top)
    with pytest.raises(OSError, match=re.escape(claude_temp.FIXTURE_LEFT.format(path=top))):
        claude_temp.remove_fixture_tree_with(top, files)


def test_control_an_absent_fixture_tree_is_never_removed() -> None:
    files = KeptFiles()
    claude_temp.remove_fixture_tree_with(drive_folder(), files)
    assert files.removed == []


def test_must_make_the_scratch_folder_under_the_adapters_scratch_root() -> None:
    files = FakeFiles()
    adapters = fake_adapters(files)
    folder = claude_temp.scratch_dir_of(adapters)
    assert (folder, files.exists(folder)) == (claude_temp.scratch_root_of(adapters), True)


def test_control_another_platform_deletes_the_tree_whole_as_spelled() -> None:
    files, top = FakeFiles(), drive_folder()
    files.write_text(os.path.join(top, generated.file_name(generated.extension())), generated.text())
    assert (claude_temp.remove_tree_with(top, files, generated.lowercase_token()), files.exists(top)) == ([], False)
