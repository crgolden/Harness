import dataclasses

from harness.hooks import declaration
from tests.fakes import FakeFiles
from tests.hooks.declaration_bench import Bench


class WatchedFiles(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.locked_writes: list[bool] = []

    def write_temp_bytes(self, folder: str, suffix: str, data: bytes) -> str:
        self.locked_writes.append(bool(self.exclusive_paths))
        return super().write_temp_bytes(folder, suffix, data)


def test_must_save_a_declaration_only_while_holding_its_lock() -> None:
    files = WatchedFiles()
    Bench(files=files).declared()
    assert (bool(files.locked_writes), all(files.locked_writes)) == (True, True)


def test_must_release_the_lock_once_the_command_ends() -> None:
    files = WatchedFiles()
    Bench(files=files).declared()
    assert files.exclusive_paths == []


def test_control_a_cli_holding_no_lock_saves_unlocked() -> None:
    files = WatchedFiles()
    bench = Bench(files=files)
    unlocked = dataclasses.replace(bench.cli(), exclusive=declaration.unheld)
    declaration.run([declaration.PATH, bench.path, declaration.DECLARE], unlocked)
    assert (bool(files.locked_writes), any(files.locked_writes)) == (True, False)
