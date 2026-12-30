import functools
import json
import os
import re
from collections.abc import Callable, Collection, Sequence
from datetime import UTC, datetime
from types import ModuleType
from typing import Any, NamedTuple, Protocol

from harness.hooks import commit_blocks, declaration, declaration_fields, parking_lot_fields, work_product_items
from harness.ports import ErrorRecorder, FileChecks, FolderListing, RealPaths, Reported, ReportedGit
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
    utc_marks,
)
from harness.shared.adapter_set import Adapters, built

BEST_ROOT = 2
NEVER_WRITTEN = 0.0
UNREACHED_START = 1

WORKED_JSON = ".worked.json"
TREE_ID = "tree_id"
READ_RECORD = "read_record"

MACHINE = "machine"
CHECKOUTS = "checkouts"
COMPLETEDAT = "completedAt"
PASSED = "PASSED"
GATECOMPLETEDAT = "gateCompletedAt"
GATESTATE = "gateState"
GATE_VERDICT = "gateVerdict"
READY = "ready"
WRITTEN_AT = "writtenAt"
CARD_REPO = "repo"
CHECKOUT = "checkout"
VERDICT = "verdict"
SESSION = "session"
STEPS = "steps"
STEP_NAME = "name"
STEP_FAIL = "FAIL"
NOT_REACHED = "NOT REACHED"
NOT_RUN = "NOT RUN"
UNPROVEN_VERDICTS = (STEP_FAIL, NOT_REACHED, NOT_RUN)

GREEN_CURRENT = "GREEN-CURRENT"
GREEN_STALE = "GREEN-STALE"
RUNNING = "RUNNING"
STOPPED = "STOPPED"
DRIFTED = "DRIFTED"
UNKNOWN = "UNKNOWN"
STATE_DETAILS = {
    GREEN_STALE: "inputs changed since the pass",
    RUNNING: "the gate is still running",
    STOPPED: "the gate was stopped before its verdict",
    DRIFTED: "inputs drifted during the run",
    UNKNOWN: "no gate record from this session",
}
NOT_A_PASS = "the record is not a pass on these inputs"
FAILED_LABEL = "failed: "
UNREACHED_LABEL = "not reached: "
NAME_JOIN = ", "
PART_JOIN = "; "

GATE_STATUS_TIMED = ("status", TREE_ID, READ_RECORD)
GATE_STATUS_PREFIX = "gate_status."
TIMED_FLAG = "_stop_timed"
REPO_NAME_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$"

REFLOG_FOLDER = "logs"
REFLOG_COMMIT = "commit"
REFLOG_FIELD_SEPARATOR = "\t"
REFLOG_TIME_FROM_END = 2
SESSION_STASH_REF = "refs/sessions/{session}/stash"
QUOTE_PATH_OFF = ("-c", "core.quotePath=false")
UNTRACKED_ALL = "--untracked-files=all"
FETCH = ("fetch", "--quiet", "origin")
COUNT = "--count"
BEHIND_RANGE = "{head}..{branch}"
GIT_FAILED = "git {command} failed in {path}: {stderr}"
GIT_DID_NOT_START = "git {command} did not start in {path}"

WINDOWS_SEPARATOR = "\\"
KEY_SEPARATOR = "@"
EDITED_SUFFIX = ".edited"
PENDING_SUFFIX = ".pending"
LANDED_SUFFIX = ".landed"
KEY_REPLACEMENT = "-"

STATUS_COMMAND = (
    'git -C "<checkout>" '
    + plain_words.SPACE.join(QUOTE_PATH_OFF)
    + " status --porcelain "
    + plain_words.SPACE.join((git_args.NO_RENAMES, UNTRACKED_ALL))
    + " (one file line per path after its two status letters, without the double "
    "quotes git puts around a path holding a space)"
)
MISSING_MESSAGE_PROBLEM = messages.Message(
    "parking_lot_commits.MISSING_MESSAGE_PROBLEM",
    "{repo}: {why}, but the parking lot holds no commit message for it; run commit {repo} <message file>",
)
UNREADABLE_PROBLEM = messages.Message(
    "parking_lot_commits.UNREADABLE_PROBLEM",
    "{key}: its uncommitted files could not be read, so its message cannot be judged: {error}; fix what "
    "that error names if this session caused it, otherwise end on a REFUSING: line quoting the error "
    "and four or more of the operator's words",
)
COMMITTED_PROBLEM = messages.Message(
    "parking_lot_commits.COMMITTED_PROBLEM",
    "{key}: committed, but its message is still in the parking lot; run committed {repo}",
)
STALE_PROBLEM = messages.Message(
    "parking_lot_commits.STALE_PROBLEM",
    "{key}: the card's readiness data is out of date ({stale}); run commit {repo} again with the same message file",
)
STALE_PUBLISH = messages.Message(
    "parking_lot_commits.STALE_PUBLISH", ", and db_write set the object it prints on commits/{key}"
)
CHECKOUT_FLAG = ' --checkout "{checkout}"'
STATE_CHANGED = messages.Message(
    "parking_lot_commits.STATE_CHANGED", "the gate state is {state}, the card shows {shown}"
)
COMPLETED_CHANGED = messages.Message(
    "parking_lot_commits.COMPLETED_CHANGED", "a gate completed at {completed}, the card shows {shown}"
)
NOTHING_SHOWN = messages.Message("parking_lot_commits.NOTHING_SHOWN", "none")
GREEN_WHY = messages.Message("parking_lot_commits.GREEN_WHY", "its latest gate passed {by} and it is dirty")
GREEN_BY_SESSION = messages.Message("parking_lot_commits.GREEN_BY_SESSION", "in this session")
GREEN_BY_PEER = messages.Message(
    "parking_lot_commits.GREEN_BY_PEER", "(a peer's gate, on a checkout this session declared work in)"
)
WORKED_WHY = messages.Message(
    "parking_lot_commits.WORKED_WHY",
    "this session wrote files in {checkout} and it is dirty (gated or not, the operator commits it)",
)
NOT_A_CHECKOUT = "{explicit} is not the main checkout or a registered worktree of {repo}"

type Record = dict[str, Any]
type Green = tuple[bool, str | None, str | None]
type Worked = dict[str, list[str]]
type GateKey = tuple[str, str, str, str, str | None]

REPO_NAME = deferred_pattern.deferred(REPO_NAME_PATTERN)


class LotFiles(commit_blocks.CommitFiles, FolderListing, FileChecks, RealPaths, Protocol):
    def make_dirs(self, path: str) -> None: ...

    def remove(self, path: str) -> None: ...


class GateRecords(Protocol):
    def checkouts(self, repo: str, workspace: str) -> list[str]: ...

    def read_record(self, repo: str, checkout: str) -> Record | None: ...

    def record_moment(self, record: Record) -> str | None: ...

    def state(self, repo: str, workspace: str, checkout: str) -> str | None: ...

    def landed_state(self, repo: str, workspace: str, checkout: str) -> str: ...


class Commits(NamedTuple):
    files: LotFiles
    git: ReportedGit
    gates: GateRecords
    view: Callable[[str], object]
    declared: Callable[[str], dict[str, Any] | None]
    write_times: Callable[[str], dict[str, dict[str, float]]]
    landed_over: Callable[[str, dict[str, str], float | None], dict[str, str]]
    running: Callable[[str], Collection[str]]
    account_root: str
    state_root: str
    machine: str | None
    home: str
    clock: Callable[[], float]
    record_error: ErrorRecorder
    gate_states: dict[GateKey, str]


GATE_STATES: dict[GateKey, str] = {}


def gate_status_module() -> ModuleType:
    from harness.hooks import stop_timings
    from harness.shared import gate_status

    if not getattr(gate_status, TIMED_FLAG, False):
        stop_timings.wrap(vars(gate_status), GATE_STATUS_TIMED, GATE_STATUS_PREFIX)
        setattr(gate_status, TIMED_FLAG, True)
    return gate_status


class LiveGates(NamedTuple):
    adapters: Adapters

    def checkouts(self, repo: str, workspace: str) -> list[str]:
        return [str(found) for found in gate_status_module().checkouts(repo, workspace, statuses=self.adapters)]

    def read_record(self, repo: str, checkout: str) -> Record | None:
        gate_status = gate_status_module()
        record = gate_status.read_record(
            repo, gate_status.checkout_state_dir(checkout, statuses=self.adapters), statuses=self.adapters
        )
        return record if isinstance(record, dict) else None

    def record_moment(self, record: Record) -> str | None:
        moment = gate_status_module().record_moment(record)
        return moment if isinstance(moment, str) else None

    def state(self, repo: str, workspace: str, checkout: str) -> str | None:
        gate_status = gate_status_module()
        state_dir = gate_status.checkout_state_dir(checkout, statuses=self.adapters)
        found = gate_status.status(repo, workspace, state_dir, statuses=self.adapters).get(gate_status.STATUS_STATE)
        return None if found is None else str(found)

    def landed_state(self, repo: str, workspace: str, checkout: str) -> str:
        gate_status = gate_status_module()
        found = gate_status.status_of_checkout(repo, workspace, checkout, statuses=self.adapters)
        return str(found[gate_status.STATUS_STATE])


def process_commits(adapters: Adapters) -> Commits:
    import time

    return Commits(
        files=adapters.files,
        git=adapters.git,
        gates=LiveGates(adapters),
        view=lambda session: declaration.read_view(session_home.declaration_path(session, adapters=adapters), adapters),
        declared=lambda session: declaration.load(session_home.declaration_path(session, adapters=adapters), adapters),
        write_times=functools.partial(live_write_times, adapters=adapters),
        landed_over=lambda checkout, digests, since: commit_blocks.landed_times(
            checkout,
            digests,
            since,
            files=adapters.files,
            git=adapters.git,
            record=adapters.record,
            kept=functools.partial(gate_status_module().kept_answers, statuses=adapters),
        ),
        running=functools.partial(live_running, adapters=adapters),
        account_root=claude_temp.account_root_of(adapters),
        state_root=str(claude_temp.stop_hook_state_root_of(adapters)),
        machine=adapters.environ.get(env_names.COMPUTERNAME),
        home=claude_temp.home_in(adapters.environ),
        clock=time.time,
        record_error=adapters.record,
        gate_states=GATE_STATES,
    )


class Rule(NamedTuple):
    REPO_NAME: re.Pattern[str]
    items_in_flight: Callable[..., dict[str, list[str]]]
    resolve_checkout: Callable[..., str]
    commits_behind_origin: Callable[..., tuple[str, int]]
    dirty_files: Callable[..., list[str]]
    answered_files: Callable[..., list[str]]
    unowned_files: Callable[..., list[str]]
    gate_state: Callable[..., tuple[str, Record | None]]
    this_machine: Callable[..., str | None]
    commit_key: Callable[..., str]
    commit_path: Callable[..., str]
    landed_path: Callable[..., str]
    landed_state: Callable[..., str]
    mark_pending: Callable[..., None]
    clear_pending: Callable[..., None]
    held_messages: Callable[..., list[tuple[str, Record]]]
    key_repo: Callable[[str, object], str]
    judged_elsewhere: Callable[..., bool]
    message_checkout: Callable[..., str]
    problems: Callable[..., Sequence[str]]
    unproven: Callable[[str, Record], tuple[str, str, list[str]]]


def process_rule(adapters: Adapters) -> Rule:
    commits = process_commits(adapters)
    return Rule(
        REPO_NAME=REPO_NAME,
        items_in_flight=functools.partial(items_in_flight, commits=commits),
        resolve_checkout=functools.partial(resolve_checkout, commits=commits),
        commits_behind_origin=functools.partial(commits_behind_origin, commits=commits),
        dirty_files=functools.partial(dirty_files, commits=commits),
        answered_files=functools.partial(answered_files, commits=commits),
        unowned_files=functools.partial(unowned_files, commits=commits),
        gate_state=functools.partial(gate_state, commits=commits),
        this_machine=functools.partial(this_machine, commits=commits),
        commit_key=functools.partial(commit_key, commits=commits),
        commit_path=functools.partial(commit_path, commits=commits),
        landed_path=functools.partial(landed_path, commits=commits),
        landed_state=functools.partial(landed_state, commits=commits),
        mark_pending=functools.partial(mark_pending, commits=commits),
        clear_pending=functools.partial(clear_pending, commits=commits),
        held_messages=functools.partial(held_messages, commits=commits),
        key_repo=key_repo,
        judged_elsewhere=functools.partial(judged_elsewhere, commits=commits),
        message_checkout=functools.partial(message_checkout, commits=commits),
        problems=functools.partial(problems, commits=commits),
        unproven=unproven,
    )


def live_write_times(session_id: str, *, adapters: Adapters) -> dict[str, dict[str, float]]:
    from harness.hooks import invoke_command_writes

    return invoke_command_writes.write_times(session_id, writes=adapters)


def live_running(session_id: str, *, adapters: Adapters) -> Collection[str]:
    from harness.hooks import stop_check

    return stop_check.running_addresses(session_id, adapters=adapters)


def read_json(path: str, files: LotFiles) -> object:
    return json.loads(files.read_text(path).removeprefix(plain_words.BYTE_ORDER_MARK))


def read_mapping(path: str, files: LotFiles) -> dict[str, Any]:
    found = read_json(path, files)
    return found if isinstance(found, dict) else {}


def git_stdout(path: str, arguments: tuple[str, ...], c: Commits) -> str:
    return checked_output(path, arguments, c.git.git(path, *arguments))


def checked_output(path: str, arguments: tuple[str, ...], result: Reported) -> str:
    command = plain_words.SPACE.join(arguments)
    if result.returncode is None or result.stdout is None:
        raise RuntimeError(GIT_DID_NOT_START.format(command=command, path=path))
    if result.returncode != exit_codes.SUCCEEDED:
        raise RuntimeError(GIT_FAILED.format(command=command, path=path, stderr=run_output.stripped_error(result)))
    return result.stdout


def git_output(path: str, *arguments: str, commits: Commits) -> str:
    return git_stdout(path, arguments, commits).strip()


def dirty_files(path: str, *, commits: Commits) -> list[str]:
    status = checkout_status.read(path, lambda asked: commits.git.git(asked, *checkout_status.ARGUMENTS))
    checked_output(path, checkout_status.ARGUMENTS, status)
    return sorted(set(checkout_status.changed_paths(status) or []))


def commits_behind_origin(path: str, *, commits: Commits) -> tuple[str, int]:
    c = commits
    git_output(path, *FETCH, commits=c)
    branch = git_output(path, git_args.REV_PARSE, git_args.ABBREV_REF, git_args.ORIGIN_HEAD, commits=c)
    behind = git_output(
        path, git_args.REV_LIST, COUNT, BEHIND_RANGE.format(head=git_args.HEAD, branch=branch), commits=c
    )
    return branch, int(behind)


def session_checkout(
    repo: str, workspace: str, session_id: str, *, commits: Commits
) -> tuple[str | None, Record | None]:
    c = commits
    try:
        best: tuple[str | None, Record | None] = (None, None)
        for checkout in c.gates.checkouts(repo, workspace):
            try:
                record = c.gates.read_record(repo, checkout)
            except OSError, ValueError:
                continue
            _, best_record = best
            if (
                record
                and record.get(SESSION) == session_id
                and (
                    best_record is None
                    or utc_marks.later(c.gates.record_moment(record), c.gates.record_moment(best_record))
                )
            ):
                best = (checkout, record)
        return best
    except OSError, ValueError, RuntimeError:
        return None, None


def session_gate_state(repo: str, workspace: str, session_id: str, *, commits: Commits) -> str:
    c = commits
    checkout, record = session_checkout(repo, workspace, session_id, commits=c)
    if record is None or checkout is None:
        return UNKNOWN
    try:
        key = (repo, workspace, session_id, checkout, c.gates.record_moment(record))
        if key not in c.gate_states:
            c.gate_states[key] = c.gates.state(repo, workspace, checkout) or UNKNOWN
        return c.gate_states[key]
    except Exception as hook_error:
        c.record_error(hook_error)
        return UNKNOWN


def item_entries(view: object) -> dict[str, list[dict[str, Any]]]:
    repos = view.get(declaration_fields.REPOS) if isinstance(view, dict) else None
    if not isinstance(repos, dict):
        return {}
    return {
        repo: [entry for entry in entries if isinstance(entry, dict)]
        for repo, entries in repos.items()
        if isinstance(entries, list)
    }


def declared_items(session_id: str, *, commits: Commits) -> dict[str, list[str]]:
    c = commits
    return {
        repo: [named for entry in entries if (named := json_fields.text(entry, declaration_fields.NAMED))]
        for repo, entries in item_entries(c.view(session_id)).items()
    }


def items_in_flight(session_id: str, *, commits: Commits | Adapters) -> dict[str, list[str]]:
    c = built(commits, process_commits)
    return declared_in_flight(c.view(session_id))


def declared_in_flight(data: object) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for repo, entries in item_entries(data).items():
        open_items = [
            entry[declaration_fields.ITEM]
            for entry in entries
            if isinstance(entry.get(declaration_fields.ITEM), str)
            and entry.get(declaration_fields.DONE) is False
            and not entry.get(declaration_fields.PENDING)
            and not entry.get(declaration_fields.WAITS_ON)
        ]
        if open_items:
            found[repo] = open_items
    return found


def repos_with_open_items(session_id: str, *, commits: Commits | Adapters) -> set[str]:
    c = built(commits, process_commits)
    return {
        repo
        for repo, entries in item_entries(c.view(session_id)).items()
        if any(entry.get(declaration_fields.DONE) is False for entry in entries)
    }


def state_file(session_id: str | None, suffix: str, state_root: str | None = None, *, commits: Commits) -> str:
    root = state_root or commits.state_root
    return os.path.join(root, safe_names.safe_name(session_id) + suffix)


def canonical_path(path: str, *, commits: Commits) -> str:
    return os.path.normcase(commits.files.real_path(path))


def same_path(first: str, second: str, *, commits: Commits) -> bool:
    c = commits
    return canonical_path(first, commits=c) == canonical_path(second, commits=c)


def repos_in(workspace: str, c: Commits) -> list[str]:
    return sorted(
        name
        for name in c.files.list_dir(workspace)
        if REPO_NAME.fullmatch(name) and c.files.is_dir(os.path.join(workspace, name, session_home.DOT_GIT))
    )


def checkout_of(path: str, workspace: str, *, commits: Commits | Adapters) -> tuple[str, str] | None:
    c = built(commits, process_commits)
    try:
        full = canonical_path(path, commits=c)
        names = repos_in(workspace, c)
        best: tuple[str, str, str] | None = None
        for repo in names:
            for checkout in c.gates.checkouts(repo, workspace):
                root = canonical_path(checkout, commits=c) + os.sep
                if full.startswith(root) and (best is None or len(root) > len(best[BEST_ROOT])):
                    best = (repo, checkout, root)
    except OSError, ValueError, RuntimeError:
        return None
    if best is None:
        return None
    best_repo, best_checkout, _ = best
    return best_repo, best_checkout


def worked_checkouts(session_id: str, state_root: str | None = None, *, commits: Commits) -> Worked:
    c = commits
    found: Worked = {}
    try:
        stored = read_mapping(state_file(session_id, WORKED_JSON, state_root, commits=c), c.files)
        for repo, checkouts in json_fields.mapping(stored, CHECKOUTS).items():
            if REPO_NAME.fullmatch(repo) and isinstance(checkouts, list):
                found[repo] = [checkout for checkout in checkouts if isinstance(checkout, str)]
    except OSError, ValueError:
        pass
    try:
        repos = read_mapping(state_file(session_id, commit_blocks.REPOS_SUFFIX, state_root, commits=c), c.files).get(
            commit_blocks.REPOS
        )
    except OSError, ValueError:
        repos = None
    if not isinstance(repos, list):
        repos = []
    for repo in repos:
        if isinstance(repo, str) and REPO_NAME.fullmatch(repo):
            found.setdefault(repo, [])
    return found


def remember_worked(
    session_id: str, worked: Worked, state_root: str | None = None, *, commits: Commits | Adapters
) -> Worked:
    c = built(commits, process_commits)
    remembered = worked_checkouts(session_id, state_root, commits=c)
    merged = {repo: list(checkouts) for repo, checkouts in remembered.items()}
    for repo, checkouts in worked.items():
        if not REPO_NAME.fullmatch(repo):
            continue
        known = merged.setdefault(repo, [])
        for checkout in checkouts:
            if checkout and not any(os.path.normcase(checkout) == os.path.normcase(held) for held in known):
                known.append(checkout)
    if merged != remembered:
        try:
            path = state_file(session_id, WORKED_JSON, state_root, commits=c)
            c.files.make_dirs(os.path.dirname(path))
            c.files.write_text(path, json.dumps({CHECKOUTS: merged}, separators=json_fields.COMPACT_SEPARATORS))
        except OSError as hook_error:
            c.record_error(hook_error)
    return merged


def resolve_checkout(
    repo: str,
    workspace: str,
    session_id: str,
    explicit: str | None = None,
    state_root: str | None = None,
    *,
    commits: Commits,
) -> str:
    c = commits
    registered = c.gates.checkouts(repo, workspace)
    if explicit:
        match = next((found for found in registered if same_path(found, explicit, commits=c)), None)
        if match is None:
            raise ValueError(NOT_A_CHECKOUT.format(explicit=explicit, repo=repo))
        return match
    gated, _ = session_checkout(repo, workspace, session_id, commits=c)
    if gated:
        return gated
    worked = [
        found for found in worked_checkouts(session_id, state_root, commits=c).get(repo, []) if c.files.is_dir(found)
    ]
    for candidate in sorted(worked, key=lambda found: (str(session_id) not in found, found)):
        return candidate
    own = next((found for found in registered if str(session_id) in found), None)
    return own or os.path.join(workspace, repo)


def any_checkout(_checkout: str) -> bool:
    return True


def green_owned_checkout(
    repo: str, workspace: str, session_id: str, ours: Callable[[str], bool] = any_checkout, *, commits: Commits
) -> str | None:
    c = commits
    try:
        main = canonical_path(os.path.join(workspace, repo), commits=c)
        for checkout in c.gates.checkouts(repo, workspace):
            owned = canonical_path(checkout, commits=c) == main or session_id in checkout
            if owned and ours(checkout) and c.gates.state(repo, workspace, checkout) == GREEN_CURRENT:
                return checkout
    except OSError, ValueError, RuntimeError:
        return None
    return None


def message_checkout(
    entry: Record | None,
    repo: str,
    workspace: str,
    session_id: str,
    green_checkout: str | None = None,
    *,
    commits: Commits,
) -> str:
    recorded = (entry or {}).get(CHECKOUT)
    if isinstance(recorded, str) and recorded:
        return recorded
    gated, _ = session_checkout(repo, workspace, session_id, commits=commits)
    return gated or green_checkout or os.path.join(workspace, repo)


def landed_files(path: str, *, commits: Commits | Adapters) -> list[str]:
    c = built(commits, process_commits)
    return dirty_files(path, commits=c) if c.files.is_dir(path) else []


def this_machine(*, commits: Commits) -> str | None:
    return commits.machine


def judged_elsewhere(entry: Record | None, *, commits: Commits) -> bool:
    c = commits
    machine = (entry or {}).get(MACHINE)
    if isinstance(machine, str) and machine:
        return c.machine is None or machine.upper() != c.machine.upper()
    checkout = (entry or {}).get(CHECKOUT)
    if not isinstance(checkout, str) or not checkout or c.files.is_dir(checkout):
        return False
    profile = os.path.normcase(os.path.normpath(c.home))
    return not allowed_paths.beneath(os.path.normcase(os.path.normpath(checkout)), profile)


def session_paths(session_id: str, repo: str, state_root: str | None = None, *, commits: Commits) -> set[str]:
    c = commits
    try:
        stored = read_mapping(state_file(session_id, commit_blocks.REPOS_SUFFIX, state_root, commits=c), c.files)
        paths = json_fields.mapping(stored, commit_blocks.PATHS).get(repo)
    except OSError, ValueError:
        return set()
    if not isinstance(paths, list):
        return set()
    return {path.replace(WINDOWS_SEPARATOR, declaration.PATH_SEPARATOR) for path in paths if isinstance(path, str)}


def owed_files(
    checkout: str,
    repo: str,
    session_id: str,
    state_root: str | None = None,
    items: list[str] | None = None,
    *,
    commits: Commits,
) -> list[str]:
    c = commits
    files = landed_files(checkout, commits=c)
    if not files or str(session_id) in os.path.normcase(os.path.normpath(checkout)):
        return files
    answered = owned_files(checkout, repo, session_id, files, state_root, items, commits=c)
    return [name for name in files if name in answered]


def owned_files(
    checkout: str,
    repo: str,
    session_id: str,
    files: list[str],
    state_root: str | None = None,
    items: list[str] | None = None,
    *,
    commits: Commits,
) -> set[str]:
    c = commits
    named = declared_items(session_id, commits=c).get(repo, []) if items is None else items
    written = session_written(session_id, repo, checkout, state_root, commits=c)
    return written | work_product_items.files_named(checkout, files, named)


def unowned_files(checkout: str, repo: str, session_id: str, files: list[str], *, commits: Commits) -> list[str]:
    c = commits
    if not files:
        return files
    held: set[str] = set()
    for peer in c.running(session_id):
        held |= owned_files(checkout, repo, peer, files, commits=c)
    return [name for name in files if name not in held]


def session_written(
    session_id: str, repo: str, checkout: str, state_root: str | None = None, *, commits: Commits | Adapters
) -> set[str]:
    c = built(commits, process_commits)
    commanded = set(command_written(session_id, checkout, commits=c))
    return session_paths(session_id, repo, state_root, commits=c) | commanded


def command_written(session_id: str, checkout: str, *, commits: Commits) -> dict[str, float]:
    return commits.write_times(session_id).get(os.path.normcase(os.path.normpath(checkout)), {})


def record_write(
    session_id: str, path: str, workspace: str, state_root: str | None = None, *, commits: Commits | Adapters
) -> None:
    c = built(commits, process_commits)
    mark_worktree_edit(session_id, path, commits=c)
    located = commit_blocks.repo_relative(path, workspace, files=c.files, record=c.record_error)
    if located is None:
        return
    repo, relative = located
    try:
        digest: str | None = commit_blocks.content_digest(c.files.read_bytes(path))
    except OSError as hook_error:
        c.record_error(hook_error)
        digest = None
    root = state_root or c.state_root
    safe = safe_names.safe_name(session_id)
    commit_blocks.remember_edited_paths(root, safe, {repo: {relative}}, files=c.files, record=c.record_error)
    commit_blocks.remember_written_digests(root, safe, {repo: {relative: digest}}, files=c.files, record=c.record_error)
    mark_edited_after_ready(session_id, repo, commits=c)


def card_marker(card: str, suffix: str) -> str:
    return card.removesuffix(session_home.JSON_SUFFIX) + suffix


def mark_pending(card: str, written_at: str, *, commits: Commits) -> None:
    commits.files.write_text(card_marker(card, PENDING_SUFFIX), written_at)


def clear_pending(card: str, *, commits: Commits) -> None:
    c = commits
    marker = card_marker(card, PENDING_SUFFIX)
    if c.files.is_file(marker):
        c.files.remove(marker)


def mark_worktree_edit(session_id: str, path: str, *, commits: Commits) -> None:
    c = commits
    target = canonical_path(path, commits=c)
    for key, entry in held_messages(session_id, commits=c):
        checkout = entry.get(CHECKOUT)
        if (
            KEY_SEPARATOR in key
            and isinstance(checkout, str)
            and target.startswith(canonical_path(checkout, commits=c) + os.sep)
            and not landed_since(checkout, entry.get(WRITTEN_AT), commits=c)
        ):
            stamp_edited(os.path.join(commits_dir(session_id, commits=c), key + session_home.JSON_SUFFIX), commits=c)


def head_sha(checkout: str, *, commits: Commits | Adapters) -> str | None:
    c = built(commits, process_commits)
    dirs = git_files.git_dirs(checkout, c.files)
    if dirs is None:
        return None
    git_dir, common_dir = dirs
    return git_files.ref_sha(git_dir, common_dir, git_args.HEAD, c.files)


def session_stash_ref(session_id: str) -> str:
    return SESSION_STASH_REF.format(session=session_id)


def set_aside(checkout: str, session_id: str, *, commits: Commits | Adapters) -> bool:
    c = built(commits, process_commits)
    dirs = git_files.git_dirs(checkout, c.files)
    if dirs is None:
        return False
    git_dir, common_dir = dirs
    return git_files.ref_sha(git_dir, common_dir, session_stash_ref(session_id), c.files) is not None


def head_committed_at(git_dir: str, *, commits: Commits) -> float | None:
    c = commits
    reflog = git_files.git_text(os.path.join(git_dir, REFLOG_FOLDER, git_args.HEAD), c.files)
    lines = reflog.splitlines() if reflog else []
    if not lines:
        return None
    head, _, subject = next(reversed(lines)).partition(REFLOG_FIELD_SEPARATOR)
    fields = head.split()
    if not subject.startswith(REFLOG_COMMIT) or len(fields) < REFLOG_TIME_FROM_END:
        return None
    try:
        return float(fields[-REFLOG_TIME_FROM_END])
    except ValueError:
        return None


def landed_since(checkout: str, written_at: object, *, commits: Commits) -> bool:
    c = commits
    dirs = git_files.git_dirs(checkout, c.files)
    written = declaration.parse_at(written_at)
    if dirs is None or written is None:
        return False
    git_dir, common_dir = dirs
    head = git_files.ref_sha(git_dir, common_dir, git_args.HEAD, c.files)
    moved = head_committed_at(git_dir, commits=c)
    return (
        head is not None
        and head == git_files.ref_sha(git_dir, common_dir, git_args.ORIGIN_HEAD_REF, c.files)
        and moved is not None
        and moved > written.timestamp()
    )


def mark_edited_after_ready(session_id: str, repo: str, *, commits: Commits) -> None:
    c = commits
    stamp_edited(commit_path(session_id, repo, commits=c), commits=c)


def stamp_edited(card: str, *, commits: Commits) -> None:
    c = commits
    try:
        entry = read_json(card, c.files)
    except OSError, ValueError:
        return
    if not isinstance(entry, dict) or entry.get(GATESTATE) != GREEN_CURRENT:
        return
    try:
        c.files.write_text(card_marker(card, EDITED_SUFFIX), datetime.fromtimestamp(c.clock(), UTC).isoformat())
    except OSError as hook_error:
        c.record_error(hook_error)


def peer_green_is_ours(
    checkout: str, repo: str, session_id: str, state_root: str | None = None, *, commits: Commits
) -> bool:
    c = commits
    try:
        return bool(session_paths(session_id, repo, state_root, commits=c) & set(landed_files(checkout, commits=c)))
    except RuntimeError:
        return True


def written_digests(session_id: str, repo: str, state_root: str | None = None, *, commits: Commits) -> dict[str, str]:
    c = commits
    try:
        written = read_mapping(
            state_file(session_id, commit_blocks.WRITTEN_SUFFIX, state_root, commits=c), c.files
        ).get(repo)
    except OSError, ValueError:
        return {}
    if not isinstance(written, dict):
        return {}
    return {path: digest for path, digest in written.items() if isinstance(digest, str)}


def superseded_files(
    checkout: str,
    repo: str,
    session_id: str,
    state_root: str | None = None,
    *,
    owed: Collection[str],
    commits: Commits,
) -> dict[str, str]:
    c = commits
    wanted = set(owed)
    written = written_digests(session_id, repo, state_root, commits=c)
    digests = {path: digest for path, digest in written.items() if path in wanted}
    if not digests:
        return {}
    record = state_file(session_id, commit_blocks.WRITTEN_SUFFIX, state_root, commits=c)
    since = commit_blocks.written_since(record, files=c.files)
    return dict(c.landed_over(checkout, digests, since))


def answered_files(
    checkout: str,
    repo: str,
    workspace: str,
    session_id: str,
    state_root: str | None = None,
    items: list[str] | None = None,
    *,
    commits: Commits,
) -> list[str]:
    c = commits
    if not same_path(checkout, os.path.join(workspace, repo), commits=c):
        return landed_files(checkout, commits=c)
    files = owed_files(checkout, repo, session_id, state_root, items, commits=c)
    if not files:
        return files
    superseded = superseded_files(checkout, repo, session_id, state_root, owed=files, commits=c)
    reclaimed = (
        reclaimed_files(
            checkout,
            superseded,
            item_approvals(session_id, repo, commits=c),
            command_written(session_id, checkout, commits=c),
        )
        if superseded
        else set()
    )
    return [name for name in files if name not in superseded or name in reclaimed]


def item_approvals(session_id: str, repo: str, *, commits: Commits) -> list[tuple[str, str]]:
    c = commits
    doc = c.declared(session_id)
    if doc is None:
        return []
    found: list[tuple[str, str]] = []
    for item in doc[declaration_fields.ITEMS].values():
        approval = item.get(declaration_fields.APPROVAL)
        if (
            item.get(declaration_fields.REPO) == repo
            and isinstance(approval, dict)
            and approval.get(declaration_fields.EVENT_AT)
        ):
            found.append((declaration.named_text(item), str(approval[declaration_fields.EVENT_AT])))
    return found


def reclaimed_files(
    checkout: str,
    superseded: dict[str, str],
    approvals: list[tuple[str, str]],
    written: dict[str, float] | None = None,
) -> set[str]:
    reclaimed: set[str] = set()
    for relative, landed in sorted(superseded.items()):
        committed = declaration.parse_at(landed)
        if committed is None:
            continue
        if (written or {}).get(relative, NEVER_WRITTEN) > committed.timestamp():
            reclaimed.add(relative)
        for named, at in approvals:
            approved = declaration.parse_at(at)
            if approved is not None and approved > committed:
                reclaimed |= work_product_items.files_named(checkout, [relative], [named])
    return reclaimed


def commits_dir(session_id: str, *, commits: Commits | Adapters) -> str:
    c = built(commits, process_commits)
    return os.path.join(session_home.parking_dir(c.account_root, session_id), parking_lot_fields.COMMITS)


def commit_path(session_id: str, repo: str, key: str | None = None, *, commits: Commits) -> str:
    return os.path.join(commits_dir(session_id, commits=commits), (key or repo) + session_home.JSON_SUFFIX)


def key_repo(key: str, entry: object) -> str:
    repo = entry.get(CARD_REPO) if isinstance(entry, dict) else None
    return repo if isinstance(repo, str) and REPO_NAME.fullmatch(repo) else plain_words.before(key, KEY_SEPARATOR)


def landed_path(session_id: str, repo: str, key: str | None = None, *, commits: Commits) -> str:
    return os.path.join(commits_dir(session_id, commits=commits), (key or repo) + LANDED_SUFFIX)


def landed_state(repo: str, workspace: str, checkout: str, *, commits: Commits) -> str:
    gate_status = gate_status_module()
    if not commits.files.is_dir(checkout):
        return str(gate_status.CURRENT_IMPLICIT)
    try:
        return commits.gates.landed_state(repo, workspace, checkout)
    except OSError, ValueError:
        return str(gate_status.UNREADABLE)


def written_messages(key: str, *, commits: Commits | Adapters) -> list[str]:
    c = built(commits, process_commits)
    repo = key_repo(key, {})
    try:
        sessions = sorted(c.files.list_dir(session_home.parking_root(c.account_root)))
    except OSError:
        return []
    messages = [commit_path(session, repo, key, commits=c) for session in sessions]
    landed = [landed_path(session, repo, key, commits=c) for session in sessions]
    return [path for path in messages + landed if c.files.is_file(path)]


def held_messages(session_id: str, *, commits: Commits | Adapters) -> list[tuple[str, Record]]:
    c = built(commits, process_commits)
    held: list[tuple[str, Record]] = []
    folder = commits_dir(session_id, commits=c)
    if not c.files.is_dir(folder):
        return held
    for name in sorted(c.files.list_dir(folder)):
        if not name.endswith(session_home.JSON_SUFFIX):
            continue
        try:
            entry = read_json(os.path.join(folder, name), c.files)
        except OSError, ValueError:
            entry = {}
        held.append((name.removesuffix(session_home.JSON_SUFFIX), entry if isinstance(entry, dict) else {}))
    return held


def checkout_gate(
    repo: str, workspace: str, session_id: str, checkout: str, *, commits: Commits
) -> tuple[str, Record | None]:
    c = commits
    try:
        record = c.gates.read_record(repo, checkout)
        state = c.gates.state(repo, workspace, checkout) if record else None
    except OSError, ValueError, RuntimeError:
        return UNKNOWN, None
    if record and record.get(SESSION) == session_id:
        return state or UNKNOWN, record
    owned = same_path(checkout, os.path.join(workspace, repo), commits=c) or str(session_id) in checkout
    if record and owned:
        return state or UNKNOWN, None
    return UNKNOWN, None


def other_checkout(repo: str, workspace: str, session_id: str, checkout: str | None, *, commits: Commits) -> bool:
    if not checkout:
        return False
    c = commits
    gated, _ = session_checkout(repo, workspace, session_id, commits=c)
    default = gated or os.path.join(workspace, repo)
    return not same_path(checkout, default, commits=c)


def gate_state(
    repo: str, workspace: str, session_id: str, checkout: str | None = None, *, commits: Commits | Adapters
) -> tuple[str, Record | None]:
    c = built(commits, process_commits)
    if checkout and other_checkout(repo, workspace, session_id, checkout, commits=c):
        return checkout_gate(repo, workspace, session_id, checkout, commits=c)
    state = session_gate_state(repo, workspace, session_id, commits=c)
    if state == UNKNOWN:
        return checkout_gate(repo, workspace, session_id, checkout or os.path.join(workspace, repo), commits=c)
    _, record = session_checkout(repo, workspace, session_id, commits=c)
    return state, record


def landing_state(
    repo: str, workspace: str, session_id: str, checkout: str | None = None, *, commits: Commits | Adapters
) -> tuple[str, str | None, list[str]]:
    state, record, green = landed_record(repo, workspace, session_id, checkout, commits=built(commits, process_commits))
    if green:
        return GREEN_CURRENT, None, []
    if record is None:
        return UNKNOWN, STATE_DETAILS[UNKNOWN], []
    return unproven(state, record)


def landed_record(
    repo: str, workspace: str, session_id: str, checkout: str | None, *, commits: Commits
) -> tuple[str, Record | None, bool]:
    c = commits
    if checkout and other_checkout(repo, workspace, session_id, checkout, commits=c):
        state, record = checkout_gate(repo, workspace, session_id, checkout, commits=c)
        return state, record, state == GREEN_CURRENT
    state = session_gate_state(repo, workspace, session_id, commits=c)
    _, record = session_checkout(repo, workspace, session_id, commits=c)
    green = state == GREEN_CURRENT or (
        record is None and bool(green_owned_checkout(repo, workspace, session_id, commits=c))
    )
    return state, record, green


def unproven(state: str, record: Record) -> tuple[str, str, list[str]]:
    steps = [step for step in record.get(STEPS) or [] if isinstance(step, dict) and step.get(STEP_NAME)]
    failed = [str(step[STEP_NAME]) for step in steps if step.get(VERDICT) == STEP_FAIL]
    unreached = [str(step[STEP_NAME]) for step in steps if step.get(VERDICT) in UNPROVEN_VERDICTS[UNREACHED_START:]]
    parts = [
        label + NAME_JOIN.join(names)
        for label, names in ((FAILED_LABEL, failed), (UNREACHED_LABEL, unreached))
        if names
    ]
    detail = PART_JOIN.join(parts) or STATE_DETAILS.get(state, NOT_A_PASS)
    return state, detail, failed + unreached


def shown_on_card(entry: Record, field: str) -> object:
    return entry.get(field) or messages.text(NOTHING_SHOWN)


def readiness_change(
    entry: Record, repo: str, workspace: str, session_id: str, checkout: str | None, *, commits: Commits
) -> messages.Text | None:
    state, record = gate_state(repo, workspace, session_id, checkout, commits=commits)
    completed = (record or {}).get(COMPLETEDAT)
    if state != entry.get(GATESTATE):
        return messages.text(STATE_CHANGED, state=state, shown=shown_on_card(entry, GATESTATE))
    if completed != entry.get(GATECOMPLETEDAT):
        return messages.text(COMPLETED_CHANGED, completed=completed, shown=shown_on_card(entry, GATECOMPLETEDAT))
    return None


def commit_key(repo: str, checkout: str | None, workspace: str, *, commits: Commits) -> str:
    if not checkout or same_path(checkout, os.path.join(workspace, repo), commits=commits):
        return repo
    name = os.path.basename(os.path.normpath(checkout))
    if name.lower() == repo.lower():
        name = os.path.basename(os.path.dirname(os.path.normpath(checkout)))
    return repo + KEY_SEPARATOR + safe_names.UNSAFE.sub(KEY_REPLACEMENT, name)


def problems(
    workspace: str,
    session_id: str,
    worked: Worked | None = None,
    state_root: str | None = None,
    *,
    commits: Commits | Adapters,
) -> list[messages.Text]:
    c = built(commits, process_commits)
    written = dict(worked) if worked is not None else worked_checkouts(session_id, state_root, commits=c)
    found: list[messages.Text] = []
    held = messages_by_repo(session_id, commits=c)
    declared = declared_items(session_id, commits=c)
    in_flight = items_in_flight(session_id, commits=c)
    for repo in repos_in(workspace, c):
        scope = RepoScope(
            repo,
            workspace,
            session_id,
            state_root,
            declared.get(repo, []),
            green_checkout_of(repo, workspace, session_id, state_root, repo in declared, commits=c),
            c,
        )
        entries = held.get(repo, [])
        owed = owed_checkouts(scope, written)
        if not entries and not owed:
            continue
        found.extend(scope_problems(scope, entries, owed, editing=repo in in_flight, readiness=True))
    return found


def messages_by_repo(session_id: str, *, commits: Commits) -> dict[str, list[tuple[str, Record]]]:
    held: dict[str, list[tuple[str, Record]]] = {}
    for key, entry in held_messages(session_id, commits=commits):
        held.setdefault(key_repo(key, entry), []).append((key, entry))
    return held


NOT_PROVEN: Green = (False, None, None)


def launch_problems(
    workspace: str, session_id: str, repo: str, checkout: str, *, commits: Commits | Adapters
) -> list[messages.Text]:
    c = built(commits, process_commits)
    items = declared_items(session_id, commits=c).get(repo, [])
    scope = RepoScope(repo, workspace, session_id, None, items, NOT_PROVEN, c)
    entries = messages_by_repo(session_id, commits=c).get(repo, [])
    editing = repo in items_in_flight(session_id, commits=c)
    return scope_problems(scope, entries, owed_checkouts(scope, {repo: [checkout]}), editing=editing, readiness=False)


class RepoScope(NamedTuple):
    repo: str
    workspace: str
    session_id: str
    state_root: str | None
    items: list[str]
    green: Green
    commits: Commits

    @property
    def main(self) -> str:
        return os.path.join(self.workspace, self.repo)

    def answered_for(self, checkout: str) -> list[str]:
        return answered_files(
            checkout, self.repo, self.workspace, self.session_id, self.state_root, self.items, commits=self.commits
        )

    def with_checkout(self, command: messages.Text, checkout: str) -> messages.Text:
        if same_path(checkout, self.main, commits=self.commits):
            return command
        return messages.concatenated(command, messages.Text(CHECKOUT_FLAG.format(checkout=checkout)))


def scope_problems(
    scope: RepoScope,
    entries: list[tuple[str, Record]],
    owed: dict[str, tuple[str, messages.Text]],
    *,
    editing: bool,
    readiness: bool,
) -> list[messages.Text]:
    held_found, covered = held_message_problems(scope, entries, readiness and not editing)
    return held_found if editing else [*held_found, *missing_message_problems(scope, owed, covered)]


def green_checkout_of(
    repo: str,
    workspace: str,
    session_id: str,
    state_root: str | None,
    declared: bool,
    *,
    commits: Commits,
) -> Green:
    c = commits
    gated_checkout, record = session_checkout(repo, workspace, session_id, commits=c)
    green_here = (record or {}).get(VERDICT) == PASSED and session_gate_state(
        repo, workspace, session_id, commits=c
    ) in (
        GREEN_CURRENT,
        UNKNOWN,
    )
    if green_here or not declared:
        return green_here, gated_checkout, None
    green_checkout = green_owned_checkout(
        repo,
        workspace,
        session_id,
        lambda checkout: peer_green_is_ours(checkout, repo, session_id, state_root, commits=c),
        commits=c,
    )
    return green_checkout is not None, gated_checkout, green_checkout


def owed_checkouts(scope: RepoScope, worked: Worked) -> dict[str, tuple[str, messages.Text]]:
    green_here, gated_checkout, green_checkout = scope.green
    owed: dict[str, tuple[str, messages.Text]] = {}
    if green_here:
        checkout = gated_checkout or green_checkout or scope.main
        by = messages.text(GREEN_BY_SESSION if green_checkout is None else GREEN_BY_PEER)
        owed[canonical_path(checkout, commits=scope.commits)] = (checkout, messages.text(GREEN_WHY, by=by))
    if scope.repo in worked:
        recorded = worked.get(scope.repo, [])
        checkouts = [found for found in recorded if scope.commits.files.is_dir(found)] if recorded else [scope.main]
        for checkout in checkouts:
            owed.setdefault(
                canonical_path(checkout, commits=scope.commits),
                (checkout, messages.text(WORKED_WHY, checkout=checkout)),
            )
    return owed


def held_message_problems(
    scope: RepoScope, entries: list[tuple[str, Record]], judge_readiness: bool
) -> tuple[list[messages.Text], set[str]]:
    c = scope.commits
    found: list[messages.Text] = []
    covered: set[str] = set()
    _, _, green_checkout = scope.green
    for key, entry in entries:
        if judged_elsewhere(entry, commits=c):
            continue
        judged = message_checkout(entry, scope.repo, scope.workspace, scope.session_id, green_checkout, commits=c)
        covered.add(canonical_path(judged, commits=c))
        try:
            files = scope.answered_for(judged)
        except RuntimeError as error:
            found.append(messages.text(UNREADABLE_PROBLEM, key=key, error=error))
            continue
        if not files:
            found.append(messages.text(COMMITTED_PROBLEM, key=key, repo=scope.repo))
            continue
        stale = (
            readiness_change(entry, scope.repo, scope.workspace, scope.session_id, judged, commits=c)
            if judge_readiness
            else None
        )
        if stale:
            command = scope.with_checkout(messages.text(STALE_PROBLEM, key=key, stale=stale, repo=scope.repo), judged)
            found.append(messages.concatenated(command, messages.text(STALE_PUBLISH, key=key)))
    return found, covered


def missing_message_problems(
    scope: RepoScope, owed: dict[str, tuple[str, messages.Text]], covered: set[str]
) -> list[messages.Text]:
    found: list[messages.Text] = []
    for normalised, (checkout, why) in sorted(owed.items()):
        if normalised in covered:
            continue
        try:
            files = scope.answered_for(checkout)
        except RuntimeError as error:
            found.append(messages.text(UNREADABLE_PROBLEM, key=scope.repo, error=error))
            continue
        if files:
            found.append(
                scope.with_checkout(messages.text(MISSING_MESSAGE_PROBLEM, repo=scope.repo, why=why), checkout)
            )
    return found
