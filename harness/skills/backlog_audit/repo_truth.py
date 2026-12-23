import argparse
import os
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from harness import ports
from harness.shared import argparse_words, plain_words, run_output, session_home, text_lines, workspace_names
from harness.skills.backlog_audit import reconcile

STATUS_CODE_GROUP = 1
STATUS_PATH_GROUP = 2

ROOT_OPTION = "--root"
SINCE_OPTION = "--since"
OUT_OPTION = "--out"
BRANCHES_OPTION = "--branches"
DEPTH_OPTION = "--depth"
DEFAULT_DEPTH = 2
BRANCH_JOIN = ","
SKIPPED_FOLDERS = (
    workspace_names.NODE_MODULES,
    workspace_names.BIN_FOLDER,
    workspace_names.OBJ_FOLDER,
    workspace_names.VIRTUAL_ENV,
    workspace_names.DIST_FOLDER,
    workspace_names.ANGULAR_CACHE,
)
ABSENT_STATE = "ABSENT"
REV_PARSE = ("rev-parse", "--abbrev-ref", "HEAD")
HEAD_LOG = ("log", "-1", "--format=%h %ad %s", "--date=short")
STATUS = ("status", "--porcelain")
DIFF_STAT = ("diff", "--stat")
WORKTREE_LIST = ("worktree", "list")
BRANCH_LIST = ("branch", "--list")
REMOTE_BRANCH_LIST = ("branch", "-r", "--list")
REMOTE_PATTERN = "*/{branch}"
WINDOW_LOG = ("log", "--format=%h%x09%ad%x09%s", "--date=short")
SINCE_ARGUMENT = "--since={since}"
STATUS_CODE_WIDTH = 2
RE_STATUS = re.compile(r"^(.{" + str(STATUS_CODE_WIDTH) + r"})\s(.+)$")
RE_LOG_ROW = re.compile(r"^\s*([0-9a-f]{7,})\t(\S+)\t(.*)$")
PATH_QUOTE = '"'
INDENT = "  "
HEADER = "########## {name} ##########"
PATH_LINE = "path: {path}"
BRANCH_LINE = "branch: {branch}"
HEAD_LINE = "head:   {head}"
DIRTY_LINE = "DIRTY:"
DIFF_STAT_LINE = "diff --stat:"
CLEAN_LINE = "clean"
WORKTREES_LINE = "worktrees:"
PROBE_LINE = "branch-probe[{branch}]: {state}"
LOG_LINE = "log since {since}:"
DIRTY_FLAG = "DIRTY  {name}  ({count} path(s))"
BRANCH_FLAG = "BRANCH {branch}  {name}  {state}"
FOUND = "found {count} repo(s) under {root}"
WROTE = "wrote {commits} commit rows, {dirty} dirty path(s) -> {out}"
FLAGS = "--- flags ---"
COMMIT_COLUMNS = (reconcile.REPO, reconcile.HASH, reconcile.DATE, reconcile.SUBJECT)
DIRTY_COLUMNS = (reconcile.REPO, reconcile.CODE, reconcile.PATH)
BRANCH_COLUMNS = (reconcile.REPO, reconcile.BRANCH, reconcile.STATE)

type Row = tuple[str, ...]


class TruthFiles(ports.FolderListing, ports.PathChecks, Protocol):
    def make_dirs(self, path: str) -> None: ...

    def write_text(self, path: str, text: str) -> None: ...


@dataclass(frozen=True)
class Options:
    root: str
    since: str
    out: str
    branches: tuple[str, ...] = ()
    depth: int = DEFAULT_DEPTH


@dataclass
class Dump:
    lines: list[str] = field(default_factory=list)
    commits: list[Row] = field(default_factory=list)
    dirty: list[Row] = field(default_factory=list)
    branches: list[Row] = field(default_factory=list)
    flags: list[str] = field(default_factory=list)


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser()
    command.add_argument(ROOT_OPTION, required=True)
    command.add_argument(SINCE_OPTION, required=True)
    command.add_argument(OUT_OPTION, required=True)
    command.add_argument(BRANCHES_OPTION, action=argparse_words.APPEND, default=[])
    command.add_argument(DEPTH_OPTION, type=int, default=DEFAULT_DEPTH)
    return command


def options_of(parsed: argparse.Namespace) -> Options:
    return Options(parsed.root, parsed.since, parsed.out, branch_names(parsed.branches), parsed.depth)


def branch_names(values: Sequence[str]) -> tuple[str, ...]:
    return tuple(part.strip() for value in values for part in value.split(BRANCH_JOIN) if part.strip())


def is_repo(path: str, files: TruthFiles) -> bool:
    return files.exists(os.path.join(path, session_home.DOT_GIT))


def child_folders(folder: str, files: TruthFiles) -> list[str]:
    if not files.is_dir(folder):
        return []
    children = (os.path.join(folder, name) for name in sorted(files.list_dir(folder)) if name not in SKIPPED_FOLDERS)
    return [child for child in children if files.is_dir(child)]


def discover(root: str, depth: int, files: TruthFiles) -> list[str]:
    found = [root] if is_repo(root, files) else []
    search = [root]
    for _ in range(depth):
        following: list[str] = []
        for folder in search:
            children = child_folders(folder, files)
            found.extend(child for child in children if is_repo(child, files))
            following.extend(child for child in children if not is_repo(child, files))
        search = following
    return sorted(set(found))


def output(git: ports.GitCalls, repo: str, arguments: Sequence[str]) -> list[str]:
    return run_output.output_lines(git.git(repo, *arguments))


def status_part(name: str, repo: str, git: ports.GitCalls, dump: Dump) -> None:
    status = output(git, repo, STATUS)
    if not status:
        dump.lines.append(CLEAN_LINE)
        return
    dump.lines.append(DIRTY_LINE)
    for entry in status:
        dump.lines.append(INDENT + entry)
        match = RE_STATUS.match(entry)
        if match:
            dump.dirty.append((name, match.group(STATUS_CODE_GROUP), match.group(STATUS_PATH_GROUP).strip(PATH_QUOTE)))
    stat = output(git, repo, DIFF_STAT)
    if stat:
        dump.lines.append(DIFF_STAT_LINE)
        dump.lines.extend(INDENT + line for line in stat)
    dump.flags.append(DIRTY_FLAG.format(name=name, count=len(status)))


def branch_state(repo: str, branch: str, git: ports.GitCalls) -> str:
    local = output(git, repo, (*BRANCH_LIST, branch))
    remote = output(git, repo, (*REMOTE_BRANCH_LIST, REMOTE_PATTERN.format(branch=branch)))
    return reconcile.PRESENT_STATE if local or remote else ABSENT_STATE


def repo_dump(repo: str, options: Options, git: ports.GitCalls) -> Dump:
    name = os.path.basename(repo)
    dump = Dump(lines=[HEADER.format(name=name), PATH_LINE.format(path=repo)])
    dump.lines.append(BRANCH_LINE.format(branch=plain_words.SPACE.join(output(git, repo, REV_PARSE))))
    dump.lines.append(HEAD_LINE.format(head=plain_words.SPACE.join(output(git, repo, HEAD_LOG))))
    status_part(name, repo, git, dump)
    dump.lines.append(WORKTREES_LINE)
    dump.lines.extend(INDENT + line for line in output(git, repo, WORKTREE_LIST))
    for branch in options.branches:
        state = branch_state(repo, branch, git)
        dump.lines.append(PROBE_LINE.format(branch=branch, state=state))
        dump.branches.append((name, branch, state))
        dump.flags.append(BRANCH_FLAG.format(branch=branch, name=name, state=state))
    dump.lines.append(LOG_LINE.format(since=options.since))
    for line in output(git, repo, (*WINDOW_LOG, SINCE_ARGUMENT.format(since=options.since))):
        dump.lines.append(INDENT + line)
        match = RE_LOG_ROW.match(line)
        if match:
            dump.commits.append((name, *match.groups()))
    return dump


def table(columns: Row, rows: list[Row]) -> str:
    return text_of([reconcile.TAB.join(row) for row in [columns, *rows]])


def text_of(lines: Sequence[str]) -> str:
    return "".join(line + text_lines.LINE_END for line in lines)


def run(options: Options, files: TruthFiles, git: ports.GitCalls) -> list[str]:
    files.make_dirs(options.out)
    repos = discover(options.root, options.depth, files)
    whole = Dump()
    for repo in repos:
        dump = repo_dump(repo, options, git)
        files.write_text(os.path.join(options.out, os.path.basename(repo) + reconcile.DUMP_SUFFIX), text_of(dump.lines))
        whole.commits.extend(dump.commits)
        whole.dirty.extend(dump.dirty)
        whole.branches.extend(dump.branches)
        whole.flags.extend(dump.flags)
    files.write_text(os.path.join(options.out, reconcile.COMMITS_FILE), table(COMMIT_COLUMNS, whole.commits))
    files.write_text(os.path.join(options.out, reconcile.DIRTY_FILE), table(DIRTY_COLUMNS, whole.dirty))
    files.write_text(os.path.join(options.out, reconcile.BRANCHES_FILE), table(BRANCH_COLUMNS, whole.branches))
    files.write_text(os.path.join(options.out, reconcile.SUMMARY_FILE), text_of(whole.flags))
    lines = [
        FOUND.format(count=len(repos), root=options.root),
        WROTE.format(commits=len(whole.commits), dirty=len(whole.dirty), out=options.out),
    ]
    return [*lines, FLAGS, *whole.flags] if whole.flags else lines
