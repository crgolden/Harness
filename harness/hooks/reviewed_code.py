import os
from collections.abc import Callable
from typing import Protocol

from harness.ports import FirstLines, FolderChecks, PathChecks, Ran, RealPaths
from harness.shared import git_args, run_output, session_home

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

type GitRunner = Callable[[list[str]], Ran]


class ReviewFiles(RealPaths, FolderChecks, PathChecks, FirstLines, Protocol): ...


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


def repo_root(path: str, files: ReviewFiles) -> str | None:
    folder = os.path.dirname(os.path.abspath(path))
    while True:
        if files.exists(os.path.join(folder, session_home.DOT_GIT)):
            return folder
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent
