import functools
import json
import operator
import os
import re
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from datetime import datetime
from typing import Any, Final, NamedTuple, Protocol

from harness import ports
from harness.hooks import (
    declaration,
    declaration_fields,
    landing_claims,
    parking_lot_fields,
    stop_timings,
)
from harness.shared import (
    allowed_paths,
    checkout_status,
    claude_temp,
    deferred_pattern,
    env_names,
    exit_codes,
    git_args,
    git_files,
    json_fields,
    messages,
    plain_words,
    run_output,
    safe_names,
    session_home,
    side_by_side,
    stop_tokens,
    text_lines,
)
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

COUNT = "--count"
FORMAT = "--format="
LOG = "log"
DIFF = "diff"
QUIET = "--quiet"
PATHS_FOLLOW = "--"
NAME_ONLY = "--name-only"
NOT = "--not"
ORIGIN_REMOTES = "--remotes=origin"
MERGE_HEAD = "MERGE_HEAD"
PACKED_REFS = "packed-refs"
REFS = "refs"
HEADS = "heads"
PACKED_HEAD = " " + git_args.HEADS_PREFIX
NOTHING_AHEAD = "0"
NO_SECONDS = 0
KEPT_LANDED = "landed-since"
HEAD_LOG = os.path.join("logs", git_args.HEAD)
AHEAD_ARGUMENTS = (git_args.REV_LIST, COUNT, git_args.HEAD, NOT, ORIGIN_REMOTES)
COMMIT_MARK = "\x00"
COMMIT_MARK_FORMAT = "%x00"
COMMIT_TIME = "%ct"

NONE_NAMED = "none named"
GREEN_CURRENT = "GREEN-CURRENT"
DONE_PROBLEM = "done_problem"
CLOSURE_PROBLEM = "closure_problem"
COMMAND_CHANGED_FILES = "command_changed_files"
AFTER_WORDS = 4
FILES_SHOWN = 5
ITEMS_SHOWN = 3
IDS_SHOWN = 5
SLASH = "/"
BACKSLASH = "\\"
ITEM_SEPARATOR = "; "
LIST_SEPARATOR = ", "
SLUG_SEPARATOR = "-"
TOKEN_END = ":"
PEER_TRAILING = ".-"
RE_QUESTION_ID = deferred_pattern.deferred(parking_lot_fields.QUESTION_LETTER + r"\d+", re.IGNORECASE)
RE_PEER_NAME = deferred_pattern.deferred(r"[A-Za-z0-9][\w.-]*")
OPERATOR_PEER = "operator"
RE_SESSION_ID = deferred_pattern.deferred(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
ROW_FROM = "from"
ROW_TO = "to"
ROW_AT = "at"
ONE_MATCH = 1
NO_COMMIT_TIME = 0
SEPARATOR_LENGTH = len(os.sep)
CHECKOUT_PART: Final = 1
RELATIVE_PART = 2
ITEM_PART = 0
PAYLOAD_GROUP = 1
WAITING = "waiting"
EXPIRED = "expired"
INVALID = "invalid"


type KeptTimes = dict[str, int] | None
type Edit = tuple[str, str, str]
type StatusCache = dict[str, set[str] | None]
type EditsCache = dict[tuple[str, str], list[Edit]]
type Dirty = tuple[str, str, str, float | None]
type Located = tuple[str, str]
type FileStamp = tuple[int, int]
type Record = dict[str, Any]

UNCOVERED_REASON = messages.Message(
    "work_product_closure.UNCOVERED_REASON",
    "your work product is not closed: {count} file(s) this session edited are still uncommitted in a repo no "
    "declared item or ask covers: {files}. Add an item for that repo, the deliverable in the operator's words that "
    "asked for it, in {path}.",
)
UNGATED_REASON = messages.Message(
    "work_product_closure.UNGATED_REASON",
    "your work product is not closed: {repo} holds uncommitted file(s) a gate covers ({files}) and its gate record "
    "in {checkout} is {state}, so a done item there is written, not proven. Run its gate, or keep working.",
)
UNLINED_REASON = messages.Message(
    "work_product_closure.UNLINED_REASON",
    "your work product is not closed: {repos} hold(s) finished edits no passing gate covers. A wait on a gate excuses "
    "only the repo that gate runs in and the one this session has queued. Join the gate queue for one of them; when "
    "your place in the queue is taken, name each of the others on this stop's own line.",
)
STANDING_CANCELS_REASON = messages.Message(
    "work_product_closure.STANDING_CANCELS_REASON",
    "your work product is not closed: {repo}'s gate record in {checkout} is {state}, and a wait on a gate would "
    "excuse it, but the open standing item(s) {items} (peer {peers}) cancel that excuse, since standing work is "
    'work you can do now. Do it, or record what it waits on: "pending" on a parked question, or "after" a done '
    "item it follows.",
)
FAILED_HERE_REASON = messages.Message(
    "work_product_closure.FAILED_HERE_REASON",
    "your work product is not closed: {repo}'s last gate in {checkout} failed on exactly its current tree, so its "
    "next step is a fix, not a gate, and no wait on a gate excuses it. Read its failed step logs and fix them.",
)
STANDING_REASON = messages.Message(
    "work_product_closure.STANDING_REASON",
    "your work product is not closed: standing item(s) are still open: {items}. A QUEUED: line is honest about one "
    "only when it names its peer ({peers}); otherwise do that work now.",
)
STANDING_UNNAMED_REASON = messages.Message(
    "work_product_closure.STANDING_UNNAMED_REASON",
    "your work product is not closed: standing item(s) are still open, and your {token} line names none of their "
    "peers: {items}. A hand-off past an open standing item names its peer by session id ({peers}); otherwise do "
    "that work now.",
)
WRITE_THIS_LINE = "Write this line instead: "
PEER_NAMED_SUFFIX = messages.Message(
    "work_product_closure.PEER_NAMED_SUFFIX",
    " (the standing item waits on session {peers})",
)
HANDOFF_WORD = "hand-off"
HANDOFF_LINE = "{token}: {payload}"
HANDOFF_LINES = tuple((token, stop_tokens.token_line(token)) for token in stop_tokens.HANDOFF_TOKENS)
STANDING_OPERATOR_REASON = messages.Message(
    "work_product_closure.STANDING_OPERATOR_REASON",
    "your work product is not closed: standing item(s) waiting on the operator are still open: {items}. No QUEUED: "
    'line waits on the operator; park the decision only the operator can make, mark the item "pending" on that '
    "question, and end on a NEEDED: naming it; otherwise do that work now.",
)
STANDING_OPERATOR_UNNAMED_REASON = messages.Message(
    "work_product_closure.STANDING_OPERATOR_UNNAMED_REASON",
    "your hand-off never names the operator, whom these open standing item(s) wait on: {items}. A hand-off past an "
    "open standing item names its peer: put the word operator on the stop line, beside the parked question each "
    'item is "pending" on (NEEDED: qN, which only the operator can answer). With no question parked, park the '
    "decision only the operator can make and mark the item pending on it; otherwise do that work now.",
)
STANDING_AFTER_REASON = messages.Message(
    "work_product_closure.STANDING_AFTER_REASON",
    "your work product is not closed: standing item(s) waiting on the operator's landing are still open: {items}. "
    "Each waits on a done item's landing, which only the operator does, so the hand-off line names the operator; "
    "nothing needs parking.",
)
AUDITED_REASON = messages.Message(
    "work_product_closure.AUDITED_REASON",
    "your work product is not closed: this session's audit holds {count} open verdict(s) whose evidence names no "
    "open declared item: {rows}. The audit found work the declaration does not admit to. Declare it in {path} (a "
    "repos item, or a standing item for work that edits no file) with the operator's words as its approval, then "
    "re-record each verdict quoting four words of that item.",
)
AUDIT_ROW = "{id} [{status}]"
UNRECORDED_REASON = messages.Message(
    "work_product_closure.UNRECORDED_REASON",
    "your work product is not closed: this session's audit has no verdict for {count} operator message(s) other "
    "than the newest: {ids}. An unrecorded message is an ask nobody has checked was met. Run "
    "scripts/session_audit.py sync,then record each one, before handing off.",
)
STALE_PAGE_REASON = messages.Message(
    "work_product_closure.STALE_PAGE_REASON",
    "your work product is not closed: this session's audit page was published before its newest verdict ({at}), so "
    "the operator reads verdicts older than the audit's. Run scripts/session_audit.py page, then publish that file "
    "to the url it names, before handing off.",
)
LEFTOVER_REASON = messages.Message(
    "work_product_closure.LEFTOVER_REASON",
    "your work product is not closed: this session's worktree work has landed but its leftovers remain: {items}. "
    "Remove them before handing off: git worktree remove <worktree> and git worktree prune from the repo's main "
    "checkout, git branch -d {session} there, then delete {folder} with a python script in your scratchpad that "
    "removes only that folder (no allowed form runs Remove-Item); git worktree list and git branch --list "
    "{session} confirm it. A branch git branch -d refuses holds commits origin lacks: report that to the operator "
    "instead.",
)
UNLANDED_REASON = messages.Message(
    "work_product_closure.UNLANDED_REASON",
    "your work product is not closed: your DONE: claims the work finished while this session's worktree {items} "
    "still holds work that has not landed. A change waiting on the operator's commit is not done: stop with a "
    "QUEUED: line that waits on that landing and carries its commit message block.",
)
STANDING_UNAPPROVED_REASON = messages.Message(
    "work_product_closure.STANDING_UNAPPROVED_REASON",
    "a standing item carries no approval quoting the operator's own words: {items}. Standing work is part of the "
    "work product only when the operator asked for it.",
)
QUOTED = '"{}"'
MORE_FILES_TAIL = messages.Message("work_product_closure.MORE_FILES_TAIL", "and {count} more")
LEFTOVER_BRANCH_PHRASE = messages.Message(
    "work_product_closure.LEFTOVER_BRANCH_PHRASE",
    "the branch {branch} in {repo}",
)
LANDED_WORKTREE = messages.Message("work_product_closure.LANDED_WORKTREE", "the landed worktree {path}")
EMPTY_FOLDER = messages.Message("work_product_closure.EMPTY_FOLDER", "the empty folder {path}")

WAIT_NEEDS_PEER = messages.Message(
    "work_product_closure.WAIT_NEEDS_PEER",
    "waitsOn needs a peer session id and the files you wait on",
)
WAIT_NAMES_NO_FILE = messages.Message(
    "work_product_closure.WAIT_NAMES_NO_FILE",
    "the item names none of the files it waits on",
)
NO_PEER_WAIT_MAX = messages.Message("work_product_closure.NO_PEER_WAIT_MAX", "the Harness setting {setting} is not set")
PEER_NOT_RUNNING = messages.Message(
    "work_product_closure.PEER_NOT_RUNNING",
    "peer {peer} is not running on this machine",
)
PEER_NOT_GATING = messages.Message(
    "work_product_closure.PEER_NOT_GATING",
    "peer {peer} holds no running gate, so its open files block nothing: work the item in your own worktree, and "
    "whichever of you lands second rebases",
)
PEER_FILES_STALE = messages.Message(
    "work_product_closure.PEER_FILES_STALE",
    "peer {peer}'s waited files have not changed in {seconds} seconds",
)
PEER_HOLDS = messages.Message("work_product_closure.PEER_HOLDS", "peer {peer} holds {files}")
PEER_UNREADABLE = messages.Message(
    "work_product_closure.PEER_UNREADABLE",
    "git cannot read peer {peer}'s {repo} worktree",
)
PEER_NOTHING_UNLANDED = messages.Message(
    "work_product_closure.PEER_NOTHING_UNLANDED",
    "peer {peer} holds no unlanded change to {files}",
)
PEER_ITEM_LANDED = messages.Message(
    "work_product_closure.PEER_ITEM_LANDED",
    "peer {peer}'s item naming {files} is done and landed",
)
HANDOFF_NEEDS_PEER = messages.Message(
    "work_product_closure.HANDOFF_NEEDS_PEER",
    "a handoff wait needs a peer session id and the board handoffs row id",
)
HANDOFF_UNREAD = messages.Message(
    "work_product_closure.HANDOFF_UNREAD",
    "no read in this turn shows handoffs/{handoff}: read it on the board",
)
HANDOFF_NOT_OURS = messages.Message(
    "work_product_closure.HANDOFF_NOT_OURS",
    "handoffs/{handoff} is not from this session to peer {peer}",
)
HANDOFF_CLOSED = messages.Message(
    "work_product_closure.HANDOFF_CLOSED",
    "handoffs/{handoff} is {status}: read its answer and work the item",
)
HANDOFF_NO_TIME = messages.Message(
    "work_product_closure.HANDOFF_NO_TIME",
    "handoffs/{handoff} carries no readable at",
)
HANDOFF_STALE = messages.Message(
    "work_product_closure.HANDOFF_STALE",
    "handoffs/{handoff} has waited over {seconds} seconds: check the peer and work the item",
)
HANDOFF_OWED = messages.Message("work_product_closure.HANDOFF_OWED", "peer {peer} owes handoffs/{handoff}")


class ClosureFiles(
    ports.FolderListing, ports.FileChecks, ports.PathChecks, ports.FirstLines, ports.StreamedLines, Protocol
):
    def read_text(self, path: str, *, errors: str = text_lines.STRICT) -> str: ...

    def modified(self, path: str) -> float: ...

    def stamp(self, path: str) -> FileStamp | None: ...

    def make_dirs(self, path: str) -> None: ...

    def write_text(self, path: str, text: str) -> None: ...


class AuditReads(Protocol):
    def unrecorded(self, session_id: str) -> list[str]: ...

    def open_rows(self, data: Record, session_id: str) -> list[tuple[str, Any]]: ...

    def stale(self, session_id: str) -> datetime | None: ...


class CommandReads(Protocol):
    def session_command_checkouts(self, transcript: handle.Session, workspace: str) -> Collection[str]: ...


class CadenceReads(CommandReads, Protocol):
    def hook_state_root(self) -> str: ...

    def workspace_checkouts(self, workspace: str) -> list[tuple[str, str]]: ...

    def session_edits_past(
        self, transcript: handle.Session, marks: Mapping[str, session.EditMark]
    ) -> session.EditsPast: ...

    def work_product_path(self, transcript: handle.Session) -> object: ...


class GateLine(NamedTuple):
    gating: frozenset[str] = frozenset()
    queued: frozenset[str] = frozenset()


class Closure(NamedTuple):
    files: ClosureFiles
    git: ports.GitCalls
    read_view: Callable[[str], Record | None]
    written: Callable[[str], Mapping[str, set[str]]]
    session_written: Callable[[str, str, str], Collection[str]]
    audit: AuditReads
    master: bool
    worktrees: str
    kept_since: Callable[[str, str, int, Callable[[str], KeptTimes]], KeptTimes]
    gate_line: Callable[[handle.Session], GateLine]
    ledger_root: str | None = None


class LiveAudits:
    def __init__(self, adapters: Adapters, root: str | None = None) -> None:
        self.adapters, self.root = adapters, root

    @functools.cached_property
    def audits(self) -> Any:
        from harness.hooks import declared_items

        return declared_items.process_audits(self.adapters, self.root)

    def unrecorded(self, session_id: str) -> list[str]:
        from harness.hooks import declared_items

        return declared_items.unrecorded_messages(session_id, audits=self.audits)

    def open_rows(self, data: Record, session_id: str) -> list[tuple[str, Any]]:
        from harness.hooks import declared_items

        path = declared_items.audit_verdicts_path(session_id, self.audits.root)
        return declared_items.undeclared_open_rows(data, path, self.audits.files)

    def stale(self, session_id: str) -> datetime | None:
        from harness.hooks import declared_items

        return declared_items.stale_page(session_id, audits=self.audits)


def peer_wait_max_in(environ: Mapping[str, str]) -> float | None:
    try:
        setting = environ.get(env_names.HARNESS_PEER_WAIT_MAX_SECONDS)
        if setting is None:
            return None
        value = float(setting)
    except ValueError:
        return None
    return value if value > NO_SECONDS else None


def process_closure(adapters: Adapters) -> Closure:
    from harness.hooks import invoke_command_writes, master_session, parking_lot_commits
    from harness.shared import gate_status

    return Closure(
        files=adapters.files,
        git=adapters.git,
        read_view=functools.partial(declaration.read_view, store=adapters),
        written=functools.partial(invoke_command_writes.written_files, writes=adapters),
        session_written=functools.partial(parking_lot_commits.session_written, commits=adapters),
        audit=LiveAudits(adapters),
        master=master_session.runs_as(master_session.MASTER_SESSION_VARIABLE, adapters.environ),
        worktrees=session_home.worktrees_in(adapters.environ),
        kept_since=functools.partial(gate_status.kept_since, statuses=adapters),
        gate_line=functools.partial(gate_line, adapters=adapters),
    )


def gate_line(transcript: handle.Session, *, adapters: Adapters) -> GateLine:
    from harness.hooks import stop_check

    items = stop_check.process_items(adapters)
    cadence = items.cadence_module()
    gating = (
        items.own_gating_repos(transcript, cadence, items.workspace_root, items.record)
        if cadence is not None
        else set[str]()
    )
    queue = os.path.join(claude_temp.gate_slot_root_of(adapters), claude_temp.GATE_QUEUE_RECORD)
    return GateLine(
        frozenset(repo.lower() for repo in gating),
        queued_repos(queue, session.session_id(transcript), adapters.files),
    )


def queued_repos(path: str, session_id: str, files: ClosureFiles) -> frozenset[str]:
    try:
        queue = json.loads(files.read_text(path).removeprefix(plain_words.BYTE_ORDER_MARK))
    except OSError, ValueError:
        return frozenset()
    return frozenset(
        repo.lower()
        for entry in (queue if isinstance(queue, list) else [queue])
        if json_fields.same_text(entry, claude_temp.GATE_QUEUE_SESSION, session_id)
        and (repo := json_fields.text(entry, claude_temp.GATE_QUEUE_REPO))
    )


def read_declaration(path: str, *, closure: Closure | Adapters) -> Record | None:
    return built(closure, process_closure).read_view(path)


def declared_items_by_repo(data: Record) -> dict[str, list[str | None]]:
    repos = json_fields.mapping(data, declaration_fields.REPOS)
    return {
        repo: [
            json_fields.text(entry, declaration_fields.NAMED)
            for entry in entries
            if isinstance(entry, dict) and isinstance(entry.get(declaration_fields.ITEM), str)
        ]
        for repo, entries in repos.items()
        if isinstance(entries, list)
    }


def done_repos(data: Record) -> set[str]:
    repos = json_fields.mapping(data, declaration_fields.REPOS)
    return {
        repo
        for repo, entries in repos.items()
        if isinstance(entries, list)
        and any(isinstance(entry, dict) and entry.get(declaration_fields.DONE) is True for entry in entries)
    }


def held_text(entry: Mapping[str, Any], key: str) -> str | None:
    value = entry.get(key)
    stripped = str(value).strip() if value is not None else None
    return stripped or None


def standing_entries(data: Record) -> list[Record]:
    entries = data.get(declaration_fields.STANDING)
    return (
        [
            entry
            for entry in entries
            if isinstance(entry, dict)
            and isinstance(entry.get(declaration_fields.ITEM), str)
            and entry[declaration_fields.ITEM].strip()
        ]
        if isinstance(entries, list)
        else []
    )


def gate_bound_standing(data: Record, gate_bound: Callable[[str], bool] | None) -> set[str]:
    if not callable(gate_bound):
        return set()
    return {
        entry[declaration_fields.ITEM].strip()
        for entry in standing_entries(data)
        if entry.get(declaration_fields.DONE) is not True
        and (peer := held_text(entry, declaration_fields.PEER)) is not None
        and gate_bound(peer)
    }


def parked_standing(data: Record, waits_on_open: Callable[[Record], bool] | None) -> set[str]:
    if not callable(waits_on_open):
        return set()
    return {
        entry[declaration_fields.ITEM].strip()
        for entry in standing_entries(data)
        if entry.get(declaration_fields.DONE) is not True and waits_on_open(entry)
    }


def made_work_item(item: str | None, edit_times: Mapping[str, float | None] | None, since: float | None) -> bool:
    from harness.hooks import work_product_items

    if since is None:
        return False
    files = [path.lower() for path in work_product_items.item_paths(item)]
    written = [
        str(path).replace(BACKSLASH, SLASH).lower()
        for path, at in (edit_times or {}).items()
        if at is not None and at > since
    ]
    return bool(files) and all(
        any(path == wanted or path.endswith(SLASH + wanted) for path in written) for wanted in files
    )


def needed_names_pending(text: str | None, entry: Record) -> bool:
    pending = held_text(entry, declaration_fields.PENDING)
    if not text or pending is None:
        return False
    short, _, _ = pending.partition(SLUG_SEPARATOR)
    if not RE_QUESTION_ID.fullmatch(short):
        return False
    named = re.compile(r"\b" + re.escape(short) + r"\b", re.IGNORECASE)
    return any(line.strip().startswith(landing_claims.NEEDED) and named.search(line) for line in text.splitlines())


def after_target(quote: str | None, data: Record) -> tuple[str, Record] | None:
    if not quote:
        return None
    words = quote.lower().split()
    if len(words) < AFTER_WORDS:
        return None
    needle = " ".join(words)
    repos = json_fields.mapping(data, declaration_fields.REPOS)
    found = [
        (repo, entry)
        for repo, entries in repos.items()
        if isinstance(entries, list)
        for entry in entries
        if isinstance(entry, dict)
        and isinstance(entry.get(declaration_fields.ITEM), str)
        and needle in " ".join(entry[declaration_fields.ITEM].lower().split())
    ]
    return next(iter(found)) if len(found) == ONE_MATCH else None


def after_held_standing(data: Record, edits: list[Edit]) -> set[str]:
    held: set[str] = set()
    for entry in standing_entries(data):
        if entry.get(declaration_fields.DONE) is True or declaration_fields.AFTER not in entry:
            continue
        target = after_target(entry.get(declaration_fields.AFTER), data)
        if target is None:
            continue
        target_repo, target_entry = target
        if target_entry.get(declaration_fields.DONE) is not True:
            continue
        if any(edit_repo == target_repo for edit_repo, _, _ in edits):
            held.add(entry[declaration_fields.ITEM].strip())
    return held


def checkout_key(checkout: str) -> str:
    return os.path.normcase(os.path.abspath(checkout))


def dirty_paths(checkout: str, cache: StatusCache, *, closure: Closure) -> set[str] | None:
    read_statuses([checkout], cache, closure=closure)
    return cache[checkout_key(checkout)]


def read_statuses(checkouts: Iterable[str], cache: StatusCache, *, closure: Closure) -> None:
    unread = {key: checkout for checkout in checkouts if (key := checkout_key(checkout)) not in cache}
    found = checkout_status.read_all(
        unread.values(), lambda checkout: closure.git.git(checkout, *checkout_status.ARGUMENTS)
    )
    cache.update({key: status_paths(found[checkout]) for key, checkout in unread.items()})


def status_paths(status: ports.Ran) -> set[str] | None:
    paths = checkout_status.changed_paths(status)
    return None if paths is None else {path.replace(BACKSLASH, SLASH) for path in paths}


def landed_by_checkout(dirty: Iterable[Dirty], *, closure: Closure) -> dict[str, set[str]]:
    edited: dict[str, dict[str, float]] = {}
    for _, checkout, relative, since in dirty:
        if since is not None:
            edited.setdefault(checkout, {})[relative] = since
    earliest = {checkout: min(files.values()) for checkout, files in edited.items()}
    asks = [
        (checkout, since) for checkout, since in earliest.items() if head_moved_since(checkout, since, closure=closure)
    ]

    def logged(ask: tuple[str, float]) -> dict[str, int]:
        checkout, since = ask

        def read(revision: str) -> dict[str, int] | None:
            done = closure.git.git(checkout, *log_since_arguments(since, revision))
            return newest_commit_times(done) if done.returncode == exit_codes.SUCCEEDED else None

        return closure.kept_since(checkout, KEPT_LANDED, int(since), read) or {}

    answered = side_by_side.answers(logged, asks)
    times = {checkout: found for (checkout, _), found in zip(asks, answered, strict=True)}
    return {checkout: landed_since_edits(files, times.get(checkout, {})) for checkout, files in edited.items()}


def head_moved_since(checkout: str, since: float, *, closure: Closure) -> bool:
    folder = git_files.own_dir(checkout, closure.files)
    if folder is None:
        return True
    try:
        return closure.files.modified(os.path.join(folder, HEAD_LOG)) >= int(since)
    except OSError:
        return True


def log_since_arguments(since: float, revision: str) -> tuple[str, ...]:
    return (
        LOG,
        git_args.SINCE_EPOCH.format(int(since)),
        FORMAT + COMMIT_MARK_FORMAT + COMMIT_TIME,
        NAME_ONLY,
        revision,
    )


def newest_commit_times(done: ports.Ran) -> dict[str, int]:
    newest: dict[str, int] = {}
    stamp = NO_COMMIT_TIME
    for line in run_output.output_lines(done):
        if line.startswith(COMMIT_MARK):
            stamp = int(line[len(COMMIT_MARK) :] or NO_COMMIT_TIME)
        elif line:
            key = os.path.normcase(line)
            newest[key] = max(newest.get(key, NO_COMMIT_TIME), stamp)
    return newest


def landed_since_edits(edited: Mapping[str, float], times: Mapping[str, int]) -> set[str]:
    return {
        relative for relative, since in edited.items() if times.get(os.path.normcase(relative), NO_COMMIT_TIME) > since
    }


def merge_in_progress(checkout: str, *, closure: Closure | Adapters) -> bool:
    closure = built(closure, process_closure)
    folder = git_files.own_dir(checkout, closure.files)
    return folder is not None and closure.files.is_file(os.path.join(folder, MERGE_HEAD))


def merged_in(checkout: str, relative: str, *, closure: Closure) -> bool:
    return closure.git.git(checkout, DIFF, QUIET, MERGE_HEAD, PATHS_FOLLOW, relative).returncode == exit_codes.SUCCEEDED


def edit_place(checkouts: Iterable[tuple[str, str]], file_path: str) -> Edit | None:
    absolute = checkout_key(file_path)
    matched = {checkout: repo for checkout, repo in checkouts if allowed_paths.beneath(absolute, checkout)}
    if not matched:
        return None
    checkout = max(matched, key=len)
    relative = os.path.abspath(file_path)[len(checkout) + SEPARATOR_LENGTH :].replace(BACKSLASH, SLASH)
    return matched[checkout], checkout, relative


class SessionEdit(NamedTuple):
    path: str
    since: float | None


type Edits = Mapping[str, SessionEdit]
type Places = Mapping[str, Edit]


class SettledCheckout(NamedTuple):
    stamp: git_files.CheckoutStamp
    edits: Edits


class KnownWrites(NamedTuple):
    stamp: git_files.CheckoutStamp
    files: Mapping[str, FileStamp | None]
    dirty: tuple[str, ...]


class EditLedger(NamedTuple):
    marks: Mapping[str, session.EditMark]
    unsettled: Edits
    settled: Mapping[str, SettledCheckout]
    worked: frozenset[str]
    known: Mapping[str, KnownWrites]


class Folded(NamedTuple):
    held: EditLedger
    ledger: EditLedger
    seen: Edits
    waiting: Edits


MARKS = "marks"
UNSETTLED = "unsettled"
SETTLED = "settled"
WORKED = "worked"
KNOWN = "known"


def edit_ledger_path(root: str, stem: str) -> str:
    return os.path.join(root, claude_temp.WORK_PRODUCTS, stem + claude_temp.EDITS_SUFFIX)


def kept_edits(held: Mapping[str, Any]) -> dict[str, SessionEdit]:
    return {target: SessionEdit(path, since) for target, (path, since) in held.items()}


def kept_writes(stamp: Iterable[Any], files: Mapping[str, Any], dirty: Iterable[str]) -> KnownWrites:
    head, indexed = stamp
    absent: dict[str, FileStamp | None] = {path: None for path, held in files.items() if held is None}
    present = {path: (size, at) for path, held in files.items() if held is not None for size, at in [held]}
    return KnownWrites((head, indexed), {**absent, **present}, tuple(dirty))


def read_edit_ledger(path: str, *, closure: Closure) -> EditLedger:
    held = read_ledger(path, closure=closure)
    try:
        return EditLedger(
            {name: session.EditMark(at, used, tuple(waiting)) for name, (at, used, waiting) in held[MARKS].items()},
            kept_edits(held[UNSETTLED]),
            {
                checkout: SettledCheckout((head, indexed), kept_edits(edits))
                for checkout, ((head, indexed), edits) in held[SETTLED].items()
            },
            frozenset(held[WORKED]),
            {checkout: kept_writes(*kept) for checkout, kept in held.get(KNOWN, {}).items()},
        )
    except AttributeError, KeyError, TypeError, ValueError:
        return EditLedger({}, {}, {}, frozenset(), {})


def write_ledger(path: str, held: object, *, closure: Closure) -> None:
    try:
        closure.files.make_dirs(os.path.dirname(path))
        closure.files.write_text(path, json.dumps(held))
    except OSError:
        pass


def write_edit_ledger(path: str, ledger: EditLedger, *, closure: Closure) -> None:
    held = {
        MARKS: dict(ledger.marks),
        UNSETTLED: dict(ledger.unsettled),
        SETTLED: dict(ledger.settled),
        WORKED: sorted(ledger.worked),
        KNOWN: dict(ledger.known),
    }
    write_ledger(path, held, closure=closure)


def checkout_stamp(checkout: str, *, closure: Closure) -> git_files.CheckoutStamp | None:
    return git_files.checkout_stamp(checkout, closure.files)


def plan_ahead(checkouts: Iterable[str], *, closure: Closure | Adapters) -> None:
    reads = built(closure, process_closure)
    checkout_status.plan_ahead(
        checkouts,
        lambda checkout: reads.git.git(checkout, *checkout_status.ARGUMENTS),
        lambda checkout: checkout_stamp(checkout, closure=reads),
    )


def stamp_before_status(checkout: str, cache: StatusCache, *, closure: Closure) -> git_files.CheckoutStamp | None:
    if checkout_status.is_ahead(checkout):
        ahead: git_files.CheckoutStamp | None = checkout_status.stamp_ahead(checkout)
        return ahead
    if checkout_key(checkout) in cache or checkout_status.already_read(checkout):
        return None
    return checkout_stamp(checkout, closure=closure)


def timed_edits(edited: Mapping[str, session.EditedFile]) -> dict[str, SessionEdit]:
    return {
        target: SessionEdit(file.path, None if file.at is None else file.at.timestamp())
        for target, file in edited.items()
    }


def edited_before(edit: SessionEdit, held: SessionEdit | None) -> bool:
    return held is not None and held.since is not None and (edit.since is None or edit.since < held.since)


def edit_places(edits: Edits, checkouts: list[tuple[str, str]]) -> dict[str, Edit]:
    return {target: place for target, edit in edits.items() if (place := edit_place(checkouts, edit.path)) is not None}


def worked_checkouts(edits: Edits, checkouts: list[tuple[str, str]]) -> set[str]:
    return {checkout for _, checkout, _ in edit_places(edits, checkouts).values()}


def folded_edits(
    cadence: CadenceReads, transcript: handle.Session, checkouts: list[tuple[str, str]], *, closure: Closure
) -> Folded:
    held = read_edit_ledger(session_edit_ledger(cadence, transcript, closure=closure), closure=closure)
    past = cadence.session_edits_past(transcript, held.marks)
    settled = {
        checkout: kept
        for checkout, kept in held.settled.items()
        if checkout_stamp(checkout, closure=closure) == kept.stamp
    }
    reopened = {
        target: edit
        for checkout, kept in held.settled.items()
        if checkout not in settled
        for target, edit in kept.edits.items()
    }
    seen = {**reopened, **held.unsettled}
    landed = {
        target: edit for target, edit in timed_edits(past.landed).items() if not edited_before(edit, seen.get(target))
    }
    unsettled = {**seen, **landed}
    ledger = EditLedger(past.marks, unsettled, settled, held.worked | worked_checkouts(unsettled, checkouts), {})
    return Folded(held, ledger, seen, timed_edits(past.waiting))


def session_edit_ledger(cadence: CadenceReads, transcript: handle.Session, *, closure: Closure) -> str:
    return edit_ledger_path(ledger_root_of(cadence, closure=closure), session.session_id(transcript))


def changed_in(checkouts: Iterable[str], cache: StatusCache) -> dict[str, set[str] | None]:
    found: dict[str, set[str] | None] = {}
    for checkout in checkouts:
        paths = cache[checkout_key(checkout)]
        found[checkout] = None if paths is None else {path_case(path) for path in paths}
    return found


def settled_ledger(
    folded: Folded,
    places: Places,
    changed: Mapping[str, set[str] | None],
    stamps: Mapping[str, git_files.CheckoutStamp | None],
    may_join: Callable[[str], bool],
) -> EditLedger:
    earlier = folded.ledger.settled
    held_stamps = {**stamps, **{checkout: kept.stamp for checkout, kept in earlier.items()}}
    unsettled: dict[str, SessionEdit] = {}
    settling: dict[str, dict[str, SessionEdit]] = {}

    def found_clean(target: str, edit: SessionEdit, checkout: str, relative: str) -> bool:
        paths = changed[checkout]
        return paths is not None and path_case(relative) not in paths and folded.seen.get(target) == edit

    for target, edit in folded.ledger.unsettled.items():
        place = places.get(target)
        if place is None:
            if may_join(edit.path):
                unsettled[target] = edit
            continue
        _, checkout, relative = place
        if held_stamps[checkout] is not None and found_clean(target, edit, checkout, relative):
            settling.setdefault(checkout, {})[target] = edit
        else:
            unsettled[target] = edit
    settled = {
        checkout: SettledCheckout(stamp, {**(earlier[checkout].edits if checkout in earlier else {}), **edits})
        for checkout, edits in settling.items()
        if (stamp := held_stamps[checkout]) is not None
    }
    return EditLedger(folded.ledger.marks, unsettled, {**earlier, **settled}, folded.ledger.worked, {})


def dirty_edits(edits: Edits, places: Places, changed: Mapping[str, set[str] | None]) -> list[Dirty]:
    return [
        (repo, checkout, relative, edits[target].since)
        for target, (repo, checkout, relative) in sorted(places.items())
        if path_case(relative) in (changed[checkout] or ())
    ]


def dirty_session_edits(
    cadence: CadenceReads,
    transcript: handle.Session,
    workspace: str,
    cache: StatusCache,
    edits: EditsCache | None = None,
    *,
    closure: Closure | Adapters,
) -> list[Edit]:
    held: EditsCache = {} if edits is None else edits
    asked = (session.session_id(transcript), workspace)
    if asked not in held:
        held[asked] = uncommitted_session_edits(cadence, transcript, workspace, cache, closure=closure)
    return list(held[asked])


def uncommitted_session_edits(
    cadence: CadenceReads,
    transcript: handle.Session,
    workspace: str,
    cache: StatusCache,
    *,
    closure: Closure | Adapters,
) -> list[Edit]:
    closure = built(closure, process_closure)
    session_id = session.session_id(transcript)
    checkouts = cadence.workspace_checkouts(workspace)
    found: list[Edit] = []
    merging: dict[str, bool] = {}
    owned: dict[str, bool] = {}

    def from_the_merge(checkout: str, relative: str) -> bool:
        if checkout not in merging:
            merging[checkout] = merge_in_progress(checkout, closure=closure)
        return merging[checkout] and merged_in(checkout, relative, closure=closure)

    def own(checkout: str) -> bool:
        if checkout not in owned:
            owned[checkout] = session_home.own_worktree(checkout, session_id)
        return owned[checkout]

    def may_join(path: str) -> bool:
        roots = (workspace, closure.worktrees)
        placed = any(allowed_paths.beneath(checkout_key(path), checkout_key(root)) for root in roots)
        return placed and closure.files.is_file(path)

    folded = folded_edits(cadence, transcript, checkouts, closure=closure)
    edits = {**folded.ledger.unsettled, **folded.waiting}
    places = edit_places(edits, checkouts)
    edited = dict.fromkeys(checkout for _, checkout, _ in places.values())
    written = closure.written(session_id)
    reached = {*cadence.session_command_checkouts(transcript, workspace), *written}
    targets = holding_command_files(checkouts, reached, written, session_id)
    files = {
        checkout: written_stamps(checkout, written[checkout], closure=closure)
        for checkout in targets
        if checkout not in edited and not own(checkout)
    }
    known = still_known(folded.held.known, files, closure=closure)
    unknown = [checkout for checkout in files if checkout not in known]
    begun = {checkout for checkout in unknown if checkout_status.is_ahead(checkout)}
    stamps = {checkout: stamp_before_status(checkout, cache, closure=closure) for checkout in [*edited, *unknown]}
    read_statuses([*edited, *(checkout for checkout in targets if checkout not in known)], cache, closure=closure)
    changed = changed_in(edited, cache)
    fresh = {checkout: stamps[checkout] for checkout in unknown if checkout not in begun}
    learned = learned_writes(fresh, files, cache)
    checkout_status.leave_unplanned([*begun, *learned])
    after = settled_ledger(folded, places, changed, stamps, may_join)
    ledger = EditLedger(after.marks, after.unsettled, after.settled, after.worked, {**known, **learned})
    remembered: StatusCache = {checkout_key(checkout): set(kept.dirty) for checkout, kept in known.items()}
    answers = {**remembered, **cache}
    if ledger != folded.held:
        write_edit_ledger(session_edit_ledger(cadence, transcript, closure=closure), ledger, closure=closure)
    dirty = dirty_edits(edits, places, changed)
    seen = {(checkout, relative) for _, checkout, relative, _ in dirty}
    landed = landed_by_checkout([entry for entry in dirty if not own(entry[CHECKOUT_PART])], closure=closure)
    for repo, checkout, relative, _ in dirty:
        if relative not in landed.get(checkout, set()) and not from_the_merge(checkout, relative):
            found.append((repo, checkout, relative))
    found += [
        entry
        for entry in files_commands_left(targets, written, session_id, checkouts, answers, seen, closure=closure)
        if not from_the_merge(entry[CHECKOUT_PART], entry[RELATIVE_PART])
    ]
    return found


def command_changed_files(
    cadence: CommandReads,
    transcript: handle.Session,
    workspace: str,
    cache: StatusCache,
    session_id: str,
    checkouts: list[tuple[str, str]],
    seen: set[Located],
    journaled: Iterable[str] = (),
    *,
    closure: Closure | Adapters,
) -> list[Edit]:
    reached = {*cadence.session_command_checkouts(transcript, workspace), *journaled}
    if not reached:
        return []
    closure = built(closure, process_closure)
    written = closure.written(session_id)
    targets = holding_command_files(checkouts, reached, written, session_id)
    read_statuses(targets, cache, closure=closure)
    return files_commands_left(targets, written, session_id, checkouts, cache, seen, closure=closure)


def holding_command_files(
    checkouts: Iterable[tuple[str, str]], reached: Collection[str], written: Mapping[str, set[str]], session_id: str
) -> list[str]:
    return [
        checkout
        for checkout, _ in checkouts
        if checkout in reached and (written.get(checkout) or session_home.own_worktree(checkout, session_id))
    ]


def written_stamps(checkout: str, paths: Iterable[str], *, closure: Closure) -> dict[str, FileStamp | None]:
    return {path: closure.files.stamp(os.path.normpath(os.path.join(checkout, path))) for path in paths}


def still_known(
    held: Mapping[str, KnownWrites], files: Mapping[str, Mapping[str, FileStamp | None]], *, closure: Closure
) -> dict[str, KnownWrites]:
    return {
        checkout: kept
        for checkout, kept in held.items()
        if kept.files == files.get(checkout) and kept.stamp == checkout_stamp(checkout, closure=closure)
    }


def learned_writes(
    stamps: Mapping[str, git_files.CheckoutStamp | None],
    files: Mapping[str, Mapping[str, FileStamp | None]],
    cache: StatusCache,
) -> dict[str, KnownWrites]:
    return {
        checkout: KnownWrites(stamp, files[checkout], dirty_among(files[checkout], paths))
        for checkout, stamp in stamps.items()
        if stamp is not None and (paths := cache[checkout_key(checkout)]) is not None
    }


def dirty_among(written: Iterable[str], dirty: Iterable[str]) -> tuple[str, ...]:
    measured = {path_case(path) for path in written}
    return tuple(sorted(path for path in dirty if path_case(path) in measured))


def files_commands_left(
    targets: Collection[str],
    written: Mapping[str, set[str]],
    session_id: str,
    checkouts: Iterable[tuple[str, str]],
    cache: StatusCache,
    seen: set[Located],
    *,
    closure: Closure,
) -> list[Edit]:
    found: list[Edit] = []
    for checkout, repo in checkouts:
        if checkout in targets:
            for relative in sessions_dirty_files(
                checkout,
                session_home.own_worktree(checkout, session_id),
                written.get(checkout, set()),
                cache,
                seen,
                closure=closure,
            ):
                seen.add((checkout, relative))
                found.append((repo, checkout, relative))
    return found


def sessions_dirty_files(
    checkout: str,
    own: bool,
    written: set[str],
    cache: StatusCache,
    seen: set[Located],
    *,
    closure: Closure,
) -> list[str]:
    measured = {path_case(path) for path in written}
    return [
        relative
        for relative in sorted(dirty_paths(checkout, cache, closure=closure) or ())
        if (checkout, relative) not in seen and (own or path_case(relative) in measured)
    ]


def path_case(text: str) -> str:
    return os.path.normcase(text)


def listed(values: Iterable[str], limit: int, separator: str = ITEM_SEPARATOR) -> messages.Text:
    every = [messages.Text(value) for value in values]
    tail = [messages.text(MORE_FILES_TAIL, count=len(every) - limit)] if len(every) > limit else []
    return messages.joined(separator, every[:limit] + tail)


def uncovered_problem(data: Record, edits: list[Edit], path: str) -> str | None:
    if json_fields.sequence(data, declaration_fields.ASKS):
        return None
    items = declared_items_by_repo(data)
    uncovered = sorted(repo + SLASH + relative for repo, _, relative in edits if not items.get(repo))
    if not uncovered:
        return None
    return messages.text(
        UNCOVERED_REASON, count=len(uncovered), files=listed(uncovered, FILES_SHOWN, LIST_SEPARATOR), path=path
    )


def ungated_problem(
    data: Record,
    edits: list[Edit],
    workspace: str,
    session_id: str,
    landing_state: Callable[[str, str, str, str], tuple[Any, ...]],
    covered: Callable[[str], bool],
    gate_wait: bool = False,
    failed_here: Callable[[str, str, str, str], bool] | None = None,
    blocked: Callable[[str, str], bool] | None = None,
    cancelled_by: Sequence[tuple[str, str | None]] = (),
    lined_up: Callable[[str], bool] | None = None,
) -> str | None:
    unlined: list[str] = []
    for repo, checkout, state, files in unproven_checkouts(data, edits, workspace, session_id, landing_state, covered):
        if failed_here is not None and failed_here(repo, workspace, session_id, checkout):
            return messages.text(FAILED_HERE_REASON, repo=repo, checkout=checkout)
        if blocked is not None and blocked(repo, checkout):
            continue
        if not gate_wait:
            return ungated_reason(repo, checkout, state, files, cancelled_by)
        if lined_up is not None and not lined_up(repo):
            unlined.append(repo)
    return unlined_reason(unlined)


def unlined_reason(repos: Collection[str]) -> str | None:
    return messages.text(UNLINED_REASON, repos=LIST_SEPARATOR.join(sorted(set(repos)))) if repos else None


def unproven_checkouts(
    data: Record,
    edits: list[Edit],
    workspace: str,
    session_id: str,
    landing_state: Callable[[str, str, str, str], tuple[Any, ...]],
    covered: Callable[[str], bool],
) -> Iterator[tuple[str, str, str, list[str]]]:
    for (repo, checkout), files in sorted(gated_edits_by_checkout(edits, done_repos(data), covered).items()):
        state, *_ = landing_state(repo, workspace, session_id, checkout)
        if state != GREEN_CURRENT:
            yield repo, checkout, state, files


def open_repos(data: Record) -> frozenset[str]:
    repos = json_fields.mapping(data, declaration_fields.REPOS)
    return frozenset(
        repo.lower()
        for repo, entries in repos.items()
        if isinstance(entries, list)
        and any(isinstance(entry, dict) and entry.get(declaration_fields.DONE) is not True for entry in entries)
    )


def lined_up_in(data: Record, line: GateLine, text: str | None) -> Callable[[str], bool]:
    named = line_words(handoff_line(text)) if line.queued else set[str]()
    excused = open_repos(data) | line.gating | line.queued | named

    def lined_up(repo: str) -> bool:
        return repo.lower() in excused

    return lined_up


def unlined_repos(
    cadence: CadenceReads,
    transcript: handle.Session,
    workspace: str,
    landing_state: Callable[[str, str, str, str], tuple[Any, ...]],
    covered: Callable[[str], bool],
    cache: StatusCache,
    held_edits: EditsCache,
    blocked: Callable[[str, str], bool],
    *,
    closure: Closure | Adapters,
) -> list[str]:
    closure = built(closure, process_closure)
    data = read_declaration(str(cadence.work_product_path(transcript)), closure=closure)
    if data is None:
        return []
    line = closure.gate_line(transcript)
    if line.queued:
        return []
    lined_up = lined_up_in(data, line, None)
    edits = dirty_session_edits(cadence, transcript, workspace, cache, held_edits, closure=closure)
    unproven = unproven_checkouts(data, edits, workspace, session.session_id(transcript), landing_state, covered)
    return sorted({repo for repo, checkout, *_ in unproven if not (lined_up(repo) or blocked(repo, checkout))})


every_path: Callable[[str], bool] = functools.partial(operator.is_not, None)


def gated_edits_by_checkout(
    edits: list[Edit], repos: set[str], covered: Callable[[str], bool]
) -> dict[tuple[str, str], list[str]]:
    by_checkout: dict[tuple[str, str], list[str]] = {}
    for repo, checkout, relative in edits:
        if repo in repos and covered(relative):
            by_checkout.setdefault((repo, checkout), []).append(relative)
    return by_checkout


def ungated_reason(
    repo: str, checkout: str, state: str, files: list[str], cancelled_by: Sequence[tuple[str, str | None]]
) -> str:
    if cancelled_by:
        return messages.text(
            STANDING_CANCELS_REASON,
            repo=repo,
            checkout=checkout,
            state=state,
            items=listed((QUOTED.format(item) for item, _ in cancelled_by), ITEMS_SHOWN),
            peers=LIST_SEPARATOR.join(sorted({peer for _, peer in cancelled_by if peer})) or NONE_NAMED,
        )
    return messages.text(
        UNGATED_REASON,
        repo=repo,
        files=listed(sorted(files), FILES_SHOWN, LIST_SEPARATOR),
        checkout=checkout,
        state=state,
    )


def standing_ledger_path(root: str, stem: str) -> str:
    return os.path.join(root, claude_temp.WORK_PRODUCTS, stem + claude_temp.STANDING_SUFFIX)


def approved_drops(data: Record) -> set[str]:
    drops = [
        entry
        for entries in json_fields.mapping(data, declaration_fields.DROPPED).values()
        if isinstance(entries, list)
        for entry in entries
        if isinstance(entry, dict)
        and isinstance(entry.get(declaration_fields.ITEM), str)
        and entry.get(declaration_fields.APPROVAL)
    ]
    return {str(entry[declaration_fields.ITEM]).strip() for entry in drops} | {
        str(entry[declaration_fields.ID]) for entry in drops if entry.get(declaration_fields.ID)
    }


def standing_key(entry: Record) -> str:
    return str(entry.get(declaration_fields.ID) or entry[declaration_fields.ITEM].strip())


def cli_written(data: Record) -> bool:
    return isinstance(data.get(declaration_fields.ASKS), list)


def read_ledger(path: str, *, closure: Closure) -> Any:
    try:
        return json.loads(closure.files.read_text(path))
    except OSError, ValueError:
        return None


def ledger_entry(item: str, peer: str | None, done: bool) -> Record:
    return {declaration_fields.ITEM: item, declaration_fields.PEER: peer, declaration_fields.DONE: done}


def open_standing(data: Record, ledger_path: str, *, closure: Closure) -> list[tuple[str, str | None]]:
    current = {standing_key(entry): entry for entry in standing_entries(data)}
    by_text = {entry[declaration_fields.ITEM].strip(): key for key, entry in current.items()}
    dropped = approved_drops(data)
    seen: dict[str, Record] = {}
    loaded = read_ledger(ledger_path, closure=closure)
    for key, value in (loaded if isinstance(loaded, dict) else {}).items():
        if isinstance(value, dict):
            seen[str(key)] = value
        elif str(key).strip() in by_text or not cli_written(data):
            seen[by_text.get(str(key).strip(), str(key))] = ledger_entry(str(key), str(value), False)
    for key, entry in current.items():
        seen[key] = ledger_entry(
            entry[declaration_fields.ITEM].strip(),
            held_text(entry, declaration_fields.PEER),
            entry.get(declaration_fields.DONE) is True,
        )
    seen = {
        key: held
        for key, held in seen.items()
        if key not in dropped and held_text(held, declaration_fields.ITEM) not in dropped
    }
    write_ledger(ledger_path, seen, closure=closure)
    open_items = [held for held in seen.values() if held.get(declaration_fields.DONE) is not True]
    named = [
        (json_fields.text(held, declaration_fields.ITEM), json_fields.text(held, declaration_fields.PEER))
        for held in open_items
    ]
    return sorted(((item, peer) for item, peer in named if item is not None), key=operator.itemgetter(ITEM_PART))


def peer_names(peer: str | None) -> set[str]:
    names = {
        name.lower()
        for name in (RE_PEER_NAME.findall(peer) if peer else [])
        if any(ch.isdigit() for ch in name) or SLUG_SEPARATOR in name or name.lower() == OPERATOR_PEER
    }
    return names | {name[: safe_names.SHORT_ID_LENGTH] for name in names if RE_SESSION_ID.fullmatch(name)}


def line_names_peer(text: str | None, peer: str | None) -> bool:
    return bool(peer_names(peer) & line_words(text))


def line_words(text: str | None) -> set[str]:
    return {word.lower().rstrip(PEER_TRAILING) for word in (RE_PEER_NAME.findall(text) if text else [])}


def audited_problem(data: Record, session_id: str, path: str, *, closure: Closure) -> str | None:
    from harness.hooks import parking_lot_commits

    if parking_lot_commits.declared_in_flight(data):
        return None
    unrecorded = closure.audit.unrecorded(session_id)
    if unrecorded:
        return messages.text(
            UNRECORDED_REASON,
            count=len(unrecorded),
            ids=LIST_SEPARATOR.join(message[: safe_names.SHORT_ID_LENGTH] for message in unrecorded[:IDS_SHOWN]),
        )
    rows = closure.audit.open_rows(data, session_id)
    if rows:
        shown = LIST_SEPARATOR.join(
            AUDIT_ROW.format(id=message_id[: safe_names.SHORT_ID_LENGTH], status=status)
            for message_id, status in rows[:IDS_SHOWN]
        )
        return messages.text(AUDITED_REASON, count=len(rows), rows=shown, path=path)
    stale = closure.audit.stale(session_id)
    return messages.text(STALE_PAGE_REASON, at=stale.isoformat()) if stale else None


def checkout_unlanded(checkout: str, cache: StatusCache | None = None, *, closure: Closure | Adapters) -> bool:
    closure = built(closure, process_closure)
    dirty = dirty_paths(checkout, {} if cache is None else cache, closure=closure)
    if dirty is None:
        return False
    if dirty:
        return True
    if git_files.level_with(checkout, git_args.ORIGIN_HEAD, closure.files):
        return False
    ahead = run_output.succeeded_stripped(closure.git.git(checkout, *AHEAD_ARGUMENTS))
    return bool(ahead) and ahead != NOTHING_AHEAD


def path_key(path: object) -> str | None:
    return str(path).replace(BACKSLASH, SLASH).strip(SLASH).lower() if path else None


def names_file(text: object, files: Iterable[str]) -> bool:
    flat = path_key(text)
    if flat is None:
        return False
    return any((key := path_key(name)) and key in flat for name in files)


def peer_log_arguments(files: Sequence[str]) -> tuple[str, ...]:
    return (LOG, NAME_ONLY, FORMAT, git_args.HEAD, NOT, ORIGIN_REMOTES, PATHS_FOLLOW, *files)


def peer_changed_files(checkout: str, files: list[str], *, closure: Closure) -> set[str] | None:
    changed = unlanded_keys(checkout, files, closure=closure)
    return None if changed is None else {name for name in files if path_key(name) in changed}


def unlanded_keys(checkout: str, files: Sequence[str], *, closure: Closure) -> set[str | None] | None:
    if not closure.files.is_dir(checkout):
        return None
    dirty = dirty_paths(checkout, {}, closure=closure)
    if dirty is None:
        return None
    changed = {path_key(path) for path in dirty}
    if git_files.level_with(checkout, git_args.ORIGIN_HEAD, closure.files):
        return changed
    ahead = closure.git.git(checkout, *peer_log_arguments(files))
    if ahead.returncode != exit_codes.SUCCEEDED:
        return None
    return changed | {path_key(line) for line in run_output.output_lines(ahead)}


def main_checkout_held(repo: str, peer: str, checkout: str, *, closure: Closure | Adapters) -> bool:
    closure = built(closure, process_closure)
    wrote = {path_key(name) for name in closure.session_written(peer, repo, checkout)}
    return bool(wrote) and bool(wrote & (unlanded_keys(checkout, (), closure=closure) or set()))


def peer_checkout_of(repo: str, peer: str, workspace: str, *, closure: Closure) -> str:
    own = os.path.join(closure.worktrees, peer, repo)
    return own if closure.files.is_dir(own) else os.path.join(workspace, repo)


def peer_held_files(repo: str, peer: str, checkout: str, files: list[str], *, closure: Closure) -> set[str] | None:
    changed = peer_changed_files(checkout, files, closure=closure)
    if changed is None or checkout == os.path.join(closure.worktrees, peer, repo):
        return changed
    wrote = {path_key(name) for name in closure.session_written(peer, repo, checkout)}
    return {name for name in changed if path_key(name) in wrote}


def newest_change(checkout: str, files: list[str], fallback: str | None, *, closure: Closure) -> float | None:
    paths = [os.path.join(checkout, name) for name in files] + ([fallback] if fallback else [])
    stamps: list[float] = []
    for path in paths:
        try:
            stamps.append(closure.files.modified(path))
        except OSError:
            continue
    return max(stamps) if stamps else None


def waited_peer_and_files(wait: object) -> tuple[str | None, list[str]]:
    if not isinstance(wait, dict):
        return None, []
    files = [name for name in wait.get(declaration.FILES) or [] if isinstance(name, str) and name.strip()]
    peer = held_text(wait, declaration_fields.PEER)
    return (peer.lower() if peer is not None else None), files


def peer_items_naming(peer_declaration: str, files: list[str], *, closure: Closure) -> list[Record]:
    data = read_declaration(peer_declaration, closure=closure) or {}
    repos = json_fields.mapping(data, declaration_fields.REPOS)
    return [
        item
        for items in repos.values()
        if isinstance(items, list)
        for item in items
        if isinstance(item, dict) and names_file(item.get(declaration_fields.NAMED), files)
    ]


def holds_an_open_item(items: Iterable[Record]) -> bool:
    return any(item.get(declaration_fields.DONE) is not True for item in items)


def read_waited(
    waits: Iterable[tuple[str, Record]],
    peer_declaration: Callable[[str], str],
    workspace: str,
    cache: StatusCache,
    *,
    closure: Closure | Adapters,
) -> None:
    closure = built(closure, process_closure)
    waited: list[str] = []
    for repo, entry in waits:
        peer, files = waited_peer_and_files(entry.get(declaration_fields.WAITS_ON))
        if peer is None or not RE_SESSION_ID.fullmatch(peer) or not files:
            continue
        checkout = peer_checkout_of(repo, peer, workspace, closure=closure)
        theirs = peer_items_naming(peer_declaration(peer), files, closure=closure)
        if closure.files.is_dir(checkout) and not holds_an_open_item(theirs):
            waited.append(checkout)
    read_statuses(waited, cache, closure=closure)


def read_peer_statuses(
    shared: Iterable[tuple[str, str, str]],
    own: Iterable[str],
    cache: StatusCache,
    *,
    closure: Closure | Adapters,
) -> None:
    closure = built(closure, process_closure)
    wrote = [checkout for repo, peer, checkout in shared if closure.session_written(peer, repo, checkout)]
    read_statuses([*wrote, *own], cache, closure=closure)


def live_peer_ids(live_peers: Iterable[str]) -> set[str]:
    return {str(live).lower() for live in live_peers}


def verify_peer_wait(
    repo: str,
    entry: Record,
    live_peers: Iterable[str],
    peer_declaration: str | None,
    workspace: str,
    max_age: float | None,
    now: float,
    peer_gating: bool = True,
    *,
    closure: Closure | Adapters,
) -> tuple[str, str]:
    closure = built(closure, process_closure)
    peer, files = waited_peer_and_files(entry.get(declaration_fields.WAITS_ON))
    if peer is None or peer_declaration is None or not RE_SESSION_ID.fullmatch(peer) or not files:
        return INVALID, messages.text(WAIT_NEEDS_PEER)
    named = entry.get(declaration_fields.NAMED)
    if named and not names_file(named, files):
        return INVALID, messages.text(WAIT_NAMES_NO_FILE)
    if max_age is None:
        return INVALID, messages.text(NO_PEER_WAIT_MAX, setting=env_names.HARNESS_PEER_WAIT_MAX_SECONDS)
    short = peer[: safe_names.SHORT_ID_LENGTH]
    if peer not in live_peer_ids(live_peers):
        return INVALID, messages.text(PEER_NOT_RUNNING, peer=short)
    peer_checkout = peer_checkout_of(repo, peer, workspace, closure=closure)
    if not peer_gating and peer_checkout != os.path.join(workspace, repo):
        return EXPIRED, messages.text(PEER_NOT_GATING, peer=short)
    released = peer_released_work(repo, peer, files, peer_declaration, peer_checkout, closure=closure)
    if released is not None:
        return released
    newest = newest_change(peer_checkout, files, peer_declaration, closure=closure)
    if newest is None or now - newest > max_age:
        return EXPIRED, messages.text(PEER_FILES_STALE, peer=short, seconds=int(max_age))
    return WAITING, messages.text(PEER_HOLDS, peer=short, files=LIST_SEPARATOR.join(files))


def peer_released_work(
    repo: str, peer: str, files: list[str], peer_declaration: str, peer_checkout: str, *, closure: Closure
) -> tuple[str, str] | None:
    theirs = peer_items_naming(peer_declaration, files, closure=closure)
    if holds_an_open_item(theirs):
        return None
    changed = peer_held_files(repo, peer, peer_checkout, files, closure=closure)
    short = peer[: safe_names.SHORT_ID_LENGTH]
    if changed is None:
        return INVALID, messages.text(PEER_UNREADABLE, peer=short, repo=repo)
    if changed:
        return None
    named = LIST_SEPARATOR.join(files)
    if not theirs:
        return EXPIRED, messages.text(PEER_NOTHING_UNLANDED, peer=short, files=named)
    return EXPIRED, messages.text(PEER_ITEM_LANDED, peer=short, files=named)


def verify_handoff_wait(
    wait: Record,
    live_peers: Iterable[str],
    row: object,
    own_session: str | None,
    max_age: float | None,
    now: float,
) -> tuple[str, str]:
    named = held_text(wait, declaration_fields.PEER)
    handoff = held_text(wait, declaration_fields.HANDOFF)
    peer = named.lower() if named is not None else None
    if peer is None or not RE_SESSION_ID.fullmatch(peer) or handoff is None:
        return INVALID, messages.text(HANDOFF_NEEDS_PEER)
    if max_age is None:
        return INVALID, messages.text(NO_PEER_WAIT_MAX, setting=env_names.HARNESS_PEER_WAIT_MAX_SECONDS)
    short = peer[: safe_names.SHORT_ID_LENGTH]
    if peer not in live_peer_ids(live_peers):
        return INVALID, messages.text(PEER_NOT_RUNNING, peer=short)
    if not isinstance(row, dict):
        return INVALID, messages.text(HANDOFF_UNREAD, handoff=handoff)
    sender, recipient = json_fields.text(row, ROW_FROM), json_fields.text(row, ROW_TO)
    if (
        sender is None
        or own_session is None
        or sender.lower() != own_session.lower()
        or recipient is None
        or recipient.lower() != peer
    ):
        return INVALID, messages.text(HANDOFF_NOT_OURS, handoff=handoff, peer=short)
    if row.get(parking_lot_fields.STATUS) != parking_lot_fields.OPEN:
        return EXPIRED, messages.text(HANDOFF_CLOSED, handoff=handoff, status=row.get(parking_lot_fields.STATUS))
    try:
        written = datetime.fromisoformat(str(row.get(ROW_AT))).timestamp()
    except TypeError, ValueError:
        return INVALID, messages.text(HANDOFF_NO_TIME, handoff=handoff)
    if now - written > max_age:
        return EXPIRED, messages.text(HANDOFF_STALE, handoff=handoff, seconds=int(max_age))
    return WAITING, messages.text(HANDOFF_OWED, peer=short, handoff=handoff)


def branch_exists(main: str, branch: str, *, closure: Closure) -> bool:
    git_dir = os.path.join(main, session_home.DOT_GIT)
    if closure.files.is_file(os.path.join(git_dir, REFS, HEADS, branch)):
        return True
    try:
        lines: Iterator[str] = closure.files.stream_lines(os.path.join(git_dir, PACKED_REFS))
        return any(line.rstrip(text_lines.LINE_END).endswith(PACKED_HEAD + branch) for line in lines)
    except OSError:
        return False


def worked_in(cadence: CadenceReads, transcript: handle.Session, workspace: str, key: str, *, closure: Closure) -> bool:
    if key in cadence.session_command_checkouts(transcript, workspace):
        return True
    checkouts = cadence.workspace_checkouts(workspace)
    if key not in {checkout for checkout, _ in checkouts}:
        return False
    folded = folded_edits(cadence, transcript, checkouts, closure=closure)
    return key in folded.ledger.worked | worked_checkouts(folded.waiting, checkouts)


def folder_leftovers(
    cadence: CadenceReads,
    transcript: handle.Session,
    workspace: str,
    folder: str,
    cache: StatusCache,
    *,
    closure: Closure,
) -> tuple[list[str], list[str]]:
    children = [os.path.join(folder, name) for name in sorted(closure.files.list_dir(folder))]
    worktrees = [child for child in children if closure.files.exists(os.path.join(child, session_home.DOT_GIT))]
    read_statuses(worktrees, cache, closure=closure)
    left: list[str] = []
    unlanded: list[str] = []
    for child in children:
        if child not in worktrees:
            left.append(child)
            continue
        if checkout_unlanded(child, cache, closure=closure):
            unlanded.append(child)
        elif worked_in(cadence, transcript, workspace, checkout_key(child), closure=closure):
            left.append(messages.text(LANDED_WORKTREE, path=child))
    if not children:
        left.append(messages.text(EMPTY_FOLDER, path=folder))
    return left, unlanded


def leftover_problem(
    cadence: CadenceReads,
    transcript: handle.Session,
    workspace: str,
    session_id: str | None,
    finishing: bool = False,
    cache: StatusCache | None = None,
    *,
    closure: Closure,
) -> str | None:
    if not session_id or closure.master:
        return None
    cache = {} if cache is None else cache
    folder = os.path.join(closure.worktrees, session_id)
    left, unlanded = (
        folder_leftovers(cadence, transcript, workspace, folder, cache, closure=closure)
        if closure.files.is_dir(folder)
        else (list[str](), list[str]())
    )
    if unlanded and finishing:
        return messages.text(UNLANDED_REASON, items=LIST_SEPARATOR.join(unlanded))
    repos = {name for _, name in cadence.workspace_checkouts(workspace)}
    left.extend(
        messages.text(LEFTOVER_BRANCH_PHRASE, branch=session_id, repo=name)
        for name in sorted(repos)
        if branch_exists(os.path.join(workspace, name), session_id, closure=closure)
        and not closure.files.exists(os.path.join(folder, name, session_home.DOT_GIT))
    )
    if not left:
        return None
    return messages.text(LEFTOVER_REASON, items=listed(left, FILES_SHOWN), session=session_id, folder=folder)


def handoff_line(text: str | None) -> str | None:
    found = [
        (match.start(), HANDOFF_LINE.format(token=token, payload=match.group(PAYLOAD_GROUP)))
        for token, pattern in HANDOFF_LINES
        if text and (match := pattern.search(text))
    ]
    if not found:
        return None
    _, line = min(found)
    return line


def standing_reason(
    standing: Sequence[tuple[str, str | None]],
    held_after: Collection[str] = frozenset(),
    handoff: bool = False,
    line: str | None = None,
) -> str:
    sessions = [(item, peer) for item, peer in standing if peer is None or peer.strip().lower() != OPERATOR_PEER]
    if not sessions:
        items = listed((item for item, _ in standing), ITEMS_SHOWN)
        if all(item in held_after for item, _ in standing):
            return messages.text(STANDING_AFTER_REASON, items=items)
        if handoff:
            return messages.text(STANDING_OPERATOR_UNNAMED_REASON, items=items)
        return messages.text(STANDING_OPERATOR_REASON, items=items)
    items = listed((item for item, _ in sessions), ITEMS_SHOWN)
    peers = LIST_SEPARATOR.join(sorted({peer for _, peer in sessions if peer})) or NONE_NAMED
    if not handoff:
        return messages.text(STANDING_REASON, items=items, peers=peers)
    token = HANDOFF_WORD
    if line:
        head, _, _ = line.partition(TOKEN_END)
        token = head + TOKEN_END
    reason = messages.text(STANDING_UNNAMED_REASON, token=token, items=items, peers=peers)
    if not line or peers == NONE_NAMED:
        return reason
    written = messages.Text(text_lines.LINE_END + WRITE_THIS_LINE + line.rstrip())
    return messages.concatenated(reason, written, messages.text(PEER_NAMED_SUFFIX, peers=peers))


def ledger_root_of(cadence: CadenceReads, *, closure: Closure) -> str:
    if closure.ledger_root is not None:
        return closure.ledger_root
    return os.path.join(cadence.hook_state_root(), claude_temp.GATE_CADENCE_CACHE)


def done_problem(
    cadence: CadenceReads,
    transcript: handle.Session,
    workspace: str,
    cache: StatusCache | None = None,
    held_edits: EditsCache | None = None,
    *,
    closure: Closure | Adapters,
) -> str | None:
    closure = built(closure, process_closure)
    cache = {} if cache is None else cache
    path = str(cadence.work_product_path(transcript))
    data = read_declaration(path, closure=closure)
    if data is None:
        return None
    stem = session.session_id(transcript)
    standing = open_standing(
        data, standing_ledger_path(ledger_root_of(cadence, closure=closure), stem), closure=closure
    )
    if standing:
        return standing_reason(standing)
    problem = audited_problem(data, stem, path, closure=closure) or leftover_problem(
        cadence, transcript, workspace, stem, finishing=True, cache=cache, closure=closure
    )
    if problem:
        return problem
    edits = dirty_session_edits(cadence, transcript, workspace, cache, held_edits, closure=closure)
    return uncovered_problem(data, edits, path)


def unapproved_standing(
    data: Record, approved: Callable[[str], bool] | None, asking: Collection[str], text: str | None
) -> list[str]:
    if approved is None:
        return []
    return [
        entry[declaration_fields.ITEM]
        for entry in standing_entries(data)
        if not entry.get(declaration_fields.APPROVED_BY)
        and not ((approval := json_fields.text(entry, declaration_fields.APPROVAL)) is not None and approved(approval))
        and not (entry[declaration_fields.ITEM].strip() in asking and needed_names_pending(text, entry))
    ]


class ClosureJudges(NamedTuple):
    approved: Callable[[str], bool] | None = None
    failed_here: Callable[[str, str, str, str], bool] | None = None
    blocked: Callable[[str, str], bool] | None = None
    waits_on_open: Callable[[Record], bool] | None = None
    gate_bound: Callable[[str], bool] | None = None
    own_gate_runs: bool = False


def closure_problem(
    cadence: CadenceReads,
    transcript: handle.Session,
    workspace: str,
    session_id: str,
    text: str | None,
    waits_on_gate: bool,
    landing_state: Callable[[str, str, str, str], tuple[Any, ...]],
    covered: Callable[[str], bool],
    judges: ClosureJudges | None = None,
    cache: StatusCache | None = None,
    held_edits: EditsCache | None = None,
    *,
    closure: Closure | Adapters,
) -> str | None:
    closure = built(closure, process_closure)
    judges = judges or ClosureJudges()
    path = str(cadence.work_product_path(transcript))
    data = read_declaration(path, closure=closure)
    if data is None:
        return None
    stem = session.session_id(transcript)
    standing = open_standing(
        data, standing_ledger_path(ledger_root_of(cadence, closure=closure), stem), closure=closure
    )
    asking = parked_standing(data, judges.waits_on_open)
    unapproved = unapproved_standing(data, judges.approved, asking, text)
    if unapproved:
        return messages.text(STANDING_UNAPPROVED_REASON, items=listed(unapproved, ITEMS_SHOWN))
    cache = {} if cache is None else cache
    edits = dirty_session_edits(cadence, transcript, workspace, cache, held_edits, closure=closure)
    problem = uncovered_problem(data, edits, path) or leftover_problem(
        cadence, transcript, workspace, session_id, cache=cache, closure=closure
    )
    if problem:
        return problem
    held_after = after_held_standing(data, edits)
    after_own_gate = held_after if judges.own_gate_runs else set()
    unnamed = [
        (item, peer) for item, peer in standing if item not in after_own_gate and not line_names_peer(text, peer)
    ]
    if unnamed:
        return standing_reason(unnamed, held_after, handoff=True, line=handoff_line(text))
    parked = asking | held_after | (gate_bound_standing(data, judges.gate_bound) if waits_on_gate else set())
    unparked = [(item, peer) for item, peer in standing if item not in parked]
    waits = waits_on_gate and not unparked
    return ungated_problem(
        data,
        edits,
        workspace,
        session_id,
        landing_state,
        covered,
        gate_wait=waits,
        failed_here=judges.failed_here,
        blocked=judges.blocked,
        cancelled_by=unparked if waits_on_gate else (),
        lined_up=lined_up_in(data, closure.gate_line(transcript), text) if waits else None,
    )


TIMING_PREFIX = "closure."
TIMED_STEPS = stop_timings.two_levels(
    (closure_problem, done_problem, uncommitted_session_edits, command_changed_files),
    globals(),
    skip=(CLOSURE_PROBLEM, DONE_PROBLEM, COMMAND_CHANGED_FILES),
)
stop_timings.wrap(globals(), TIMED_STEPS, TIMING_PREFIX)
