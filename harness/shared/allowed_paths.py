import os
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from harness.ports import RealPaths
from harness.shared import claude_code_protocol, claude_temp, session_home
from harness.shared.adapter_set import Adapters

SOURCE = "source"
OUTSIDE = "path {path!r} is outside every folder a command may open"
SEPARATORS = "\\/"


@dataclass(frozen=True)
class StateRoots:
    scratch: str
    account: str
    gates: str


def candidate_roots(home: str, workspace: str, environ: Mapping[str, str], state: StateRoots) -> list[str]:
    folders = [
        workspace,
        os.path.join(home, SOURCE, session_home.WORKTREES),
        os.path.join(home, claude_temp.CLAUDE_FOLDER),
        environ.get(claude_code_protocol.CONFIG_DIR_ENV),
        state.scratch,
        state.account,
        state.gates,
    ]
    return [folder for folder in folders if folder]


def same_folder(path: str, root: str) -> bool:
    return path.rstrip(SEPARATORS) == root.rstrip(SEPARATORS)


def beneath(path: str, root: str) -> bool:
    return not same_folder(path, root) and path.startswith(root.rstrip(SEPARATORS) + os.sep)


def within(path: str, root: str) -> bool:
    return same_folder(path, root) or beneath(path, root)


def confined_in(path: str, allowed: Iterable[str], files: RealPaths) -> str:
    resolved = files.real_path(path)
    if any(within(resolved, files.real_path(folder)) for folder in allowed):
        return resolved
    raise ValueError(OUTSIDE.format(path=path))


def payload_path_in(value: object, allowed: Iterable[str], files: RealPaths) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return confined_in(value, allowed, files)
    except ValueError:
        return None


def roots_of(adapters: Adapters) -> list[str]:
    environ = adapters.environ
    state = StateRoots(
        claude_temp.scratch_root_of(adapters),
        claude_temp.account_root_of(adapters),
        claude_temp.gate_slot_root_of(adapters),
    )
    return candidate_roots(claude_temp.home_in(environ), session_home.workspace_root(environ), environ, state)


def payload_path_of(value: object, adapters: Adapters) -> str | None:
    if not isinstance(value, str) or not value:
        return None
    return payload_path_in(value, roots_of(adapters), adapters.files)
