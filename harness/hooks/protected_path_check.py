import contextlib
import itertools
import os
from collections.abc import Collection, Mapping
from typing import Protocol

from harness.hooks import master_session, recorded_questions
from harness.ports import PathProbes, RealPaths
from harness.shared import claude_code_protocol, claude_temp, messages, session_home, workspace_names
from harness.transcripts import handle, session

NEXT_PART = 1
LAST_PART = -1

PRE_COMMIT_CONFIG_YAML = ".pre-commit-config.yaml"
BASHRC = ".bashrc"
CLAUDE_JSON = ".claude.json"
NPMRC = ".npmrc"
GITCONFIG = ".gitconfig"
CONFIG = ".config"
DEVCONTAINER = ".devcontainer"
CARGO = ".cargo"
HUSKY = ".husky"
VSCODE = ".vscode"

DENY = "deny"
DEFER = "defer"
WRITE_TOOLS = (claude_code_protocol.WRITE, claude_code_protocol.EDIT, claude_code_protocol.NOTEBOOK_EDIT)
PROTECTED_FOLDERS = (
    claude_temp.CLAUDE_FOLDER,
    session_home.DOT_GIT,
    VSCODE,
    ".idea",
    HUSKY,
    CARGO,
    DEVCONTAINER,
    ".yarn",
    ".mvn",
)
PROTECTED_FOLDER_PAIRS = ((CONFIG, "git"),)
PROTECTED_FILES = (
    session_home.DOT_GIT,
    GITCONFIG,
    ".gitmodules",
    BASHRC,
    ".bash_profile",
    ".bash_login",
    ".bash_aliases",
    ".bash_logout",
    ".zshrc",
    ".zprofile",
    ".zshenv",
    ".zlogin",
    ".zlogout",
    ".profile",
    ".envrc",
    NPMRC,
    ".yarnrc",
    ".yarnrc.yml",
    ".pnp.cjs",
    ".pnp.loader.mjs",
    ".pnpmfile.cjs",
    "bunfig.toml",
    ".bunfig.toml",
    ".bazelrc",
    ".bazelversion",
    ".bazeliskrc",
    PRE_COMMIT_CONFIG_YAML,
    "lefthook.yml",
    "lefthook.yaml",
    ".lefthook.yml",
    ".lefthook.yaml",
    "gradle-wrapper.properties",
    "maven-wrapper.properties",
    ".devcontainer.json",
    ".ripgreprc",
    "pyrightconfig.json",
    claude_code_protocol.MCP_JSON,
    CLAUDE_JSON,
)
PAIR_JOIN = "\\"

SCRIPT_ROUTE_FOLDERS = (claude_temp.CLAUDE_FOLDER,)

REASON = messages.Message(
    "protected_path_check.REASON",
    "Blocked: {path} is inside a {folder} folder, where Claude Code asks for approval on every file-tool write "
    "whatever settings.json allows, and nobody answers the master session's prompts, so this call would wait for "
    'good. Write the file from a script run through PowerShell (python "<script>" with the script in your '
    "scratchpad), which the allow rules approve, or leave the write out.",
)

CODE_FOLDER_REASON = messages.Message(
    "protected_path_check.CODE_FOLDER_REASON",
    "Blocked: {path} is a protected path ({folder}), where Claude Code asks for approval on every file-tool write "
    "whatever settings.json allows, because a file there can run as code or change how a tool runs later (git and "
    "husky hooks, shell and package-manager startup files, editor tasks). Nobody answers the master session's "
    "prompts, and no other route may stand in for that approval: leave the write out, and name it in your report "
    "as work for a session the operator attends.",
)


OPERATOR_RECORDS = (recorded_questions.RECORDS_FOLDER, recorded_questions.OPERATOR_FOLDER)
OPERATOR_RECORD_REASON = messages.Message(
    "protected_path_check.OPERATOR_RECORD_REASON",
    "Blocked: {path} holds what the operator answered and asked. Only the sync service writes it, and an answer "
    "without the operator's signature counts for nothing. Read it with session_record_cli.py answers, and park "
    "what you need decided with session_record_cli.py park.",
)


class SpellingFiles(RealPaths, PathProbes, Protocol): ...


def spellings(path: str, *, files: SpellingFiles) -> set[str]:
    absolute = os.path.abspath(path)
    forms = {absolute, claude_temp.long_path_with(absolute, files)}
    with contextlib.suppress(OSError, ValueError):
        forms.add(files.real_path(absolute))
    return forms


def parts_of(form: str) -> list[str]:
    return [part for part in os.path.normcase(form).replace("/", "\\").split("\\") if part]


def own_memory_folders(transcript: handle.Session, *, files: SpellingFiles) -> list[list[str]]:
    if not transcript:
        return []
    return [parts_of(form) for form in spellings(session.memory_folder(transcript), files=files)]


def excepted(parts: list[str], index: int, memory_folders: Collection[list[str]]) -> bool:
    if index + NEXT_PART < len(parts[:LAST_PART]) and parts[index + NEXT_PART] == session_home.WORKTREES:
        return True
    if parts[LAST_PART].endswith(workspace_names.MARKDOWN_SUFFIX):
        folder = parts[:LAST_PART]
        return any(folder == memory for memory in memory_folders)
    return False


def protected_name(form: str, memory_folders: Collection[list[str]]) -> str | None:
    parts = parts_of(form)
    if not parts:
        return None
    for index, part in enumerate(parts[:LAST_PART]):
        if part in PROTECTED_FOLDERS:
            if part == claude_temp.CLAUDE_FOLDER and excepted(parts, index, memory_folders):
                continue
            return part
        for pair in PROTECTED_FOLDER_PAIRS:
            if index + len(pair) < len(parts) and tuple(parts[index : index + len(pair)]) == pair:
                return PAIR_JOIN.join(pair)
    if parts[LAST_PART] in PROTECTED_FILES:
        return parts[LAST_PART]
    return None


def protected_folder(path: str, transcript: handle.Session, *, files: SpellingFiles) -> str | None:
    memory_folders = own_memory_folders(transcript, files=files)
    for form in spellings(path, files=files):
        name = protected_name(form, memory_folders)
        if name:
            return name
    return None


def holds_the_operators_words(path: str, *, files: SpellingFiles) -> bool:
    try:
        forms = spellings(path, files=files)
    except TypeError, ValueError:
        return False
    return any(OPERATOR_RECORDS in itertools.pairwise(parts_of(form)) for form in forms)


def evaluate(
    tool_name: object,
    tool_input: object,
    environ: Mapping[str, str],
    *,
    transcript: handle.Session,
    files: SpellingFiles,
) -> tuple[str, messages.Text | None]:
    if tool_name not in WRITE_TOOLS or not isinstance(tool_input, dict):
        return DEFER, None
    target = tool_input.get(claude_code_protocol.FILE_PATH) or tool_input.get(claude_code_protocol.NOTEBOOK_PATH)
    if not isinstance(target, str) or not target.strip():
        return DEFER, None
    if holds_the_operators_words(target, files=files):
        return DENY, messages.text(OPERATOR_RECORD_REASON, path=target)
    if not master_session.runs_as(master_session.MASTER_SESSION_VARIABLE, environ):
        return DEFER, None
    try:
        folder = protected_folder(target, transcript, files=files)
    except TypeError, ValueError:
        return DEFER, None
    if not folder:
        return DEFER, None
    reason = REASON if folder in SCRIPT_ROUTE_FOLDERS else CODE_FOLDER_REASON
    return DENY, messages.text(reason, path=target, folder=folder)
