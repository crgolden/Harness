import dataclasses
import functools
import json
import operator
import os
import re
import types
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from datetime import datetime
from typing import Any, Protocol

from harness import ports
from harness.hooks import (
    declaration,
    declaration_fields,
    landing_claims,
    parking_lot_fields,
    stop_timings,
    stop_tokens,
)
from harness.shared import (
    claude_code_protocol,
    env_names,
    git_args,
    json_fields,
    messages,
    pwsh_args,
    pytest_args,
    run_output,
    safe_names,
    session_home,
    text_lines,
    workspace_names,
)
from harness.shared.adapter_set import Adapters, built

COUNT = "--count"
FORMAT = "--format="
NUL_SEPARATED = "-z"
PORCELAIN_V1 = "--porcelain=v1"
ALL_UNTRACKED = "--untracked-files=all"
LOG = "log"
DIFF = "diff"
QUIET = "--quiet"
PATHS_FOLLOW = "--"
NAME_ONLY = "--name-only"
RECURSIVE = "-r"
NO_CONTEXT = "-U0"
NOT = "--not"
ORIGIN_REMOTES = "--remotes=origin"
LS_TREE = "ls-tree"
MERGE_HEAD = "MERGE_HEAD"
PACKED_REFS = "packed-refs"
REFS = "refs"
HEADS = "heads"
PACKED_HEAD = " " + git_args.HEADS_PREFIX
STATUS_PATH_START = 3
RENAME_ARROW = " -> "
QUOTE = '"'
NOTHING_AHEAD = "0"
STATUS_READER = "uncommitted_paths"
BOUND_MODULE = "module"
STATUS_ARGUMENTS = (
    git_args.CONFIG_OPTION,
    git_args.QUOTE_PATH_OFF,
    git_args.STATUS,
    NUL_SEPARATED,
    PORCELAIN_V1,
    git_args.NO_RENAMES,
    ALL_UNTRACKED,
)
AHEAD_ARGUMENTS = (git_args.REV_LIST, COUNT, git_args.HEAD, NOT, ORIGIN_REMOTES)
COMMIT_MARK = "\x00"
COMMIT_MARK_FORMAT = "%x00"
COMMIT_TIME = "%ct"

NONE_NAMED = "none named"
GREEN_CURRENT = "GREEN-CURRENT"
DONE_PROBLEM = "done_problem"
CLOSURE_PROBLEM = "closure_problem"
COMMAND_CHANGED_FILES = "command_changed_files"
PYTEST = "pytest"
PESTER = "pester"
HARNESS = "harness"
HARNESS_PREFIX = "Test-"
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
RE_QUESTION_ID = re.compile(parking_lot_fields.QUESTION_LETTER + r"\d+", re.IGNORECASE)
RE_PEER_NAME = re.compile(r"[A-Za-z0-9][\w.-]*")
OPERATOR_PEER = "operator"
RE_SESSION_ID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
ROW_FROM = "from"
ROW_TO = "to"
ROW_AT = "at"
WAITING, EXPIRED, INVALID = "waiting", "expired", "invalid"

LAUNCHES = "launches"
PASSED = "passed"
BACKGROUND = "background"
PROBE_FOLD_KIND = "passed probes"
FOLD_SEPARATOR = "\0"
PROBE_NEEDLES = (b"-Only", b'"tool_result"')
PROBE_SEPARATOR = "::"
PROBE_PASSED = "PROBE: PASSED"
RE_PYTEST_TEST = re.compile(r"^\s*(?:async\s+)?def\s+(test_\w+)\s*\(")
RE_PESTER_TEST = re.compile(r"^\s*" + pwsh_args.PESTER_TEST + r"\s+(?:'([^']+)'|\"([^\"]+)\")")
RE_HUNK = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", re.MULTILINE)
RE_DIFF_FILE = re.compile("^" + re.escape(git_args.DIFF_FILE_HEADER) + "(.+)$", re.MULTILINE)
ANY_CASE = None
ONE_LINE = "1"
WORK_PRODUCTS = "work-products"
STANDING_SUFFIX = ".standing.json"

type Edit = tuple[str, str, str]
type StatusCache = dict[str, set[str] | None]
type Launch = tuple[str, str, str, float | None]
type Dirty = tuple[str, str, str, float | None]
type Located = tuple[str, str]
type Record = dict[str, Any]
type Fold = Callable[..., Record]
type Digest = Callable[..., str]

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
    "checkout, git branch -d {session} there, then delete {folder}; git worktree list and git branch --list "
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
    "peer {peer}'s worktree holds no unlanded change to {files}",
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
    def read_text(self, path: str, *, errors: str = "strict") -> str: ...

    def modified(self, path: str) -> float: ...

    def make_dirs(self, path: str) -> None: ...

    def write_text(self, path: str, text: str) -> None: ...


class AuditReads(Protocol):
    def unrecorded(self, session_id: str) -> list[str]: ...

    def open_rows(self, data: Record, session_id: str) -> list[tuple[str, Any]]: ...

    def stale(self, session_id: str) -> datetime | None: ...


class CommandReads(Protocol):
    def session_command_checkouts(self, transcript_path: str, workspace: str) -> Collection[str]: ...


class CadenceReads(CommandReads, Protocol):
    SCAN_CACHE_DIRECTORY: str

    def hook_state_root(self) -> str: ...

    def only_probe_test(self, command: str | None, workspace: str) -> str | None: ...

    def workspace_checkouts(self, workspace: str) -> list[tuple[str, str]]: ...

    def session_file_edit_times(self, transcript_path: str) -> Mapping[str, float]: ...

    def session_repo_edits(self, transcript_path: str, workspace: str) -> Iterable[tuple[str, str]]: ...

    def gate_checkout(self, command: str | None, workspace: str) -> tuple[str, str] | None: ...

    def message_blocks(self, record: Record) -> list[Record]: ...

    def result_text(self, block: Record) -> object: ...

    def record_time(self, record: Record) -> float | None: ...

    def session_files(self, transcript_path: str) -> list[str]: ...

    def work_product_path(self, transcript_path: str) -> object: ...


@dataclasses.dataclass(frozen=True)
class Closure:
    files: ClosureFiles
    git: ports.GitCalls
    read_view: Callable[[str], Record | None]
    written: Callable[[str], Mapping[str, set[str]]]
    fold: Fold
    digest: Digest
    output_file: Callable[[str], str | None]
    audit: AuditReads
    master: bool
    worktrees: str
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
    return value if value > 0 else None


def process_closure(adapters: Adapters) -> Closure:
    from harness.hooks import invoke_command_writes, master_session, transcript_fold, transcript_scan

    return Closure(
        files=adapters.files,
        git=adapters.git,
        read_view=functools.partial(declaration.read_view, store=adapters),
        written=functools.partial(invoke_command_writes.written_files, writes=adapters),
        fold=functools.partial(transcript_fold.fold, folds=adapters),
        digest=transcript_fold.reader_digest,
        output_file=functools.partial(background_output, transcript_scan.RE_OUTPUT_FILE),
        audit=LiveAudits(adapters),
        master=master_session.runs_as(master_session.MASTER_SESSION_VARIABLE, adapters.environ),
        worktrees=session_home.worktrees_in(adapters.environ),
    )


def background_output(pattern: re.Pattern[str], text: str) -> str | None:
    found = pattern.search(text)
    return found.group(1) if found else None


def read_declaration(path: str, *, closure: Closure | Adapters) -> Record | None:
    return built(closure, process_closure).read_view(path)


def session_of(transcript_path: str) -> str:
    return os.path.splitext(os.path.basename(transcript_path))[0]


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
    short = pending.split(SLUG_SEPARATOR, 1)[0]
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
    return found[0] if len(found) == 1 else None


def after_held_standing(data: Record, edits: list[Edit]) -> set[str]:
    held: set[str] = set()
    for entry in standing_entries(data):
        if entry.get(declaration_fields.DONE) is True or declaration_fields.AFTER not in entry:
            continue
        target = after_target(entry.get(declaration_fields.AFTER), data)
        if target is None or target[1].get(declaration_fields.DONE) is not True:
            continue
        if any(edit_repo == target[0] for edit_repo, _, _ in edits):
            held.add(entry[declaration_fields.ITEM].strip())
    return held


def checkout_key(checkout: str) -> str:
    return os.path.normcase(os.path.abspath(checkout))


def dirty_paths(
    checkout: str,
    cache: StatusCache,
    read: Callable[[str], Iterable[str]] | None = None,
    *,
    closure: Closure,
) -> set[str] | None:
    key = checkout_key(checkout)
    if key not in cache and read is not None:
        cache[key] = {path.replace(BACKSLASH, SLASH) for path in read(checkout)}
    if key not in cache:
        printed = run_output.succeeded_output(closure.git.git(checkout, *STATUS_ARGUMENTS))
        cache[key] = (
            {
                entry[STATUS_PATH_START:].replace(BACKSLASH, SLASH)
                for entry in printed.split(COMMIT_MARK)
                if len(entry) > STATUS_PATH_START
            }
            if printed is not None
            else None
        )
    return cache[key]


def shared_status_reader(cadence: object) -> Callable[[str], Iterable[str]] | None:
    bound = isinstance(getattr(cadence, BOUND_MODULE, None), types.ModuleType)
    reader = getattr(cadence, STATUS_READER, None) if bound else None
    return reader if callable(reader) else None


def landed_by_checkout(dirty: Iterable[Dirty], *, closure: Closure) -> dict[str, set[str]]:
    edited: dict[str, dict[str, float]] = {}
    for _, checkout, relative, since in dirty:
        if since is not None:
            edited.setdefault(checkout, {})[relative] = since
    return {checkout: landed_since_edits(checkout, files, closure=closure) for checkout, files in edited.items()}


def log_since_arguments(since: float) -> tuple[str, ...]:
    return (
        LOG,
        git_args.SINCE_EPOCH.format(int(since)),
        FORMAT + COMMIT_MARK_FORMAT + COMMIT_TIME,
        NAME_ONLY,
        git_args.HEAD,
    )


def newest_commit_times(checkout: str, since: float, *, closure: Closure) -> dict[str, int] | None:
    done = closure.git.git(checkout, *log_since_arguments(since))
    if done.returncode != 0:
        return None
    newest: dict[str, int] = {}
    stamp = 0
    for line in run_output.output_lines(done):
        if line.startswith(COMMIT_MARK):
            stamp = int(line[len(COMMIT_MARK) :] or 0)
        elif line:
            key = os.path.normcase(line)
            newest[key] = max(newest.get(key, 0), stamp)
    return newest


def landed_since_edits(checkout: str, edited: dict[str, float], *, closure: Closure) -> set[str]:
    if not edited:
        return set()
    times = newest_commit_times(checkout, min(edited.values()), closure=closure)
    if times is None:
        return set()
    return {relative for relative, since in edited.items() if times.get(os.path.normcase(relative), 0) > since}


def git_directory(checkout: str, *, closure: Closure) -> str | None:
    dot_git = os.path.join(checkout, session_home.DOT_GIT)
    if closure.files.is_dir(dot_git):
        return dot_git
    try:
        line = closure.files.read_first_line(dot_git).strip()
    except OSError:
        return None
    if not line.startswith(git_args.GITDIR_PREFIX):
        return None
    named = line[len(git_args.GITDIR_PREFIX) :].strip()
    return named if os.path.isabs(named) else os.path.normpath(os.path.join(checkout, named))


def merge_in_progress(checkout: str, *, closure: Closure | Adapters) -> bool:
    closure = built(closure, process_closure)
    folder = git_directory(checkout, closure=closure)
    return folder is not None and closure.files.is_file(os.path.join(folder, MERGE_HEAD))


def merged_in(checkout: str, relative: str, *, closure: Closure) -> bool:
    return closure.git.git(checkout, DIFF, QUIET, MERGE_HEAD, PATHS_FOLLOW, relative).returncode == 0


def edit_checkout(checkouts: Iterable[tuple[str, str]], repo: str, file_path: str) -> Located | None:
    absolute = os.path.normcase(os.path.abspath(file_path))
    matched = [checkout for checkout, name in checkouts if name == repo and absolute.startswith(checkout + os.sep)]
    if not matched:
        return None
    checkout = max(matched, key=len)
    return checkout, os.path.abspath(file_path)[len(checkout) + 1 :].replace(BACKSLASH, SLASH)


def is_dirty(dirty: Iterable[str] | None, relative: str) -> bool:
    return dirty is not None and any(os.path.normcase(path) == os.path.normcase(relative) for path in dirty)


def dirty_edits(
    cadence: object,
    edits: Sequence[tuple[str, str]],
    checkouts: list[tuple[str, str]],
    cache: StatusCache,
    edit_times: Mapping[str, float],
    seen: set[Located],
    *,
    closure: Closure,
) -> list[Dirty]:
    dirty: list[Dirty] = []
    for repo, file_path in edits:
        located = edit_checkout(checkouts, repo, file_path)
        if located is None or located in seen:
            continue
        seen.add(located)
        checkout, relative = located
        if is_dirty(dirty_paths(checkout, cache, shared_status_reader(cadence), closure=closure), relative):
            dirty.append((repo, checkout, relative, edit_times.get(checkout_key(file_path))))
    return dirty


def dirty_session_edits(
    cadence: CadenceReads, transcript_path: str, workspace: str, cache: StatusCache, *, closure: Closure | Adapters
) -> list[Edit]:
    closure = built(closure, process_closure)
    session_id = session_of(transcript_path)
    checkouts = cadence.workspace_checkouts(workspace)
    edit_times = cadence.session_file_edit_times(transcript_path)
    found: list[Edit] = []
    seen: set[Located] = set()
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

    edits = list(dict.fromkeys(cadence.session_repo_edits(transcript_path, workspace)))
    dirty = dirty_edits(cadence, edits, checkouts, cache, edit_times, seen, closure=closure)
    landed = landed_by_checkout([entry for entry in dirty if not own(entry[1])], closure=closure)
    for repo, checkout, relative, _ in dirty:
        if relative not in landed.get(checkout, set()) and not from_the_merge(checkout, relative):
            found.append((repo, checkout, relative))
    found += [
        entry
        for entry in command_changed_files(
            cadence, transcript_path, workspace, cache, session_id, checkouts, seen, closure=closure
        )
        if not from_the_merge(entry[1], entry[2])
    ]
    return found


def command_changed_files(
    cadence: CommandReads,
    transcript_path: str,
    workspace: str,
    cache: StatusCache,
    session_id: str,
    checkouts: list[tuple[str, str]],
    seen: set[Located],
    *,
    closure: Closure | Adapters,
) -> list[Edit]:
    targets = cadence.session_command_checkouts(transcript_path, workspace)
    if not targets:
        return []
    closure = built(closure, process_closure)
    written = closure.written(session_id)
    found: list[Edit] = []
    for checkout, repo in checkouts:
        if checkout in targets:
            for relative in sessions_dirty_files(
                cadence,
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
    cadence: object,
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
        for relative in sorted(dirty_paths(checkout, cache, shared_status_reader(cadence), closure=closure) or ())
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


def test_file_kind(relative: str) -> str | None:
    name = relative.replace(BACKSLASH, SLASH).rsplit(SLASH, 1)[-1]
    if name.startswith(pytest_args.TEST_PREFIX) and name.endswith(workspace_names.PYTHON_SUFFIX):
        return PYTEST
    if name.endswith(workspace_names.TESTS_PS1):
        return PESTER
    if name.startswith(HARNESS_PREFIX) and name.endswith(workspace_names.POWERSHELL_SUFFIX):
        return HARNESS
    return None


CHANGED_LINES: dict[tuple[str, tuple[str, ...], object], dict[str, set[int] | None]] = {}


def changed_lines_by_file(checkout: str, relatives: list[str], *, closure: Closure) -> dict[str, set[int] | None]:
    if not relatives:
        return {}
    key = (checkout_key(checkout), tuple(sorted(relatives)), closure.git)
    if key not in CHANGED_LINES:
        CHANGED_LINES[key] = diffed_lines(checkout, relatives, closure=closure)
    return {relative: (None if lines is None else set(lines)) for relative, lines in CHANGED_LINES[key].items()}


def ls_tree_arguments(relatives: Sequence[str]) -> tuple[str, ...]:
    return (
        git_args.CONFIG_OPTION,
        git_args.QUOTE_PATH_OFF,
        LS_TREE,
        RECURSIVE,
        NAME_ONLY,
        git_args.HEAD,
        PATHS_FOLLOW,
        *relatives,
    )


def diff_arguments(tracked: Iterable[str]) -> tuple[str, ...]:
    return (
        git_args.CONFIG_OPTION,
        git_args.QUOTE_PATH_OFF,
        DIFF,
        NO_CONTEXT,
        git_args.HEAD,
        PATHS_FOLLOW,
        *sorted(tracked),
    )


def diffed_lines(checkout: str, relatives: list[str], *, closure: Closure) -> dict[str, set[int] | None]:
    shown = closure.git.git(checkout, *ls_tree_arguments(relatives))
    tracked = {line.strip() for line in run_output.output_lines(shown)}
    found: dict[str, set[int] | None] = {relative: (set() if relative in tracked else None) for relative in relatives}
    if not tracked:
        return found
    diff = closure.git.git(checkout, *diff_arguments(tracked))
    sections = RE_DIFF_FILE.split(diff.stdout) if diff.stdout is not None else []
    for name, body in zip(sections[1::2], sections[2::2], strict=True):
        changed = found.get(name.strip())
        if changed is None:
            continue
        for match in RE_HUNK.finditer(body):
            start, count = int(match.group(1)), int(match.group(2) or ONE_LINE)
            changed.update(range(start, start + count) if count else {start})
    return found


def every_line(lines: list[str]) -> set[int]:
    return set(range(1, len(lines) + 1))


def changed_tests(
    checkout: str, relative: str, known: dict[str, set[int] | None], *, closure: Closure
) -> set[str | None]:
    kind = test_file_kind(relative)
    if kind is None:
        return set()
    try:
        lines = closure.files.read_text(
            os.path.join(checkout, *relative.split(SLASH)), errors=text_lines.REPLACE
        ).splitlines()
    except OSError:
        return set()
    changed = changed_lines(checkout, relative, lines, known, closure=closure)
    if kind == HARNESS:
        return {ANY_CASE} if changed else set()
    pattern = RE_PYTEST_TEST if kind == PYTEST else RE_PESTER_TEST
    return enclosing_tests(lines, changed, pattern)


def enclosing_tests(lines: list[str], numbers: set[int], pattern: re.Pattern[str]) -> set[str | None]:
    found: set[str | None] = set()
    current: str | None = None
    last = max(numbers, default=0)
    for number, line in enumerate(lines[:last], start=1):
        match = pattern.match(line)
        if match:
            current = next(group for group in match.groups() if group)
        if number in numbers and current is not None:
            found.add(current)
    return found


def changed_lines(
    checkout: str, relative: str, lines: list[str], known: dict[str, set[int] | None], *, closure: Closure
) -> set[int]:
    held = (
        known[relative]
        if relative in known
        else changed_lines_by_file(checkout, [relative], closure=closure).get(relative)
    )
    return every_line(lines) if held is None else held


def probe_launch(cadence: CadenceReads, block: Record, workspace: str) -> tuple[str, str, str] | None:
    tool_input = json_fields.mapping(block, claude_code_protocol.TOOL_INPUT_FIELD)
    command = tool_input.get(claude_code_protocol.COMMAND)
    if block.get(claude_code_protocol.TYPE) != claude_code_protocol.TOOL_USE or not isinstance(command, str):
        return None
    found = cadence.gate_checkout(command, workspace)
    named = cadence.only_probe_test(command, workspace)
    if not found or not named:
        return None
    file, separator, test = named.partition(PROBE_SEPARATOR)
    if not separator:
        return None
    return checkout_key(found[1]), file.strip().replace(BACKSLASH, SLASH), test.strip()


def probe_state() -> Record:
    return {LAUNCHES: {}, PASSED: {}, BACKGROUND: {}}


def passed_probes(cadence: CadenceReads, transcript_path: str, workspace: str, *, closure: Closure) -> list[Launch]:
    def step(state: Record, record: Record) -> Record:
        for block in cadence.message_blocks(record):
            fold_probe_block(cadence, state, block, record, workspace, closure.output_file)
        return state

    passed: list[Launch] = []
    digest = closure.digest(
        passed_probes,
        fold_probe_block,
        probe_launch,
        cadence.gate_checkout,
        cadence.only_probe_test,
        cadence.result_text,
        cadence.record_time,
        cadence.message_blocks,
    )
    for transcript in cadence.session_files(transcript_path):
        state = closure.fold(
            transcript,
            PROBE_FOLD_KIND + FOLD_SEPARATOR + os.path.normcase(workspace),
            PROBE_NEEDLES,
            probe_state,
            step,
            digest,
        )
        for tool_id, launch in state[LAUNCHES].items():
            output = state[BACKGROUND].get(tool_id)
            if tool_id in state[PASSED] or (output and output_passed(output, closure=closure)):
                passed.append((launch[0], launch[1], launch[2], launch[3]))
    return passed


def fold_probe_block(
    cadence: CadenceReads,
    state: Record,
    block: Record,
    record: Record,
    workspace: str,
    output_file: Callable[[str], str | None],
) -> None:
    if block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_USE and isinstance(
        block.get(claude_code_protocol.BLOCK_ID), str
    ):
        launch = probe_launch(cadence, block, workspace)
        if launch is not None:
            state[LAUNCHES][block[claude_code_protocol.BLOCK_ID]] = [*launch, cadence.record_time(record)]
        return
    tool_id = block.get(claude_code_protocol.TOOL_USE_ID)
    if (
        block.get(claude_code_protocol.TYPE) != claude_code_protocol.TOOL_RESULT
        or tool_id not in state[LAUNCHES]
        or block.get(claude_code_protocol.IS_ERROR)
    ):
        return
    text = cadence.result_text(block)
    if not isinstance(text, str):
        return
    output = output_file(text)
    if PROBE_PASSED in text:
        state[PASSED][tool_id] = True
    elif output:
        state[BACKGROUND][tool_id] = output


def output_text(path: str, *, closure: Closure) -> str | None:
    try:
        return closure.files.read_text(path, errors=text_lines.REPLACE)
    except OSError:
        return None


def output_passed(path: str, *, closure: Closure) -> bool:
    text = output_text(path, closure=closure)
    return text is not None and PROBE_PASSED in text


def probes_cover(
    cadence: CadenceReads, transcript_path: str, workspace: str, checkout: str, files: list[str], *, closure: Closure
) -> bool:
    known = changed_lines_by_file(
        checkout, [relative for relative in files if test_file_kind(relative)], closure=closure
    )
    owed = [
        (relative, test) for relative in files for test in changed_tests(checkout, relative, known, closure=closure)
    ]
    if not owed:
        return False
    key = checkout_key(checkout)
    passes = [entry for entry in passed_probes(cadence, transcript_path, workspace, closure=closure) if entry[0] == key]
    edited = {checkout_key(path): stamp for path, stamp in cadence.session_file_edit_times(transcript_path).items()}
    for relative, test in owed:
        last_edit = edited.get(checkout_key(os.path.join(checkout, *relative.split(SLASH))))
        if not any(
            file == relative
            and (test is ANY_CASE or name == test)
            and launched is not None
            and (last_edit is None or launched > last_edit)
            for _, file, name, launched in passes
        ):
            return False
    return True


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
    probed: Callable[[str, str, list[str]], bool] | None = None,
) -> str | None:
    for (repo, checkout), files in sorted(gated_edits_by_checkout(edits, done_repos(data), covered).items()):
        state = landing_state(repo, workspace, session_id, checkout)[0]
        if state == GREEN_CURRENT or (probed is not None and probed(repo, checkout, files)):
            continue
        if failed_here is not None and failed_here(repo, workspace, session_id, checkout):
            return messages.text(FAILED_HERE_REASON, repo=repo, checkout=checkout)
        if not gate_wait and not (blocked is not None and blocked(repo, checkout)):
            return ungated_reason(repo, checkout, state, files, cancelled_by)
    return None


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
    return os.path.join(root, WORK_PRODUCTS, stem + STANDING_SUFFIX)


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


def read_ledger(path: str, *, closure: Closure) -> object:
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
    try:
        closure.files.make_dirs(os.path.dirname(ledger_path))
        closure.files.write_text(ledger_path, json.dumps(seen))
    except OSError:
        pass
    open_items = [held for held in seen.values() if held.get(declaration_fields.DONE) is not True]
    named = [
        (json_fields.text(held, declaration_fields.ITEM), json_fields.text(held, declaration_fields.PEER))
        for held in open_items
    ]
    return sorted(((item, peer) for item, peer in named if item is not None), key=lambda pair: pair[0])


def peer_names(peer: str | None) -> set[str]:
    names = {
        name.lower()
        for name in (RE_PEER_NAME.findall(peer) if peer else [])
        if any(ch.isdigit() for ch in name) or SLUG_SEPARATOR in name or name.lower() == OPERATOR_PEER
    }
    return names | {name[: safe_names.SHORT_ID_LENGTH] for name in names if RE_SESSION_ID.fullmatch(name)}


def line_names_peer(text: str | None, peer: str | None) -> bool:
    words = {word.lower().rstrip(PEER_TRAILING) for word in (RE_PEER_NAME.findall(text) if text else [])}
    return bool(peer_names(peer) & words)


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
    dirty = dirty_paths(checkout, {} if cache is None else cache, None, closure=closure)
    if dirty is None:
        return False
    if dirty:
        return True
    ahead = run_output.succeeded_stripped(closure.git.git(checkout, *AHEAD_ARGUMENTS))
    return bool(ahead) and ahead != NOTHING_AHEAD


def path_key(path: object) -> str | None:
    return str(path).replace(BACKSLASH, SLASH).strip(SLASH).lower() if path else None


def names_file(text: object, files: Iterable[str]) -> bool:
    flat = path_key(text)
    if flat is None:
        return False
    return any((key := path_key(name)) and key in flat for name in files)


def peer_status_arguments(files: Sequence[str]) -> tuple[str, ...]:
    return (git_args.STATUS, git_args.PORCELAIN, ALL_UNTRACKED, PATHS_FOLLOW, *files)


def peer_log_arguments(files: Sequence[str]) -> tuple[str, ...]:
    return (LOG, NAME_ONLY, FORMAT, git_args.HEAD, NOT, ORIGIN_REMOTES, PATHS_FOLLOW, *files)


def peer_changed_files(checkout: str, files: list[str], *, closure: Closure) -> set[str] | None:
    if not closure.files.is_dir(checkout):
        return None
    status = closure.git.git(checkout, *peer_status_arguments(files))
    ahead = closure.git.git(checkout, *peer_log_arguments(files))
    if status.returncode != 0 or ahead.returncode != 0:
        return None
    changed = {
        path_key(line[STATUS_PATH_START:].split(RENAME_ARROW)[-1].strip(QUOTE))
        for line in run_output.output_lines(status)
    }
    changed |= {path_key(line) for line in run_output.output_lines(ahead)}
    return {name for name in files if path_key(name) in changed}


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


def live_peer_ids(live_peers: Iterable[str]) -> set[str]:
    return {str(live).lower() for live in live_peers}


def verify_peer_wait(
    repo: str,
    entry: Record,
    live_peers: Iterable[str],
    peer_declaration: str | None,
    peer_checkout: str | None,
    max_age: float | None,
    now: float,
    peer_gating: bool = True,
    *,
    closure: Closure | Adapters,
) -> tuple[str, str]:
    closure = built(closure, process_closure)
    peer, files = waited_peer_and_files(entry.get(declaration_fields.WAITS_ON))
    if (
        peer is None
        or peer_declaration is None
        or peer_checkout is None
        or not RE_SESSION_ID.fullmatch(peer)
        or not files
    ):
        return INVALID, messages.text(WAIT_NEEDS_PEER)
    if not names_file(entry.get(declaration_fields.NAMED), files):
        return INVALID, messages.text(WAIT_NAMES_NO_FILE)
    if max_age is None:
        return INVALID, messages.text(NO_PEER_WAIT_MAX, setting=env_names.HARNESS_PEER_WAIT_MAX_SECONDS)
    short = peer[: safe_names.SHORT_ID_LENGTH]
    if peer not in live_peer_ids(live_peers):
        return INVALID, messages.text(PEER_NOT_RUNNING, peer=short)
    if not peer_gating:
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
    if theirs and any(item.get(declaration_fields.DONE) is not True for item in theirs):
        return None
    changed = peer_changed_files(peer_checkout, files, closure=closure)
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


def folder_leftovers(
    cadence: CadenceReads, transcript_path: str, workspace: str, folder: str, cache: StatusCache, *, closure: Closure
) -> tuple[list[str], list[str]]:
    edited = [checkout_key(path) for _, path in cadence.session_repo_edits(transcript_path, workspace)]
    commanded = set(cadence.session_command_checkouts(transcript_path, workspace) or ())
    children = sorted(closure.files.list_dir(folder))
    left: list[str] = []
    unlanded: list[str] = []
    for name in children:
        child = os.path.join(folder, name)
        if not closure.files.exists(os.path.join(child, session_home.DOT_GIT)):
            left.append(child)
            continue
        key = checkout_key(child)
        if checkout_unlanded(child, cache, closure=closure):
            unlanded.append(child)
        elif key in commanded or any(path.startswith(key + os.sep) for path in edited):
            left.append(messages.text(LANDED_WORKTREE, path=child))
    if not children:
        left.append(messages.text(EMPTY_FOLDER, path=folder))
    return left, unlanded


def leftover_problem(
    cadence: CadenceReads,
    transcript_path: str,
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
        folder_leftovers(cadence, transcript_path, workspace, folder, cache, closure=closure)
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
        (match.start(), HANDOFF_LINE.format(token=token, payload=match.group(1)))
        for token, pattern in HANDOFF_LINES
        if text and (match := pattern.search(text))
    ]
    return min(found)[1] if found else None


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
    token = line.split(TOKEN_END, 1)[0] + TOKEN_END if line else HANDOFF_WORD
    reason = messages.text(STANDING_UNNAMED_REASON, token=token, items=items, peers=peers)
    if not line or peers == NONE_NAMED:
        return reason
    written = messages.Text(text_lines.LINE_END + WRITE_THIS_LINE + line.rstrip())
    return messages.concatenated(reason, written, messages.text(PEER_NAMED_SUFFIX, peers=peers))


def ledger_root_of(cadence: CadenceReads, *, closure: Closure) -> str:
    if closure.ledger_root is not None:
        return closure.ledger_root
    return os.path.join(cadence.hook_state_root(), cadence.SCAN_CACHE_DIRECTORY)


def done_problem(
    cadence: CadenceReads,
    transcript_path: str,
    workspace: str,
    cache: StatusCache | None = None,
    *,
    closure: Closure | Adapters,
) -> str | None:
    closure = built(closure, process_closure)
    cache = {} if cache is None else cache
    path = str(cadence.work_product_path(transcript_path))
    data = read_declaration(path, closure=closure)
    if data is None:
        return None
    stem = session_of(transcript_path)
    standing = open_standing(
        data, standing_ledger_path(ledger_root_of(cadence, closure=closure), stem), closure=closure
    )
    if standing:
        return standing_reason(standing)
    problem = audited_problem(data, stem, path, closure=closure) or leftover_problem(
        cadence, transcript_path, workspace, stem, finishing=True, cache=cache, closure=closure
    )
    if problem:
        return problem
    edits = dirty_session_edits(cadence, transcript_path, workspace, cache, closure=closure)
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


@dataclasses.dataclass(frozen=True)
class ClosureJudges:
    approved: Callable[[str], bool] | None = None
    failed_here: Callable[[str, str, str, str], bool] | None = None
    blocked: Callable[[str, str], bool] | None = None
    waits_on_open: Callable[[Record], bool] | None = None
    gate_bound: Callable[[str], bool] | None = None


def closure_problem(
    cadence: CadenceReads,
    transcript_path: str,
    workspace: str,
    session_id: str,
    text: str | None,
    waits_on_gate: bool,
    landing_state: Callable[[str, str, str, str], tuple[Any, ...]],
    covered: Callable[[str], bool],
    judges: ClosureJudges | None = None,
    cache: StatusCache | None = None,
    *,
    closure: Closure | Adapters,
) -> str | None:
    closure = built(closure, process_closure)
    judges = judges or ClosureJudges()
    path = str(cadence.work_product_path(transcript_path))
    data = read_declaration(path, closure=closure)
    if data is None:
        return None
    stem = session_of(transcript_path)
    standing = open_standing(
        data, standing_ledger_path(ledger_root_of(cadence, closure=closure), stem), closure=closure
    )
    asking = parked_standing(data, judges.waits_on_open)
    unapproved = unapproved_standing(data, judges.approved, asking, text)
    if unapproved:
        return messages.text(STANDING_UNAPPROVED_REASON, items=listed(unapproved, ITEMS_SHOWN))
    cache = {} if cache is None else cache
    edits = dirty_session_edits(cadence, transcript_path, workspace, cache, closure=closure)
    problem = uncovered_problem(data, edits, path) or leftover_problem(
        cadence, transcript_path, workspace, session_id, cache=cache, closure=closure
    )
    if problem:
        return problem
    held_after = after_held_standing(data, edits)
    unnamed = [(item, peer) for item, peer in standing if not line_names_peer(text, peer)]
    if unnamed:
        return standing_reason(unnamed, held_after, handoff=True, line=handoff_line(text))
    parked = asking | held_after | (gate_bound_standing(data, judges.gate_bound) if waits_on_gate else set())
    unparked = [(item, peer) for item, peer in standing if item not in parked]

    def probed(repo: str, checkout: str, files: list[str]) -> bool:
        return probes_cover(cadence, transcript_path, workspace, checkout, files, closure=closure)

    return ungated_problem(
        data,
        edits,
        workspace,
        session_id,
        landing_state,
        covered,
        gate_wait=waits_on_gate and not unparked,
        failed_here=judges.failed_here,
        blocked=judges.blocked,
        cancelled_by=unparked if waits_on_gate else (),
        probed=probed,
    )


TIMING_PREFIX = "closure."
TIMED_STEPS = stop_timings.two_levels(
    (closure_problem, done_problem, command_changed_files),
    globals(),
    skip=(CLOSURE_PROBLEM, DONE_PROBLEM, COMMAND_CHANGED_FILES),
)
stop_timings.wrap(globals(), TIMED_STEPS, TIMING_PREFIX)
