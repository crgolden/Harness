import contextlib
import hashlib
import json
import os
from collections.abc import Callable
from typing import Any, Protocol

from harness.ports import AtomicWrites, FirstLines, FolderChecks, PathChecks, Ran, RealPaths
from harness.shared import atomic_write, git_args, run_output, session_home, text_lines

VERIFY = "--verify"
QUIET = "--quiet"
REV_PARSE = "rev-parse"
SHOW = "show"
HASH_OBJECT = "hash-object"
END_OF_OPTIONS = "--"
CHECKOUT_OPTION = "-C"
GITDIR = "gitdir"
GITDIR_LINE = "gitdir:"
NO_FSMONITOR = "core.fsmonitor=false"
HEAD_PREFIX = "HEAD:"
HEAD_FILE = "HEAD"
REF_PREFIX = "ref:"
COMMON_DIR_FILE = "commondir"
PACKED_REFS = "packed-refs"
REF_SEPARATOR = "/"
PACKED_MARK = "@"
VERDICTS_FOLDER = "reviewed-scripts"
VERDICTS_FILE = "verdicts" + session_home.JSON_SUFFIX
KEPT_VERDICTS = 64
PATH_FIELD = "path"
CONTENT_FIELD = "content"
HEAD_FIELD = "head"
VERDICT_FIELD = "reviewed"

type GitRunner = Callable[[list[str]], Ran]


class ReviewFiles(RealPaths, FolderChecks, PathChecks, FirstLines, Protocol): ...


class VerdictFiles(ReviewFiles, AtomicWrites, Protocol):
    def read_text(self, path: str) -> str: ...

    def stamp(self, path: str) -> tuple[int, int] | None: ...

    def read_bytes(self, path: str) -> bytes: ...


def content_digest(path: str, files: VerdictFiles) -> str | None:
    try:
        return hashlib.sha256(files.read_bytes(path)).hexdigest()
    except OSError:
        return None


def git_in(checkout: str, *arguments: str) -> list[str]:
    return [git_args.GIT, CHECKOUT_OPTION, checkout, git_args.CONFIG_OPTION, NO_FSMONITOR, *arguments]


def inside_checkout(path: str, checkout: str) -> str:
    return os.path.relpath(path, os.path.abspath(checkout)).replace(os.sep, "/")


def tracked_unmodified(repo: str, path: str, inside: str | None = None, *, run: GitRunner) -> bool:
    inside = inside or inside_checkout(os.path.abspath(path), repo)
    committed = run_output.succeeded_stripped(run(git_in(repo, REV_PARSE, VERIFY, QUIET, HEAD_PREFIX + inside)))
    if not committed:
        return False
    return committed == run_output.succeeded_stripped(run(git_in(repo, HASH_OBJECT, END_OF_OPTIONS, inside)))


def tracked(path: str, workspace: str | None, files: ReviewFiles, run: GitRunner) -> bool:
    checkout = reviewed_checkout(path, workspace, files)
    if checkout is None:
        return False
    inside = inside_checkout(files.real_path(path), checkout)
    return bool(run_output.succeeded_stripped(run(git_in(checkout, REV_PARSE, VERIFY, QUIET, HEAD_PREFIX + inside))))


def committed_text(path: str, workspace: str | None, files: ReviewFiles, run: GitRunner) -> str | None:
    checkout = reviewed_checkout(path, workspace, files)
    if checkout is None:
        return None
    inside = inside_checkout(files.real_path(path), checkout)
    return run_output.succeeded_output(run(git_in(checkout, SHOW, HEAD_PREFIX + inside)))


def same(first: str, second: str, files: ReviewFiles) -> bool:
    return os.path.normcase(files.real_path(first)) == os.path.normcase(files.real_path(second))


def reviewed_checkout(path: str, workspace: str | None, files: ReviewFiles) -> str | None:
    root = repo_root(files.real_path(path), files)
    if root is None or not workspace:
        return None
    dot_git = os.path.join(root, session_home.DOT_GIT)
    if files.is_dir(dot_git):
        return root if same(os.path.dirname(root), workspace, files) else None
    try:
        line = files.read_first_line(dot_git).strip()
    except OSError:
        return None
    if not line.startswith(GITDIR_LINE):
        return None
    admin = files.real_path(os.path.join(root, line[len(GITDIR_LINE) :].strip()))
    worktrees = os.path.dirname(admin)
    clone_git = os.path.dirname(worktrees)
    if (
        os.path.basename(worktrees).lower() != session_home.WORKTREES
        or os.path.basename(clone_git).lower() != session_home.DOT_GIT
    ):
        return None
    if not files.is_dir(clone_git) or not same(os.path.dirname(os.path.dirname(clone_git)), workspace, files):
        return None
    try:
        back = files.read_first_line(os.path.join(admin, GITDIR)).strip()
    except OSError:
        return None
    target = back if os.path.isabs(back) else os.path.join(admin, back)
    return root if back and same(target, dot_git, files) else None


def reviewed(path: str, workspace: str | None, files: ReviewFiles, run: GitRunner) -> bool:
    checkout = reviewed_checkout(path, workspace, files)
    return checkout is not None and tracked_unmodified(checkout, files.real_path(path), run=run)


def git_dir(checkout: str, files: ReviewFiles) -> str | None:
    dot_git = os.path.join(checkout, session_home.DOT_GIT)
    if files.is_dir(dot_git):
        return dot_git
    try:
        line = files.read_first_line(dot_git).strip()
    except OSError:
        return None
    if not line.startswith(GITDIR_LINE):
        return None
    return files.real_path(os.path.join(checkout, line[len(GITDIR_LINE) :].strip()))


def common_dir(admin: str, files: ReviewFiles) -> str:
    try:
        back = files.read_first_line(os.path.join(admin, COMMON_DIR_FILE)).strip()
    except OSError:
        return admin
    return files.real_path(os.path.join(admin, back)) if back else admin


def head_commit(checkout: str, files: VerdictFiles) -> str | None:
    admin = git_dir(checkout, files)
    if admin is None:
        return None
    try:
        head = files.read_first_line(os.path.join(admin, HEAD_FILE)).strip()
    except OSError:
        return None
    if not head.startswith(REF_PREFIX):
        return head or None
    ref = head[len(REF_PREFIX) :].strip()
    common = common_dir(admin, files)
    for folder in (admin, common):
        try:
            value = files.read_first_line(os.path.join(folder, *ref.split(REF_SEPARATOR))).strip()
        except OSError:
            continue
        if value:
            return value
    packed = files.stamp(os.path.join(common, PACKED_REFS))
    return None if packed is None else ref + PACKED_MARK + json.dumps(packed)


def held_verdicts(store: str, files: VerdictFiles) -> list[dict[str, Any]]:
    try:
        held = json.loads(files.read_text(store))
    except OSError, ValueError:
        return []
    return [entry for entry in held if isinstance(entry, dict)] if isinstance(held, list) else []


def kept_verdicts(held: list[dict[str, Any]], entry: dict[str, Any]) -> list[dict[str, Any]]:
    others = [kept for kept in held if kept.get(PATH_FIELD) != entry[PATH_FIELD]]
    return [*others, entry][-KEPT_VERDICTS:]


def remembered(path: str, workspace: str | None, store: str, files: VerdictFiles, run: GitRunner) -> bool:
    checkout = reviewed_checkout(path, workspace, files)
    if checkout is None:
        return False
    real = files.real_path(path)
    content = content_digest(real, files)
    head = head_commit(checkout, files)
    if content is None or head is None:
        return tracked_unmodified(checkout, real, run=run)
    entry: dict[str, Any] = {PATH_FIELD: os.path.normcase(real), CONTENT_FIELD: content, HEAD_FIELD: head}
    held = held_verdicts(store, files)
    for kept in held:
        if {name: kept.get(name) for name in entry} == entry and isinstance(kept.get(VERDICT_FIELD), bool):
            return bool(kept[VERDICT_FIELD])
    verdict = tracked_unmodified(checkout, real, run=run)
    if content_digest(real, files) != content:
        return verdict
    entry[VERDICT_FIELD] = verdict
    with contextlib.suppress(OSError):
        atomic_write.write(store, json.dumps(kept_verdicts(held, entry)).encode(text_lines.UTF8), files)
    return verdict


def repo_root(path: str, files: ReviewFiles) -> str | None:
    folder = os.path.dirname(os.path.abspath(path))
    while True:
        if files.exists(os.path.join(folder, session_home.DOT_GIT)):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent
