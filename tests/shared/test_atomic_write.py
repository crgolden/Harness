import os

import pytest

from harness.shared import atomic_write, session_home
from harness.testing import generated
from tests.fakes import FakeFiles


def target() -> str:
    return os.path.join(
        generated.lowercase_token(), generated.lowercase_token(), generated.file_name(session_home.JSON_SUFFIX)
    )


def test_a_write_into_a_new_folder_leaves_only_the_target() -> None:
    files, path, data = FakeFiles(), target(), generated.text().encode()
    atomic_write.write(path, data, files)
    assert (files.read_text(path), files.list_dir(os.path.dirname(path))) == (
        data.decode(),
        [os.path.basename(path)],
    )


def test_a_second_write_replaces_the_first() -> None:
    files, path, replacement = FakeFiles(), target(), generated.text()
    atomic_write.write(path, generated.text().encode(), files)
    atomic_write.write(path, replacement.encode(), files)
    assert files.read_text(path) == replacement


class RefusingReplace(FakeFiles):
    def __init__(self, reason: str) -> None:
        super().__init__()
        self.reason = reason

    def replace(self, source: str, target: str) -> None:
        raise PermissionError(self.reason)


class RecordingMoves(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.moves: list[str] = []

    def replace(self, source: str, target: str) -> None:
        self.moves.append(self.replace.__name__)
        super().replace(source, target)

    def replace_existing(self, source: str, target: str) -> None:
        self.moves.append(self.replace_existing.__name__)
        if not self.is_file(target):
            raise FileNotFoundError(target)
        FakeFiles.replace(self, source, target)


class RefusingExisting(FakeFiles):
    def __init__(self, reason: str) -> None:
        super().__init__()
        self.reason = reason

    def replace_existing(self, source: str, target: str) -> None:
        raise PermissionError(self.reason)


def test_must_replace_an_existing_file_in_place_and_never_move_over_it() -> None:
    files, path = RecordingMoves(), target()
    files.write_text(path, generated.text())
    atomic_write.write(path, generated.text().encode(), files)
    assert files.moves == [files.replace_existing.__name__]


def test_must_move_a_file_into_place_when_no_file_is_there_yet() -> None:
    files, path = RecordingMoves(), target()
    atomic_write.write(path, generated.text().encode(), files)
    assert files.moves == [files.replace_existing.__name__, files.replace.__name__]


def test_must_keep_the_old_file_and_no_temporary_one_when_replacing_it_is_refused() -> None:
    reason, path, old = generated.text(), target(), generated.text()
    files = RefusingExisting(reason)
    files.write_text(path, old)
    given = generated.text().encode()
    with pytest.raises(PermissionError, match=reason):
        atomic_write.write(path, given, files)
    assert (files.read_text(path), files.list_dir(os.path.dirname(path))) == (old, [os.path.basename(path)])


def test_control_a_refused_rename_removes_the_temporary_file_and_raises() -> None:
    reason, path = generated.text(), target()
    files = RefusingReplace(reason)
    given = generated.text().encode()
    with pytest.raises(PermissionError, match=reason):
        atomic_write.write(path, given, files)
    assert files.list_dir(os.path.dirname(path)) == []
