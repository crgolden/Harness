import argparse
import json
import os
import re
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol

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

SESSION_ID = re.compile(r"[0-9a-f-]{36}")
TRAILER_KEYS = ("Co-Authored-By", "Claude-Session")
TRAILER = re.compile(r"^\s*(?:" + "|".join(TRAILER_KEYS) + "):", re.IGNORECASE | re.MULTILINE)
UTC_SUFFIX = "+00:00"
ITEM_WIDTH = 120
SHOWN_FILES = 5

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
    " this change and the card reads ready to commit"
)
UNGATED_LINE = (
    "UNGATED: {repo} is {state} and the gate covers {covered} of its {count} file(s); the card shows that gate state"
    " beside its readiness"
)
NOT_READY_LINE = "NOT READY: {reasons}"
READY_LINE = (
    'READY: the operator reads this card as ready to commit; pass --not-ready "<reason>" when the operator should not'
    " commit it"
)
UNCHANGED = "UNCHANGED: the card {key} already holds this message and gate state"
COMMIT_LINE = "COMMIT: {path}"
ELSEWHERE = (
    "{key}'s message covers {checkout} on {machine}, so only that machine can judge it; run committed {repo} there"
)
ANOTHER_MACHINE = "another machine"
STILL_DIRTY = "{key} still has {count} uncommitted file(s) in {path}, so its message stays: {files}"
NO_MESSAGE = "No message of {repo} is held under {key}, so there is no card to close"
CLOSED_LINE = "CLOSED: {key}"
HELD_LINE = "{state}: {key} ({checkout}): {subject}"
READY_WORD = "READY"
NOT_READY_WORD = "NOT READY"
NONE_HELD = "no commit card is open in this session"
MISSING_LINE = "MISSING: {problem}"
CHECK_OK = (
    "OK: every repo this session worked in or gated green and still dirty has its current commit message in a card"
)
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
    files: LotFiles
    rule: CommitRule
    fingerprinted: Callable[[str], bool]
    allowed: Sequence[str]
    now: Callable[[], datetime]


@dataclass(frozen=True)
class CommitRequest:
    repo: str
    message_file: str
    checkout: str | None = None
    not_ready: str | None = None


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
    return Outcome(SUCCEEDED_EXIT, [*lines, COMMIT_LINE.format(path=out)])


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
        lines.append(CLOSED_LINE.format(key=key))
    return refused(text_lines.LINE_END.join(kept), lines) if kept else Outcome(SUCCEEDED_EXIT, lines)


def check(lot: Lot) -> Outcome:
    found = [str(line) for line in lot.rule.problems(lot.workspace, lot.session)]
    if not found:
        return Outcome(SUCCEEDED_EXIT, [CHECK_OK])
    return Outcome(REFUSED_EXIT, [MISSING_LINE.format(problem=line) for line in found])


def held_line(key: str, entry: Record) -> str:
    return HELD_LINE.format(
        state=READY_WORD if entry.get(READY) else NOT_READY_WORD,
        key=key,
        checkout=entry.get(CHECKOUT),
        subject=next(iter(str(entry.get(MESSAGE)).splitlines()), None),
    )


def show(lot: Lot) -> Outcome:
    held = lot.rule.held_messages(lot.session)
    return Outcome(SUCCEEDED_EXIT, [held_line(key, entry) for key, entry in held] or [NONE_HELD])


def run(options: argparse.Namespace, lot: Lot) -> Outcome:
    lot.files.make_dirs(lot.folder)
    if options.command == CHECK:
        return check(lot)
    if options.command == SHOW:
        return show(lot)
    try:
        if options.command == COMMIT:
            return commit(lot, CommitRequest(options.repo, options.message_file, options.checkout, options.not_ready))
        return committed(lot, options.repo)
    except (ValueError, RuntimeError) as error:
        return refused(str(error))


def run_in(options: argparse.Namespace, environ: Mapping[str, str], lot_for: Callable[[str], Lot]) -> Outcome:
    session = session_id_in(environ)
    return refused(NO_SESSION) if session is None else run(options, lot_for(session))


CHECKOUT_OPTION = "--checkout"
NOT_READY_OPTION = "--not-ready"
PROGRAM_NAME = "parking_lot.py"
COMMAND_DEST = "command"
MESSAGE_FILE_ARGUMENT = "message_file"
SHOW_HELP = "list the open commit cards"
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
COMMITTED_HELP = "retire the repo's committed cards"
CHECK_HELP = "fail while a card is owed"


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser(prog=PROGRAM_NAME)
    commands = command.add_subparsers(dest=COMMAND_DEST, required=True)
    commands.add_parser(SHOW, help=SHOW_HELP)
    add = commands.add_parser(COMMIT, help=COMMIT_HELP)
    add.add_argument(REPO)
    add.add_argument(MESSAGE_FILE_ARGUMENT)
    add.add_argument(CHECKOUT_OPTION, default=None, help=CHECKOUT_HELP)
    add.add_argument(NOT_READY_OPTION, default=None, help=NOT_READY_HELP)
    commands.add_parser(COMMITTED, help=COMMITTED_HELP).add_argument(REPO)
    commands.add_parser(CHECK, help=CHECK_HELP)
    return command
