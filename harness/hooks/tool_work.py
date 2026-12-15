import re
from collections.abc import Iterable
from typing import Any

from harness.shared import artifact_db_calls, git_args, json_fields, plain_words, workspace_names
from harness.shared import claude_code_protocol as protocol

READ_ONLY_TOOLS = frozenset(
    (
        protocol.READ,
        protocol.GLOB,
        protocol.GREP,
        protocol.LIST_AGENTS,
        protocol.TOOL_SEARCH,
        protocol.WEB_FETCH,
        protocol.WEB_SEARCH,
    )
)
READ_ONLY_ARTIFACT_ACTIONS = frozenset(
    (
        protocol.READ_ACTION,
        protocol.ARTIFACT_LIST,
        protocol.ARTIFACT_GET,
        protocol.ARTIFACT_QUERY,
        protocol.OPEN_ACTION,
    )
)
ARTIFACT_TOOLS = (protocol.ARTIFACT, protocol.ARTIFACT_DATA)
WORK_FLAG = "work"
SHELL_TOOLS = (protocol.POWERSHELL, protocol.BASH)
CALL_OPERATOR = "&"
CMDLET_JOIN = "-"
READ_ONLY_VERBS = ("Get", "Test", "Measure", "Select", "Compare", "Resolve", "Format", "Out", "Where", "Sort", "Group")
READ_ONLY_COMMANDS = ("dir", "ls", "cat", "type", "pwd", "whoami", "hostname")
EXE_SUFFIX = ".exe"
GIT_DIRECTORY_OPTION = "-C"
READ_ONLY_GIT_VERBS = (
    "status",
    "log",
    "diff",
    "show",
    "rev-parse",
    "rev-list",
    "ls-files",
    "ls-remote",
    "fetch",
    "remote",
    "describe",
    "blame",
    "cat-file",
    "branch",
)
READ_ONLY_GIT_PHRASES = (("worktree", "list"), ("config", "--get"))
PWSH = "pwsh"
FILE_OPTION = "-File"
GATE_STATE_SCRIPTS = (("Join-GateQueue.ps1", "-Show"), ("GateSlot.ps1", "-Status"))
PYTHON = "python"
STATUS_SCRIPTS = ("gate_status_cli", "gate_status", "hook_status")


def phrase(words: Iterable[str]) -> str:
    return plain_words.WHITESPACE_RUN.join(re.escape(word) for word in words)


CALLED = r"^\s*(?:" + re.escape(CALL_OPERATOR) + r"\s*)?"
RE_READ_ONLY_CMDLET = re.compile(
    CALLED
    + r"(?:"
    + plain_words.either(READ_ONLY_VERBS)
    + re.escape(CMDLET_JOIN)
    + r"\w+|"
    + plain_words.either(READ_ONLY_COMMANDS)
    + r")\b",
    re.IGNORECASE,
)
RE_READ_ONLY_GIT = re.compile(
    CALLED
    + re.escape(git_args.GIT)
    + r"(?:"
    + re.escape(EXE_SUFFIX)
    + r")?\s+(?:"
    + re.escape(GIT_DIRECTORY_OPTION)
    + r"\s+(?:\"[^\"]*\"|'[^']*'|\S+)\s+)?(?:"
    + plain_words.either(READ_ONLY_GIT_VERBS)
    + r"|"
    + r"|".join(phrase(words) for words in READ_ONLY_GIT_PHRASES)
    + r")\b",
    re.IGNORECASE,
)
RE_READ_ONLY_SCRIPT = re.compile(
    r"^\s*(?:"
    + re.escape(PWSH)
    + r"(?:"
    + re.escape(EXE_SUFFIX)
    + r")?\s+"
    + re.escape(FILE_OPTION)
    + r"\s+[\"']?[^\"'\s]*(?:"
    + r"|".join(re.escape(script) + r"[\"']?\s+" + re.escape(option) for script, option in GATE_STATE_SCRIPTS)
    + r")\b|"
    + re.escape(PYTHON)
    + r"(?:"
    + re.escape(EXE_SUFFIX)
    + r")?\s+[\"']?[^\"'\s]*"
    + plain_words.either(STATUS_SCRIPTS)
    + re.escape(workspace_names.PYTHON_SUFFIX)
    + r"\b)",
    re.IGNORECASE,
)


def read_only_command(command: str) -> bool:
    return bool(
        RE_READ_ONLY_CMDLET.match(command) or RE_READ_ONLY_GIT.match(command) or RE_READ_ONLY_SCRIPT.match(command)
    )


def tool_use_is_work(block: dict[str, Any]) -> bool:
    block = artifact_db_calls.translated_part(block)
    name = block.get(protocol.TOOL_NAME_FIELD)
    arguments = json_fields.mapping(block, protocol.TOOL_INPUT_FIELD)
    if name in READ_ONLY_TOOLS:
        return False
    if name in ARTIFACT_TOOLS:
        action = str(arguments.get(protocol.ACTION) or protocol.PUBLISH_ACTION)
        return action.strip().lower() not in READ_ONLY_ARTIFACT_ACTIONS
    if name in SHELL_TOOLS:
        command = json_fields.text(arguments, protocol.COMMAND)
        return command is None or not read_only_command(command)
    return True


def call_is_work(tool_name: object, tool_input: dict[str, Any]) -> bool:
    return tool_use_is_work(
        {protocol.TYPE: protocol.TOOL_USE, protocol.TOOL_NAME_FIELD: tool_name, protocol.TOOL_INPUT_FIELD: tool_input}
    )
