import re
from typing import Any

from harness.shared import claude_code_protocol as protocol
from harness.shared import deferred_pattern, git_args, json_fields, plain_words, workspace_names

READ_ONLY_TOOLS = frozenset(
    (
        protocol.READ,
        protocol.GLOB,
        protocol.GREP,
        protocol.LIST_AGENTS,
        protocol.TOOL_SEARCH,
        protocol.WEB_FETCH,
        protocol.WEB_SEARCH,
        *protocol.DB_READ_TOOLS,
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
ACTION_TOOLS = (protocol.ARTIFACT, protocol.ARTIFACT_DATA)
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
SESSION_RECORD_SCRIPT = "session_record_cli.py"


CALLED = r"^\s*(?:" + re.escape(CALL_OPERATOR) + r"\s*)?"
RE_READ_ONLY_CMDLET = deferred_pattern.deferred(
    CALLED
    + r"(?:"
    + plain_words.either(READ_ONLY_VERBS)
    + re.escape(CMDLET_JOIN)
    + r"\w+|"
    + plain_words.either(READ_ONLY_COMMANDS)
    + r")\b",
    re.IGNORECASE,
)
RE_READ_ONLY_GIT = deferred_pattern.deferred(
    CALLED
    + re.escape(git_args.GIT)
    + r"(?:"
    + re.escape(EXE_SUFFIX)
    + r")?\s+(?:"
    + re.escape(GIT_DIRECTORY_OPTION)
    + r"\s+(?:\"[^\"]*\"|'[^']*'|\S+)\s+)?(?:"
    + plain_words.either(READ_ONLY_GIT_VERBS)
    + r"|"
    + plain_words.ALTERNATIVE.join(plain_words.phrase_pattern(words) for words in READ_ONLY_GIT_PHRASES)
    + r")\b",
    re.IGNORECASE,
)
RE_READ_ONLY_SCRIPT = deferred_pattern.deferred(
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
RE_RECORD_COMMAND = deferred_pattern.deferred(
    r"^\s*"
    + re.escape(PYTHON)
    + r"(?:"
    + re.escape(EXE_SUFFIX)
    + r")?\s+[\"']?(?:[^\"'\s]*[\\/])?"
    + re.escape(SESSION_RECORD_SCRIPT)
    + r"[\"']?(?:\s|$)",
    re.IGNORECASE,
)


def read_only_command(command: str) -> bool:
    return bool(
        RE_READ_ONLY_CMDLET.match(command) or RE_READ_ONLY_GIT.match(command) or RE_READ_ONLY_SCRIPT.match(command)
    )


def keeps_the_record(tool_name: object, tool_input: dict[str, Any]) -> bool:
    command = json_fields.text(tool_input, protocol.COMMAND) if tool_name in SHELL_TOOLS else None
    return command is not None and bool(RE_RECORD_COMMAND.match(command))


def call_is_work(tool_name: object, tool_input: dict[str, Any]) -> bool:
    if tool_name in READ_ONLY_TOOLS:
        return False
    if tool_name in ACTION_TOOLS:
        action = str(tool_input.get(protocol.ACTION) or protocol.PUBLISH_ACTION)
        return action.strip().lower() not in READ_ONLY_ARTIFACT_ACTIONS
    if tool_name in SHELL_TOOLS:
        command = json_fields.text(tool_input, protocol.COMMAND)
        return command is None or not read_only_command(command)
    return True
