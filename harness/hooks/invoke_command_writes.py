import hashlib
import json
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.hooks import commit_blocks
from harness.ports import ErrorRecorder
from harness.shared import allowed_paths, exit_codes, hook_errors, messages, session_home, text_lines
from harness.shared import claude_code_protocol as protocol
from harness.shared.adapter_set import Adapters, built
from harness.shared.safe_names import safe_name

WRITES_DIRECTORY = "command-writes"
BEFORE_SUFFIX = ".before.json"
JOURNAL_SUFFIX = ".writes.jsonl"
DEFER = "defer"
STALE_BEFORE_SECONDS = 86400
EPOCH = 0.0
NAME_JOIN = "."
COMMAND = "command"
CHECKOUT = "checkout"
BEFORE = "before"
PATHS = "paths"
AT = "at"


class WriteFiles(ports.RealPaths, ports.FolderListing, ports.FirstLines, ports.PathChecks, Protocol):
    def read_bytes(self, path: str) -> bytes: ...

    def read_text(self, path: str) -> str: ...

    def write_text(self, path: str, text: str) -> None: ...

    def make_dirs(self, path: str) -> None: ...

    def remove(self, path: str) -> None: ...

    def modified(self, path: str) -> float: ...

    def append_text(self, path: str, text: str) -> None: ...

    def read_lines(self, path: str) -> list[str]: ...


@dataclass(frozen=True)
class Writes:
    files: WriteFiles
    status: Callable[[str, Sequence[str]], ports.Ran]
    targets: Callable[[str | None], Sequence[str]]
    home: str
    root: str
    workspace: str
    record: ErrorRecorder
    now: Callable[[], float]


def process_writes(adapters: Adapters) -> Writes:
    import time

    from harness.shared import claude_temp

    def status(checkout: str, arguments: Sequence[str]) -> ports.Ran:
        command = adapters.git.git_command(None, arguments)
        ran: ports.Ran = adapters.run(command, cwd=checkout, env=adapters.git.git_environment())
        return ran

    def targets(command: str | None) -> Sequence[str]:
        from harness.hooks import gate_cadence_check

        return gate_cadence_check.written_targets(command)

    return Writes(
        files=adapters.files,
        status=status,
        targets=targets,
        home=claude_temp.home_in(adapters.environ),
        root=claude_temp.account_root_of(adapters),
        workspace=session_home.workspace_root(adapters.environ),
        record=adapters.record,
        now=time.time,
    )


def writes_dir(root: str) -> str:
    return os.path.join(root, WRITES_DIRECTORY)


def before_path(session_id: object, tool_use_id: object, root: str) -> str:
    return os.path.join(writes_dir(root), safe_name(session_id) + NAME_JOIN + safe_name(tool_use_id) + BEFORE_SUFFIX)


def journal_path(session_id: object, root: str) -> str:
    return os.path.join(writes_dir(root), safe_name(session_id) + JOURNAL_SUFFIX)


def file_digest(path: str, files: WriteFiles) -> str | None:
    try:
        return hashlib.sha256(files.read_bytes(path)).hexdigest()
    except OSError:
        return None


def inside(checkout: str, relative: str, files: WriteFiles) -> str | None:
    root = os.path.normcase(files.real_path(checkout))
    resolved = os.path.normcase(files.real_path(os.path.join(root, relative)))
    return resolved if allowed_paths.beneath(resolved, root) else None


def dirty_digests(checkout: str, *, writes: Writes) -> dict[str, str | None] | None:
    resolved = writes.files.real_path(checkout)
    base = writes.files.real_path(writes.home)
    if not allowed_paths.within(resolved, base):
        return None
    done = writes.status(resolved, commit_blocks.STATUS)
    if done.returncode != exit_codes.SUCCEEDED:
        return None
    digests: dict[str, str | None] = {}
    for path in commit_blocks.porcelain_paths(done.stdout):
        located = inside(checkout, path, writes.files)
        digests[path] = file_digest(located, writes.files) if located else None
    return digests


def workspace_checkout(folder: str, *, writes: Writes) -> bool:
    if not writes.files.exists(os.path.join(folder, session_home.DOT_GIT)):
        return False
    held_in = os.path.dirname(session_home.main_checkout_with(folder, writes.files))
    return os.path.normcase(held_in) == os.path.normcase(os.path.abspath(writes.workspace))


def checkout_holding(target: str, *, writes: Writes) -> str | None:
    folder = os.path.normcase(os.path.abspath(target))
    while not workspace_checkout(folder, writes=writes):
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent
    return folder


def target_checkouts(command: str | None, *, writes: Writes) -> list[str]:
    found = (checkout_holding(target, writes=writes) for target in writes.targets(command))
    return list(dict.fromkeys(checkout for checkout in found if checkout is not None))


def evaluate(payload: dict[str, Any], *, writes: Writes | Adapters) -> tuple[str, messages.Text | None]:
    try:
        writes = built(writes, process_writes)
        given = payload.get(protocol.TOOL_INPUT)
        tool_input: dict[str, Any] = given if isinstance(given, dict) else {}
        command = tool_input.get(COMMAND)
        checkouts = target_checkouts(command if isinstance(command, str) else None, writes=writes)
        taken = [
            {CHECKOUT: checkout, BEFORE: digests, AT: writes.now()}
            for checkout in checkouts
            if (digests := dirty_digests(checkout, writes=writes)) is not None
        ]
        if not taken:
            return DEFER, None
        path = before_path(payload.get(protocol.SESSION_ID), payload.get(protocol.TOOL_USE_ID), writes.root)
        writes.files.make_dirs(os.path.dirname(path))
        drop_stale_befores(os.path.dirname(path), writes=writes)
        writes.files.write_text(path, json.dumps(taken))
    except Exception as hook_error:
        hook_errors.record_through(writes, hook_error)
    return DEFER, None


def record_after(payload: dict[str, Any], *, writes: Writes | Adapters) -> None:
    try:
        writes = built(writes, process_writes)
        path = before_path(payload.get(protocol.SESSION_ID), payload.get(protocol.TOOL_USE_ID), writes.root)
        try:
            taken = json.loads(writes.files.read_text(path))
            writes.files.remove(path)
        except OSError, ValueError:
            return None
        for snapshot in taken:
            journal_written(payload.get(protocol.SESSION_ID), snapshot, writes=writes)
    except Exception as hook_error:
        hook_errors.record_through(writes, hook_error)
    return None


def journal_written(session_id: object, snapshot: dict[str, Any], *, writes: Writes) -> None:
    checkout, before = str(snapshot[CHECKOUT]), dict(snapshot[BEFORE])
    after = dirty_digests(checkout, writes=writes) or {}
    written = sorted(
        relative for relative, digest in after.items() if relative not in before or before[relative] != digest
    )
    if written:
        entry = json.dumps({CHECKOUT: checkout, PATHS: written, AT: writes.now()})
        writes.files.append_text(journal_path(session_id, writes.root), entry + text_lines.LINE_END)


def drop_stale_befores(folder: str, *, writes: Writes) -> None:
    cutoff = writes.now() - STALE_BEFORE_SECONDS
    for name in writes.files.list_dir(folder):
        full = os.path.join(folder, name)
        if name.endswith(BEFORE_SUFFIX) and writes.files.modified(full) < cutoff:
            writes.files.remove(full)


def written_files(session_id: object, *, writes: Writes | Adapters) -> dict[str, set[str]]:
    return {checkout: set(times) for checkout, times in write_times(session_id, writes=writes).items()}


def write_times(session_id: object, *, writes: Writes | Adapters) -> dict[str, dict[str, float]]:
    writes = built(writes, process_writes)
    found: dict[str, dict[str, float]] = {}
    try:
        lines = writes.files.read_lines(journal_path(session_id, writes.root))
    except OSError:
        return found
    for line in lines:
        try:
            entry = json.loads(line)
            times = found.setdefault(os.path.normcase(str(entry[CHECKOUT])), {})
            for path in map(str, entry[PATHS]):
                times[path] = max(times.get(path, EPOCH), float(entry.get(AT) or EPOCH))
        except ValueError, KeyError, TypeError:
            continue
    return found
