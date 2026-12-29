from __future__ import annotations

import contextlib
import functools
import json
import os
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol

from harness import ports
from harness.shared import (
    allowed_paths,
    atomic_write,
    checkout_status,
    claude_code_protocol,
    claude_temp,
    deferred_pattern,
    env_names,
    gates_checkout,
    git_args,
    git_files,
    harness_root,
    plain_words,
    process_liveness,
    run_output,
    session_home,
    sha256_digest,
    side_by_side,
    text_lines,
    utc_marks,
    workspace_names,
)
from harness.shared.adapter_set import Adapters, built

SECONDS_GROUP = "seconds"
FRACTION_GROUP = "fraction"
GLOB_START = 0
ONE_CHARACTER = 1
ONE_SPLIT = 1
NEWEST_ROW = -1

ALL_CHECKOUTS = "--all-checkouts"
NO_PID = 0
JSON = "--json"
OPTION_MARK = "--"

CLI = os.path.join(harness_root.PACKAGE, "entries", "gate_status_cli.py")
LANDING_ENTRY = "Write-GateLanding.ps1"
UNNAMED_GATES = "<the Gates checkout " + gates_checkout.GATE_LIBRARY + " names>"
LANDING_PULL = 'git -C "{main}" pull --ff-only'
LANDING_STEP_JOIN = "; then "
LANDING_WRITE = 'pwsh -File "{entry}" -RepoPath "{main}"'
LANDING_COMMAND = LANDING_PULL + LANDING_STEP_JOIN + LANDING_WRITE
LANDED = "landed"

SUPERSEDED_RUN = "superseded_run"
SESSION = "session"
VOLATILE_AGE_HOURS = "volatile_age_hours"
NOT_PASSED = "not_passed"
CURRENT = "current"
CURRENT_SINCE = "current_since"
LAST = "last"
FINISHED = "finished"
CHECKOUT = "checkout"
STARTED_AT = "started_at"
COMPLETED_AT = "completed_at"
REPO = "repo"
REPO_PATH = "repo_path"
ERROR = "error"
HEAD_FIELD = "head"
STEP_NAME = "name"
GITDIR = "gitdir"
COMPLETEDAT = "completedAt"
STARTEDAT = "startedAt"
MACHINE = "machine"
PID = "pid"
PROCESS_STARTED_AT = "processStartedAt"
FILETIME_EPOCH = datetime(1601, 1, 1, tzinfo=UTC)
ONE_MICROSECOND = timedelta(microseconds=1)
TICKS_PER_MICROSECOND = 10
MICROSECOND_DIGITS = 6
FRACTION_PAD = "0"
FRACTION_POINT = "."
RE_ROUND_TRIP_MOMENT = deferred_pattern.deferred(
    r"^(?P<seconds>\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?P<fraction>(?:\.\d+)?)" + re.escape(utc_marks.ZULU) + "$"
)
PROGRESS = "progress"
CURRENTSTEPSTARTEDAT = "currentStepStartedAt"
CURRENTSTEP = "currentStep"
REPOPATH = "repoPath"
GATED_GREEN = "gatedGreen"

RECORD_SUFFIX = ".last.json"
LEFTOVER_FOLDERS = ("StrykerOutput", ".sonarqube")
LEFTOVER = deferred_pattern.deferred(r"(^|/)" + plain_words.either(LEFTOVER_FOLDERS) + "/")

FIELD_VERDICT = "verdict"
FIELD_STEPS = "steps"
FIELD_FINGERPRINT = "fingerprint"
FIELD_TREE = "tree"
TREE_EXCLUDED_PATHSPECS = "treeExcludedPathspecs"
GIT_INDEX_FILE = "GIT_INDEX_FILE"
GATE_SETTINGS_JSON = "gate-settings.json"

CHECKOUT_OPTION = "-C"
INDEX_PATH = ("rev-parse", "--git-path", git_args.INDEX)
ADD_ALL = ("add", "-A", OPTION_MARK, ".")
FORCE_OPTION = "-f"
UNCACHE = ("rm", "--cached", "-r", "-q", FORCE_OPTION, "--ignore-unmatch", OPTION_MARK)
WRITE_TREE = ("write-tree",)
DIFF_NAMES = ("diff", "--name-only", "--no-renames")
HEAD = "HEAD"
REV_PARSE = "rev-parse"
COMMIT_TIME = ("log", "-1", "--format=%cI")
HEAD_COMMIT_TIME = (*COMMIT_TIME, HEAD)
TREE_SCRATCH_PREFIX = "gate-tree-"
KEPT_TREE = "tree"
KEPT_CHANGES = "changes"
KEPT_COMMITTED = "committed-{ref}"
REF_JOIN = "-"
KEPT_KEY = "key"
KEPT_VALUE = "value"
KEPT_SUFFIX = ".json"

MAGIC_OPEN = ":("
MAGIC_CLOSE = ")"
MAGIC_SEPARATOR = ","
EXCLUDE_MAGIC = "exclude"
GLOB_MAGIC = "glob"
ICASE_MAGIC = "icase"
LEADING_DIRECTORIES = "**/"
TRAILING_CONTENTS = "/**"
ANY_IN_SEGMENT = "*"
ONE_IN_SEGMENT = "?"
LEADING_DIRECTORIES_PATTERN = "(?:.*/)?"
TRAILING_CONTENTS_PATTERN = "/.*"
ANY_IN_SEGMENT_PATTERN = "[^/]*"
ONE_IN_SEGMENT_PATTERN = "[^/]"

VERDICT_RUNNING = "RUNNING"
VERDICT_PASSED = "PASSED"
VERDICT_FAILED = "FAILED"
VERDICT_DRIFTED = "DRIFTED"
VERDICT_LANDED = "LANDED"
VERDICT_SUPERSEDED = "SUPERSEDED"
STEP_PASS = "PASS"
STEP_CARRIED = "CARRIED"

STATUS_STATE = "state"
STATUS_CHANGED = "changed"

GREEN_CURRENT = "GREEN-CURRENT"
CURRENT_IMPLICIT = "CURRENT-IMPLICIT"
GREEN_STATES = (GREEN_CURRENT, CURRENT_IMPLICIT)
GREEN_STALE = "GREEN-STALE"
GREEN_STALE_AUDIT = "GREEN-STALE-AUDIT"
FIELD_VOLATILE = "volatile"
VOLATILE_MAX_AGE = timedelta(hours=24)
SECONDS_PER_HOUR = 3600
HOURS_SHOWN = 1
RED = "RED"
STOPPED = "STOPPED"
NEVER_GATED = "NEVER-GATED"
UNREADABLE = "UNREADABLE"
NO_TREE = "the record names no tree id; gate it again"

GIT_FAILED = "git {arguments} exited {code} in {checkout}: {error}"
NO_GATES = "{variable} names no Gates checkout, so no tree id can be taken"
NO_PATHSPECS = "{path} holds no {key} list of magic pathspecs"
NO_MACHINE = env_names.COMPUTERNAME + " is unset, so no gate record can be named for this machine"
NOT_A_REPO = "{name!r} is not a repo folder of the workspace"
REFUSED = "gate_status refused: {refusal}"
REFUSED_EXIT = 2
REPORTED_EXIT = 0
JSON_INDENT = 2

REPO_WIDTH = 16
INDENT = " " * (REPO_WIDTH + 1)
HEADER = "{repo:<" + str(REPO_WIDTH) + "} {state}"
HEADER_DETAIL = "  ({verdict} {moment}, {machine})"
WORKTREE_LINE = "from the worktree {}"
FINISHED_LINE = "{} step(s) finished"
LAST_STEP_SUFFIX = ", last {}"
RUNNING_STEP_SUFFIX = "; running {} since {}"
GONE_SUFFIX = "; its gate process {} is gone, so this run never reaches a verdict"
NOT_PASSED_LINE = "not passed: {}"
CHANGED_LINE = "changed: {}"
VOLATILE_LINE = "volatile steps {} ran {} h ago; re-run them"
LIST_JOIN = ", "
STEP_ROW = "{}: {}"
LAST_ROW = "{} {}"

HEAD_RUN_STATES = (VERDICT_RUNNING, STOPPED, RED, VERDICT_DRIFTED)


class GitFailed(OSError):
    pass


class StatusFiles(
    ports.FolderListing, ports.FileChecks, ports.RealPaths, ports.PathProbes, ports.AtomicWrites, Protocol
):
    def stamp(self, path: str) -> tuple[int, int] | None: ...

    def read_text(self, path: str) -> str: ...

    def copy_file(self, source: str, target: str) -> None: ...

    def remove_tree(self, path: str) -> None: ...


@dataclass(frozen=True)
class Statuses:
    files: StatusFiles
    run: Callable[..., ports.Reported]
    process_status: Callable[[int], ports.ProcessState]
    environ: Mapping[str, str]
    now: Callable[[], datetime]
    make_scratch: Callable[[str], str]
    workspace: Callable[[], str]
    platform: str = os.name
    parsed: dict[str, tuple[tuple[int, int], Any]] = field(default_factory=dict)


MEMO: list[Statuses] = []


def utc_now() -> datetime:
    return datetime.now(UTC)


def scratch_in(files: Any, prefix: str) -> str:
    return str(files.make_temp_dir(prefix, files.temp_dir()))


def holds(statuses: Statuses, adapters: Adapters) -> bool:
    return (
        statuses.files is adapters.files
        and statuses.run is adapters.run
        and statuses.process_status is adapters.process_status
        and statuses.environ is adapters.environ
    )


def process_statuses(adapters: Adapters) -> Statuses:
    held = next(iter(MEMO), None)
    if held is not None and holds(held, adapters):
        return held
    made = Statuses(
        files=adapters.files,
        run=adapters.run,
        process_status=adapters.process_status,
        environ=adapters.environ,
        now=utc_now,
        make_scratch=functools.partial(scratch_in, adapters.files),
        workspace=functools.partial(session_home.workspace_root, adapters.environ),
    )
    MEMO[:] = [made]
    return made


def chosen(statuses: Statuses | Adapters) -> Statuses:
    return built(statuses, process_statuses)


def started_microseconds(moment: object) -> int | None:
    found = RE_ROUND_TRIP_MOMENT.match(moment) if isinstance(moment, str) else None
    if found is None:
        return None
    whole = datetime.fromisoformat(found[SECONDS_GROUP]).replace(tzinfo=UTC)
    fraction = (
        found[FRACTION_GROUP].removeprefix(FRACTION_POINT)[:MICROSECOND_DIGITS].ljust(MICROSECOND_DIGITS, FRACTION_PAD)
    )
    return (whole - FILETIME_EPOCH) // ONE_MICROSECOND + int(fraction)


def reused(state: ports.ProcessState, started: int | None) -> bool:
    if started is None or not state.opened:
        return False
    if state.created is not None:
        return state.created // TICKS_PER_MICROSECOND != started
    return process_liveness.began_after(state, (FILETIME_EPOCH + started * ONE_MICROSECOND).timestamp())


def process_alive(pid: object, *, statuses: Statuses | Adapters, started: int | None = None) -> bool:
    found = chosen(statuses)
    if not isinstance(pid, int) or isinstance(pid, bool) or pid <= NO_PID:
        return True
    state = found.process_status(pid)
    if reused(state, started):
        return False
    return process_liveness.runs(state, None)


def run_is_gone(record: dict[str, Any], *, statuses: Statuses | Adapters) -> bool:
    found = chosen(statuses)
    machine = record.get(MACHINE)
    here = found.environ.get(env_names.COMPUTERNAME)
    if not isinstance(machine, str) or here is None or machine.upper() != here.upper():
        return False
    started = started_microseconds(record.get(PROCESS_STARTED_AT))
    return not process_alive(record.get(PID), statuses=found, started=started)


def glob_pattern(glob: str) -> str:
    parts = []
    index = GLOB_START
    while index < len(glob):
        if glob.startswith(LEADING_DIRECTORIES, index):
            parts.append(LEADING_DIRECTORIES_PATTERN)
            index += len(LEADING_DIRECTORIES)
        elif glob.startswith(TRAILING_CONTENTS, index) and index + len(TRAILING_CONTENTS) == len(glob):
            parts.append(TRAILING_CONTENTS_PATTERN)
            index += len(TRAILING_CONTENTS)
        elif glob[index] == ANY_IN_SEGMENT:
            parts.append(ANY_IN_SEGMENT_PATTERN)
            index += ONE_CHARACTER
        elif glob[index] == ONE_IN_SEGMENT:
            parts.append(ONE_IN_SEGMENT_PATTERN)
            index += ONE_CHARACTER
        else:
            parts.append(re.escape(glob[index]))
            index += ONE_CHARACTER
    return "".join(parts)


def pathspec_matcher(spec: str) -> re.Pattern[str]:
    magic, glob = spec[len(MAGIC_OPEN) :].split(MAGIC_CLOSE, ONE_SPLIT)
    words = magic.split(MAGIC_SEPARATOR)
    pattern = glob_pattern(glob) if GLOB_MAGIC in words else re.escape(glob)
    return re.compile(pattern, re.IGNORECASE if ICASE_MAGIC in words else re.NOFLAG)


def fingerprinted_by(name: str, specs: Iterable[str]) -> bool:
    return not any(pathspec_matcher(spec).fullmatch(name) for spec in specs)


def fingerprinted(name: str, *, statuses: Statuses | Adapters) -> bool:
    return fingerprinted_by(name, tree_excluded_pathspecs(statuses=statuses))


def gate_settings(*, statuses: Statuses | Adapters) -> str:
    gates = gates_checkout.root(chosen(statuses).environ)
    if not gates:
        raise FileNotFoundError(NO_GATES.format(variable=gates_checkout.GATE_LIBRARY))
    return os.path.join(gates, GATE_SETTINGS_JSON)


def parsed_json(path: str, statuses: Statuses) -> Any:
    stamp = statuses.files.stamp(path)
    if stamp is None:
        raise FileNotFoundError(path)
    held = statuses.parsed.get(path)
    if held is not None:
        held_stamp, held_value = held
        if held_stamp == stamp:
            return held_value
    found = json.loads(statuses.files.read_text(path).removeprefix(plain_words.BYTE_ORDER_MARK))
    statuses.parsed[path] = (stamp, found)
    return found


def tree_excluded_pathspecs(settings_path: str | None = None, *, statuses: Statuses | Adapters) -> list[str]:
    found = chosen(statuses)
    settings_path = settings_path or gate_settings(statuses=found)
    settings = parsed_json(settings_path, found)
    specs = settings.get(TREE_EXCLUDED_PATHSPECS) if isinstance(settings, dict) else None
    if not isinstance(specs, list) or not all(isinstance(spec, str) and spec.startswith(MAGIC_OPEN) for spec in specs):
        raise ValueError(NO_PATHSPECS.format(path=settings_path, key=TREE_EXCLUDED_PATHSPECS))
    return specs


def excluding(pathspec: str) -> str:
    return MAGIC_OPEN + EXCLUDE_MAGIC + MAGIC_SEPARATOR + pathspec[len(MAGIC_OPEN) :]


def git_command(checkout: str, arguments: Sequence[str]) -> list[str]:
    return [git_args.GIT, CHECKOUT_OPTION, checkout, *arguments]


def git_in(checkout: str, *arguments: str, statuses: Statuses | Adapters) -> ports.Reported:
    return chosen(statuses).run(git_command(checkout, arguments))


def asked_status(checkout: str, *, statuses: Statuses | Adapters) -> ports.Reported:
    return git_in(checkout, *checkout_status.ARGUMENTS, statuses=statuses)


def working_status(checkout: str, *, statuses: Statuses | Adapters) -> ports.Reported:
    return checkout_status.read(checkout, functools.partial(asked_status, statuses=statuses))


def git_checked(
    checkout: str, arguments: Sequence[str], statuses: Statuses, env: Mapping[str, str] | None = None
) -> str:
    done = statuses.run(git_command(checkout, arguments), env=env)
    printed = run_output.succeeded_stripped(done)
    if printed is None:
        joined = plain_words.SPACE.join(arguments)
        raise GitFailed(GIT_FAILED.format(arguments=joined, code=done.returncode, checkout=checkout, error=done.stderr))
    return printed


def kept_path(checkout: str, name: str, found: Statuses) -> str:
    account = claude_temp.account_root_in(found.environ, found.files, found.platform)
    key = claude_temp.checkout_key_with(checkout, found.files, found.platform)
    folder = os.path.join(claude_temp.gate_trees_under(account), key)
    return claude_temp.long_path_form(os.path.join(folder, name + KEPT_SUFFIX), found.platform)


def kept_value(checkout: str, name: str, key: str, found: Statuses) -> Any:
    try:
        held = parsed_json(kept_path(checkout, name, found), found)
    except OSError, ValueError:
        return None
    return held.get(KEPT_VALUE) if isinstance(held, dict) and held.get(KEPT_KEY) == key else None


def keep(checkout: str, name: str, key: str, value: Any, found: Statuses) -> None:
    held = json.dumps({KEPT_KEY: key, KEPT_VALUE: value}).encode(text_lines.UTF8)
    with contextlib.suppress(OSError):
        atomic_write.write(kept_path(checkout, name, found), held, found.files)


def kept(checkout: str, name: str, key: str, read: Callable[[], Any], found: Statuses) -> Any:
    held = kept_value(checkout, name, key, found)
    if held is not None:
        return held
    value = read()
    if value is not None:
        keep(checkout, name, key, value, found)
    return value


def working_state(checkout: str, specs: Sequence[str], status: ports.Reported, found: Statuses) -> str | None:
    printed = run_output.succeeded_output(status)
    if printed is None:
        return None
    commits, entries = checkout_status.commits(printed), checkout_status.entries(printed)
    paths = [path for entry in entries if (path := checkout_status.entry_path(entry)) is not None]
    if not commits or len(paths) != len(entries) or any(path.endswith(checkout_status.FOLDER_END) for path in paths):
        return None
    stamps = [found.files.stamp(os.path.join(checkout, path)) for path in paths]
    state = json.dumps([list(specs), commits, entries, stamps])
    return sha256_digest.hex_of(state.encode(text_lines.UTF8))


def tree_id(checkout: str, settings_path: str | None = None, *, statuses: Statuses | Adapters) -> str:
    found = chosen(statuses)
    finish_tree(checkout)
    specs = tree_excluded_pathspecs(settings_path, statuses=found)
    state = working_state(checkout, specs, working_status(checkout, statuses=found), found)
    if state is None:
        return written_tree(checkout, specs, found)
    ask = functools.partial(asked_status, statuses=found)
    return tree_of_state(checkout, specs, state, functools.partial(checkout_status.read_afresh, checkout, ask), found)


def tree_of_state(
    checkout: str, specs: Sequence[str], state: str, status_after: Callable[[], ports.Reported], found: Statuses
) -> str:
    held = kept_value(checkout, KEPT_TREE, state, found)
    if held is not None:
        return str(held)
    tree = written_tree(checkout, specs, found)
    if working_state(checkout, specs, status_after(), found) == state:
        keep(checkout, KEPT_TREE, state, tree, found)
    return tree


type StatusAhead = tuple[str, Callable[[], ports.Reported]]

TREES_AHEAD: dict[str, Callable[[], None]] = {}


def last_gate_passed(checkout: str, found: Statuses) -> bool:
    state_dir = checkout_state_dir(checkout, statuses=found)
    record = read_record(os.path.basename(checkout), state_dir, statuses=found)
    return record is not None and record.get(FIELD_VERDICT) == VERDICT_PASSED


def settle_tree(ahead: StatusAhead, *, found: Statuses) -> None:
    checkout, status = ahead
    with contextlib.suppress(OSError, RuntimeError, ValueError):
        if not last_gate_passed(checkout, found):
            return
        specs = tree_excluded_pathspecs(statuses=found)
        state = working_state(checkout, specs, status(), found)
        if state is not None:
            status_after = functools.partial(asked_status, checkout, statuses=found)
            tree_of_state(checkout, specs, state, status_after, found)


def start_trees(checkouts: Iterable[str], *, statuses: Statuses | Adapters) -> None:
    ahead = [
        (checkout, status) for checkout in checkouts if (status := checkout_status.status_ahead(checkout)) is not None
    ]
    settling = side_by_side.started(functools.partial(settle_tree, found=chosen(statuses)), ahead)
    keys = [checkout_status.checkout_key(checkout) for checkout, _ in ahead]
    TREES_AHEAD.update(zip(keys, settling, strict=True))


def finish_tree(checkout: str) -> None:
    settled = TREES_AHEAD.pop(checkout_status.checkout_key(checkout), None)
    if settled is not None:
        settled()


def finish_trees() -> None:
    while TREES_AHEAD:
        _, settled = TREES_AHEAD.popitem()
        settled()


def index_path(checkout: str, found: Statuses) -> str:
    own = git_files.own_dir(checkout, found.files)
    if own is not None:
        return os.path.join(own, git_args.INDEX)
    index = git_checked(checkout, INDEX_PATH, found)
    return index if os.path.isabs(index) else os.path.join(checkout, index)


def written_tree(checkout: str, specs: Sequence[str], found: Statuses) -> str:
    index = index_path(checkout, found)
    scratch = found.make_scratch(TREE_SCRATCH_PREFIX)
    try:
        copy = os.path.join(scratch, git_args.INDEX)
        if found.files.is_file(index):
            found.files.copy_file(index, copy)
        env = {**found.environ, GIT_INDEX_FILE: copy}
        git_checked(checkout, (*ADD_ALL, *(excluding(spec) for spec in specs)), found, env)
        git_checked(checkout, (*UNCACHE, *specs), found, env)
        return git_checked(checkout, WRITE_TREE, found, env)
    finally:
        found.files.remove_tree(scratch)


def tree_changes(checkout: str, recorded: str, current: str, *, statuses: Statuses | Adapters) -> list[str]:
    found = chosen(statuses)

    def changed() -> list[str]:
        listed = git_checked(checkout, (*DIFF_NAMES, recorded, current), found)
        return sorted(name for name in listed.splitlines() if name)

    try:
        return list(kept(checkout, KEPT_CHANGES, plain_words.SPACE.join((recorded, current)), changed, found))
    except GitFailed:
        return [recorded]


def holds_gated_tree(checkout: str, record: dict[str, Any], *, statuses: Statuses | Adapters) -> bool:
    recorded = record.get(FIELD_TREE)
    return isinstance(recorded, str) and bool(recorded) and tree_id(checkout, statuses=statuses) == recorded


def workspace_or_root(workspace: str | None, *, statuses: Statuses | Adapters) -> str:
    return workspace or chosen(statuses).workspace()


def gated_repos(workspace: str | None = None, *, statuses: Statuses | Adapters) -> list[str]:
    found = chosen(statuses)
    root = workspace_or_root(workspace, statuses=found)
    names = found.files.list_dir(root)
    return sorted(name for name in names if found.files.is_file(os.path.join(root, name, workspace_names.GATE_PS1)))


def this_machine(*, statuses: Statuses | Adapters) -> str:
    machine = chosen(statuses).environ.get(env_names.COMPUTERNAME)
    if machine is None or not machine.strip():
        raise RuntimeError(NO_MACHINE)
    return machine.strip()


def checkout_state_dir(checkout: str, *, statuses: Statuses | Adapters) -> str:
    found = chosen(statuses)
    gates = claude_temp.gate_slot_root_in(found.environ, found.files, found.platform)
    return os.path.join(
        claude_temp.gate_records_under_root(gates), claude_temp.checkout_key_with(checkout, found.files, found.platform)
    )


def repo_state_dir(repo: str, workspace: str | None = None, *, statuses: Statuses | Adapters) -> str:
    return checkout_state_dir(os.path.join(workspace_or_root(workspace, statuses=statuses), repo), statuses=statuses)


def checkouts(repo: str, workspace: str | None = None, *, statuses: Statuses | Adapters) -> list[str]:
    found = chosen(statuses)
    main = os.path.join(workspace_or_root(workspace, statuses=found), repo)
    listed = [main] if found.files.is_dir(main) else []
    registry = os.path.join(main, session_home.DOT_GIT, session_home.WORKTREES)
    if not found.files.is_dir(registry):
        return listed
    for name in sorted(found.files.list_dir(registry)):
        try:
            gitfile = found.files.read_text(os.path.join(registry, name, GITDIR)).strip()
        except OSError:
            continue
        checkout = os.path.dirname(os.path.normpath(gitfile))
        if gitfile and found.files.is_dir(checkout):
            listed.append(checkout)
    return listed


def record_moment(record: dict[str, Any] | None) -> str | None:
    found = record or {}
    return found.get(COMPLETEDAT) or found.get(STARTEDAT)


def session_checkouts(
    repo: str, session_id: str | None, workspace: str | None = None, *, statuses: Statuses | Adapters
) -> list[str]:
    workspace = workspace_or_root(workspace, statuses=statuses)
    main = os.path.join(workspace, repo)
    return [
        checkout
        for checkout in checkouts(repo, workspace, statuses=statuses)
        if not session_id
        or os.path.normcase(checkout) == os.path.normcase(main)
        or session_home.own_worktree(checkout, session_id)
    ]


def latest_checkout(
    repo: str, workspace: str | None = None, session_id: str | None = None, *, statuses: Statuses | Adapters
) -> tuple[str, dict[str, Any] | None]:
    found = chosen(statuses)
    workspace = workspace_or_root(workspace, statuses=found)
    best: tuple[str, dict[str, Any] | None] = (os.path.join(workspace, repo), None)
    for checkout in session_checkouts(repo, session_id, workspace, statuses=found):
        try:
            record = read_record(repo, checkout_state_dir(checkout, statuses=found), statuses=found)
        except OSError, ValueError:
            continue
        _, best_record = best
        if record and (best_record is None or utc_marks.later(record_moment(record), record_moment(best_record))):
            best = (checkout, record)
    return best


def commit_at(checkout: str, name: str, *, statuses: Statuses | Adapters) -> str | None:
    found = chosen(statuses)
    return git_files.commit_of(checkout, name, found.files) or run_output.succeeded_stripped(
        git_in(checkout, REV_PARSE, name, statuses=found)
    )


def origin_head(checkout: str, *, statuses: Statuses | Adapters) -> str | None:
    head = checkout_head(checkout, statuses=statuses)
    origin = commit_at(checkout, git_args.ORIGIN_HEAD, statuses=statuses)
    return head if head is not None and head == origin else None


def uncommitted(checkout: str, *, statuses: Statuses | Adapters) -> list[str] | None:
    paths = checkout_status.changed_paths(working_status(checkout, statuses=statuses))
    return None if paths is None else [path for path in paths if not LEFTOVER.search(path)]


def pushed_and_clean(checkout: str, *, statuses: Statuses | Adapters) -> bool:
    return uncommitted(checkout, statuses=statuses) == [] and origin_head(checkout, statuses=statuses) is not None


type HeadAnswers = Callable[[str, list[str]], Mapping[str, Any]]


def kept_answers(
    checkout: str, name: str, asked: Sequence[str], read: HeadAnswers, *, statuses: Statuses | Adapters
) -> dict[str, Any]:
    found = chosen(statuses)
    head = git_files.commit_of(checkout, HEAD, found.files)
    if head is None:
        return dict(read(HEAD, list(asked)))
    held = kept_value(checkout, name, head, found)
    answers = held if isinstance(held, dict) else {}
    unread = [each for each in asked if each not in answers]
    fresh = read(head, unread) if unread else {}
    if fresh:
        answers = {**answers, **fresh}
        keep(checkout, name, head, answers, found)
    return {each: answers[each] for each in asked if each in answers}


def kept_since(
    checkout: str, name: str, since: int, read: Callable[[str], Any], *, statuses: Statuses | Adapters
) -> Any:
    found = chosen(statuses)
    head = git_files.commit_of(checkout, HEAD, found.files)
    if head is None:
        return read(HEAD)
    held = kept_value(checkout, name, head, found)
    for start, value in (held if isinstance(held, dict) else {}).items():
        if int(start) <= since:
            return value
    fresh = read(head)
    if fresh is not None:
        keep(checkout, name, head, {str(since): fresh}, found)
    return fresh


def commit_moment(checkout: str, name: str, *, statuses: Statuses | Adapters) -> tuple[str, str] | None:
    found = chosen(statuses)
    commit = git_files.commit_of(checkout, name, found.files)
    if commit is None:
        return None

    def read() -> str | None:
        return run_output.succeeded_stripped(git_in(checkout, *COMMIT_TIME, commit, statuses=found)) or None

    ref = name.replace(git_files.REF_SEPARATOR, REF_JOIN)
    moment = kept(checkout, KEPT_COMMITTED.format(ref=ref), commit, read, found)
    return (commit, moment) if isinstance(moment, str) else None


def head_moment(checkout: str, *, statuses: Statuses | Adapters) -> str | None:
    kept_moment = commit_moment(checkout, HEAD, statuses=statuses)
    if kept_moment is not None:
        _, moment = kept_moment
        return moment
    return run_output.succeeded_stripped(git_in(checkout, *HEAD_COMMIT_TIME, statuses=statuses))


def head_committed_at(checkout: str, *, statuses: Statuses | Adapters) -> datetime | None:
    stamp = head_moment(checkout, statuses=statuses)
    try:
        return datetime.fromisoformat(stamp) if stamp else None
    except ValueError:
        return None


def ran_on_head(entry: dict[str, Any], checkout: str, *, statuses: Statuses | Adapters) -> bool:
    started, committed = entry.get(STARTED_AT), head_committed_at(checkout, statuses=statuses)
    if entry.get(STATUS_STATE) not in HEAD_RUN_STATES or not started or committed is None:
        return False
    try:
        return datetime.fromisoformat(str(started)) >= committed
    except ValueError:
        return False


def with_implicit(entry: dict[str, Any], checkout: str, *, statuses: Statuses | Adapters) -> dict[str, Any]:
    found = chosen(statuses)
    if entry.get(STATUS_STATE) == GREEN_CURRENT or not found.files.is_dir(checkout):
        return entry
    if not pushed_and_clean(checkout, statuses=found) or ran_on_head(entry, checkout, statuses=found):
        return entry
    implicit = {**entry, STATUS_STATE: CURRENT_IMPLICIT}
    if entry.get(STATUS_STATE) in (VERDICT_RUNNING, STOPPED):
        implicit[SUPERSEDED_RUN] = {STARTED_AT: entry.get(STARTED_AT), SESSION: entry.get(SESSION)}
    return implicit


def checkout_head(checkout: str, *, statuses: Statuses | Adapters) -> str | None:
    return commit_at(checkout, HEAD, statuses=statuses)


def is_green(entry: dict[str, Any] | None) -> bool:
    return entry is not None and entry.get(STATUS_STATE) in GREEN_STATES


def status_of_checkout(repo: str, workspace: str, checkout: str, *, statuses: Statuses | Adapters) -> dict[str, Any]:
    found = chosen(statuses)
    entry = {
        **status(repo, workspace, checkout_state_dir(checkout, statuses=found), statuses=statuses),
        CHECKOUT: checkout,
    }
    return with_implicit(entry, checkout, statuses=found)


def latest_status(
    repo: str, workspace: str | None = None, session_id: str | None = None, *, statuses: Statuses | Adapters
) -> dict[str, Any]:
    found = chosen(statuses)
    workspace = workspace_or_root(workspace, statuses=found)
    checkout, _ = latest_checkout(repo, workspace, session_id, statuses=found)
    return status_of_checkout(repo, workspace, checkout, statuses=statuses)


def checkout_statuses(
    repo: str, workspace: str | None = None, *, statuses: Statuses | Adapters
) -> list[dict[str, Any]]:
    found = chosen(statuses)
    workspace = workspace_or_root(workspace, statuses=found)
    entries = []
    for checkout in checkouts(repo, workspace, statuses=found):
        try:
            entries.append(status_of_checkout(repo, workspace, checkout, statuses=statuses))
        except (OSError, ValueError) as error:
            entries.append({REPO: repo, STATUS_STATE: UNREADABLE, CHECKOUT: checkout, ERROR: str(error)})
    return sorted(
        entries, key=lambda entry: utc_marks.order(entry.get(COMPLETED_AT) or entry.get(STARTED_AT)), reverse=True
    )


def record_path(repo: str, state_dir: str, machine: str | None = None, *, statuses: Statuses | Adapters) -> str:
    found = chosen(statuses)
    name = f"{repo}.{machine or this_machine(statuses=found)}{RECORD_SUFFIX}"
    return claude_temp.long_path_form(os.path.join(state_dir, name), found.platform)


def read_record(
    repo: str, state_dir: str, machine: str | None = None, *, statuses: Statuses | Adapters
) -> dict[str, Any] | None:
    found = chosen(statuses)
    path = record_path(repo, state_dir, machine, statuses=found)
    try:
        record = parsed_json(path, found)
    except FileNotFoundError:
        return None
    return record if isinstance(record, dict) else None


def step_verdicts(record: dict[str, Any]) -> dict[str, str]:
    return {row[STEP_NAME]: row[FIELD_VERDICT] for row in record.get(FIELD_STEPS, [])}


def recorded_path(
    record: dict[str, Any], field_name: str, known: list[str], fallback: str, *, statuses: Statuses | Adapters
) -> str:
    found = chosen(statuses)
    path = record.get(field_name)
    if not isinstance(path, str) or not path:
        return fallback
    try:
        resolved = allowed_paths.confined_in(path, known, found.files)
    except ValueError:
        return fallback
    return resolved if found.files.is_dir(resolved) else fallback


def volatile_age(record: dict[str, Any], now: datetime) -> timedelta | None:
    completed = record.get(COMPLETEDAT)
    if not record.get(FIELD_VOLATILE) or not completed:
        return None
    return now - datetime.fromisoformat(completed)


def progress(record: dict[str, Any]) -> dict[str, Any]:
    rows = [row for row in record.get(FIELD_STEPS) or [] if isinstance(row, dict)]
    return {
        FINISHED: len(rows),
        LAST: LAST_ROW.format(rows[NEWEST_ROW].get(STEP_NAME), rows[NEWEST_ROW].get(FIELD_VERDICT)) if rows else None,
        CURRENT: record.get(CURRENTSTEP),
        CURRENT_SINCE: record.get(CURRENTSTEPSTARTEDAT),
        PID: record.get(PID),
    }


DECISION_STATUSES: dict[tuple[str, str, str | None, int], dict[str, Any]] | None = None


def begin_decision() -> None:
    global DECISION_STATUSES
    DECISION_STATUSES = {}
    checkout_status.begin_decision()


def end_decision() -> None:
    global DECISION_STATUSES
    DECISION_STATUSES = None
    finish_trees()
    checkout_status.end_decision()


def status(
    repo: str, workspace: str | None = None, state_dir: str | None = None, *, statuses: Statuses | Adapters
) -> dict[str, Any]:
    found = chosen(statuses)
    workspace = workspace_or_root(workspace, statuses=found)
    memo = DECISION_STATUSES
    key = (repo, workspace, state_dir, id(found))
    if memo is not None and key in memo:
        return dict(memo[key])
    derived = derived_status(repo, workspace, state_dir, found)
    if memo is not None:
        memo[key] = dict(derived)
    return derived


def proof_audit_stale(proof: dict[str, Any], now: datetime) -> bool:
    try:
        age = volatile_age(proof, now)
    except ValueError, TypeError:
        return True
    return age is not None and age > VOLATILE_MAX_AGE


def landed_status(
    repo: str, workspace: str, record: dict[str, Any], result: dict[str, Any], statuses: Statuses
) -> dict[str, Any]:
    known = checkouts(repo, workspace, statuses=statuses)
    checkout = recorded_path(record, REPOPATH, known, os.path.join(workspace, repo), statuses=statuses)
    changed = uncommitted(checkout, statuses=statuses) or []
    proof = record.get(GATED_GREEN)
    proven = (
        isinstance(proof, dict)
        and not proof_audit_stale(proof, statuses.now())
        and not changed
        and checkout_head(checkout, statuses=statuses) == record.get(HEAD_FIELD)
    )
    return {
        **result,
        STATUS_STATE: GREEN_CURRENT if proven else NEVER_GATED,
        LANDED: record.get(HEAD_FIELD),
        GATED_GREEN: proof,
        STATUS_CHANGED: changed,
    }


def recorded_result(repo: str, record: dict[str, Any]) -> dict[str, Any]:
    return {
        REPO: repo,
        FIELD_VERDICT: record.get(FIELD_VERDICT),
        STARTED_AT: record.get(STARTEDAT),
        COMPLETED_AT: record.get(COMPLETEDAT),
        MACHINE: record.get(MACHINE),
        SESSION: record.get(SESSION),
        REPO_PATH: record.get(REPOPATH),
        NOT_PASSED: [
            STEP_ROW.format(name, step)
            for name, step in step_verdicts(record).items()
            if step not in (STEP_PASS, STEP_CARRIED)
        ],
    }


def derived_status(repo: str, workspace: str, state_dir: str | None, statuses: Statuses) -> dict[str, Any]:
    record = read_record(repo, state_dir or repo_state_dir(repo, workspace, statuses=statuses), statuses=statuses)
    if record is None:
        return {REPO: repo, STATUS_STATE: NEVER_GATED}
    verdict = record.get(FIELD_VERDICT)
    result = recorded_result(repo, record)
    if verdict == VERDICT_RUNNING:
        state = STOPPED if run_is_gone(record, statuses=statuses) else VERDICT_RUNNING
        return {**result, STATUS_STATE: state, PROGRESS: progress(record)}
    if verdict == VERDICT_LANDED:
        return landed_status(repo, workspace, record, result, statuses)
    if verdict == VERDICT_SUPERSEDED:
        return {**result, STATUS_STATE: VERDICT_SUPERSEDED}
    if verdict == VERDICT_DRIFTED:
        return {**result, STATUS_STATE: VERDICT_DRIFTED}
    if verdict != VERDICT_PASSED:
        return {**result, STATUS_STATE: RED}
    known = checkouts(repo, workspace, statuses=statuses)
    checkout = recorded_path(record, REPOPATH, known, os.path.join(workspace, repo), statuses=statuses)
    recorded = record.get(FIELD_TREE)
    if not isinstance(recorded, str) or not recorded:
        return {**result, STATUS_STATE: GREEN_STALE, STATUS_CHANGED: [NO_TREE]}
    current = tree_id(checkout, statuses=statuses)
    if current != recorded:
        changes = tree_changes(checkout, recorded, current, statuses=statuses)
        return {**result, STATUS_STATE: GREEN_STALE, STATUS_CHANGED: changes}
    age = volatile_age(record, statuses.now())
    if age is not None and age > VOLATILE_MAX_AGE:
        return {
            **result,
            STATUS_STATE: GREEN_STALE_AUDIT,
            VOLATILE_AGE_HOURS: round(age.total_seconds() / SECONDS_PER_HOUR, HOURS_SHOWN),
            FIELD_VOLATILE: record.get(FIELD_VOLATILE),
        }
    return {**result, STATUS_STATE: GREEN_CURRENT, FIELD_TREE: recorded}


def indented(text: str) -> str:
    return text_lines.LINE_END + INDENT + text


def render(entry: dict[str, Any], workspace: str | None = None, *, statuses: Statuses | Adapters) -> str:
    line = HEADER.format(repo=entry[REPO], state=entry[STATUS_STATE])
    moment = entry.get(COMPLETED_AT) or entry.get(STARTED_AT)
    if moment:
        line += HEADER_DETAIL.format(verdict=entry.get(FIELD_VERDICT), moment=moment, machine=entry.get(MACHINE))
    if entry.get(CHECKOUT) and os.path.normcase(entry[CHECKOUT]) != os.path.normcase(
        os.path.join(workspace_or_root(workspace, statuses=statuses), entry[REPO])
    ):
        line += indented(WORKTREE_LINE.format(entry[CHECKOUT]))
    running = entry.get(PROGRESS)
    if running:
        line += indented(FINISHED_LINE.format(running[FINISHED]))
        if running.get(LAST):
            line += LAST_STEP_SUFFIX.format(running[LAST])
        if entry.get(STATUS_STATE) == STOPPED:
            line += GONE_SUFFIX.format(running.get(PID))
        elif running.get(CURRENT):
            line += RUNNING_STEP_SUFFIX.format(running[CURRENT], running[CURRENT_SINCE])
    line += "".join(indented(NOT_PASSED_LINE.format(row)) for row in entry.get(NOT_PASSED) or [])
    line += "".join(indented(CHANGED_LINE.format(name)) for name in entry.get(STATUS_CHANGED) or [])
    if entry.get(VOLATILE_AGE_HOURS) is not None:
        steps = LIST_JOIN.join(entry.get(FIELD_VOLATILE, []))
        line += indented(VOLATILE_LINE.format(steps, entry[VOLATILE_AGE_HOURS]))
    return line


def workspace_repo(name: str, workspace: str | None = None, *, statuses: Statuses | Adapters) -> str:
    found = chosen(statuses)
    root = workspace_or_root(workspace, statuses=found)
    checkout = allowed_paths.confined_in(os.path.join(root, name), [root], found.files)
    if os.path.normcase(os.path.dirname(checkout)) != os.path.normcase(found.files.real_path(root)):
        raise ValueError(NOT_A_REPO.format(name=name))
    return os.path.basename(checkout)


def landing_command(repo: str, environ: Mapping[str, str]) -> str:
    gates = gates_checkout.root(environ) or UNNAMED_GATES
    return LANDING_COMMAND.format(main=os.path.normpath(repo), entry=os.path.join(gates, LANDING_ENTRY))


def run(argv: list[str], statuses: Statuses, workspace: str | None = None) -> tuple[int, list[str]]:
    try:
        named = [workspace_repo(arg, workspace, statuses=statuses) for arg in argv if not arg.startswith(OPTION_MARK)]
    except ValueError as refusal:
        return REFUSED_EXIT, [REFUSED.format(refusal=refusal)]
    return REPORTED_EXIT, report(argv, named, statuses, workspace)


def report(argv: list[str], named: list[str], statuses: Statuses, workspace: str | None = None) -> list[str]:
    repos = named or gated_repos(workspace, statuses=statuses)
    if ALL_CHECKOUTS in argv:
        entries = [entry for repo in repos for entry in checkout_statuses(repo, workspace, statuses=statuses)]
    else:
        session = statuses.environ.get(claude_code_protocol.SESSION_ENV)
        entries = [latest_status(repo, workspace, session, statuses=statuses) for repo in repos]
    if JSON in argv:
        return [json.dumps(entries, indent=JSON_INDENT)]
    return [render(entry, workspace, statuses=statuses) for entry in entries]
