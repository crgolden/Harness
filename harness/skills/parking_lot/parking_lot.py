import argparse
import json
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

from harness.hooks import parking_lot_fields
from harness.ports import RealPaths
from harness.shared import (
    allowed_paths,
    claude_code_protocol,
    session_home,
    text_lines,
    utc_marks,
)

SKILL = "parking-lot"
TEMPLATE_PARTS = ("assets", "parking-lot.html")
SESSION_SLOT = "{{SESSION}}"
SESSION_ID_SLOT = "{{SESSION_ID}}"
SESSION_ID = re.compile(r"[0-9a-f-]{36}")
SESSION_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}$")
TRAILER_KEYS = ("Co-Authored-By", "Claude-Session")
TRAILER = re.compile(r"^\s*(?:" + "|".join(TRAILER_KEYS) + "):", re.IGNORECASE | re.MULTILINE)
ARTIFACT_HOST = "https://claude.ai/"
ARTIFACT_PATH = "artifact/"
ARTIFACT_URL = re.compile(re.escape(ARTIFACT_HOST) + "(code/)?" + ARTIFACT_PATH + "[A-Za-z0-9-]+")
PAGE_FILE = "parking-lot.html"
UTC_SUFFIX = "+00:00"

RENDER = "render"
RECORD_URL = "record-url"
SHOW = "show"
COMMIT = "commit"
CHECK = "check"


REPO = "repo"
CHECKOUT = "checkout"
MACHINE = "machine"
MESSAGE = "message"
WRITTEN_AT = "writtenAt"
STATE_NAME = "name"

REFUSED_EXIT = 1
NO_SESSION = "CLAUDE_CODE_SESSION_ID is not set to a session id; run this from a Claude Code tool call"
NOT_A_REPO = "not a repo under the workspace: {repo}"
BEHIND = (
    "{path} is {behind} commit(s) behind {branch} as fetched just now, so a message written for it describes a tree"
    " origin has moved past, and committing it makes a merge. Bring the checkout up to {branch} first (merge or"
    " rebase it, resolving every conflict), then write the message."
)
HAS_TRAILER = "the message carries an attribution trailer; this workspace never uses one"
NOTHING_OWED = (
    "{repo} has nothing uncommitted of this session's (files it wrote or its items name), so it owes no message"
)
NOT_THIS_SESSIONS = "; not this session's: {files}"
LIST_SEPARATOR = ", "
CHECKOUT_LINE = "CHECKOUT: {path}"
LEFT_OUT = "LEFT OUT (not this session's, a peer's or a sync's): {files}"
COMMIT_LINE = "COMMIT: {path}"
MISSING_LINE = "MISSING: {problem}"
CHECK_OK = (
    "OK: every repo this session worked in or gated green and still dirty has its current commit message in the"
    " parking lot"
)
BAD_NAME = "session name must be 1-64 letters, digits, spaces, dots, underscores or hyphens"
PAGE_LINE = "PAGE: {page}"
URL_LINE = "URL: {url}"
UNPUBLISHED = "not published yet: publish PAGE, then run record-url <url>"
NOT_PUBLISHED = "not published yet"
NOT_RENDERED = "not rendered: run render <session id>"
NOT_AN_ARTIFACT = "not a claude.ai artifact url: {url}"
URL_KEPT = "this session's page is already {url}; a session keeps one page, so the URL is never replaced"
SUCCEEDED_EXIT = 0
JSON_INDENT = 2

type Record = dict[str, Any]


class LotFiles(RealPaths, Protocol):
    def is_dir(self, path: str) -> bool: ...

    def is_file(self, path: str) -> bool: ...

    def make_dirs(self, path: str) -> None: ...

    def read_text(self, path: str, *, errors: str) -> str: ...

    def write_text(self, path: str, text: str) -> None: ...

    def read_bytes(self, path: str) -> bytes: ...

    def write_bytes(self, path: str, data: bytes) -> None: ...


class CommitRule(Protocol):
    @property
    def REPO_NAME(self) -> re.Pattern[str]: ...

    def resolve_checkout(self, repo: str, workspace: str, session_id: str, explicit: str | None = None) -> str: ...

    def commits_behind_origin(self, path: str) -> tuple[str, int]: ...

    def dirty_files(self, path: str) -> list[str]: ...

    def answered_files(self, checkout: str, repo: str, workspace: str, session_id: str) -> list[str]: ...

    def this_machine(self) -> str | None: ...

    def commit_key(self, repo: str, checkout: str | None, workspace: str) -> str: ...

    def commit_path(self, session_id: str, repo: str, key: str | None = None) -> str: ...

    def problems(self, workspace: str, session_id: str) -> Sequence[str]: ...


@dataclass(frozen=True)
class Lot:
    session: str
    workspace: str
    folder: str
    template: str
    files: LotFiles
    rule: CommitRule
    allowed: Sequence[str]
    now: Callable[[], datetime]


@dataclass(frozen=True)
class CommitRequest:
    repo: str
    message_file: str
    checkout: str | None = None


@dataclass
class Outcome:
    code: int = SUCCEEDED_EXIT
    lines: list[str] = field(default_factory=list)
    refusal: str | None = None


def refused(refusal: str, lines: list[str] | None = None) -> Outcome:
    return Outcome(REFUSED_EXIT, lines or [], refusal)


def session_id_in(environ: Mapping[str, str]) -> str | None:
    value = environ.get(claude_code_protocol.SESSION_ENV) or None
    return value if value is not None and SESSION_ID.fullmatch(value) else None


def session_folder(candidates: Sequence[str], files: LotFiles) -> str:
    return next((candidate for candidate in candidates if files.is_dir(candidate)), next(iter(candidates)))


def stamp(lot: Lot) -> str:
    return lot.now().isoformat().replace(UTC_SUFFIX, utc_marks.ZULU)


def check_repo(repo: str, lot: Lot) -> None:
    if not lot.rule.REPO_NAME.fullmatch(repo) or not lot.files.is_dir(
        os.path.join(lot.workspace, repo, session_home.DOT_GIT)
    ):
        raise ValueError(NOT_A_REPO.format(repo=repo))


def read_record(path: str, files: LotFiles) -> object:
    return json.loads(files.read_text(path, errors=text_lines.STRICT))


def template_text(path: str, files: LotFiles) -> str:
    return files.read_bytes(path).decode()


def state_path(lot: Lot) -> str:
    return os.path.join(lot.folder, parking_lot_fields.STATE_FILE)


def page_file(lot: Lot) -> str:
    return os.path.join(lot.folder, PAGE_FILE)


def read_state(lot: Lot) -> Record:
    try:
        state = read_record(state_path(lot), lot.files)
    except FileNotFoundError:
        return {}
    return state if isinstance(state, dict) else {}


def write_state(lot: Lot, state: Record) -> None:
    lot.files.write_text(state_path(lot), json.dumps(state, indent=JSON_INDENT))


def rendered(lot: Lot, name: str) -> str:
    return template_text(lot.template, lot.files).replace(SESSION_ID_SLOT, lot.session).replace(SESSION_SLOT, name)


NOT_BEHIND = 0


def commit(lot: Lot, request: CommitRequest) -> Outcome:
    check_repo(request.repo, lot)
    rule = lot.rule
    path = rule.resolve_checkout(request.repo, lot.workspace, lot.session, request.checkout)
    lines = [CHECKOUT_LINE.format(path=path)]
    branch, behind = rule.commits_behind_origin(path)
    if behind != NOT_BEHIND:
        return refused(BEHIND.format(path=path, behind=behind, branch=branch), lines)
    confined = allowed_paths.confined_in(request.message_file, lot.allowed, lot.files)
    message = lot.files.read_text(confined, errors=text_lines.STRICT).strip(text_lines.LINE_END)
    if TRAILER.search(message):
        return refused(HAS_TRAILER, lines)
    dirty = rule.dirty_files(path)
    files = rule.answered_files(path, request.repo, lot.workspace, lot.session)
    left_out = [name for name in dirty if name not in files]
    if not files:
        refusal = NOTHING_OWED.format(repo=request.repo)
        if left_out:
            refusal += NOT_THIS_SESSIONS.format(files=LIST_SEPARATOR.join(left_out))
        return refused(refusal, lines)
    if left_out:
        lines.append(LEFT_OUT.format(files=LIST_SEPARATOR.join(left_out)))
    entry = {
        REPO: request.repo,
        CHECKOUT: path,
        MACHINE: rule.this_machine(),
        MESSAGE: message,
        WRITTEN_AT: stamp(lot),
    }
    out = rule.commit_path(lot.session, request.repo, rule.commit_key(request.repo, path, lot.workspace))
    lot.files.make_dirs(os.path.dirname(out))
    lot.files.write_text(out, json.dumps(entry, indent=JSON_INDENT))
    return Outcome(SUCCEEDED_EXIT, [*lines, COMMIT_LINE.format(path=out)])


def check(lot: Lot) -> Outcome:
    found = [str(line) for line in lot.rule.problems(lot.workspace, lot.session)]
    if not found:
        return Outcome(SUCCEEDED_EXIT, [CHECK_OK])
    return Outcome(REFUSED_EXIT, [MISSING_LINE.format(problem=line) for line in found])


def render(lot: Lot, name: str) -> Outcome:
    if not SESSION_NAME.fullmatch(name):
        return refused(BAD_NAME)
    out = page_file(lot)
    lot.files.write_bytes(out, rendered(lot, name).encode())
    state = read_state(lot)
    state[STATE_NAME] = name
    state[parking_lot_fields.STATE_PAGE] = out
    write_state(lot, state)
    return Outcome(
        SUCCEEDED_EXIT,
        [PAGE_LINE.format(page=out), URL_LINE.format(url=state.get(parking_lot_fields.STATE_URL) or UNPUBLISHED)],
    )


def record_url(lot: Lot, url: str) -> Outcome:
    if not ARTIFACT_URL.fullmatch(url):
        return refused(NOT_AN_ARTIFACT.format(url=url))
    state = read_state(lot)
    if state.get(parking_lot_fields.STATE_URL) and state[parking_lot_fields.STATE_URL] != url:
        return refused(URL_KEPT.format(url=state[parking_lot_fields.STATE_URL]))
    state[parking_lot_fields.STATE_URL] = url
    write_state(lot, state)
    return Outcome(SUCCEEDED_EXIT, [URL_LINE.format(url=url)])


def show(lot: Lot) -> Outcome:
    state = read_state(lot)
    page = PAGE_LINE.format(page=state.get(parking_lot_fields.STATE_PAGE) or NOT_RENDERED)
    return Outcome(
        SUCCEEDED_EXIT, [page, URL_LINE.format(url=state.get(parking_lot_fields.STATE_URL) or NOT_PUBLISHED)]
    )


def run(options: argparse.Namespace, lot: Lot) -> Outcome:
    lot.files.make_dirs(lot.folder)
    if options.command == RENDER:
        return render(lot, options.name)
    if options.command == RECORD_URL:
        return record_url(lot, options.url)
    if options.command == CHECK:
        return check(lot)
    if options.command == SHOW:
        return show(lot)
    try:
        return commit(lot, CommitRequest(options.repo, options.message_file, options.checkout))
    except (ValueError, RuntimeError) as error:
        return refused(str(error))


def run_in(options: argparse.Namespace, environ: Mapping[str, str], lot_for: Callable[[str], Lot]) -> Outcome:
    session = session_id_in(environ)
    return refused(NO_SESSION) if session is None else run(options, lot_for(session))


CHECKOUT_OPTION = "--checkout"
PROGRAM_NAME = "parking_lot.py"
COMMAND_DEST = "command"
NAME_ARGUMENT = "name"
URL_ARGUMENT = "url"
MESSAGE_FILE_ARGUMENT = "message_file"
RENDER_HELP = "render the session's page"
RECORD_URL_HELP = "record the page's published URL"
SHOW_HELP = "print the page and its URL"
COMMIT_HELP = "save the repo's commit message, which puts it on the operator's page of changes"
CHECKOUT_HELP = (
    "the main checkout or a registered worktree of the repo the message covers; by default the checkout this"
    " session gated, else the one the Stop hook recorded it writing in, else a worktree named for the session,"
    " else the main checkout"
)
CHECK_HELP = "fail while a commit message is owed"


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser(prog=PROGRAM_NAME)
    commands = command.add_subparsers(dest=COMMAND_DEST, required=True)
    commands.add_parser(RENDER, help=RENDER_HELP).add_argument(NAME_ARGUMENT)
    commands.add_parser(RECORD_URL, help=RECORD_URL_HELP).add_argument(URL_ARGUMENT)
    commands.add_parser(SHOW, help=SHOW_HELP)
    add = commands.add_parser(COMMIT, help=COMMIT_HELP)
    add.add_argument(REPO)
    add.add_argument(MESSAGE_FILE_ARGUMENT)
    add.add_argument(CHECKOUT_OPTION, default=None, help=CHECKOUT_HELP)
    commands.add_parser(CHECK, help=CHECK_HELP)
    return command
