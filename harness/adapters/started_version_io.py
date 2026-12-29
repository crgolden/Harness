import os
import runpy
import sys
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from importlib.machinery import SOURCE_SUFFIXES, FileFinder, ModuleSpec, SourceFileLoader
from importlib.util import spec_from_file_location
from types import ModuleType
from typing import IO, Any, ClassVar, Final

from harness import started_version

MODIFIED = "mtime"
READ_BYTES: Final = "rb"
FIRST_HOOK = 0


class StartedSources:
    def __init__(self, started: started_version.Started) -> None:
        self.started = started
        self.turn = threading.Lock()
        self.commit: str | None = None
        self.reader: object = None
        self.pipes: tuple[IO[bytes], IO[bytes]] | None = None

    def committed(self, path: str) -> bytes | None:
        with self.turn:
            try:
                return self._answer(path)
            except OSError, ValueError:
                return None

    def _answer(self, path: str) -> bytes | None:
        if self.commit is None:
            with open(os.path.join(self.started.root, started_version.HEAD_LOG), READ_BYTES) as log:
                self.commit = started_version.commit_in(log.read(), self.started.logged_bytes)
        if self.commit is None:
            return None
        asked, answers = self._reader()
        asked.write(started_version.request(self.started.root, self.commit, path))
        asked.flush()
        size = started_version.blob_size(answers.readline())
        if size is None:
            return None
        source = answers.read(size)
        answers.readline()
        return source

    def _reader(self) -> tuple[IO[bytes], IO[bytes]]:
        import subprocess

        if self.pipes is None:
            reader = subprocess.Popen(
                started_version.read_command(self.started.root),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if reader.stdin is None or reader.stdout is None:
                raise OSError(self.started.root)
            self.reader, self.pipes = reader, (reader.stdin, reader.stdout)
        return self.pipes


class StartedLoader(SourceFileLoader):
    sources: ClassVar[StartedSources]

    def __init__(self, fullname: str, path: str) -> None:
        super().__init__(fullname, path)
        self.kept: bytes | None = None

    def path_stats(self, path: str) -> Mapping[str, Any]:
        try:
            found = super().path_stats(path)
        except OSError:
            self.kept = self.sources.committed(path)
            raise
        if found[MODIFIED] > self.sources.started.moment:
            self.kept = self.sources.committed(path)
        if self.kept is not None:
            raise OSError(path)
        return found

    def get_data(self, path: str) -> bytes:
        return self.kept if self.kept is not None and path == self.path else super().get_data(path)


class RemovedFinder:
    def find_spec(
        self, fullname: str, path: Sequence[str] | None, target: ModuleType | None = None
    ) -> ModuleSpec | None:
        source = started_version.missing_source(fullname, list(path or ()))
        if source is None or StartedLoader.sources.committed(source) is None:
            return None
        spec = spec_from_file_location(fullname, source)
        if spec is not None:
            spec.loader = StartedLoader(fullname, source)
        return spec


def born(path: str) -> float | None:
    try:
        found = os.stat(path)
    except OSError:
        return None
    return float(getattr(found, "st_birthtime", found.st_mtime))


def hold(root: str) -> Callable[..., dict[str, Any]]:
    now = time.time()
    locked = born(os.path.join(root, started_version.INDEX_LOCK))
    try:
        logged = os.stat(os.path.join(root, started_version.HEAD_LOG)).st_size
    except OSError:
        return runpy.run_path
    StartedLoader.sources = StartedSources(started_version.Started(root, started_version.began(now, locked), logged))

    def package_finder(folder: str) -> FileFinder:
        if not started_version.holds(root, folder):
            raise ImportError(path=folder)
        return FileFinder(folder, (StartedLoader, SOURCE_SUFFIXES))

    def run_held(path: str, run_name: str) -> dict[str, Any]:
        return runpy.run_module(started_version.module_name(root, path), run_name=run_name)

    sys.path_hooks.insert(FIRST_HOOK, package_finder)
    for folder in [each for each in sys.path_importer_cache if started_version.holds(root, each)]:
        del sys.path_importer_cache[folder]
    sys.meta_path.append(RemovedFinder())
    return run_held
