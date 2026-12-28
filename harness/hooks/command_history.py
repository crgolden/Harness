import dataclasses
import os
import re
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any

from harness.shared import (
    claude_code_protocol,
    deferred_pattern,
    json_fields,
    judge_names,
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
RE_PLAIN_BUILD = deferred_pattern.deferred(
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
RE_EDITING_COMMAND = deferred_pattern.deferred(
    COMMAND_ALTERNATION.join((CLEANUP_COMMAND, FORMAT_COMMAND, IMPORT_FIX_COMMAND)), re.IGNORECASE
)
RE_FORMAT_COMMAND = deferred_pattern.deferred(FORMAT_COMMAND, re.IGNORECASE)
RE_IMPORT_FIX_COMMAND = deferred_pattern.deferred(IMPORT_FIX_COMMAND, re.IGNORECASE)
RE_ABSOLUTE_ARGUMENT = deferred_pattern.deferred(r'"([A-Za-z]:[\\/][^"]+)"|(?<!\S)([A-Za-z]:[\\/][^\s"]+)')

EDIT_TOOLS = {
    claude_code_protocol.EDIT,
    claude_code_protocol.WRITE,
    claude_code_protocol.NOTEBOOK_EDIT,
    claude_code_protocol.MULTI_EDIT,
}
AGENT_TOOLS = {claude_code_protocol.AGENT, claude_code_protocol.TASK}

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
    return {GATES: {}, RESULTS: {}, FINISHED: [], STOPPED: []}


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


def editing_targets(command: str) -> list[str | None]:
    paths: list[str | None] = [quoted or bare for quoted, bare in RE_ABSOLUTE_ARGUMENT.findall(command)]
    return paths or [None]


def agent_command(call: session.ToolCall) -> str | None:
    if not call.input.get(claude_code_protocol.RUN_IN_BACKGROUND):
        return None
    description = json_fields.text(call.input, claude_code_protocol.DESCRIPTION)
    return (
        AGENT_COMMAND.format(tool=claude_code_protocol.AGENT, description=description)
        if description
        else claude_code_protocol.AGENT
    )


def launch_command(call: session.ToolCall) -> str | None:
    if call.name in AGENT_TOOLS:
        return agent_command(call)
    command = json_fields.text(call.input, claude_code_protocol.COMMAND)
    return None if command is None or is_editing_command(command) else command


def absorb_launch(call: session.ToolCall, launches: Launches) -> None:
    command = launch_command(call)
    if command is not None:
        note_launch(launches, call, command)


LAUNCH_TOOLS = (*sorted(tool_work.SHELL_TOOLS), *sorted(AGENT_TOOLS))


def gated_commands(
    transcript: handle.Session, judges: Judges, launches: Launches, transcripts: Adapters
) -> dict[str, str] | session.Unavailable:
    commands = {call_id: command for call_id, (_, command) in launches.items()}
    gated = session.judged_calls(transcript, judges.gate_name, commands, judges.gate, transcripts=transcripts)
    if isinstance(gated, session.Unavailable):
        return gated
    return {call_id: command for call_id, command in commands.items() if gated[call_id]}


def history_launch(call: session.ToolCall) -> str | None:
    if call.result is not None and call.result.hook_refused:
        return None
    return launch_command(call)


@dataclasses.dataclass(frozen=True)
class HistoryAsk:
    checkout_of: session.CheckoutOf
    probe: Judge
    checkout: str | None
    before: float | None


def history_judging(judges: Judges, ask: HistoryAsk) -> session.HistoryJudging:
    rules = (judges.history_name, judge_names.judge_name(ask.checkout_of), judge_names.judge_name(ask.probe))
    return session.HistoryJudging(
        LAUNCH_TOOLS,
        history_launch,
        judges.gate_name,
        judges.gate,
        plain_words.SPACE.join(rules),
        judges.history,
        ask.checkout_of,
        ask.probe,
    )


def gate_launch(
    transcript: handle.Session, found: session.HistoryGate, transcripts: Adapters
) -> session.OpenTask | session.Unavailable | None:
    task = found.call.result.launched if found.call.result is not None else None
    return None if task is None else session.task_launch(transcript, task, LAUNCH_TOOLS, transcripts=transcripts)


def keep_ending(scan: dict[str, Any], launched: session.OpenTask) -> None:
    if launched.ended:
        scan[FINISHED].append(launched.task)
    if launched.stopped:
        scan[STOPPED].append(launched.task)


def history_scan(
    transcript: handle.Session, judges: Judges, ask: HistoryAsk, *, transcripts: Adapters
) -> dict[str, Any] | session.Unavailable:
    judging = history_judging(judges, ask)
    before = None if ask.before is None else datetime.fromtimestamp(ask.before, UTC)
    walked = session.newest_history_gates(
        transcript, judging, session.HistoryAsk(ask.checkout, before), transcripts=transcripts
    )
    if isinstance(walked, session.Unavailable):
        return walked
    scan = empty_scan()
    for found in walked:
        keep_call(scan, found.call, found.command, True)
        launched = gate_launch(transcript, found, transcripts)
        if isinstance(launched, session.Unavailable):
            return launched
        if launched is not None:
            keep_ending(scan, launched)
    return scan


def keep_judged(
    transcript: handle.Session,
    judges: Judges,
    ask: HistoryAsk,
    edits: Iterable[session.EditJudging],
    *,
    transcripts: Adapters,
) -> None:
    session.keep_history(transcript, history_judging(judges, ask), transcripts=transcripts)
    for judging in edits:
        session.keep_edits(transcript, judging, transcripts=transcripts)


def shell_edit_targets(call: session.ToolCall) -> list[str | None] | None:
    command = json_fields.text(call.input, claude_code_protocol.COMMAND)
    return editing_targets(command) if command is not None and is_editing_command(command) else None


EDIT_JUDGING = session.EditJudging(
    tuple(sorted(EDIT_TOOLS)),
    tuple(sorted(tool_work.SHELL_TOOLS)),
    shell_edit_targets,
    judge_names.judge_name(shell_edit_targets),
)


type Edit = tuple[float, str | None]


def kept_edits(found: list[session.FileEdit]) -> list[Edit]:
    return [
        (edit.at.timestamp(), edit.target)
        for edit in found
        if edit.at is not None
        and (edit.shell or edit.target is None or not edit.target.lower().endswith(workspace_names.MARKDOWN_SUFFIX))
    ]


def edits_named(transcript: handle.Session, path: str, *, transcripts: Adapters) -> list[Edit] | session.Unavailable:
    found = session.edits_named(transcript, path, EDIT_JUDGING, transcripts=transcripts)
    return found if isinstance(found, session.Unavailable) else kept_edits(found)


def edits_since(transcript: handle.Session, since: float, *, transcripts: Adapters) -> list[Edit] | session.Unavailable:
    moment = datetime.fromtimestamp(since, UTC)
    found = session.edits_since(transcript, moment, EDIT_JUDGING, transcripts=transcripts)
    if isinstance(found, session.Unavailable):
        return found
    return [edit for edit in kept_edits(found) if edit[0] > since]


def task_gate_scan(
    transcript: handle.Session, task: str, judges: Judges, *, transcripts: Adapters
) -> dict[str, Any] | session.Unavailable:
    found = session.task_launch(transcript, task, LAUNCH_TOOLS, transcripts=transcripts)
    if isinstance(found, session.Unavailable):
        return found
    scan = empty_scan()
    if found is None or found.call is None:
        return scan
    launches: Launches = {}
    absorb_launch(found.call, launches)
    kept = gated_commands(transcript, judges, launches, transcripts)
    if isinstance(kept, session.Unavailable):
        return kept
    for call_id, command in kept.items():
        keep_call(scan, launches[call_id][0], command, False)
    scan[FINISHED] = [task] if found.ended else []
    scan[STOPPED] = [task] if found.stopped else []
    return scan


def known_launches(
    transcript: handle.Session, ids: set[str], *, transcripts: Adapters
) -> set[str] | session.Unavailable:
    return session.known_uses(transcript, ids, transcripts=transcripts)


def open_gate_scan(
    transcript: handle.Session, judges: Judges, alone: bool = False, *, transcripts: Adapters
) -> dict[str, Any] | session.Unavailable:
    found = session.open_launches(transcript, LAUNCH_TOOLS, transcripts=transcripts, alone=alone)
    if isinstance(found, session.Unavailable):
        return found
    scan = empty_scan()
    for owner, launched in found.items():
        launches: Launches = {}
        calls = [*launched.pending, *(task.call for task in launched.running if task.call is not None)]
        for call in calls:
            absorb_launch(call, launches)
        kept = gated_commands(owner, judges, launches, transcripts)
        if isinstance(kept, session.Unavailable):
            return kept
        for call_id in kept:
            call, command = launches[call_id]
            keep_call(scan, call, command, False)
    return scan
