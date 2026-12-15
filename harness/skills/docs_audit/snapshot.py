import itertools
import os
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

from harness.ports import FileChecks, FolderChecks, RealPaths
from harness.shared import allowed_paths, exit_codes, session_home, workspace_names

ALSO = "--also"
VERIFY = "--verify"
OPTION_PREFIX = "--"
SLASH = "/"
BACKSLASH = "\\"
ALSO_PREFIX = "ALSO/"
ALSO_LABEL = ALSO_PREFIX + "{parent}" + SLASH + "{name}"
ARCHIVE_NAME = "docs-{stamp}.zip"
STAMP_FORMAT = "%Y%m%d-%H%M%S"
PRUNE = (
    session_home.DOT_GIT,
    workspace_names.NODE_MODULES,
    workspace_names.VIRTUAL_ENV,
    workspace_names.PYTHON_CACHE,
    workspace_names.SYNC_VERSIONS,
)
VERIFY_ARGUMENTS = 4
SNAPSHOT_ARGUMENTS = 2
FIRST_OPTION = 2

NOT_A_DIRECTORY = "refusing: {path} is not a directory"
NOT_A_FILE = "refusing: --also {path} is not a file"
NOTHING_UNDER = "refusing: nothing under {path} to archive"
FAILED_TESTZIP = "archive failed testzip at {entry}"
COUNT_MISMATCH = "archive lists {listed} entries but {written} were written"
ARCHIVED = "{archive}: {entries} entries, testzip clean"
NOT_IN = "{rel} is NOT in {archive}; snapshot again before editing it"
DIFFERS = "{rel} DIFFERS from its copy in {archive}; another writer has edited it, snapshot again before editing it"
IDENTICAL = "{rel} is in {archive} and byte-identical to the live file"
REFUSED_EXIT = 1
USAGE = (
    "Usage: python snapshot.py <docs-root> <run dir> [--also <file> ...]\n"
    "       python snapshot.py --verify <zip> <docs-root> <relative path>\n"
    "       python snapshot.py --verify <zip> <live file path> ALSO/<parent>/<basename>\n"
)


class Refused(Exception): ...


class SnapshotFiles(FolderChecks, FileChecks, RealPaths, Protocol):
    def walk(self, root: str) -> Iterator[tuple[str, list[str], list[str]]]: ...

    def make_dirs(self, path: str) -> None: ...

    def read_bytes(self, path: str) -> bytes: ...

    def write_zip(self, path: str, members: Sequence[tuple[str, str]]) -> None: ...

    def zip_first_bad_entry(self, path: str) -> str | None: ...

    def zip_names(self, path: str) -> list[str]: ...

    def zip_read(self, path: str, name: str) -> bytes: ...


@dataclass(frozen=True)
class Snapshot:
    docs_root: str
    run: str
    also: tuple[str, ...]


@dataclass(frozen=True)
class Verify:
    archive: str
    root: str
    rel: str


def route(arguments: Sequence[str]) -> Snapshot | Verify | None:
    if len(arguments) == VERIFY_ARGUMENTS and next(iter(arguments)) == VERIFY:
        _, archive, root, rel = arguments
        return Verify(archive, root, rel)
    if len(arguments) >= SNAPSHOT_ARGUMENTS and not next(iter(arguments)).startswith(OPTION_PREFIX):
        docs_root, run, *options = arguments
        also = tuple(value for option, value in itertools.pairwise(options) if option == ALSO)
        return Snapshot(docs_root, run, also)
    return None


def also_label(path: str) -> str:
    return ALSO_LABEL.format(parent=os.path.basename(os.path.dirname(path)), name=os.path.basename(path))


def tree_members(docs_root: str, files: SnapshotFiles) -> list[tuple[str, str]]:
    members: list[tuple[str, str]] = []
    for base, folders, names in files.walk(docs_root):
        folders[:] = [folder for folder in folders if folder not in PRUNE]
        for name in names:
            full = os.path.join(base, name)
            members.append((full, os.path.relpath(full, docs_root).replace(BACKSLASH, SLASH)))
    return members


def snapshot(request: Snapshot, files: SnapshotFiles, now: datetime) -> list[str]:
    if not files.is_dir(request.docs_root):
        raise Refused(NOT_A_DIRECTORY.format(path=request.docs_root))
    for path in request.also:
        if not files.is_file(path):
            raise Refused(NOT_A_FILE.format(path=path))
    members = [*tree_members(request.docs_root, files), *((path, also_label(path)) for path in request.also)]
    if not members:
        raise Refused(NOTHING_UNDER.format(path=request.docs_root))
    files.make_dirs(request.run)
    target = os.path.join(request.run, ARCHIVE_NAME.format(stamp=now.strftime(STAMP_FORMAT)))
    files.write_zip(target, members)
    bad = files.zip_first_bad_entry(target)
    if bad:
        raise Refused(FAILED_TESTZIP.format(entry=bad))
    listed = len(files.zip_names(target))
    if listed != len(members):
        raise Refused(COUNT_MISMATCH.format(listed=listed, written=len(members)))
    return [ARCHIVED.format(archive=target, entries=len(members))]


def verify(request: Verify, files: SnapshotFiles, allowed: Iterable[str]) -> list[str]:
    rel = request.rel.replace(BACKSLASH, SLASH)
    if rel not in files.zip_names(request.archive):
        raise Refused(NOT_IN.format(rel=rel, archive=request.archive))
    archived = files.zip_read(request.archive, rel)
    live = request.root if rel.startswith(ALSO_PREFIX) else os.path.join(request.root, rel)
    try:
        live_path = allowed_paths.confined_in(live, allowed, files)
    except ValueError as refusal:
        raise Refused(str(refusal)) from refusal
    if files.read_bytes(live_path) != archived:
        raise Refused(DIFFERS.format(rel=rel, archive=request.archive))
    return [IDENTICAL.format(rel=rel, archive=request.archive)]


def run(
    request: Snapshot | Verify, files: SnapshotFiles, allowed: Iterable[str], now: datetime
) -> tuple[int, list[str]]:
    try:
        if isinstance(request, Verify):
            return exit_codes.SUCCEEDED, verify(request, files, allowed)
        return exit_codes.SUCCEEDED, snapshot(request, files, now)
    except Refused as refusal:
        return REFUSED_EXIT, [str(refusal)]
