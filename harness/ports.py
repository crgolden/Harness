from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import AbstractContextManager
from typing import Any, BinaryIO, NamedTuple, Protocol

from harness.shared import text_lines

type ErrorRecorder = Callable[[BaseException], object]
type Statement = tuple[str, Sequence[Any]]


class StoreError(OSError):
    def __init__(self, message: str, *, corrupt: bool, stale: bool = False) -> None:
        super().__init__(message)
        self.corrupt = corrupt
        self.stale = stale


class StoreReads(Protocol):
    def read(self, store: str, statement: str, values: Sequence[Any]) -> list[tuple[Any, ...]]: ...


class Stores(StoreReads, Protocol):
    def locked(self, store: str) -> AbstractContextManager[None]: ...

    def snapshot(self, store: str) -> AbstractContextManager[object]: ...

    def pinned_read(
        self, store: str, snapshot: object, statement: str, values: Sequence[Any]
    ) -> list[tuple[Any, ...]]: ...

    def write(self, store: str, statements: Sequence[Statement]) -> None: ...

    def remove(self, store: str) -> None: ...


class TextFiles(Protocol):
    def read_text(self, path: str) -> str: ...

    def write_text(self, path: str, text: str) -> None: ...


class ListedTextFiles(TextFiles, Protocol):
    def list_dir(self, path: str) -> list[str]: ...


class FileChecks(Protocol):
    def is_file(self, path: str) -> bool: ...


class SourceFiles(ListedTextFiles, FileChecks, Protocol): ...


class FolderChecks(Protocol):
    def is_dir(self, path: str) -> bool: ...


class WorkingFolder(Protocol):
    def cwd(self) -> str: ...


class AtomicWrites(Protocol):
    def make_dirs(self, path: str) -> None: ...

    def write_temp_bytes(self, folder: str, suffix: str, data: bytes) -> str: ...

    def replace(self, source: str, target: str) -> None: ...

    def replace_existing(self, source: str, target: str) -> None: ...

    def remove(self, path: str) -> None: ...


class RecordFolders(ListedTextFiles, FolderChecks, AtomicWrites, Protocol): ...


class GrowingFiles(Protocol):
    def size(self, path: str) -> int: ...

    def read_bytes_from(self, path: str, offset: int) -> bytes: ...


class OpenedFiles(Protocol):
    def opened(self, path: str) -> AbstractContextManager[BinaryIO]: ...


class ByteLines(Protocol):
    def byte_lines_from(self, path: str, offset: int) -> Iterator[bytes]: ...


class LatchFiles(GrowingFiles, FolderChecks, AtomicWrites, Protocol):
    def read_text(self, path: str) -> str: ...


class Ran(Protocol):
    @property
    def returncode(self) -> int | None: ...

    @property
    def stdout(self) -> str | None: ...


class GitCalls(Protocol):
    def git(self, checkout: str | None, *arguments: str) -> Ran: ...


class ProcessRuns(Protocol):
    def run(self, arguments: Sequence[str], *, env: Mapping[str, str] | None = None) -> Ran: ...


class Reported(Ran, Protocol):
    @property
    def stderr(self) -> str | None: ...


class ReportedGit(Protocol):
    def git(self, checkout: str | None, *arguments: str) -> Reported: ...


class ReportedRuns(Protocol):
    def run(self, arguments: Sequence[str], *, timeout: float | None = None) -> Reported: ...


class ProcessState(Protocol):
    @property
    def opened(self) -> bool: ...

    @property
    def access_denied(self) -> bool: ...

    @property
    def created(self) -> int | None: ...

    @property
    def began(self) -> float | None: ...

    @property
    def active(self) -> bool: ...


class ReplacedFiles(AtomicWrites, Protocol):
    def read_text(self, path: str) -> str: ...


class StreamedLines(Protocol):
    def stream_lines(self, path: str, errors: str = text_lines.STRICT) -> Iterator[str]: ...


class ReadFiles(FileChecks, StreamedLines, Protocol):
    def read_text(self, path: str) -> str: ...


class TreeLines(StreamedLines, Protocol):
    def walk(self, root: str) -> Iterator[tuple[str, list[str], list[str]]]: ...


class ConfigTree(TreeLines, FolderChecks, Protocol): ...


class LogAppends(Protocol):
    def make_dirs(self, path: str) -> None: ...

    def append_text(self, path: str, text: str) -> None: ...


class PathProbes(Protocol):
    def exists(self, path: str) -> bool: ...

    def long_name(self, path: str) -> str: ...

    def temp_dir(self) -> str: ...


class FolderListing(FolderChecks, Protocol):
    def list_dir(self, path: str) -> list[str]: ...


class RecordListing(FolderListing, PathProbes, Protocol): ...


class ListedEntry(NamedTuple):
    name: str
    is_folder: bool
    modified: float
    stamp: tuple[int, int]


class FolderEntries(Protocol):
    def listed_entries(self, path: str) -> list[ListedEntry]: ...


class FirstLines(Protocol):
    def read_first_line(self, path: str) -> str: ...


class RealPaths(Protocol):
    def real_path(self, path: str) -> str: ...


class PathChecks(Protocol):
    def exists(self, path: str) -> bool: ...


class WorktreeFolders(FolderListing, PathChecks, Protocol): ...


class LedgerFiles(PathChecks, StreamedLines, Protocol):
    def read_lines(self, path: str) -> list[str]: ...

    def append_text(self, path: str, text: str, newline: str | None = None) -> None: ...


class ReadDocs(PathChecks, Protocol):
    def read_text(self, path: str) -> str: ...


class TreeRemoval(Protocol):
    def entry_exists(self, path: str) -> bool: ...

    def is_dir(self, path: str) -> bool: ...

    def is_link(self, path: str) -> bool: ...

    def is_junction(self, path: str) -> bool: ...

    def subfolders_and_files(self, path: str) -> list[tuple[str, bool]]: ...

    def unlink_posix(self, path: str) -> None: ...

    def remove_tree(self, path: str) -> None: ...

    def files_under(self, folder: str) -> list[str]: ...


class FixtureRemoval(PathProbes, TreeRemoval, Protocol): ...


class LinkTree(Protocol):
    def walk(self, root: str) -> Iterator[tuple[str, list[str], list[str]]]: ...

    def attributes(self, path: str) -> int | None: ...

    def reparse_data(self, path: str) -> bytes | None: ...

    def symlink_target(self, path: str) -> str | None: ...
