import os

from harness.hooks import checkpoints
from harness.shared import session_home
from harness.testing import generated
from tests.fakes import FakeFiles, RefusedReads, RefusingFolders
from tests.words import folder, word


def base() -> str:
    return folder(word(), word() + session_home.JSON_SUFFIX)


def offsets(count: int) -> list[int]:
    start, gap = generated.count(), generated.count()
    return [start + step * gap for step in range(count)]


def put_each(files: FakeFiles, path: str, placed: list[int]) -> None:
    for offset in placed:
        checkpoints.put(path, offset, str(offset).encode(), files)


def test_must_keep_only_the_newest_checkpoints() -> None:
    files, path = FakeFiles(), base()
    placed = offsets(checkpoints.KEPT_CHECKPOINTS + generated.count())
    put_each(files, path, placed)
    kept = [checkpoints.checkpoint_name(path, offset) for offset in reversed(placed)]
    assert checkpoints.newest_first(path, files) == kept[: checkpoints.KEPT_CHECKPOINTS]


def test_must_keep_each_keys_checkpoints_in_a_folder_of_its_own() -> None:
    files, root = FakeFiles(), folder(word())
    first, second = checkpoints.key_file(root, word()), checkpoints.key_file(root, word())
    put_each(files, first, offsets(checkpoints.KEPT_CHECKPOINTS))
    put_each(files, second, offsets(checkpoints.KEPT_CHECKPOINTS))
    own_folder = os.path.dirname(first)
    listed = sorted(os.path.join(own_folder, name) for name in files.list_dir(own_folder))
    assert listed == sorted(checkpoints.newest_first(first, files))


def test_must_discard_checkpoints_past_the_one_just_written() -> None:
    files, path = FakeFiles(), base()
    placed = offsets(checkpoints.KEPT_CHECKPOINTS)
    put_each(files, path, placed)
    rewound = min(placed) - generated.positive_below(min(placed))
    checkpoints.put(path, rewound, word().encode(), files)
    assert checkpoints.newest_first(path, files) == [checkpoints.checkpoint_name(path, rewound)]


def test_must_keep_a_further_checkpoint_when_a_shared_reader_saves_beside_it() -> None:
    files, path = FakeFiles(), base()
    placed = offsets(checkpoints.KEPT_CHECKPOINTS)
    put_each(files, path, placed)
    behind = min(placed) - generated.positive_below(min(placed))
    checkpoints.put(path, behind, word().encode(), files, pruned=checkpoints.beside_newer)
    kept = [checkpoints.checkpoint_name(path, offset) for offset in reversed(placed)]
    assert checkpoints.newest_first(path, files) == kept


def test_must_take_the_newest_checkpoint_it_accepts() -> None:
    files, path = FakeFiles(), base()
    *_, older, newer = offsets(checkpoints.KEPT_CHECKPOINTS)
    put_each(files, path, [older, newer])
    accepted = {str(older).encode(): str(older).encode()}
    assert checkpoints.newest(path, files, files.read_bytes, accepted.get) == str(older).encode()


def test_must_pass_over_a_checkpoint_it_cannot_read() -> None:
    files, path = RefusedReads(), base()
    *_, older, newer = offsets(checkpoints.KEPT_CHECKPOINTS)
    put_each(files, path, [older, newer])
    files.refused.add(checkpoints.checkpoint_name(path, newer))
    assert checkpoints.newest(path, files, files.read_bytes, bytes) == str(older).encode()


def test_control_no_checkpoint_gives_nothing() -> None:
    files = FakeFiles()
    assert checkpoints.newest(base(), files, files.read_bytes, bytes) is None


def test_control_a_folder_that_cannot_be_made_saves_nothing_and_raises_nothing() -> None:
    files, path = RefusingFolders(), base()
    checkpoints.put(path, generated.count(), word().encode(), files)
    assert checkpoints.newest_first(path, files) == []


def test_control_another_name_in_the_folder_is_no_checkpoint() -> None:
    files, path = FakeFiles(), base()
    files.write_text(path, word())
    files.write_text(
        checkpoints.checkpoint_name(path, generated.count()).replace(checkpoints.OFFSET_MARK, word()), word()
    )
    assert checkpoints.newest_first(path, files) == []
