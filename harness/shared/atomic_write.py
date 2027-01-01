import os

from harness.ports import AtomicWrites

TEMPORARY_SUFFIX = ".tmp"


def write(path: str, data: bytes, files: AtomicWrites) -> None:
    folder = os.path.dirname(path) or os.curdir
    files.make_dirs(folder)
    temporary = files.write_temp_bytes(folder, TEMPORARY_SUFFIX, data)
    try:
        files.replace(temporary, path)
    except OSError:
        files.remove(temporary)
        raise
