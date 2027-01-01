import contextlib
import errno
import functools
import glob as globbing
import itertools
import os
import stat
import struct
import sys
from collections.abc import Callable, Iterator, Sequence
from typing import BinaryIO, Final, Protocol

from harness.adapters import appending_io, module_io
from harness.ports import ListedEntry
from harness.shared import os_names, text_lines

READ_BYTES: Final = "rb"
WRITE_BYTES: Final = "wb"
CREATE_BYTES: Final = "xb"
FILE_SHARE_READ = 1
FILE_SHARE_WRITE = 2
FILE_SHARE_DELETE = 4
SHARE_EVERY_ACCESS = FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE
FIRST_BYTE_LENGTH = 1
FIRST_BYTE_START = 0
NO_PID = 0
LINUX_FLOCK = "hhqqixxxx"
LINUX_TYPE_FIELD = 0
NO_SECURITY_ATTRIBUTES = 0
NO_FLAGS = 0
NO_TEMPLATE = 0
NO_ACCESS = 0
NO_BYTES_RETURNED = 0
NO_INPUT_BYTES = 0
NO_ROOT_FOLDER = 0
TEMPORARY_NAME_BYTES = 6
INVALID_HANDLE = -1
WRITE_TEXT = "w"
ZIP_WRITE: Final = "w"
INTERNAL_FIELD = "internal"
INTERNAL_HIGH_FIELD = "internal_high"
OFFSET_FIELD = "offset"
OFFSET_HIGH_FIELD = "offset_high"
EVENT_FIELD = "event"
BIRTH_TIME = "st_birthtime"
EXTENDED_STATUS = "statx"


def delete_sharing_reader(path: str, flags: int) -> int:
    if not os_names.ON_WINDOWS:
        return os.open(path, flags)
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


READER = delete_sharing_reader if os_names.ON_WINDOWS else None


def stamp(path: str) -> tuple[int, int] | None:
    try:
        status = os.stat(path)
    except OSError, TypeError, ValueError:
        return None
    return status.st_size, status.st_mtime_ns


@contextlib.contextmanager
def opened(path: str) -> Iterator[BinaryIO]:
    with open(path, READ_BYTES, opener=READER) as handle:
        yield handle


def write_temp_bytes(folder: str, suffix: str, data: bytes) -> str:
    path = os.path.join(folder, os.urandom(TEMPORARY_NAME_BYTES).hex() + suffix)
    with open(path, CREATE_BYTES) as handle:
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
        return [(entry.path, is_own_folder(entry)) for entry in listing]


@functools.cache
def long_name(path: str) -> str:
    if not os_names.ON_WINDOWS:
        return path
    import _winapi

    try:
        return _winapi.GetLongPathName(path)
    except OSError:
        return path


DELETE_ACCESS = 0x00010000
OPEN_EXISTING = 3
BACKUP_SEMANTICS = 0x02000000
OPEN_REPARSE_POINT = 0x00200000
FILE_DISPOSITION_INFO_EX = 21
DISPOSITION_DELETE_POSIX_IGNORE_READONLY = 0x1 | 0x2 | 0x10
DISPOSITION_LAYOUT = "I"
FILE_RENAME_INFO_EX = 22
RENAME_REPLACE_POSIX = 0x1 | 0x2
RENAME_LAYOUT = "IPI"
WIDE_CHARACTERS = "utf-16-le"
LONE_SURROGATES = "surrogatepass"
WIDE_END = b"\0\0"
KERNEL32 = "kernel32"


def set_with_delete_access(path: str, kind: int, information: bytes) -> None:
    if not os_names.ON_WINDOWS:
        raise OSError(errno.ENOSYS, os.strerror(errno.ENOSYS), path)
    import ctypes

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
        if not kernel32.SetFileInformationByHandle(ctypes.c_void_p(handle), kind, information, len(information)):
            raise ctypes.WinError(ctypes.get_last_error())
    finally:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def unlink_posix(path: str) -> None:
    if not os_names.ON_WINDOWS:
        if os.path.isdir(path) and not os.path.islink(path):
            os.rmdir(path)
        else:
            os.unlink(path)
        return
    flags = struct.pack(DISPOSITION_LAYOUT, DISPOSITION_DELETE_POSIX_IGNORE_READONLY)
    set_with_delete_access(path, FILE_DISPOSITION_INFO_EX, flags)


FSCTL_GET_REPARSE_POINT = 0x000900A8
INVALID_FILE_ATTRIBUTES = 0xFFFFFFFF
REPARSE_BUFFER_BYTES = 16 * 1024


def attributes(path: str) -> int | None:
    if not os_names.ON_WINDOWS:
        return None
    import ctypes

    found = ctypes.windll.kernel32.GetFileAttributesW(path)
    return None if found == INVALID_FILE_ATTRIBUTES else int(found)


def symlink_target(path: str) -> str | None:
    try:
        return os.readlink(path) if os.path.islink(path) else None
    except OSError:
        return None


def reparse_data(path: str) -> bytes | None:
    if not os_names.ON_WINDOWS:
        return None
    import ctypes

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


def is_own_folder(entry: os.DirEntry[str]) -> bool:
    return entry.is_dir(follow_symlinks=False) and not entry.is_junction()


def listed_entries(path: str) -> list[ListedEntry]:
    found = []
    with os.scandir(path) as listing:
        for entry in listing:
            with contextlib.suppress(FileNotFoundError):
                status = entry.stat()
                stamp = status.st_size, status.st_mtime_ns
                found.append(ListedEntry(entry.name, is_own_folder(entry), status.st_mtime, stamp))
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
    if os_names.ON_WINDOWS:
        return os.stat(path).st_birthtime
    born = getattr(os.stat(path), BIRTH_TIME, None)
    if born is None and hasattr(os, EXTENDED_STATUS):
        born = os.statx(path, os.STATX_BTIME).stx_btime
    if born is None:
        raise OSError(errno.ENOTSUP, os.strerror(errno.ENOTSUP), path)
    return float(born)


def size(path: str) -> int:
    return os.path.getsize(path)


def make_temp_dir(prefix: str, folder: str) -> str:
    import tempfile

    return tempfile.mkdtemp(prefix=prefix, dir=folder)


def clear_read_only_and_retry(func: Callable[[str], object], path: str, _: BaseException) -> None:
    os.chmod(path, stat.S_IWRITE)
    func(path)


def remove_tree(path: str) -> None:
    import shutil

    shutil.rmtree(path, onexc=clear_read_only_and_retry)


def write_temp_text(folder: str, suffix: str, text: str) -> str:
    import tempfile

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
    import tempfile

    return tempfile.gettempdir()


def read_text(
    path: str, encoding: str = text_lines.UTF8, errors: str = text_lines.STRICT, newline: str | None = None
) -> str:
    with open(path, encoding=encoding, errors=errors, newline=newline, opener=READER) as handle:
        return handle.read()


def read_first_line(path: str) -> str:
    with open(path, encoding=text_lines.UTF8, opener=READER) as handle:
        return handle.readline()


class PosixLocks(Protocol):
    @property
    def LOCK_SH(self) -> int: ...

    @property
    def LOCK_EX(self) -> int: ...

    @property
    def LOCK_NB(self) -> int: ...

    @property
    def F_WRLCK(self) -> int: ...

    @property
    def F_GETLK(self) -> int: ...

    @property
    def F_UNLCK(self) -> int: ...

    def flock(self, fd: int, operation: int, /) -> None: ...

    def fcntl(self, fd: int, cmd: int, arg: bytes, /) -> bytes: ...


def posix_locks() -> PosixLocks:
    locks: PosixLocks = module_io.imported(os_names.POSIX_LOCKS)
    return locks


def windows_first_byte(path: str) -> bytes:
    with open(path, READ_BYTES, opener=READER) as handle:
        return handle.read(FIRST_BYTE_LENGTH)


def flock_first_byte(path: str) -> bytes:
    locks = posix_locks()
    with open(path, READ_BYTES, opener=READER) as handle:
        try:
            locks.flock(handle.fileno(), locks.LOCK_SH | locks.LOCK_NB)
        except BlockingIOError as error:
            raise PermissionError(path) from error
        return handle.read(FIRST_BYTE_LENGTH)


def range_first_byte(path: str) -> bytes:
    locks = posix_locks()
    query = struct.pack(LINUX_FLOCK, locks.F_WRLCK, os.SEEK_SET, FIRST_BYTE_START, FIRST_BYTE_LENGTH, NO_PID)
    with open(path, READ_BYTES, opener=READER) as handle:
        answer = locks.fcntl(handle.fileno(), locks.F_GETLK, query)
        if struct.unpack(LINUX_FLOCK, answer)[LINUX_TYPE_FIELD] != locks.F_UNLCK:
            raise PermissionError(path)
        return handle.read(FIRST_BYTE_LENGTH)


def platform_first_byte() -> Callable[[str], bytes]:
    if os_names.ON_WINDOWS:
        return windows_first_byte
    if sys.platform == os_names.MACOS:
        return flock_first_byte
    return range_first_byte


read_first_byte = platform_first_byte()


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
    appending_io.append_text(path, text, text_lines.UTF8, newline)


def replace(source: str, target: str) -> None:
    if not os_names.ON_WINDOWS:
        os.replace(source, target)
        return
    name = os.path.abspath(target).encode(WIDE_CHARACTERS, LONE_SURROGATES)
    lead = struct.pack(RENAME_LAYOUT, RENAME_REPLACE_POSIX, NO_ROOT_FOLDER, len(name))
    set_with_delete_access(source, FILE_RENAME_INFO_EX, lead + name + WIDE_END)


LOCK_SUFFIX: Final = ".lock"
APPEND_BYTES: Final = "ab"
LOCKFILE_EXCLUSIVE_LOCK = 2
LOCK_RESERVED = 0
LOCKED_RANGE_LOW = 1
LOCKED_RANGE_HIGH = 0


def wait_for_windows_lock(handle: BinaryIO) -> None:
    if not os_names.ON_WINDOWS:
        posix_lock(handle)
        return
    import ctypes
    import msvcrt

    class Overlapped(ctypes.Structure):
        _fields_ = (
            (INTERNAL_FIELD, ctypes.c_void_p),
            (INTERNAL_HIGH_FIELD, ctypes.c_void_p),
            (OFFSET_FIELD, ctypes.c_ulong),
            (OFFSET_HIGH_FIELD, ctypes.c_ulong),
            (EVENT_FIELD, ctypes.c_void_p),
        )

    kernel = ctypes.WinDLL(KERNEL32, use_last_error=True)
    region = Overlapped()
    if not kernel.LockFileEx(
        ctypes.c_void_p(msvcrt.get_osfhandle(handle.fileno())),
        LOCKFILE_EXCLUSIVE_LOCK,
        LOCK_RESERVED,
        LOCKED_RANGE_LOW,
        LOCKED_RANGE_HIGH,
        ctypes.byref(region),
    ):
        raise ctypes.WinError(ctypes.get_last_error())


def windows_lock(handle: BinaryIO, waits: bool = True) -> bool:
    if not os_names.ON_WINDOWS:
        return posix_lock(handle, waits)
    import msvcrt

    handle.seek(FIRST_BYTE_START)
    try:
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, LOCKED_RANGE_LOW)
    except PermissionError:
        if waits:
            wait_for_windows_lock(handle)
        return waits
    return True


def posix_lock(handle: BinaryIO, waits: bool = True) -> bool:
    locks = posix_locks()
    try:
        locks.flock(handle.fileno(), locks.LOCK_EX if waits else locks.LOCK_EX | locks.LOCK_NB)
    except BlockingIOError:
        if waits:
            raise
        return False
    return True


lock_exclusive = windows_lock if os_names.ON_WINDOWS else posix_lock


def same_file(handle: BinaryIO, path: str) -> bool:
    try:
        listed = os.stat(path)
    except FileNotFoundError:
        return False
    held = os.fstat(handle.fileno())
    return (held.st_dev, held.st_ino) == (listed.st_dev, listed.st_ino)


@contextlib.contextmanager
def held_lock(path: str, waits: bool) -> Iterator[bool]:
    lock = path + LOCK_SUFFIX
    while True:
        with open(lock, APPEND_BYTES) as handle:
            if not lock_exclusive(handle, waits):
                yield False
                return
            if same_file(handle, lock):
                yield True
                return


@contextlib.contextmanager
def exclusive(path: str) -> Iterator[None]:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with held_lock(path, waits=True):
        yield


@contextlib.contextmanager
def try_exclusive(path: str) -> Iterator[bool]:
    with held_lock(path, waits=False) as held:
        yield held


def zip_names(path: str) -> list[str]:
    import zipfile

    with zipfile.ZipFile(path) as archive:
        return archive.namelist()


def zip_sizes(path: str) -> list[tuple[str, int]]:
    import zipfile

    with zipfile.ZipFile(path) as archive:
        return [(info.filename, info.file_size) for info in archive.infolist()]


def write_zip(path: str, members: Sequence[tuple[str, str]]) -> None:
    import zipfile

    with zipfile.ZipFile(path, ZIP_WRITE, zipfile.ZIP_DEFLATED) as archive:
        for source, name in members:
            archive.write(source, name)


def zip_first_bad_entry(path: str) -> str | None:
    import zipfile

    with zipfile.ZipFile(path) as archive:
        return archive.testzip()


def zip_read(path: str, name: str) -> bytes:
    import zipfile

    with zipfile.ZipFile(path) as archive:
        return archive.read(name)


def copy_file(source: str, target: str) -> None:
    import shutil

    shutil.copy2(source, target)


def remove(path: str) -> None:
    os.remove(path)
