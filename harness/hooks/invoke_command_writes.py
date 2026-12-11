import hashlib
import json
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.hooks import commit_blocks
from harness.ports import ErrorRecorder
from harness.shared import claude_code_protocol as protocol
from harness.shared import exit_codes, hook_errors, messages, text_lines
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


class WriteFiles(ports.RealPaths, ports.FolderListing, Protocol):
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
    checkouts: Callable[[str], list[tuple[str, str]]]
    changed: Callable[[str | None], str | None]
    home: str
    root: str
    workspace: str
    record: ErrorRecorder
    now: Callable[[], float]


def process_writes(adapters: Adapters) -> Writes:
    import functools
    import time

    from harness.hooks import gate_cadence_check
    from harness.shared import claude_temp, session_home

    def status(checkout: str, arguments: Sequence[str]) -> ports.Ran:
        command = adapters.git.git_command(None, arguments)
        ran: ports.Ran = adapters.run(command, cwd=checkout, env=adapters.git.git_environment())
        return ran

    return Writes(
        files=adapters.files,
        status=status,
        checkouts=functools.partial(
            gate_cadence_check.workspace_checkouts, cadence=gate_cadence_check.process_cadence(adapters)
        ),
        changed=gate_cadence_check.command_changed_checkout,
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
    return resolved if resolved.startswith(root + os.sep) else None


def dirty_digests(checkout: str, *, writes: Writes) -> dict[str, str | None] | None:
    resolved = writes.files.real_path(checkout)
    base = writes.files.real_path(writes.home)
    if resolved != base and not resolved.startswith(base + os.sep):
        return None
    done = writes.status(resolved, commit_blocks.STATUS)
    if done.returncode != exit_codes.SUCCEEDED:
        return None
    digests: dict[str, str | None] = {}
    for path in commit_blocks.porcelain_paths(done.stdout):
        located = inside(checkout, path, writes.files)
        digests[path] = file_digest(located, writes.files) if located else None
    return digests


def target_checkout(command: str | None, *, writes: Writes) -> str | None:
    target = writes.changed(command)
    if not target:
        return None
    absolute = os.path.normcase(os.path.abspath(target))
    held = [checkout for checkout, _ in writes.checkouts(writes.workspace)]
    matched = [checkout for checkout in held if absolute == checkout or absolute.startswith(checkout + os.sep)]
    return max(matched, key=len) if matched else None


def evaluate(payload: dict[str, Any], *, writes: Writes | Adapters) -> tuple[str, messages.Text | None]:
    try:
        writes = built(writes, process_writes)
        given = payload.get(protocol.TOOL_INPUT)
        tool_input: dict[str, Any] = given if isinstance(given, dict) else {}
        command = tool_input.get(COMMAND)
        checkout = target_checkout(command if isinstance(command, str) else None, writes=writes)
        if checkout is None:
            return DEFER, None
        digests = dirty_digests(checkout, writes=writes)
        if digests is None:
            return DEFER, None
        path = before_path(payload.get(protocol.SESSION_ID), payload.get(protocol.TOOL_USE_ID), writes.root)
        writes.files.make_dirs(os.path.dirname(path))
        drop_stale_befores(os.path.dirname(path), writes=writes)
        writes.files.write_text(path, json.dumps({CHECKOUT: checkout, BEFORE: digests, AT: writes.now()}))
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
        checkout, before = str(taken[CHECKOUT]), dict(taken[BEFORE])
        after = dirty_digests(checkout, writes=writes) or {}
        written = sorted(
            relative for relative, digest in after.items() if relative not in before or before[relative] != digest
        )
        if written:
            entry = json.dumps({CHECKOUT: checkout, PATHS: written, AT: writes.now()})
            writes.files.append_text(
                journal_path(payload.get(protocol.SESSION_ID), writes.root), entry + text_lines.LINE_END
            )
    except Exception as hook_error:
        hook_errors.record_through(writes, hook_error)
    return None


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
