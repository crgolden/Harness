import os
from typing import NamedTuple

DOT_GIT = ".git"
HEAD_LOG = os.path.join(DOT_GIT, "logs", "HEAD")
INDEX_LOCK = os.path.join(DOT_GIT, "index.lock")
PACKAGE = "harness"
MODULE_JOIN = "."
SOURCE_SUFFIX = ".py"
GIT_SEPARATOR = "/"
LINE_END = b"\n"
FIELDS_THROUGH_COMMIT = 2
ASCII = "ascii"
GIT = "git"
CHECKOUT_OPTION = "-C"
READ_OBJECTS = ("cat-file", "--batch")
REQUEST = "{commit}:{path}\n"
BLOB = b"blob"
UTF8 = "utf-8"


class Started(NamedTuple):
    root: str
    moment: float
    logged_bytes: int


def began(now: float, locked: float | None) -> float:
    return now if locked is None else min(now, locked)


def commit_in(log: bytes, logged_bytes: int) -> str | None:
    held = log[:logged_bytes]
    if len(held) != logged_bytes or not held.endswith(LINE_END):
        return None
    *_, newest = held.splitlines()
    fields = newest.split(maxsplit=FIELDS_THROUGH_COMMIT)
    if len(fields) < FIELDS_THROUGH_COMMIT:
        return None
    _, commit, *_ = fields
    return commit.decode(ASCII)


def read_command(root: str) -> list[str]:
    return [GIT, CHECKOUT_OPTION, root, *READ_OBJECTS]


def request(root: str, commit: str, path: str) -> bytes:
    named = os.path.relpath(path, root).replace(os.sep, GIT_SEPARATOR)
    return REQUEST.format(commit=commit, path=named).encode(UTF8)


def blob_size(header: bytes) -> int | None:
    match header.split():
        case [_, kind, size] if kind == BLOB:
            return int(size)
        case _:
            return None


def module_name(root: str, path: str) -> str:
    module, _ = os.path.splitext(os.path.relpath(path, root))
    return module.replace(os.sep, MODULE_JOIN)


def holds(root: str, folder: str) -> bool:
    package, asked = (os.path.normcase(os.path.abspath(path)) for path in (os.path.join(root, PACKAGE), folder))
    return asked == package or asked.startswith(package + os.sep)


def missing_source(name: str, folders: list[str]) -> str | None:
    package, _, module = name.rpartition(MODULE_JOIN)
    if package != PACKAGE and not package.startswith(PACKAGE + MODULE_JOIN):
        return None
    return next((os.path.join(folder, module + SOURCE_SUFFIX) for folder in folders), None)
