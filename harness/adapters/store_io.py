import contextlib
import os
import sqlite3
from collections.abc import Iterator, Sequence
from typing import Any, Final

from harness.adapters import file_io
from harness.ports import StoreError
from harness.shared import sqlite_words

NO_BUSY_WAIT: Final = 0
WAL_SUFFIX: Final = "-wal"
SHARED_MEMORY_SUFFIX: Final = "-shm"
CORRUPT_PREFIX: Final = "SQLITE_CORRUPT"
NOT_A_DATABASE: Final = "SQLITE_NOTADB"
ERROR_NAME: Final = "sqlite_errorname"


def is_corrupt(error: sqlite3.Error) -> bool:
    name = getattr(error, ERROR_NAME, None)
    return isinstance(name, str) and (name.startswith(CORRUPT_PREFIX) or name == NOT_A_DATABASE)


@contextlib.contextmanager
def raised_as_os_error() -> Iterator[None]:
    try:
        yield
    except sqlite3.Error as error:
        raise StoreError(str(error), corrupt=is_corrupt(error)) from error


def locked(store: str) -> contextlib.AbstractContextManager[None]:
    return file_io.exclusive(store)


def read(store: str, statement: str, values: Sequence[Any]) -> list[tuple[Any, ...]]:
    with raised_as_os_error():
        connection = sqlite3.connect(store, timeout=NO_BUSY_WAIT, isolation_level=None)
        try:
            return connection.execute(statement, values).fetchall()
        finally:
            connection.close()


def write(store: str, statements: Sequence[tuple[str, Sequence[Any]]]) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(store)), exist_ok=True)
    with raised_as_os_error():
        connection = sqlite3.connect(store, timeout=NO_BUSY_WAIT, isolation_level=None)
        try:
            connection.execute(sqlite_words.WAL_MODE)
            connection.execute(sqlite_words.BEGIN_WRITE)
            try:
                for statement, values in statements:
                    connection.execute(statement, values)
            except BaseException:
                connection.execute(sqlite_words.ROLLBACK_WRITE)
                raise
            connection.execute(sqlite_words.COMMIT_WRITE)
        finally:
            connection.close()


def group_files(store: str) -> tuple[str, ...]:
    return (store, store + WAL_SUFFIX, store + SHARED_MEMORY_SUFFIX)


def remove(store: str) -> None:
    for member in group_files(store):
        with contextlib.suppress(FileNotFoundError):
            os.remove(member)


def try_locked(store: str) -> contextlib.AbstractContextManager[bool]:
    return file_io.try_exclusive(store)


def newest_change(store: str) -> float | None:
    stamps = []
    for member in group_files(store):
        with contextlib.suppress(FileNotFoundError):
            stamps.append(os.path.getmtime(member))
    return max(stamps, default=None)


def remove_lock(store: str) -> None:
    os.remove(store + file_io.LOCK_SUFFIX)
