import os

from harness.ports import AtomicWrites

TEMPORARY_SUFFIX = ".tmp"


def move_over(source: str, target: str, files: AtomicWrites) -> None:
    try:
        files.replace_existing(source, target)
    except FileNotFoundError:
        files.replace(source, target)


def write(path: str, data: bytes, files: AtomicWrites) -> None:
    folder = os.path.dirname(path) or os.curdir
    files.make_dirs(folder)
    temporary = files.write_temp_bytes(folder, TEMPORARY_SUFFIX, data)
    try:
        move_over(temporary, path, files)
    except OSError:
        files.remove(temporary)
        raise
