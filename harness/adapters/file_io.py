import contextlib
import ctypes
import functools
import glob as globbing
import itertools
import os
import shutil
import stat
import sys
import tempfile
import zipfile
from collections.abc import Callable, Iterator, Sequence
from typing import BinaryIO, Final

from harness.shared import os_names, text_lines

READ_BYTES: Final = "rb"
WRITE_BYTES: Final = "wb"
FILE_SHARE_READ = 1
FILE_SHARE_WRITE = 2
FILE_SHARE_DELETE = 4
SHARE_EVERY_ACCESS = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
FIRST_BYTE_LENGTH = 1
NO_SECURITY_ATTRIBUTES = 0
NO_FLAGS = 0
NO_TEMPLATE = 0
NO_ACCESS = 0
NO_LENGTH = 0
NO_BYTES_RETURNED = 0
NO_INPUT_BYTES = 0
NO_REPLACE_FLAGS = 0
LONG_PATH_CHARACTERS = 32768
INVALID_HANDLE = -1
WRITE_TEXT = "w"
APPEND_TEXT = "a"
ZIP_WRITE: Final = "w"
WINDOWS_PLATFORM = "win32"
ON_WINDOWS = sys.platform == WINDOWS_PLATFORM
INTERNAL_FIELD = "internal"
INTERNAL_HIGH_FIELD = "internal_high"
OFFSET_FIELD = "offset"
OFFSET_HIGH_FIELD = "offset_high"
EVENT_FIELD = "event"


def delete_sharing_reader(path: str, flags: int) -> int:
    import _winapi
    import msvcrt

    handle = _winapi.CreateFile(
        path,
        _winapi.GENERIC_READ,
        SHARE_EVERY_ACCESS,
        NO_SECURITY_ATTRIBUTES,
        _winapi.OPEN_EXISTING,
        NO_FLAGS,
        NO_TEMPLATE,
    )
    return msvcrt.open_osfhandle(handle, flags)


READER = delete_sharing_reader if os.name == os_names.WINDOWS else None


def stamp(path: str) -> tuple[int, int] | None:
    try:
        status = os.stat(path)
    except OSError, TypeError, ValueError:
        return None
    return status.st_size, status.st_mtime_ns


@contextlib.contextmanager
def opened(path: str) -> Iterator[tuple[BinaryIO, int, int]]:
    with open(path, READ_BYTES, opener=READER) as handle:
        status = os.fstat(handle.fileno())
        yield handle, status.st_size, status.st_mtime_ns


def write_temp_bytes(folder: str, suffix: str, data: bytes) -> str:
    descriptor, path = tempfile.mkstemp(dir=folder, suffix=suffix)
    with os.fdopen(descriptor, WRITE_BYTES) as handle:
        handle.write(data)
    return path


def is_file(path: str) -> bool:
    return os.path.isfile(path)


def is_dir(path: str) -> bool:
    return os.path.isdir(path)


def exists(path: str) -> bool:
    return os.path.exists(path)


def is_link(path: str) -> bool:
    return os.path.islink(path)


def entry_exists(path: str) -> bool:
    return os.path.lexists(path)


def is_junction(path: str) -> bool:
    return os.path.isjunction(path)


def list_dir(path: str) -> list[str]:
    return os.listdir(path)


def subfolders_and_files(path: str) -> list[tuple[str, bool]]:
    with os.scandir(path) as listing:
        return [(entry.path, entry.is_dir(follow_symlinks=False) and not entry.is_junction()) for entry in listing]


@functools.cache
def long_name(path: str) -> str:
    try:
        buffer = ctypes.create_unicode_buffer(LONG_PATH_CHARACTERS)
        length = ctypes.windll.kernel32.GetLongPathNameW(path, buffer, len(buffer))
    except AttributeError, OSError:
        return path
    return buffer.value if NO_LENGTH < length < len(buffer) else path


DELETE_ACCESS = 0x00010000
OPEN_EXISTING = 3
BACKUP_SEMANTICS = 0x02000000
OPEN_REPARSE_POINT = 0x00200000
FILE_DISPOSITION_INFO_EX = 21
DISPOSITION_DELETE_POSIX_IGNORE_READONLY = 0x1 | 0x2 | 0x10
KERNEL32 = "kernel32"


def unlink_posix(path: str) -> None:
    kernel32 = ctypes.WinDLL(KERNEL32, use_last_error=True)
    kernel32.CreateFileW.restype = ctypes.c_void_p
    handle = kernel32.CreateFileW(
        ctypes.c_wchar_p(path),
        DELETE_ACCESS,
        SHARE_EVERY_ACCESS,
        None,
        OPEN_EXISTING,
        BACKUP_SEMANTICS | OPEN_REPARSE_POINT,
        None,
    )
    if handle in (None, ctypes.c_void_p(INVALID_HANDLE).value):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        flags = ctypes.c_uint32(DISPOSITION_DELETE_POSIX_IGNORE_READONLY)
        if not kernel32.SetFileInformationByHandle(
            ctypes.c_void_p(handle), FILE_DISPOSITION_INFO_EX, ctypes.byref(flags), ctypes.sizeof(flags)
        ):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


FSCTL_GET_REPARSE_POINT = 0x000900A8
INVALID_FILE_ATTRIBUTES = 0xFFFFFFFF
REPARSE_BUFFER_BYTES = 16 * 1024


def attributes(path: str) -> int | None:
    found = ctypes.windll.kernel32.GetFileAttributesW(path)
    return None if found == INVALID_FILE_ATTRIBUTES else int(found)


def reparse_data(path: str) -> bytes | None:
    kernel32 = ctypes.WinDLL(KERNEL32, use_last_error=True)
    kernel32.CreateFileW.restype = ctypes.c_void_p
    handle = kernel32.CreateFileW(
        ctypes.c_wchar_p(path),
        NO_ACCESS,
        SHARE_EVERY_ACCESS,
        None,
        OPEN_EXISTING,
        BACKUP_SEMANTICS | OPEN_REPARSE_POINT,
        None,
    )
    if handle in (None, ctypes.c_void_p(INVALID_HANDLE).value):
        return None
    try:
        buffer = ctypes.create_string_buffer(REPARSE_BUFFER_BYTES)
        returned = ctypes.c_ulong(NO_BYTES_RETURNED)
        if not kernel32.DeviceIoControl(
            ctypes.c_void_p(handle),
            FSCTL_GET_REPARSE_POINT,
            None,
            NO_INPUT_BYTES,
            buffer,
            len(buffer),
            ctypes.byref(returned),
            None,
        ):
            return None
        return buffer.raw
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def walk(root: str) -> Iterator[tuple[str, list[str], list[str]]]:
    return os.walk(root)


def list_stamps(path: str) -> list[tuple[str, int, int]]:
    found = []
    with os.scandir(path) as entries:
        for entry in entries:
            status = entry.stat()
            found.append((entry.name, status.st_size, status.st_mtime_ns))
    return found


def dated_entries(path: str, start: int, limit: int) -> list[tuple[str, bool, float]]:
    with os.scandir(path) as listing:
        return [
            (entry.name, entry.is_dir(follow_symlinks=False), entry.stat(follow_symlinks=False).st_mtime)
            for entry in itertools.islice(listing, start, start + limit)
        ]


def glob(pattern: str) -> list[str]:
    return globbing.glob(pattern)


def files_under(folder: str) -> list[str]:
    return [os.path.join(root, name) for root, _, names in os.walk(folder) for name in names]


def modified(path: str) -> float:
    return os.path.getmtime(path)


def born_at(path: str) -> float:
    return os.stat(path).st_birthtime


def size(path: str) -> int:
    return os.path.getsize(path)


def make_temp_dir(prefix: str, folder: str) -> str:
    return tempfile.mkdtemp(prefix=prefix, dir=folder)


def clear_read_only_and_retry(func: Callable[[str], object], path: str, _: BaseException) -> None:
    os.chmod(path, stat.S_IWRITE)
    func(path)


def remove_tree(path: str) -> None:
    shutil.rmtree(path, onexc=clear_read_only_and_retry)


def write_temp_text(folder: str, suffix: str, text: str) -> str:
    descriptor, path = tempfile.mkstemp(dir=folder, suffix=suffix)
    with os.fdopen(descriptor, WRITE_TEXT, encoding=text_lines.UTF8) as handle:
        handle.write(text)
    return path


def create_new(path: str) -> None:
    os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))


def real_path(path: str) -> str:
    return os.path.realpath(path)


def make_dirs(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def cwd() -> str:
    return os.getcwd()


def temp_dir() -> str:
    return tempfile.gettempdir()


def read_text(
    path: str, encoding: str = text_lines.UTF8, errors: str = text_lines.STRICT, newline: str | None = None
) -> str:
    with open(path, encoding=encoding, errors=errors, newline=newline, opener=READER) as handle:
        return handle.read()


def read_first_line(path: str) -> str:
    with open(path, encoding=text_lines.UTF8, opener=READER) as handle:
        return handle.readline()


def read_first_byte(path: str) -> bytes:
    with open(path, READ_BYTES, opener=READER) as handle:
        return handle.read(FIRST_BYTE_LENGTH)


def read_text_head(path: str, characters: int, encoding: str = text_lines.UTF8, errors: str = text_lines.STRICT) -> str:
    with open(path, encoding=encoding, errors=errors, opener=READER) as handle:
        return handle.read(characters)


def read_bytes(path: str) -> bytes:
    with open(path, READ_BYTES, opener=READER) as handle:
        return handle.read()


def read_bytes_from(path: str, offset: int) -> bytes:
    with open(path, READ_BYTES, opener=READER) as handle:
        handle.seek(offset)
        return handle.read()


def byte_lines_from(path: str, offset: int) -> Iterator[bytes]:
    with open(path, READ_BYTES, opener=READER) as handle:
        handle.seek(offset)
        yield from handle


def read_byte_range(path: str, begin: int, end: int) -> bytes:
    with open(path, READ_BYTES, opener=READER) as handle:
        handle.seek(begin)
        return handle.read(end - begin)


def write_bytes(path: str, data: bytes) -> None:
    with open(path, WRITE_BYTES) as handle:
        handle.write(data)


def write_text(path: str, text: str, newline: str | None = None) -> None:
    with open(path, WRITE_TEXT, encoding=text_lines.UTF8, newline=newline) as handle:
        handle.write(text)


def read_lines(path: str, errors: str = text_lines.STRICT, encoding: str = text_lines.UTF8) -> list[str]:
    with open(path, encoding=encoding, errors=errors, opener=READER) as handle:
        return list(handle)


def stream_lines(path: str, errors: str = text_lines.STRICT) -> Iterator[str]:
    with open(path, encoding=text_lines.UTF8, errors=errors, opener=READER) as handle:
        yield from handle


def append_text(path: str, text: str, newline: str | None = None) -> None:
    with open(path, APPEND_TEXT, encoding=text_lines.UTF8, newline=newline) as handle:
        handle.write(text)


def replace(source: str, target: str) -> None:
    os.replace(source, target)


def replace_file(source: str, target: str) -> None:
    import ctypes

    kernel = ctypes.WinDLL(KERNEL32, use_last_error=True)
    if not kernel.ReplaceFileW(target, source, None, NO_REPLACE_FLAGS, None, None):
        raise ctypes.WinError(ctypes.get_last_error())


replace_existing = replace_file if os.name == os_names.WINDOWS else replace

LOCK_SUFFIX: Final = ".lock"
APPEND_BYTES: Final = "ab"
LOCKFILE_EXCLUSIVE_LOCK = 2
LOCKED_RANGE_LOW = 1
LOCKED_RANGE_HIGH = 0


class Overlapped(ctypes.Structure):
    _fields_ = (
        (INTERNAL_FIELD, ctypes.c_void_p),
        (INTERNAL_HIGH_FIELD, ctypes.c_void_p),
        (OFFSET_FIELD, ctypes.c_ulong),
        (OFFSET_HIGH_FIELD, ctypes.c_ulong),
        (EVENT_FIELD, ctypes.c_void_p),
    )


if ON_WINDOWS:

    def lock_exclusive(handle: BinaryIO) -> None:
        import msvcrt

        kernel = ctypes.WinDLL(KERNEL32, use_last_error=True)
        native = msvcrt.get_osfhandle(handle.fileno())
        region = Overlapped()
        locked = kernel.LockFileEx(
            ctypes.c_void_p(native),
            LOCKFILE_EXCLUSIVE_LOCK,
            LOCKED_RANGE_HIGH,
            LOCKED_RANGE_LOW,
            LOCKED_RANGE_HIGH,
            ctypes.byref(region),
        )
        if not locked:
            raise ctypes.WinError(ctypes.get_last_error())

else:

    def lock_exclusive(handle: BinaryIO) -> None:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX)


@contextlib.contextmanager
def exclusive(path: str) -> Iterator[None]:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path + LOCK_SUFFIX, APPEND_BYTES) as handle:
        lock_exclusive(handle)
        yield


def zip_names(path: str) -> list[str]:
    with zipfile.ZipFile(path) as archive:
        return archive.namelist()


def zip_sizes(path: str) -> list[tuple[str, int]]:
    with zipfile.ZipFile(path) as archive:
        return [(info.filename, info.file_size) for info in archive.infolist()]


def write_zip(path: str, members: Sequence[tuple[str, str]]) -> None:
    with zipfile.ZipFile(path, ZIP_WRITE, zipfile.ZIP_DEFLATED) as archive:
        for source, name in members:
            archive.write(source, name)


def zip_first_bad_entry(path: str) -> str | None:
    with zipfile.ZipFile(path) as archive:
        return archive.testzip()


def zip_read(path: str, name: str) -> bytes:
    with zipfile.ZipFile(path) as archive:
        return archive.read(name)


def copy_file(source: str, target: str) -> None:
    shutil.copy2(source, target)


def remove(path: str) -> None:
    os.remove(path)
