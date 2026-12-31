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
    gate_status,
    session_home,
    text_lines,
    utc_marks,
    workspace_names,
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
ITEM_WIDTH = 120
SHOWN_FILES = 5

RENDER = "render"
RECORD_URL = "record-url"
SHOW = "show"
COMMIT = "commit"
COMMITTED = "committed"
CHECK = "check"

GATE_RUNNING = "RUNNING"
GREEN_CURRENT = "GREEN-CURRENT"

REPO = "repo"
CHECKOUT = "checkout"
MACHINE = "machine"
MESSAGE = "message"
FILE_COUNT = "fileCount"
COVERED_COUNT = "gateCoveredCount"
GATE_VERDICT = "gateVerdict"
GATE_STATE = "gateState"
GATE_COMPLETED = "gateCompletedAt"
GATE_TREE = "gateTree"
GATE_UNPROVEN = "gateUnproven"
READY = "ready"
NOT_READY_REASON = "notReadyReason"
WRITTEN_AT = "writtenAt"
LANDED_AT = "landedAt"
RUN_FIELDS = (GATE_VERDICT, GATE_COMPLETED, GATE_TREE, GATE_UNPROVEN)
NOTHING_COVERED = 0
VERDICT = "verdict"
COMPLETED_AT = "completedAt"
TREE = "tree"
STATE_NAME = "name"

REFUSED_EXIT = 1
NO_SESSION = "CLAUDE_CODE_SESSION_ID is not set to a session id; run this from a Claude Code tool call"
NOT_A_REPO = "not a repo under the workspace: {repo}"
STALE_PAGE = (
    "the page {page} was rendered from an older template than {template}, so it shows this session's commit cards"
    " differently from what this command reports. Run render {name}, publish {path} to that URL with"
    " publish_files, then write the card"
)
BEHIND = (
    "{path} is {behind} commit(s) behind {branch} as fetched just now, so a message written for it describes a tree"
    " origin has moved past, and committing it makes a merge. Bring the checkout up to {branch} first (merge or"
    " rebase it, resolving every conflict), then write the message."
)
HAS_TRAILER = "the message carries an attribution trailer; this workspace never uses one"
NOTHING_OWED = (
    "{repo} has nothing uncommitted of this session's (files it wrote or its items name), so it owes no message;"
    " run committed {repo}"
)
NOT_THIS_SESSIONS = "; not this session's: {files}"
LIST_SEPARATOR = ", "
REASON_SEPARATOR = "; "
EDITING_REASON = "item(s) still being edited: {items}"
RUNNING_REASON = "a gate is running on this checkout; wait for its verdict"
UNGATED_REASON = "the gate covers {covered} of its files and its state is {state}"
CHECKOUT_LINE = "CHECKOUT: {path}"
UNOWNED = "COUNTED TOO: {count} uncommitted file(s) that no running session wrote or declared"
LEFT_OUT = "LEFT OUT (a running peer's): {files}"
OUTSIDE_MANIFEST = (
    "NOTE: every uncommitted file in {repo} is outside the gate manifest (markdown, .github/), so no gate covers"
    " this change and the page marks it ready to commit"
)
UNGATED_LINE = (
    "UNGATED: {repo} is {state} and the gate covers {covered} of its {count} file(s); the page shows that gate state"
    " beside the card's readiness"
)
NOT_READY_LINE = "NOT READY: {reasons}"
READY_LINE = (
    'READY: the page shows this card as ready to commit; pass --not-ready "<reason>" when the operator should not'
    " commit it"
)
UNCHANGED = "UNCHANGED: the card {key} already holds this message and gate state; no publish is owed"
COMMIT_LINE = "COMMIT: {path}"
PUBLISH = "Publish it: db_write, op set, path commits/{key}, with this object as data, unchanged:"
ELSEWHERE = (
    "{key}'s message covers {checkout} on {machine}, so only that machine can judge it; run committed {repo} there"
)
ANOTHER_MACHINE = "another machine"
STILL_DIRTY = "{key} still has {count} uncommitted file(s) in {path}, so its message stays: {files}"
NO_MESSAGE = "No message of {repo} is held under {key}, so there is no card to fold"
FOLD = "Fold it on the page: db_write, op update, path commits/{key}, with this object as data, unchanged:"
IN_RECORD = "RECORDED: {key} is in this session's record, so no page write is owed"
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
UNPROVEN_PART = 2

type Record = dict[str, Any]


class LotFiles(RealPaths, Protocol):
    def is_dir(self, path: str) -> bool: ...

    def is_file(self, path: str) -> bool: ...

    def make_dirs(self, path: str) -> None: ...

    def read_text(self, path: str, *, errors: str) -> str: ...

    def write_text(self, path: str, text: str) -> None: ...

    def read_bytes(self, path: str) -> bytes: ...

    def write_bytes(self, path: str, data: bytes) -> None: ...

    def remove(self, path: str) -> None: ...


class CommitRule(Protocol):
    @property
    def REPO_NAME(self) -> re.Pattern[str]: ...

    def items_in_flight(self, session_id: str) -> dict[str, list[str]]: ...

    def resolve_checkout(self, repo: str, workspace: str, session_id: str, explicit: str | None = None) -> str: ...

    def commits_behind_origin(self, path: str) -> tuple[str, int]: ...

    def dirty_files(self, path: str) -> list[str]: ...

    def answered_files(self, checkout: str, repo: str, workspace: str, session_id: str) -> list[str]: ...

    def unowned_files(self, checkout: str, repo: str, session_id: str, files: list[str]) -> list[str]: ...

    def gate_state(
        self, repo: str, workspace: str, session_id: str, checkout: str | None = None
    ) -> tuple[str, Record | None]: ...

    def this_machine(self) -> str | None: ...

    def commit_key(self, repo: str, checkout: str | None, workspace: str) -> str: ...

    def commit_path(self, session_id: str, repo: str, key: str | None = None) -> str: ...

    def landed_path(self, session_id: str, repo: str, key: str | None = None) -> str: ...

    def landed_state(self, repo: str, workspace: str, checkout: str) -> str: ...

    def mark_pending(self, card: str, written_at: str) -> None: ...

    def clear_pending(self, card: str) -> None: ...

    def held_messages(self, session_id: str) -> list[tuple[str, Record]]: ...

    def key_repo(self, key: str, entry: object) -> str: ...

    def judged_elsewhere(self, entry: Record | None) -> bool: ...

    def message_checkout(self, entry: Record | None, repo: str, workspace: str, session_id: str) -> str: ...

    def problems(self, workspace: str, session_id: str) -> Sequence[str]: ...

    def unproven(self, state: str, record: Record) -> tuple[str, str, list[str]]: ...


@dataclass(frozen=True)
class Lot:
    session: str
    workspace: str
    folder: str
    template: str
    files: LotFiles
    rule: CommitRule
    fingerprinted: Callable[[str], bool]
    allowed: Sequence[str]
    now: Callable[[], datetime]
    recorded: bool = False


@dataclass(frozen=True)
class CommitRequest:
    repo: str
    message_file: str
    checkout: str | None = None
    not_ready: str | None = None
    gate_starting: bool = False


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


def gate_covered(names: list[str], fingerprinted: Callable[[str], bool]) -> list[str]:
    return [name for name in names if name != workspace_names.GATE_PS1 and fingerprinted(name)]


def stamp(lot: Lot) -> str:
    return lot.now().isoformat().replace(UTC_SUFFIX, utc_marks.ZULU)


def check_repo(repo: str, lot: Lot) -> None:
    if not lot.rule.REPO_NAME.fullmatch(repo) or not lot.files.is_dir(
        os.path.join(lot.workspace, repo, session_home.DOT_GIT)
    ):
        raise ValueError(NOT_A_REPO.format(repo=repo))


def read_record(path: str, files: LotFiles) -> object:
    return json.loads(files.read_text(path, errors=text_lines.STRICT))


def same_card(path: str, entry: Record, files: LotFiles) -> bool:
    try:
        stored = read_record(path, files)
    except OSError, ValueError:
        return False
    return isinstance(stored, dict) and {k: v for k, v in stored.items() if k != WRITTEN_AT} == {
        k: v for k, v in entry.items() if k != WRITTEN_AT
    }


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


def stale_page_problem(lot: Lot) -> str | None:
    state = read_state(lot)
    name = state.get(STATE_NAME)
    if not state.get(parking_lot_fields.STATE_PAGE) or not name:
        return None
    page = page_file(lot)
    try:
        current: str | None = lot.files.read_bytes(page).decode()
    except OSError:
        current = None
    if current == rendered(lot, name):
        return None
    return STALE_PAGE.format(
        page=state.get(parking_lot_fields.STATE_URL) or page, template=lot.template, name=name, path=page
    )


NOT_BEHIND = 0


def readiness(editing: list[str], state: str, covered: int, not_ready: str | None) -> list[str]:
    reasons = []
    if editing:
        reasons.append(EDITING_REASON.format(items=REASON_SEPARATOR.join(item[:ITEM_WIDTH] for item in editing)))
    if state == GATE_RUNNING:
        reasons.append(RUNNING_REASON)
    elif covered and state not in gate_status.GREEN_STATES:
        reasons.append(UNGATED_REASON.format(covered=covered, state=state))
    if not_ready:
        reasons.append(not_ready)
    return reasons


def card(lot: Lot, request: CommitRequest, path: str, message: str, files: list[str]) -> tuple[Record, list[str]]:
    rule = lot.rule
    editing = rule.items_in_flight(lot.session).get(request.repo) or []
    state, found = rule.gate_state(request.repo, lot.workspace, lot.session, path)
    record = found or {}
    if request.gate_starting:
        state = GATE_RUNNING
    covered = gate_covered(files, lot.fingerprinted)
    lines = []
    if not covered:
        lines.append(OUTSIDE_MANIFEST.format(repo=request.repo))
    elif state != GREEN_CURRENT:
        lines.append(UNGATED_LINE.format(repo=request.repo, state=state, covered=len(covered), count=len(files)))
    reasons = readiness(editing, state, len(covered), request.not_ready)
    lines.append(NOT_READY_LINE.format(reasons=REASON_SEPARATOR.join(reasons)) if reasons else READY_LINE)
    entry = {
        REPO: request.repo,
        CHECKOUT: path,
        MACHINE: rule.this_machine(),
        MESSAGE: message,
        FILE_COUNT: len(files),
        COVERED_COUNT: len(covered),
        GATE_VERDICT: record.get(VERDICT),
        GATE_STATE: state,
        GATE_COMPLETED: record.get(COMPLETED_AT),
        GATE_TREE: record.get(TREE),
        GATE_UNPROVEN: rule.unproven(state, record)[UNPROVEN_PART] if record else [],
        READY: not reasons,
        NOT_READY_REASON: REASON_SEPARATOR.join(reasons) or None,
        WRITTEN_AT: stamp(lot),
    }
    return entry, lines


def commit(lot: Lot, request: CommitRequest) -> Outcome:
    check_repo(request.repo, lot)
    stale = stale_page_problem(lot)
    if stale:
        return refused(stale)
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
    unowned = rule.unowned_files(path, request.repo, lot.session, left_out)
    if unowned:
        lines.append(UNOWNED.format(count=len(unowned)))
    held = [name for name in left_out if name not in unowned]
    if held:
        lines.append(LEFT_OUT.format(files=LIST_SEPARATOR.join(held)))
    entry, reported = card(lot, request, path, message, files + unowned)
    lines += reported
    key = rule.commit_key(request.repo, path, lot.workspace)
    out = rule.commit_path(lot.session, request.repo, key)
    if same_card(out, entry, lot.files):
        return Outcome(SUCCEEDED_EXIT, [*lines, UNCHANGED.format(key=key)])
    lot.files.make_dirs(os.path.dirname(out))
    lot.files.write_text(out, json.dumps(entry, indent=JSON_INDENT))
    rule.mark_pending(out, entry[WRITTEN_AT])
    return Outcome(SUCCEEDED_EXIT, [*lines, COMMIT_LINE.format(path=out), *page_step(lot, PUBLISH, key, entry)])


def page_step(lot: Lot, step: str, key: str, entry: Record) -> list[str]:
    return [IN_RECORD.format(key=key)] if lot.recorded else [step.format(key=key), json.dumps(entry)]


def landed_card(lot: Lot, repo: str, path: str, entry: Record) -> Record:
    state = lot.rule.landed_state(repo, lot.workspace, path)
    superseded = RUN_FIELDS if state == gate_status.CURRENT_IMPLICIT else ()
    reasons = readiness([], state, entry.get(COVERED_COUNT) or NOTHING_COVERED, None)
    return {
        **entry,
        **dict.fromkeys(superseded),
        GATE_STATE: state,
        READY: not reasons,
        NOT_READY_REASON: REASON_SEPARATOR.join(reasons) or None,
        LANDED_AT: stamp(lot),
    }


def committed(lot: Lot, repo: str) -> Outcome:
    check_repo(repo, lot)
    rule = lot.rule
    held: list[tuple[str, Record | None]] = [
        (key, entry) for key, entry in rule.held_messages(lot.session) if rule.key_repo(key, entry) == repo
    ]
    lines: list[str] = []
    kept: list[str] = []
    for key, entry in held or [(repo, None)]:
        if rule.judged_elsewhere(entry):
            found = entry or {}
            machine = found.get(MACHINE) or ANOTHER_MACHINE
            kept.append(ELSEWHERE.format(key=key, checkout=found.get(CHECKOUT), machine=machine, repo=repo))
            continue
        path = rule.message_checkout(entry, repo, lot.workspace, lot.session)
        files = rule.answered_files(path, repo, lot.workspace, lot.session)
        if files:
            shown = LIST_SEPARATOR.join(files[:SHOWN_FILES])
            kept.append(STILL_DIRTY.format(key=key, count=len(files), path=path, files=shown))
            continue
        out = rule.commit_path(lot.session, repo, key)
        landed = landed_card(lot, repo, path, entry) if entry else None
        if lot.files.is_file(out):
            lot.files.remove(out)
        rule.clear_pending(out)
        if landed is None:
            lines.append(NO_MESSAGE.format(repo=repo, key=key))
            continue
        lot.files.write_text(rule.landed_path(lot.session, repo, key), json.dumps(landed, indent=JSON_INDENT))
        lines += page_step(lot, FOLD, key, landed)
    return refused(text_lines.LINE_END.join(kept), lines) if kept else Outcome(SUCCEEDED_EXIT, lines)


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
        if options.command == COMMIT:
            request = CommitRequest(
                options.repo, options.message_file, options.checkout, options.not_ready, options.gate_starting
            )
            return commit(lot, request)
        return committed(lot, options.repo)
    except (ValueError, RuntimeError) as error:
        return refused(str(error))


def run_in(options: argparse.Namespace, environ: Mapping[str, str], lot_for: Callable[[str], Lot]) -> Outcome:
    session = session_id_in(environ)
    return refused(NO_SESSION) if session is None else run(options, lot_for(session))


CHECKOUT_OPTION = "--checkout"
NOT_READY_OPTION = "--not-ready"
GATE_STARTING_OPTION = "--gate-starting"
PROGRAM_NAME = "parking_lot.py"
COMMAND_DEST = "command"
NAME_ARGUMENT = "name"
URL_ARGUMENT = "url"
MESSAGE_FILE_ARGUMENT = "message_file"
STORE_TRUE = "store_true"
RENDER_HELP = "render the session's page"
RECORD_URL_HELP = "record the page's published URL"
SHOW_HELP = "print the page and its URL"
COMMIT_HELP = "write the repo's commit card"
CHECKOUT_HELP = (
    "the main checkout or a registered worktree of the repo the message covers; by default the checkout this"
    " session gated, else the one the Stop hook recorded it writing in, else a worktree named for the session,"
    " else the main checkout"
)
NOT_READY_HELP = (
    "a further reason the operator should not commit this card yet; readiness is otherwise computed: never"
    " while an item is being edited, a gate runs, or gate-covered files lack a pass on the current tree"
)
GATE_STARTING_HELP = "write the card as showing a gate running on the checkout, published before that gate is launched"
COMMITTED_HELP = "retire the repo's committed cards"
CHECK_HELP = "fail while a card is owed"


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
    add.add_argument(NOT_READY_OPTION, default=None, help=NOT_READY_HELP)
    add.add_argument(GATE_STARTING_OPTION, action=STORE_TRUE, help=GATE_STARTING_HELP)
    commands.add_parser(COMMITTED, help=COMMITTED_HELP).add_argument(REPO)
    commands.add_parser(CHECK, help=CHECK_HELP)
    return command
