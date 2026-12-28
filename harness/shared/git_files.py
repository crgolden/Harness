import os
import string
from typing import Protocol

from harness.ports import FolderChecks
from harness.shared import git_args, plain_words, session_home

PACKED_REFS = "packed-refs"
SYMBOLIC_HOPS = 3
COMMIT_ID_LENGTHS = (40, 64)
REF_SEPARATOR = "/"


class GitFiles(FolderChecks, Protocol):
    def read_text(self, path: str) -> str: ...


class StampedFiles(GitFiles, Protocol):
    def modified(self, path: str) -> float: ...


type CheckoutStamp = tuple[str, float]


def git_text(path: str, files: GitFiles) -> str | None:
    try:
        return files.read_text(path).strip()
    except OSError, UnicodeDecodeError:
        return None


def own_dir(checkout: str, files: GitFiles) -> str | None:
    dot_git = os.path.join(checkout, session_home.DOT_GIT)
    if files.is_dir(dot_git):
        return dot_git
    pointer = git_text(dot_git, files)
    if pointer is None or not pointer.startswith(git_args.GITDIR_PREFIX):
        return None
    return os.path.normpath(os.path.join(checkout, pointer.removeprefix(git_args.GITDIR_PREFIX).strip()))


def git_dirs(checkout: str, files: GitFiles) -> tuple[str, str] | None:
    own = own_dir(checkout, files)
    if own is None:
        return None
    common = git_text(os.path.join(own, git_args.COMMONDIR), files)
    return own, os.path.normpath(os.path.join(own, common)) if common else own


def ref_sha(git_dir: str, common: str, ref: str, files: GitFiles) -> str | None:
    for _ in range(SYMBOLIC_HOPS):
        text = git_text(os.path.join(git_dir if ref == git_args.HEAD else common, ref), files)
        if text is None:
            packed = git_text(os.path.join(common, PACKED_REFS), files)
            lines = packed.splitlines() if packed else []
            return next((next(iter(line.split())) for line in lines if line.endswith(plain_words.SPACE + ref)), None)
        if not text.startswith(git_args.SYMREF_PREFIX):
            return text
        ref = text.removeprefix(git_args.SYMREF_PREFIX).strip()
    return None


def is_commit_id(text: str | None) -> bool:
    return text is not None and len(text) in COMMIT_ID_LENGTHS and all(each in string.hexdigits for each in text)


def commit_of(checkout: str, name: str, files: GitFiles) -> str | None:
    dirs = git_dirs(checkout, files)
    if dirs is None:
        return None
    own, common = dirs
    found = ref_sha(own, common, name if name == git_args.HEAD else git_args.REMOTES_PREFIX + name, files)
    return found if is_commit_id(found) else None


def checkout_stamp(checkout: str, files: StampedFiles) -> CheckoutStamp | None:
    head = commit_of(checkout, git_args.HEAD, files)
    folder = own_dir(checkout, files)
    if head is None or folder is None:
        return None
    try:
        return head, files.modified(os.path.join(folder, git_args.INDEX))
    except OSError:
        return None


def level_with(checkout: str, name: str, files: GitFiles) -> bool:
    head = commit_of(checkout, git_args.HEAD, files)
    return head is not None and head == commit_of(checkout, name, files)
