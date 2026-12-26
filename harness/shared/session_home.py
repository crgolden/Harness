import os
import re
from collections.abc import Mapping

from harness.ports import FirstLines, FolderListing, PathChecks
from harness.shared import claude_temp, deferred_pattern, env_names, workspace_names
from harness.shared.adapter_set import Adapters

WORKTREE_DEPTH = 3
WORKTREES_PART = -3
SESSION_PART = -2
WORKSPACE_UNKNOWN = "set {variable} to the workspace folder"
HEX_RUN = r"[0-9a-f]{{{count}}}"
NAME_BEFORE = r"(?<![\w.-])"
NAME_AFTER = r"(?!\w)"
BEFORE_FILE_NAME = -1
ONE_PART = 1

WORKSPACE_VARIABLE = "HARNESS_WORKSPACE"
JSON_SUFFIX = ".json"
QUESTION_SUFFIX = ".question" + JSON_SUFFIX
WORKTREES = "worktrees"
WORKSPACE = "workspace"
DOC = "doc"
DOT_GIT = ".git"
GITDIR = "gitdir:"

PARKING_LOT_NAME = "parking-lot"
RE_SESSION_ID = deferred_pattern.deferred(
    lambda: re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
)


def own_worktree(checkout: str, session_id: str | None) -> bool:
    if not session_id:
        return False
    parts = os.path.normcase(os.path.normpath(checkout)).split(os.sep)
    return (
        len(parts) >= WORKTREE_DEPTH
        and parts[WORKTREES_PART] == WORKTREES
        and parts[SESSION_PART] == os.path.normcase(session_id)
    )


def worktrees_in(environ: Mapping[str, str]) -> str:
    return os.path.join(claude_temp.home_in(environ), workspace_names.SOURCE_FOLDER, WORKTREES)


def parking_root(root: str) -> str:
    return os.path.join(root, PARKING_LOT_NAME)


def parking_dir(root: str, session_id: str) -> str:
    return os.path.join(parking_root(root), str(session_id))


def parking_dirs(session_id: str, *, adapters: Adapters) -> list[str]:
    return [parking_dir(claude_temp.account_root_of(adapters), session_id)]


def parking_dirs_under(root: str, files: FolderListing) -> list[str]:
    folder = parking_root(root)
    try:
        names = files.list_dir(folder)
    except FileNotFoundError:
        return []
    return [path for path in (os.path.join(folder, name) for name in sorted(names)) if files.is_dir(path)]


def all_parking_dirs(*, adapters: Adapters) -> list[str]:
    return parking_dirs_under(claude_temp.account_root_of(adapters), adapters.files)


def work_products_dir(root: str) -> str:
    return os.path.join(root, claude_temp.WORK_PRODUCTS)


def declaration_path(session_id: str, *, adapters: Adapters) -> str:
    return os.path.join(work_products_dir(claude_temp.account_root_of(adapters)), str(session_id) + JSON_SUFFIX)


def main_checkout_with(checkout: str, files: FirstLines) -> str:
    try:
        line = files.read_first_line(os.path.join(checkout, DOT_GIT)).strip()
    except OSError:
        return checkout
    if not line.startswith(GITDIR):
        return checkout
    gitdir = os.path.normpath(os.path.join(checkout, line[len(GITDIR) :].strip()))
    if os.path.basename(os.path.dirname(gitdir)).lower() != WORKTREES:
        return checkout
    return os.path.dirname(os.path.dirname(os.path.dirname(gitdir)))


class WorkspaceUnknown(LookupError): ...


def workspace_root(environ: Mapping[str, str]) -> str:
    project = environ.get(env_names.CLAUDE_PROJECT_DIR) or os.curdir
    found = environ.get(WORKSPACE_VARIABLE) or environ.get(env_names.CLAUDE_PROJECT_DIR)
    if not found:
        raise WorkspaceUnknown(WORKSPACE_UNKNOWN.format(variable=WORKSPACE_VARIABLE))
    return os.path.abspath(os.path.join(project, found))


def session_name_prefix(workspace: str) -> str:
    return os.path.basename(os.path.normpath(workspace))


NAME_JOIN = "-"
NAME_SUFFIX_LENGTH = 2


def session_name_pattern(workspace: str) -> re.Pattern[str]:
    prefix = re.escape(session_name_prefix(workspace))
    suffix = HEX_RUN.format(count=NAME_SUFFIX_LENGTH)
    return re.compile(NAME_BEFORE + prefix + re.escape(NAME_JOIN) + suffix + NAME_AFTER, re.IGNORECASE)


def session_name_pattern_in(environ: Mapping[str, str]) -> re.Pattern[str]:
    return session_name_pattern(workspace_root(environ))


def relative_parts(relative: str) -> list[str]:
    return relative.replace(BACKSLASH, SLASH).strip(SLASH).split(SLASH)


def unsafe(parts: list[str]) -> bool:
    return any(not part or part in UNSAFE_PARTS for part in parts)


def workspace_path(relative: str, workspace: str) -> str | None:
    parts = relative_parts(relative)
    if unsafe(parts):
        return None
    return os.path.join(workspace, *parts)


def configured_folder(value: str | None) -> str | None:
    parts = relative_parts(value.strip()) if value else []
    if not parts or unsafe(parts):
        return None
    return SLASH.join(parts)


def docs_folder_in(environ: Mapping[str, str]) -> str | None:
    return configured_folder(environ.get(env_names.HARNESS_DOCS_FOLDER))


def guide_folder_in(environ: Mapping[str, str]) -> str | None:
    template = environ.get(env_names.HARNESS_REPO_GUIDE)
    return configured_folder(SLASH.join(relative_parts(template)[:BEFORE_FILE_NAME])) if template else None


NOT_A_WORKSPACE_DOC = "not a workspace doc: {relative!r}"


def workspace_doc(
    relative: str,
    workspace: str,
    must_exist: bool = True,
    files: PathChecks | None = None,
    docs_folder: str | None = None,
) -> str | None:
    parts = relative_parts(relative)
    folder = relative_parts(docs_folder) if docs_folder else []
    in_folder = bool(folder) and parts[: len(folder)] == folder
    top_doc = len(parts) == ONE_PART and next(iter(parts)) in WORKSPACE_DOCS
    if not (in_folder or top_doc) or unsafe(parts):
        raise ValueError(NOT_A_WORKSPACE_DOC.format(relative=relative))
    path = os.path.join(workspace, *parts)
    if not must_exist:
        return path
    if files is None:
        raise TypeError(EXISTENCE_NEEDS_FILES)
    return path if files.exists(path) else None


WORKSPACE_DOCS = (workspace_names.AGENTS_MD, workspace_names.CLAUDE_MD)
SLASH = "/"
BACKSLASH = "\\"
UNSAFE_PARTS = (os.curdir, os.pardir)
EXISTENCE_NEEDS_FILES = "a workspace doc that must exist is checked through the files port it is handed"
