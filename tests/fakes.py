import collections
import contextlib
import functools
import inspect
import io
import itertools
import os
import re
import sqlite3
import stat
import threading
import types
import weakref
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import BinaryIO, NoReturn

from harness.hooks import transcript_read_lint
from harness.ports import ListedEntry, StoreError
from harness.shared import allowed_paths, claude_temp, env_names, harness_root, sqlite_words, text_lines
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from tests import operator_signer
from tests.words import DRIVE_MARK, folder, word

CR = "\r"
CRLF = CR + text_lines.LINE_END
EVERY_INSTRUCTION = 1
CONTINUE_STATEMENT = 0
NOTHING_COUNTED = 0
READ_TO_END = -1


class StampedTexts(dict[str, str]):
    def __init__(
        self, touch: Callable[[str, bool], None], birth: Callable[[str], None], texts: Mapping[str, str]
    ) -> None:
        super().__init__(texts)
        self.touch, self.birth = touch, birth
        for path in texts:
            touch(path, True)
            birth(path)

    def __setitem__(self, path: str, text: str) -> None:
        fresh = path not in self
        super().__setitem__(path, text)
        self.touch(path, fresh)
        if fresh:
            self.birth(path)

    def __delitem__(self, path: str) -> None:
        super().__delitem__(path)
        self.touch(os.path.dirname(path), True)


class WholeDriveListedError(Exception):
    pass


def is_whole_drive(path: str) -> bool:
    name = os.path.basename(os.path.normpath(path))
    return not name or name.endswith(DRIVE_MARK)


class FakeFiles:
    def __init__(self, texts: dict[str, str] | None = None) -> None:
        self.ticks = itertools.count()
        self.write_ticks: dict[str, float] = {}
        self.born = float(next(self.ticks))
        self.births: dict[str, float] = {}
        self.texts: dict[str, str] = StampedTexts(self.touch, self.birth, texts or {})
        self.created: set[str] = set()
        self.folders: set[str] = set()
        self.links: dict[str, bytes] = {}
        self.symlinks: dict[str, str] = {}
        self.held: set[str] = set()
        self.exclusive_paths: list[str] = []
        self.long_names: dict[str, str] = {}
        self.stamps: dict[str, float] = {}
        self.zips: dict[str, list[tuple[str, bytes]]] = {}
        self.temp = folder(word())
        self.working = folder(word())

    def cwd(self) -> str:
        return self.working

    def exists(self, path: str) -> bool:
        self.noted(path)
        return os.path.normpath(path) in self.known()

    def entry_exists(self, path: str) -> bool:
        return self.exists(path)

    def long_name(self, path: str) -> str:
        return self.long_names.get(os.path.normpath(path), path) if self.exists(path) else path

    def temp_dir(self) -> str:
        return self.temp

    def make_temp_dir(self, prefix: str, folder: str) -> str:
        made = os.path.join(folder, prefix + generated.lowercase_token())
        self.folders.add(os.path.normpath(made))
        self.touch(made)
        return made

    def real_path(self, path: str) -> str:
        self.noted(path)
        return os.path.normpath(path)

    def is_link(self, path: str) -> bool:
        self.noted(path)
        return False

    def is_junction(self, path: str) -> bool:
        self.noted(path)
        return os.path.normpath(path) in self.links

    def subfolders_and_files(self, path: str) -> list[tuple[str, bool]]:
        if is_whole_drive(path):
            raise WholeDriveListedError(path)
        entries = [os.path.join(path, name) for name in self.list_dir(path)]
        return [(entry, self.is_dir(entry) and not self.is_junction(entry)) for entry in entries]

    def unlink_posix(self, path: str) -> None:
        self.noted(path)
        entry = os.path.normpath(path)
        if entry in self.held:
            raise PermissionError(path)
        if entry in self.links:
            del self.links[entry]
            self.folders.discard(entry)
        elif entry in self.file_paths():
            for name in [name for name in list(self.texts) if os.path.normpath(name) == entry]:
                del self.texts[name]
        elif entry in self.known():
            if any(allowed_paths.beneath(name, entry) for name in self.known()):
                raise OSError(path)
            self.folders.discard(entry)
        else:
            raise FileNotFoundError(path)

    def remove_tree(self, path: str) -> None:
        top = os.path.normpath(path)
        for name in [name for name in list(self.texts) if within(name, top)]:
            self.noted(name)
            del self.texts[name]
        self.folders = {name for name in list(self.folders) if not within(name, top)}
        self.links = {name: data for name, data in list(self.links.items()) if not within(name, top)}

    def files_under(self, folder: str) -> list[str]:
        top = os.path.normpath(folder)
        return sorted(name for name in self.file_paths() if allowed_paths.beneath(name, top))

    def stored(self, path: str) -> str:
        self.noted(path)
        if path in self.texts:
            return self.texts[path]
        wanted = os.path.normpath(path)
        for name, text in list(self.texts.items()):
            if os.path.normpath(name) == wanted:
                return text
        raise FileNotFoundError(path)

    def stored_bytes(self, path: str) -> bytes:
        return self.stored(path).encode(text_lines.UTF8, text_lines.SURROGATE_ESCAPE)

    def keep_bytes(self, path: str, data: bytes) -> None:
        self.noted(path)
        self.texts[path] = data.decode(text_lines.UTF8, text_lines.SURROGATE_ESCAPE)

    def read_text(self, path: str, errors: str = text_lines.STRICT) -> str:
        return self.stored(path).replace(CRLF, text_lines.LINE_END).replace(CR, text_lines.LINE_END)

    def write_text(self, path: str, text: str) -> None:
        self.noted(path)
        self.texts[path] = text

    def write_temp_text(self, folder: str, suffix: str, text: str) -> str:
        path = os.path.join(folder, generated.lowercase_token() + suffix)
        while self.exists(path):
            path = os.path.join(folder, generated.lowercase_token() + suffix)
        self.texts[path] = text
        return path

    def create_new(self, path: str) -> None:
        if self.exists(path):
            raise FileExistsError(path)
        self.created.add(os.path.normpath(path))
        self.keep_bytes(path, b"")
        self.touch(path)

    def read_first_line(self, path: str) -> str:
        for line in self.stream_lines(path):
            return line
        return self.read_text(path)

    def append_text(self, path: str, text: str, newline: str | None = None) -> None:
        self.noted(path)
        self.texts[path] = self.texts[path] + text if path in self.texts else text

    def read_lines(self, path: str, errors: str = text_lines.STRICT) -> list[str]:
        return list(self.stream_lines(path, errors))

    def read_text_head(self, path: str, limit: int, encoding: str, errors: str) -> str:
        return self.read_text(path).encode()[:limit].decode(errors=text_lines.REPLACE)

    def write_temp_bytes(self, folder: str, suffix: str, data: bytes) -> str:
        path = os.path.join(folder, generated.lowercase_token() + suffix)
        self.keep_bytes(path, data)
        return path

    def replace(self, source: str, target: str) -> None:
        self.noted(source)
        self.noted(target)
        if source not in self.texts:
            raise FileNotFoundError(source)
        moved = self.texts[source]
        del self.texts[source]
        self.texts[target] = moved

    def copy_file(self, source: str, target: str) -> None:
        self.noted(target)
        self.texts[target] = self.stored(source)

    def remove(self, path: str) -> None:
        self.noted(path)
        entry = os.path.normpath(path)
        if path not in self.texts and entry not in self.created:
            raise FileNotFoundError(path)
        self.texts.pop(path, None)
        self.created.discard(entry)
        self.stamps.pop(entry, None)

    def is_file(self, path: str) -> bool:
        self.noted(path)
        return os.path.normpath(path) in self.file_paths()

    def is_dir(self, path: str) -> bool:
        self.noted(path)
        path = os.path.normpath(path)
        return path in self.known() and path not in self.file_paths()

    def make_dirs(self, path: str) -> None:
        self.folders.add(os.path.normpath(path))
        self.touch(path)

    def make_link(self, path: str, reparse: bytes) -> None:
        self.make_dirs(path)
        self.links[os.path.normpath(path)] = reparse

    def make_symlink(self, path: str, target: str) -> None:
        self.make_dirs(path)
        self.symlinks[os.path.normpath(path)] = target

    def symlink_target(self, path: str) -> str | None:
        return self.symlinks.get(os.path.normpath(path))

    def attributes(self, path: str) -> int | None:
        self.noted(path)
        path = os.path.normpath(path)
        if path in self.symlinks:
            return None
        if path in self.links:
            return stat.FILE_ATTRIBUTE_DIRECTORY | stat.FILE_ATTRIBUTE_REPARSE_POINT
        if path in self.file_paths():
            return stat.FILE_ATTRIBUTE_ARCHIVE
        return stat.FILE_ATTRIBUTE_DIRECTORY if path in self.known() else None

    def reparse_data(self, path: str) -> bytes | None:
        self.noted(path)
        return self.links.get(os.path.normpath(path))

    def stream_lines(self, path: str, errors: str = text_lines.STRICT) -> Iterator[str]:
        *ended, last = self.read_text(path).split(text_lines.LINE_END)
        yield from (line + text_lines.LINE_END for line in ended)
        if last:
            yield last

    def modified(self, path: str) -> float:
        self.noted(path)
        if not self.exists(path):
            raise FileNotFoundError(path)
        return self.moment_of(path)

    def moment_of(self, path: str) -> float:
        entry = os.path.normpath(path)
        if entry in self.stamps:
            return self.stamps[entry]
        return self.write_ticks.get(entry, self.born)

    def birth(self, path: str) -> None:
        entry = os.path.normpath(path)
        self.births[entry] = self.write_ticks[entry]

    def born_at(self, path: str) -> float:
        if not self.is_file(path):
            raise FileNotFoundError(path)
        return self.births[os.path.normpath(path)]

    def touch(self, path: str, created: bool = True) -> None:
        tick = float(next(self.ticks))
        entry = os.path.normpath(path)
        for each in (entry, *parents(entry)) if created else (entry,):
            self.write_ticks[each] = tick

    def size(self, path: str) -> int:
        return len(self.stored_bytes(path))

    def stamp(self, path: str) -> tuple[int, int] | None:
        return self.content_stamp(path)

    def content_stamp(self, path: str) -> tuple[int, int] | None:
        try:
            data = self.stored_bytes(path)
        except FileNotFoundError:
            return None
        return len(data), hash(data)

    def read_bytes_from(self, path: str, offset: int) -> bytes:
        return self.stored_bytes(path)[offset:]

    def read_bytes(self, path: str) -> bytes:
        return self.stored_bytes(path)

    def byte_lines_from(self, path: str, offset: int) -> Iterator[bytes]:
        *ended, last = self.read_bytes(path)[offset:].split(text_lines.LINE_END.encode())
        yield from (line + text_lines.LINE_END.encode() for line in ended)
        if last:
            yield last

    def read_byte_range(self, path: str, begin: int, end: int) -> bytes:
        return self.read_bytes(path)[begin:end]

    @contextlib.contextmanager
    def opened(self, path: str) -> Iterator[BinaryIO]:
        yield self.handle(path, self.read_bytes(path))

    def handle(self, path: str, data: bytes) -> BinaryIO:
        return FileHandle(data)

    @contextlib.contextmanager
    def exclusive(self, path: str) -> Iterator[None]:
        self.exclusive_paths.append(path)
        try:
            yield
        finally:
            self.exclusive_paths.remove(path)

    def write_bytes(self, path: str, data: bytes) -> None:
        self.keep_bytes(path, data)

    def write_zip(self, path: str, members: Sequence[tuple[str, str]]) -> None:
        self.zips[os.path.normpath(path)] = [(name, self.read_bytes(source)) for source, name in members]
        self.touch(path)

    def zip_first_bad_entry(self, path: str) -> str | None:
        self.archive(path)
        return None

    def zip_names(self, path: str) -> list[str]:
        return [name for name, _ in self.archive(path)]

    def zip_sizes(self, path: str) -> list[tuple[str, int]]:
        return [(name, len(data)) for name, data in self.archive(path)]

    def zip_read(self, path: str, name: str) -> bytes:
        found = [data for entry, data in self.archive(path) if entry == name]
        if not found:
            raise KeyError(name)
        *_, newest = found
        return newest

    def archive(self, path: str) -> list[tuple[str, bytes]]:
        key = os.path.normpath(path)
        if key not in self.zips:
            raise FileNotFoundError(path)
        return self.zips[key]

    def list_dir(self, path: str) -> list[str]:
        folder = os.path.normpath(path)
        inside = [name for name in self.known() if allowed_paths.beneath(name, folder)]
        if folder not in self.folders and not inside:
            raise FileNotFoundError(path)
        return sorted({top_part(os.path.relpath(name, folder)) for name in inside})

    def read_first_byte(self, path: str) -> bytes:
        if os.path.normpath(path) in self.held:
            raise PermissionError(path)
        data = self.read_bytes(path)
        for byte in data:
            return bytes((byte,))
        return data

    def list_stamps(self, path: str) -> list[tuple[str, int, int]]:
        folder = os.path.normpath(path)
        return [(name, *self.entry_stamp(os.path.join(folder, name))) for name in self.list_dir(folder)]

    def dated_entries(self, path: str, start: int, limit: int) -> list[tuple[str, bool, float]]:
        folder = os.path.normpath(path)
        named = [(name, os.path.join(folder, name)) for name in self.list_dir(folder)[start : start + limit]]
        return [(name, self.is_dir(entry), self.modified(entry)) for name, entry in named]

    def entry_stamp(self, path: str) -> tuple[int, int]:
        return self.content_stamp(path) or (len(self.list_dir(path)), hash(os.path.normpath(path)))

    def listed_entries(self, path: str) -> list[ListedEntry]:
        if is_whole_drive(path):
            raise WholeDriveListedError(path)
        folder = os.path.normpath(path)
        named = [(name, os.path.join(folder, name)) for name in self.list_dir(folder)]
        return [
            ListedEntry(
                name, self.is_dir(entry) and entry not in self.links, self.moment_of(entry), self.entry_stamp(entry)
            )
            for name, entry in named
        ]

    def walk(self, root: str) -> Iterator[tuple[str, list[str], list[str]]]:
        root = os.path.normpath(root)
        names = self.file_names(root)
        inside = [path for path in self.known() if allowed_paths.beneath(path, root)]
        children = sorted({top_part(os.path.relpath(path, root)) for path in inside} - names)
        yield root, children, sorted(names)
        for child in children:
            yield from self.walk(os.path.join(root, child))

    def file_paths(self) -> set[str]:
        return {os.path.normpath(name) for name in list(self.texts)} | set(self.zips) | self.created

    def known(self) -> set[str]:
        found = self.file_paths() | self.folders
        return found | {parent for path in found for parent in parents(path)}

    def noted(self, path: str) -> None:
        entry = os.path.normpath(path)
        if entry in self.file_paths() or entry not in self.known():
            note_access(path)

    def file_names(self, folder: str) -> set[str]:
        return {os.path.basename(path) for path in self.file_paths() if os.path.dirname(path) == folder}


class LookedUpFiles(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.looked_up: list[str] = []

    def is_file(self, path: str) -> bool:
        self.looked_up.append(os.path.normpath(path))
        return super().is_file(path)

    def modified(self, path: str) -> float:
        self.looked_up.append(os.path.normpath(path))
        return super().modified(path)

    def stamp(self, path: str) -> tuple[int, int] | None:
        self.looked_up.append(os.path.normpath(path))
        return super().stamp(path)


class RefusingFolders(FakeFiles):
    def make_dirs(self, path: str) -> None:
        raise NotADirectoryError(path)


class RefusedReads(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.refused: set[str] = set()

    def read_bytes(self, path: str) -> bytes:
        if path in self.refused:
            raise PermissionError(path)
        return super().read_bytes(path)


class RefusedReplacements(FakeFiles):
    def __init__(self) -> None:
        super().__init__()
        self.refused: set[str] = set()

    def replace(self, source: str, target: str) -> None:
        if target in self.refused:
            raise PermissionError(target)
        super().replace(source, target)


class RefusingAppends(FakeFiles):
    def append_text(self, path: str, text: str, newline: str | None = None) -> None:
        raise FileNotFoundError(path)


class RefusingByteReads(FakeFiles):
    def __init__(self, refusals: int) -> None:
        super().__init__()
        self.refusals = refusals
        self.reads: list[str] = []

    def read_bytes_from(self, path: str, offset: int) -> bytes:
        self.refuse(path)
        return super().read_bytes_from(path, offset)

    @contextlib.contextmanager
    def opened(self, path: str) -> Iterator[BinaryIO]:
        self.refuse(path)
        with super().opened(path) as found:
            yield found

    def refuse(self, path: str) -> None:
        self.reads.append(path)
        if len(self.reads) <= self.refusals:
            raise OSError(path)


class RefusingLines(FakeFiles):
    def byte_lines_from(self, path: str, offset: int) -> Iterator[bytes]:
        raise OSError(path)


class RefusingOpens(FakeFiles):
    def opened(self, path: str) -> NoReturn:
        raise OSError(path)


class RefusingListings(FakeFiles):
    def list_dir(self, path: str) -> list[str]:
        raise OSError(path)


type ReadSpan = tuple[str, int, int]


class FileHandle(io.BytesIO):
    def read(self, size: int | None = None) -> bytes:
        if size is not None and size < READ_TO_END:
            raise ValueError(READ_TO_END)
        return super().read(size)


class ChunkHandle(FileHandle):
    def __init__(
        self,
        path: str,
        data: bytes,
        chunk_bytes: int | None,
        chunks: list[bytes],
        offsets: list[int],
        spans: list[ReadSpan],
    ) -> None:
        super().__init__(data)
        self.path = path
        self.chunk_bytes = chunk_bytes
        self.chunks = chunks
        self.offsets = offsets
        self.spans = spans

    def read(self, size: int | None = None) -> bytes:
        start = self.tell()
        if size is None:
            self.offsets.append(start)
        data = super().read(size)
        self.spans.append((self.path, start, len(data)))
        if size == self.chunk_bytes:
            self.chunks.append(data)
        return data


class RecordedFiles(FakeFiles):
    def __init__(self, chunk_bytes: int | None = None) -> None:
        super().__init__()
        self.chunk_bytes = chunk_bytes
        self.loads: list[str] = []
        self.saves: list[str] = []
        self.offsets: list[int] = []
        self.chunks: list[bytes] = []
        self.spans: list[ReadSpan] = []

    def read_text(self, path: str, errors: str = text_lines.STRICT) -> str:
        self.loads.append(path)
        return super().read_text(path, errors)

    def stream_lines(self, path: str, errors: str = text_lines.STRICT) -> Iterator[str]:
        self.spans.append((path, text_lines.FILE_START, self.size(path)))
        return super().stream_lines(path, errors)

    def byte_lines_from(self, path: str, offset: int) -> Iterator[bytes]:
        self.spans.append((path, offset, self.size(path) - offset))
        return super().byte_lines_from(path, offset)

    def read_byte_range(self, path: str, begin: int, end: int) -> bytes:
        self.spans.append((path, begin, end - begin))
        return super().read_byte_range(path, begin, end)

    def write_temp_bytes(self, folder: str, suffix: str, data: bytes) -> str:
        self.saves.append(folder)
        return super().write_temp_bytes(folder, suffix, data)

    def handle(self, path: str, data: bytes) -> BinaryIO:
        return ChunkHandle(path, data, self.chunk_bytes, self.chunks, self.offsets, self.spans)

    def bytes_read_before(self, path: str, end: int, since: int) -> int:
        return sum(
            min(start + length, end) - start
            for read, start, length in self.spans[since:]
            if read == path and start < end
        )


class GrowingHandle(ChunkHandle):
    def __init__(self, files: GrowingFiles, path: str, data: bytes) -> None:
        super().__init__(path, data, files.chunk_bytes, files.chunks, files.offsets, files.spans)
        self.files = files

    def read(self, size: int | None = None) -> bytes:
        data = super().read(size)
        if self.files.growth:
            grown = self.files.growth.popleft()
            self.files.write_bytes(self.path, self.files.read_bytes(self.path) + grown)
            appended(self, grown)
        return data


class GrowingFiles(RecordedFiles):
    def __init__(self, chunk_bytes: int | None = None) -> None:
        super().__init__(chunk_bytes)
        self.growth: collections.deque[bytes] = collections.deque()

    def handle(self, path: str, data: bytes) -> BinaryIO:
        return GrowingHandle(self, path, data)


def appended(handle: BinaryIO, data: bytes) -> None:
    resume = handle.tell()
    handle.seek(text_lines.FILE_START, os.SEEK_END)
    handle.write(data)
    handle.seek(resume)


@dataclass(frozen=True)
class FakeRun:
    returncode: int | None
    stdout: str | None
    stderr: str | None = None


@dataclass(frozen=True)
class FakeByteRun:
    returncode: int | None
    stdout: bytes | None
    stderr: str | None = None


type Answer = tuple[int | None, str | None] | tuple[int | None, str | None, str | None]


class FakeGit:
    def __init__(self, answer: Callable[[str | None, tuple[str, ...]], Answer]) -> None:
        self.answer = answer
        self.calls: list[tuple[str | None, tuple[str, ...]]] = []

    def git(self, checkout: str | None, *arguments: str) -> FakeRun:
        self.calls.append((checkout, arguments))
        return FakeRun(*self.answer(checkout, arguments))


class FakeProcesses:
    def __init__(self, answer: Callable[[list[str]], Answer]) -> None:
        self.answer = answer
        self.calls: list[tuple[list[str], dict[str, str]]] = []

    def run(
        self, arguments: Sequence[str], *, env: Mapping[str, str] | None = None, timeout: float | None = None
    ) -> FakeRun:
        self.calls.append((list(arguments), dict(env or {})))
        return FakeRun(*self.answer(list(arguments)))


class UnloadableModules:
    def __init__(self) -> None:
        self.asked: list[tuple[str, str]] = []

    def load(self, module_name: str, path: str) -> types.ModuleType:
        self.asked.append((module_name, path))
        raise ImportError(module_name)


class LoadedModules:
    def __init__(self, module: types.ModuleType) -> None:
        self.module = module
        self.asked: list[tuple[str, str]] = []

    def load(self, module_name: str, path: str) -> types.ModuleType:
        self.asked.append((module_name, path))
        return self.module


def bound(value: object) -> tuple[object, dict[str, object]]:
    partial = narrowed(value, functools.partial)
    return partial.func, dict(partial.keywords)


def original(value: object) -> tuple[object, dict[str, object]]:
    partial = narrowed(value, functools.partial)
    return inspect.unwrap(partial.func), dict(partial.keywords)


def dropped(error: BaseException) -> None:
    return None


def exactly(text: str) -> str:
    return f"^{re.escape(text)}$"


def narrowed[T](value: object, kind: type[T]) -> T:
    if not isinstance(value, kind):
        raise TypeError(value)
    return value


@dataclass(frozen=True, eq=False)
class FakeSnapshot:
    image: bytes | None


def opened_image(image: bytes | None) -> sqlite3.Connection:
    connection = sqlite3.connect(sqlite_words.MEMORY_DATABASE, isolation_level=None, check_same_thread=False)
    if image is not None:
        connection.deserialize(image)
    return connection


def closed_all(live: dict[str, sqlite3.Connection], views: dict[str, tuple[FakeSnapshot, sqlite3.Connection]]) -> None:
    for connection in [*live.values(), *(viewed for _, viewed in views.values())]:
        connection.close()
    live.clear()
    views.clear()


class FakeStores:
    def __init__(self) -> None:
        self.live: dict[str, sqlite3.Connection] = {}
        self.views: dict[str, tuple[FakeSnapshot, sqlite3.Connection]] = {}
        self.turn = threading.Lock()
        weakref.finalize(self, closed_all, self.live, self.views)
        self.locks: list[str] = []
        self.writes: list[str] = []
        self.reads: list[str] = []
        self.removed: list[str] = []
        self.remove_refusals: collections.deque[OSError] = collections.deque()
        self.failures: dict[tuple[str, str], collections.deque[OSError]] = {}
        self.busy: set[str] = set()
        self.changes: dict[str, float] = {}
        self.changes_under_lock: dict[str, float] = {}
        self.holding: set[str] = set()
        self.lock_files: set[str] = set()
        self.lock_removals: list[str] = []
        self.refreshed: list[str] = []
        self.snapshots: list[str] = []
        self.pinned: dict[str, FakeSnapshot] = {}
        self.counting = False
        self.steps = NOTHING_COUNTED
        self.statement_steps: collections.Counter[str] = collections.Counter()
        self.returned = NOTHING_COUNTED

    def stepped(self) -> int:
        self.steps += 1
        return CONTINUE_STATEMENT

    def fail(self, store: str, statement_start: str, *errors: OSError) -> None:
        self.failures[(store, statement_start)] = collections.deque(errors)

    def raise_planted(self, store: str, statement: str) -> None:
        for (failing, start), errors in self.failures.items():
            if failing == store and statement.startswith(start) and errors:
                raise errors.popleft()

    def image(self, store: str) -> bytes | None:
        with self.turn:
            return self.live[store].serialize() if store in self.live else None

    def images(self) -> dict[str, bytes]:
        with self.turn:
            return {store: connection.serialize() for store, connection in self.live.items()}

    def restore(self, images: Mapping[str, bytes]) -> None:
        with self.turn:
            for store, image in images.items():
                self.dropped(store)
                self.live[store] = opened_image(image)

    def dropped(self, store: str) -> None:
        connection = self.live.pop(store, None)
        if connection is not None:
            connection.close()

    def viewed(self, store: str) -> sqlite3.Connection:
        snapshot = self.pinned[store]
        viewed = self.views.get(store)
        if viewed is None or viewed[0] is not snapshot:
            if viewed is not None:
                viewed[1].close()
            viewed = self.views[store] = (snapshot, opened_image(snapshot.image))
        return viewed[1]

    def counted(
        self, connection: sqlite3.Connection, statement: str, values: Sequence[object]
    ) -> list[tuple[object, ...]]:
        if not self.counting:
            return connection.execute(statement, values).fetchall()
        before = self.steps
        connection.set_progress_handler(self.stepped, EVERY_INSTRUCTION)
        try:
            rows = connection.execute(statement, values).fetchall()
        finally:
            connection.set_progress_handler(None, EVERY_INSTRUCTION)
        self.statement_steps[statement] += self.steps - before
        self.returned += len(rows)
        return rows

    @contextlib.contextmanager
    def locked(self, store: str) -> Iterator[None]:
        self.locks.append(store)
        yield

    @contextlib.contextmanager
    def snapshot(self, store: str) -> Iterator[object]:
        self.snapshots.append(store)
        pinned = self.pinned[store] = FakeSnapshot(self.image(store))
        try:
            yield pinned
        finally:
            if self.pinned.get(store) is pinned:
                del self.pinned[store]

    def read(self, store: str, statement: str, values: Sequence[object]) -> list[tuple[object, ...]]:
        return self.answered(store, statement, values, pinned=False)

    def pinned_read(
        self, store: str, snapshot: object, statement: str, values: Sequence[object]
    ) -> list[tuple[object, ...]]:
        if self.pinned.get(store) is not snapshot:
            raise StoreError(generated.text(), corrupt=False, stale=True)
        return self.answered(store, statement, values, pinned=True)

    def answered(
        self, store: str, statement: str, values: Sequence[object], *, pinned: bool
    ) -> list[tuple[object, ...]]:
        self.raise_planted(store, statement)
        self.reads.append(statement)
        with self.turn:
            if pinned:
                return self.counted(self.viewed(store), statement, values)
            if store in self.live:
                return self.counted(self.live[store], statement, values)
            with contextlib.closing(opened_image(None)) as unwritten:
                return self.counted(unwritten, statement, values)

    def write(self, store: str, statements: Sequence[tuple[str, Sequence[object]]]) -> None:
        for statement, _ in statements:
            self.raise_planted(store, statement)
        self.writes.append(store)
        with self.turn:
            fresh = store not in self.live
            if fresh:
                self.live[store] = opened_image(None)
            connection = self.live[store]
            connection.execute(sqlite_words.BEGIN_WRITE)
            try:
                for statement, values in statements:
                    self.counted(connection, statement, values)
            except BaseException:
                connection.execute(sqlite_words.ROLLBACK_WRITE)
                if fresh:
                    self.dropped(store)
                raise
            connection.execute(sqlite_words.COMMIT_WRITE)

    def remove(self, store: str) -> None:
        if self.remove_refusals:
            raise self.remove_refusals.popleft()
        self.removed.append(store)
        with self.turn:
            self.dropped(store)

    @contextlib.contextmanager
    def try_locked(self, store: str) -> Iterator[bool]:
        self.lock_files.add(store)
        self.holding.add(store)
        try:
            yield store not in self.busy
        finally:
            self.holding.discard(store)

    def newest_change(self, store: str) -> float | None:
        if store in self.holding and store in self.changes_under_lock:
            return self.changes_under_lock[store]
        return self.changes.get(store)

    def refresh(self, store: str) -> None:
        self.refreshed.append(store)

    def remove_lock(self, store: str) -> None:
        self.lock_removals.append(store)
        self.lock_files.discard(store)


class RefusingStores(FakeStores):
    def locked(self, store: str) -> NoReturn:
        raise StoreError(generated.text(), corrupt=False)


def fake_adapters(
    files: FakeFiles | None = None,
    errors: list[BaseException] | None = None,
    environ: Mapping[str, str] | None = None,
    stores: FakeStores | None = None,
) -> Adapters:
    processes = FakeProcesses(lambda arguments: (None, None))
    recorded: list[BaseException] = [] if errors is None else errors
    held = files or FakeFiles()
    return Adapters(
        files=held,
        git=FakeGit(lambda checkout, arguments: (None, None)),
        run=processes.run,
        process_status=lambda pid: None,
        load=UnloadableModules().load,
        record=recorded.append,
        environ=generated_environ(held) if environ is None else environ,
        resolve=unresolvable,
        pid=generated.count(),
        stores=FakeStores() if stores is None else stores,
    )


def unresolvable(host: str, port: None) -> list[object]:
    raise OSError(host)


def generated_environ(files: FakeFiles) -> dict[str, str]:
    local = os.path.join(files.temp, generated.lowercase_token())
    return {
        env_names.LOCALAPPDATA: local,
        env_names.TEMP: os.path.join(local, claude_temp.TEMP_FOLDER),
        env_names.HARNESS_OPERATOR_PUBLIC_KEY: operator_signer.operator().public_key,
    }


def within(path: str, top: str) -> bool:
    return allowed_paths.within(os.path.normpath(path), top)


HARNESS_ROOT = os.path.normcase(harness_root.PACKAGE)
HANDLER_ROOT = os.path.normcase(harness_root.TRANSCRIPTS)
FAKES_FILE = os.path.normcase(os.path.abspath(__file__))
TESTS_ROOT = os.path.dirname(FAKES_FILE)


@dataclass(frozen=True)
class FileRead:
    path: str
    reader: str


FILE_READS: list[FileRead] = []


def receiver(frame: types.FrameType) -> object:
    parameters = frame.f_code.co_varnames[: frame.f_code.co_argcount]
    first = next(iter(parameters), None)
    return None if first is None else frame.f_locals.get(first)


def note_access(path: str) -> None:
    frame = inspect.currentframe()
    while frame is not None:
        reader = os.path.normcase(os.path.normpath(frame.f_code.co_filename))
        if within(reader, HARNESS_ROOT):
            FILE_READS.append(FileRead(os.path.normcase(os.path.normpath(path)), reader))
            return
        fake = reader == FAKES_FILE or isinstance(receiver(frame), FakeFiles)
        if not fake and within(reader, TESTS_ROOT):
            return
        frame = frame.f_back


def reads_outside_handler(reads: Sequence[FileRead]) -> list[FileRead]:
    transcripts = {read.path for read in reads if within(read.reader, HANDLER_ROOT)}
    return [read for read in reads if read.path in transcripts and not within(read.reader, HANDLER_ROOT)]


@contextlib.contextmanager
def reads_held_to_the_handler() -> Iterator[None]:
    FILE_READS.clear()
    yield
    outside = reads_outside_handler(FILE_READS)
    FILE_READS.clear()
    assert not outside, transcript_read_lint.UNLISTED_READER.format(reader=outside)


def top_part(relative: str) -> str:
    head, _, _ = relative.partition(os.sep)
    return head


def parents(path: str) -> Iterator[str]:
    parent = os.path.dirname(path)
    while parent and parent != path:
        yield parent
        path, parent = parent, os.path.dirname(parent)
