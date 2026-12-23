import dataclasses
import os
import re
from collections.abc import Callable
from typing import Any

from harness.shared import (
    claude_code_protocol,
    json_fields,
    plain_words,
    tool_work,
    utc_marks,
    workspace_names,
)
from harness.shared.adapter_set import Adapters
from harness.transcripts import handle, session

DOTNET_GROUP = "dotnet"
BEFORE_GROUP = "before"
AFTER_GROUP = "after"

GATES = "gates"
RESULTS = "results"
FINISHED = "finished"
STOPPED = "stopped"
EDITS = "edits"
HISTORY = "history"
GATE_ID = "gateId"
LAUNCHED_AT = "launchedAt"
GATE_COMMAND = "gateCommand"
AGENT_COMMAND = "{tool}: {description}"

DOTNET = "dotnet"
NPM = "npm"
RUFF = "ruff"
JB = "jb"
EXE_SUFFIX = ".exe"
BUILD_WORD = "build"
CHECK_WORD = "check"
FORMAT_WORD = "format"
CLEANUP_WORD = "cleanupcode"
RUN_WORD = "run"
RUN_SCRIPT_SUFFIX = "-script"
PREFIX_OPTION = "--prefix"
FIX_OPTION = "--fix"
SELECT_OPTION = "--select"
TARGET_OPTIONS = ("-t", "-target", "--target")
FORMAT_REPORT_OPTIONS = ("--check", "--diff")
FIX_REPORT_OPTIONS = (
    "--diff",
    "--no-fix",
    "--unsafe-fixes",
    "--extend-select",
    "--statistics",
    "--exit-non-zero-on-fix",
)
IMPORT_SORT_RULE = "I"
UNUSED_IMPORT_RULE = "F401"
RULE_SEPARATOR = ","


DOTNET_PATH = r'"[^"]+"|[^\s"-][^\s"]*'
PREFIX_PATH = r'"[^"]+"|[^\s"]+'
OPTION_VALUE = r'(?:[=\s](?!-)(?:"[^"]*"|[^\s"-][^\s"]*))?'
NOT_A_TARGET = "(?!" + "|".join(re.escape(option) + r"\b" for option in TARGET_OPTIONS) + ")"
PREFIX = re.escape(PREFIX_OPTION) + r"\s+"
RE_PLAIN_BUILD = re.compile(
    r"^\s*(?:"
    + plain_words.phrase_pattern((DOTNET, BUILD_WORD))
    + r"\s+(?P<dotnet>"
    + DOTNET_PATH
    + r")(?:\s+"
    + NOT_A_TARGET
    + r"-{1,2}[\w:.-]+"
    + OPTION_VALUE
    + r")*|"
    + re.escape(NPM)
    + r"\s+(?:"
    + PREFIX
    + r"(?P<before>"
    + PREFIX_PATH
    + r")\s+)?"
    + re.escape(RUN_WORD)
    + "(?:"
    + re.escape(RUN_SCRIPT_SUFFIX)
    + r")?\s+"
    + re.escape(BUILD_WORD)
    + r"(?:\s+"
    + PREFIX
    + r"(?P<after>"
    + PREFIX_PATH
    + r"))?)\s*$",
    re.IGNORECASE,
)
REST_OF_LINE = r"[^\r\n]*"
LATER = REST_OF_LINE + r"\s"
FIXED_RULE = "(?:" + re.escape(IMPORT_SORT_RULE) + r"\d*|" + re.escape(UNUSED_IMPORT_RULE) + ")"
CLEANUP_COMMAND = r"\b" + re.escape(JB) + "(?:" + re.escape(EXE_SUFFIX) + r")?\s+" + re.escape(CLEANUP_WORD) + r"\b"
FORMAT_COMMAND = (
    r"\b"
    + plain_words.phrase_pattern((RUFF, FORMAT_WORD))
    + r"\b(?!"
    + LATER
    + plain_words.either(FORMAT_REPORT_OPTIONS)
    + r"\b)"
    + REST_OF_LINE
)
IMPORT_FIX_COMMAND = (
    r"\b"
    + plain_words.phrase_pattern((RUFF, CHECK_WORD))
    + r"\b(?="
    + LATER
    + re.escape(FIX_OPTION)
    + r"\b)(?="
    + LATER
    + re.escape(SELECT_OPTION)
    + r"[=\s]+"
    + FIXED_RULE
    + "(?:"
    + re.escape(RULE_SEPARATOR)
    + FIXED_RULE
    + r")*(?:\s|$))(?!"
    + LATER
    + plain_words.either(FIX_REPORT_OPTIONS)
    + r"\b)(?!"
    + LATER
    + re.escape(SELECT_OPTION)
    + r"\b"
    + LATER
    + re.escape(SELECT_OPTION)
    + r"\b)"
    + REST_OF_LINE
)
COMMAND_ALTERNATION = "|"
RE_EDITING_COMMAND = re.compile(
    COMMAND_ALTERNATION.join((CLEANUP_COMMAND, FORMAT_COMMAND, IMPORT_FIX_COMMAND)), re.IGNORECASE
)
RE_FORMAT_COMMAND = re.compile(FORMAT_COMMAND, re.IGNORECASE)
RE_IMPORT_FIX_COMMAND = re.compile(IMPORT_FIX_COMMAND, re.IGNORECASE)
RE_ABSOLUTE_ARGUMENT = re.compile(r'"([A-Za-z]:[\\/][^"]+)"|(?<!\S)([A-Za-z]:[\\/][^\s"]+)')

EDIT_TOOLS = {
    claude_code_protocol.EDIT,
    claude_code_protocol.WRITE,
    claude_code_protocol.NOTEBOOK_EDIT,
    claude_code_protocol.MULTI_EDIT,
}
AGENT_TOOLS = {claude_code_protocol.AGENT, claude_code_protocol.TASK}
SCAN_TOOLS = (
    claude_code_protocol.TASK_STOP,
    *sorted(EDIT_TOOLS),
    *sorted(tool_work.SHELL_TOOLS),
    *sorted(AGENT_TOOLS),
)

type Judge = Callable[[str], object]


@dataclasses.dataclass(frozen=True)
class Judges:
    gate: Judge
    history: Judge
    gate_name: str
    history_name: str


def plain_build_target(command: str | None) -> str | None:
    match = RE_PLAIN_BUILD.match(command) if isinstance(command, str) else None
    if match is None:
        return None
    path = match.group(DOTNET_GROUP) or match.group(BEFORE_GROUP) or match.group(AFTER_GROUP)
    return os.path.abspath(path.strip(plain_words.DOUBLE_QUOTE)) if path else None


def is_editing_command(command: str) -> bool:
    return bool(RE_EDITING_COMMAND.search(command))


def ruff_run_kind(command: str) -> str | None:
    if RE_FORMAT_COMMAND.search(command):
        return FORMAT_WORD
    if RE_IMPORT_FIX_COMMAND.search(command):
        return CHECK_WORD
    return None


def empty_scan() -> dict[str, Any]:
    return {GATES: {}, RESULTS: {}, FINISHED: [], STOPPED: [], EDITS: []}


def stamp_of(call: session.ToolCall) -> str | None:
    return utc_marks.record_stamp(call.at) if call.at is not None else None


type Launches = dict[str, tuple[session.ToolCall, str]]


def note_launch(launches: Launches, call: session.ToolCall, command: str) -> None:
    if call.result is None or not call.result.hook_refused:
        launches[call.id] = (call, command)


def keep_call(scan: dict[str, Any], call: session.ToolCall, command: str, history: bool) -> None:
    scan[GATES][call.id] = {
        GATE_ID: call.id,
        LAUNCHED_AT: stamp_of(call),
        GATE_COMMAND: command,
        HISTORY: history,
    }
    if call.result is not None:
        scan[RESULTS][call.id] = [call.result.launched, call.result.output_file]


def record_edit(scan: dict[str, Any], timestamp: str | None, target: str | None) -> None:
    scan[EDITS] = [[at, edited] for at, edited in scan[EDITS] if edited != target] + [[timestamp, target]]


def editing_targets(command: str) -> list[str | None]:
    paths: list[str | None] = [quoted or bare for quoted, bare in RE_ABSOLUTE_ARGUMENT.findall(command)]
    return paths or [None]


def absorb_stop(scan: dict[str, Any], call: session.ToolCall) -> None:
    stopped = json_fields.text(call.input, claude_code_protocol.TASK_ID)
    if stopped is not None and call.result is not None and not call.result.is_error:
        scan[STOPPED].append(stopped)


def absorb_edit(scan: dict[str, Any], call: session.ToolCall) -> None:
    target = json_fields.text(call.input, claude_code_protocol.FILE_PATH) or json_fields.text(
        call.input, claude_code_protocol.NOTEBOOK_PATH
    )
    if target is not None and not target.lower().endswith(workspace_names.MARKDOWN_SUFFIX):
        record_edit(scan, stamp_of(call), target)


def absorb_shell(scan: dict[str, Any], call: session.ToolCall, launches: Launches) -> None:
    command = json_fields.text(call.input, claude_code_protocol.COMMAND)
    if command is None:
        return
    if not is_editing_command(command):
        note_launch(launches, call, command)
        return
    for target in editing_targets(command):
        record_edit(scan, stamp_of(call), target)


def absorb_agent(call: session.ToolCall, launches: Launches) -> None:
    if not call.input.get(claude_code_protocol.RUN_IN_BACKGROUND):
        return
    description = json_fields.text(call.input, claude_code_protocol.DESCRIPTION)
    command = (
        AGENT_COMMAND.format(tool=claude_code_protocol.AGENT, description=description)
        if description
        else claude_code_protocol.AGENT
    )
    note_launch(launches, call, command)


def absorb_call(scan: dict[str, Any], call: session.ToolCall, launches: Launches) -> None:
    if call.name == claude_code_protocol.TASK_STOP:
        absorb_stop(scan, call)
    elif call.name in EDIT_TOOLS:
        absorb_edit(scan, call)
    elif call.name in tool_work.SHELL_TOOLS:
        absorb_shell(scan, call, launches)
    elif call.name in AGENT_TOOLS:
        absorb_agent(call, launches)


def gate_scan(
    transcript: handle.Session, judges: Judges, *, transcripts: Adapters
) -> dict[str, Any] | session.Unavailable:
    calls = session.tool_calls(transcript, SCAN_TOOLS, transcripts=transcripts)
    if isinstance(calls, session.Unavailable):
        return calls
    finished = session.notified_tasks(transcript, transcripts=transcripts)
    if isinstance(finished, session.Unavailable):
        return finished
    scan = empty_scan()
    scan[FINISHED] = list(finished)
    launches: Launches = {}
    for call in calls:
        absorb_call(scan, call, launches)
    commands = {call_id: command for call_id, (_, command) in launches.items()}
    gated = session.judged_calls(transcript, judges.gate_name, commands, judges.gate, transcripts=transcripts)
    if isinstance(gated, session.Unavailable):
        return gated
    kept = {call_id: command for call_id, command in commands.items() if gated[call_id]}
    history = session.judged_calls(transcript, judges.history_name, kept, judges.history, transcripts=transcripts)
    if isinstance(history, session.Unavailable):
        return history
    for call_id in kept:
        call, command = launches[call_id]
        keep_call(scan, call, command, history[call_id])
    return scan
