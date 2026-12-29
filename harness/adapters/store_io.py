import contextlib
import dataclasses
import os
import sqlite3
import threading
from collections.abc import Iterator, Sequence
from typing import Any, Final

from harness.adapters import file_io
from harness.ports import StoreError
from harness.shared import sqlite_words

NO_BUSY_WAIT: Final = 0
WAL_SUFFIX: Final = "-wal"
CHECKPOINT_LOG_BYTES: Final = 1024 * 1024
SHARED_MEMORY_SUFFIX: Final = "-shm"
CORRUPT_PREFIX: Final = "SQLITE_CORRUPT"
NOT_A_DATABASE: Final = "SQLITE_NOTADB"
ERROR_NAME: Final = "sqlite_errorname"
STALE_SNAPSHOT: Final = "the store's read snapshot closed before this read"


def is_corrupt(error: sqlite3.Error) -> bool:
    name = getattr(error, ERROR_NAME, None)
    return isinstance(name, str) and (name.startswith(CORRUPT_PREFIX) or name == NOT_A_DATABASE)


@contextlib.contextmanager
def raised_as_os_error() -> Iterator[None]:
    try:
        yield
    except sqlite3.Error as error:
        raise StoreError(str(error), corrupt=is_corrupt(error)) from error


HELD_CONNECTIONS: dict[tuple[str, int], sqlite3.Connection | None] = {}


@dataclasses.dataclass(frozen=True)
class Shared:
    connection: sqlite3.Connection
    turn: threading.Lock


SNAPSHOTS: dict[str, Shared] = {}


def held_key(store: str) -> tuple[str, int]:
    return store, threading.get_ident()


def connect(store: str) -> sqlite3.Connection:
    os.makedirs(os.path.dirname(os.path.abspath(store)), exist_ok=True)
    connection = sqlite3.connect(store, timeout=NO_BUSY_WAIT, isolation_level=None, check_same_thread=False)
    try:
        for pragma in sqlite_words.CONNECTION_PRAGMAS:
            connection.execute(pragma)
    except sqlite3.Error:
        connection.close()
        raise
    return connection


def taken_connection(store: str) -> sqlite3.Connection:
    held = HELD_CONNECTIONS.get(held_key(store))
    if held is None:
        return connect(store)
    HELD_CONNECTIONS[held_key(store)] = None
    return held


def pinned_connection(store: str) -> sqlite3.Connection:
    with raised_as_os_error():
        connection = taken_connection(store)
        try:
            connection.execute(sqlite_words.BEGIN_READ)
            connection.execute(sqlite_words.PIN_READ).fetchall()
        except sqlite3.Error:
            connection.close()
            raise
    return connection


def log_owes_a_checkpoint(store: str) -> bool:
    try:
        return os.path.getsize(store + WAL_SUFFIX) >= CHECKPOINT_LOG_BYTES
    except FileNotFoundError:
        return False


def closed_keeping_the_log(connection: sqlite3.Connection) -> None:
    connection.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
    connection.close()


@contextlib.contextmanager
def snapshot(store: str) -> Iterator[Shared]:
    shared = SNAPSHOTS[store] = Shared(pinned_connection(store), threading.Lock())
    try:
        yield shared
    finally:
        with shared.turn:
            if SNAPSHOTS.get(store) is shared:
                del SNAPSHOTS[store]
            if log_owes_a_checkpoint(store):
                with file_io.exclusive(store):
                    shared.connection.close()
            else:
                closed_keeping_the_log(shared.connection)


def closed_held(store: str) -> None:
    connection = HELD_CONNECTIONS.get(held_key(store))
    if connection is not None:
        closed_keeping_the_log(connection)
        HELD_CONNECTIONS[held_key(store)] = None


@contextlib.contextmanager
def locked(store: str) -> Iterator[None]:
    with file_io.exclusive(store):
        HELD_CONNECTIONS[held_key(store)] = None
        try:
            yield
        finally:
            closed_held(store)
            del HELD_CONNECTIONS[held_key(store)]


@contextlib.contextmanager
def connected(store: str) -> Iterator[sqlite3.Connection]:
    key = held_key(store)
    if key not in HELD_CONNECTIONS:
        with contextlib.closing(connect(store)) as connection:
            yield connection
        return
    held = HELD_CONNECTIONS[key]
    if held is None:
        held = HELD_CONNECTIONS[key] = connect(store)
    yield held


def stale_snapshot() -> StoreError:
    return StoreError(STALE_SNAPSHOT, corrupt=False, stale=True)


def snapshot_read(shared: Shared, store: str, statement: str, values: Sequence[Any]) -> list[tuple[Any, ...]]:
    with raised_as_os_error(), shared.turn:
        if SNAPSHOTS.get(store) is not shared:
            raise stale_snapshot()
        return shared.connection.execute(statement, values).fetchall()


def pinned_read(store: str, snapshot: object, statement: str, values: Sequence[Any]) -> list[tuple[Any, ...]]:
    if not isinstance(snapshot, Shared):
        raise stale_snapshot()
    return snapshot_read(snapshot, store, statement, values)


def read(store: str, statement: str, values: Sequence[Any]) -> list[tuple[Any, ...]]:
    with raised_as_os_error(), connected(store) as connection:
        return connection.execute(statement, values).fetchall()


def write(store: str, statements: Sequence[tuple[str, Sequence[Any]]]) -> None:
    with raised_as_os_error(), connected(store) as connection:
        connection.execute(sqlite_words.BEGIN_WRITE)
        try:
            for statement, values in statements:
                connection.execute(statement, values)
        except BaseException:
            connection.execute(sqlite_words.ROLLBACK_WRITE)
            raise
        connection.execute(sqlite_words.COMMIT_WRITE)


def group_files(store: str) -> tuple[str, ...]:
    return (store, store + WAL_SUFFIX, store + SHARED_MEMORY_SUFFIX)


def remove(store: str) -> None:
    closed_held(store)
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


def refresh(store: str) -> None:
    os.utime(store)


def remove_lock(store: str) -> None:
    os.remove(store + file_io.LOCK_SUFFIX)
