import dataclasses
import hashlib
import json
import os
import re
from collections.abc import Iterable
from typing import Any, Protocol

from harness import ports
from harness.hooks import checkpoints, transcript_index
from harness.ports import ErrorRecorder
from harness.shared import (
    claude_code_protocol,
    json_fields,
    plain_words,
    text_lines,
    workspace_names,
)
from harness.shared.adapter_set import Adapters

DOTNET_GROUP = "dotnet"
BEFORE_GROUP = "before"
AFTER_GROUP = "after"
OUTPUT_FILE_GROUP = 1
RECORD_BREAK = b"\n"

SCAN_HEAD_BYTES = 4096
SCAN_KIND = "gate scan"

OFFSET = "offset"
HEAD = "head"
GATES = "gates"
RESULTS = "results"
FINISHED = "finished"
STOPPED = "stopped"
STOP_CALLS = "stop_calls"
EDITS = "edits"
DROPPED_BY = "dropped_by"
PRUNED = "pruned"
ADVANCES = "advances"
READ_AT = "read_at"
NO_ADVANCES = 0
ONE_ADVANCE = 1
JUDGE_ADVANCES_KEPT = 1000
AGENT_COMMAND = "{tool}: {description}"
RESULT_PART_JOIN = " "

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


def words(*parts: str) -> str:
    return plain_words.WHITESPACE_RUN.join(re.escape(part) for part in parts)


DOTNET_PATH = r'"[^"]+"|[^\s"-][^\s"]*'
PREFIX_PATH = r'"[^"]+"|[^\s"]+'
OPTION_VALUE = r'(?:[=\s](?!-)(?:"[^"]*"|[^\s"-][^\s"]*))?'
NOT_A_TARGET = "(?!" + "|".join(re.escape(option) + r"\b" for option in TARGET_OPTIONS) + ")"
PREFIX = re.escape(PREFIX_OPTION) + r"\s+"
RE_PLAIN_BUILD = re.compile(
    r"^\s*(?:"
    + words(DOTNET, BUILD_WORD)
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
    + words(RUFF, FORMAT_WORD)
    + r"\b(?!"
    + LATER
    + plain_words.either(FORMAT_REPORT_OPTIONS)
    + r"\b)"
    + REST_OF_LINE
)
IMPORT_FIX_COMMAND = (
    r"\b"
    + words(RUFF, CHECK_WORD)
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
TASK_ID_OPEN, TASK_ID_CLOSE = claude_code_protocol.NOTIFICATION_TASK_ID.split("{}")
RE_TASK_ID = re.compile(re.escape(TASK_ID_OPEN) + "([^<]+)" + re.escape(TASK_ID_CLOSE))
RE_OUTPUT_FILE = re.compile(
    re.escape(claude_code_protocol.OUTPUT_WRITTEN) + "(.+?" + re.escape(claude_code_protocol.OUTPUT_SUFFIX) + ")"
)
LAUNCH_OPEN, LAUNCH_BETWEEN, *_ = claude_code_protocol.BACKGROUND_LAUNCH_TEXT.split("{}")
RE_LAUNCHED_TASK = re.compile(re.escape(LAUNCH_OPEN) + "(.+?)" + re.escape(LAUNCH_BETWEEN))
LAUNCHED_TASK_GROUP = 1
RE_HOOK_REFUSAL = re.compile(
    r"\s*"
    + re.escape(claude_code_protocol.PRE_TOOL_USE + claude_code_protocol.EVENT_SEPARATOR)
    + r"\w+"
    + re.escape(claude_code_protocol.HOOK_ERROR)
)
RE_ABSOLUTE_ARGUMENT = re.compile(r'"([A-Za-z]:[\\/][^"]+)"|(?<!\S)([A-Za-z]:[\\/][^\s"]+)')

EDIT_TOOLS = {
    claude_code_protocol.EDIT,
    claude_code_protocol.WRITE,
    claude_code_protocol.NOTEBOOK_EDIT,
    claude_code_protocol.MULTI_EDIT,
}
SHELL_TOOLS = {claude_code_protocol.POWERSHELL, claude_code_protocol.BASH}
AGENT_TOOLS = {claude_code_protocol.AGENT, claude_code_protocol.TASK}
COPIED_TOOLS = EDIT_TOOLS | SHELL_TOOLS
REQUEST_NEEDLE = (
    json.dumps(claude_code_protocol.TYPE)
    + claude_code_protocol.RECORD_KEY_SEPARATOR
    + json.dumps(claude_code_protocol.API_REQUEST)
    + claude_code_protocol.RECORD_ITEM_SEPARATOR
)
SHAPE_NEEDLE = (
    json.dumps(claude_code_protocol.TYPE)
    + claude_code_protocol.RECORD_KEY_SEPARATOR
    + json.dumps(claude_code_protocol.API_REQUEST_SHAPE)
)
REQUEST_AT = "requestAt"
SEEN_CALLS = "seenCalls"
PRIOR_CALLS = "priorCalls"
RESENDING = "resending"
LINE_NEEDLES = (
    json.dumps(claude_code_protocol.TOOL_USE),
    json.dumps(claude_code_protocol.TOOL_RESULT),
    claude_code_protocol.TASK_NOTIFICATION,
    REQUEST_NEEDLE,
    SHAPE_NEEDLE,
    json.dumps(claude_code_protocol.COMPACT_BOUNDARY),
)


class ScanFiles(
    ports.ReplacedFiles, ports.GrowingFiles, ports.OpenedFiles, ports.RealPaths, checkpoints.CheckpointFiles, Protocol
): ...


SCAN_GROUPS = tuple((needle.encode(text_lines.UTF8),) for needle in LINE_NEEDLES)


@dataclasses.dataclass(frozen=True)
class Scans:
    files: ScanFiles
    record: ErrorRecorder
    indexes: transcript_index.Indexes | None = None


def process_scans(adapters: Adapters) -> Scans:
    return Scans(
        files=adapters.files,
        record=adapters.record,
        indexes=transcript_index.process_indexes(adapters),
    )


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


def message_blocks(record: dict[str, Any]) -> list[dict[str, Any]]:
    message = record.get(claude_code_protocol.MESSAGE)
    if not isinstance(message, dict):
        return []
    content = message.get(claude_code_protocol.CONTENT)
    return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []


def result_text(block: dict[str, Any]) -> str | None:
    content = block.get(claude_code_protocol.CONTENT)
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    return RESULT_PART_JOIN.join(
        text for part in content if (text := json_fields.text(part, claude_code_protocol.TEXT)) is not None
    )


def hook_refused(block: dict[str, Any]) -> bool:
    text = result_text(block)
    return bool(block.get(claude_code_protocol.IS_ERROR)) and text is not None and bool(RE_HOOK_REFUSAL.match(text))


def output_file(block: dict[str, Any]) -> str | None:
    text = result_text(block)
    found = RE_OUTPUT_FILE.search(text) if text is not None else None
    return found.group(OUTPUT_FILE_GROUP) if found else None


def launched_task(block: dict[str, Any]) -> str | None:
    text = result_text(block)
    found = RE_LAUNCHED_TASK.search(text) if text is not None else None
    return found.group(LAUNCHED_TASK_GROUP) if found else None


def empty_scan(head: str | None = None) -> dict[str, Any]:
    return {
        HEAD: head,
        OFFSET: text_lines.FILE_START,
        GATES: {},
        RESULTS: {},
        FINISHED: [],
        STOPPED: [],
        STOP_CALLS: {},
        EDITS: [],
    }


def absorb(scan: dict[str, Any], line: str, record_error: ErrorRecorder) -> None:
    if not any(needle in line for needle in LINE_NEEDLES):
        return
    try:
        record = json.loads(line)
    except ValueError as error:
        record_error(error)
        return
    if isinstance(record, dict):
        scan[FINISHED].extend(notified_tasks(record))
        absorb_kind(scan, record)


def notification_record(record: dict[str, Any]) -> bool:
    attachment = json_fields.mapping(record, claude_code_protocol.ATTACHMENT)
    origin = record.get(claude_code_protocol.ORIGIN) or attachment.get(claude_code_protocol.ORIGIN)
    if (
        isinstance(origin, dict)
        and origin.get(claude_code_protocol.ORIGIN_KIND) == claude_code_protocol.TASK_NOTIFICATION
    ):
        return True
    texts = (
        record.get(claude_code_protocol.CONTENT),
        attachment.get(claude_code_protocol.PROMPT),
        json_fields.mapping(record, claude_code_protocol.MESSAGE).get(claude_code_protocol.CONTENT),
    )
    return any(
        isinstance(text, str) and text.lstrip().startswith(claude_code_protocol.NOTIFICATION_OPEN) for text in texts
    )


def notified_tasks(record: dict[str, Any]) -> list[str]:
    if not notification_record(record):
        return []
    return [task.strip() for task in RE_TASK_ID.findall(json.dumps(record))]


def absorb_kind(scan: dict[str, Any], record: dict[str, Any]) -> None:
    kind = record.get(claude_code_protocol.TYPE)
    if kind == claude_code_protocol.API_REQUEST:
        absorb_request(scan, record)
    elif kind == claude_code_protocol.API_REQUEST_BLOB:
        absorb_request_copy(scan, record)
    elif kind == claude_code_protocol.API_REQUEST_SHAPE or (
        record.get(claude_code_protocol.SUBTYPE) == claude_code_protocol.COMPACT_BOUNDARY
    ):
        scan[RESENDING] = True
    else:
        absorb_record(scan, record)


def absorb_request(scan: dict[str, Any], record: dict[str, Any]) -> None:
    if record.get(claude_code_protocol.QUERY_SOURCE) == claude_code_protocol.MAIN_THREAD_QUERY:
        scan[REQUEST_AT] = record.get(claude_code_protocol.TIMESTAMP)
        scan[PRIOR_CALLS] = seen_calls(scan)
        scan[SEEN_CALLS] = []
        scan[RESENDING] = False


def absorb_record(scan: dict[str, Any], record: dict[str, Any]) -> None:
    timestamp = record.get(claude_code_protocol.TIMESTAMP)
    for block in message_blocks(record):
        if block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_USE:
            absorb_tool_use(scan, block, timestamp)
        elif block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_RESULT and isinstance(
            block.get(claude_code_protocol.TOOL_USE_ID), str
        ):
            absorb_tool_result(scan, block, record.get(claude_code_protocol.TOOL_USE_RESULT))


def absorb_request_copy(scan: dict[str, Any], record: dict[str, Any]) -> None:
    if scan.get(RESENDING):
        return
    for block in message_blocks(record):
        if block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_USE:
            absorb_copied_call(scan, block)
            continue
        call_id = block.get(claude_code_protocol.TOOL_USE_ID)
        if (
            block.get(claude_code_protocol.TYPE) != claude_code_protocol.TOOL_RESULT
            or not isinstance(call_id, str)
            or call_id not in scan[GATES]
            or call_id in scan[RESULTS]
        ):
            continue
        absorb_copied_result(scan, call_id, block)


def absorb_copied_result(scan: dict[str, Any], call_id: str, block: dict[str, Any]) -> None:
    if hook_refused(block):
        scan[GATES].pop(call_id, None)
        return
    written, task_id = output_file(block), launched_task(block)
    if written is None:
        scan[RESULTS][call_id] = [None, None]
    elif task_id is not None:
        scan[RESULTS][call_id] = [task_id, written]


def absorb_copied_call(scan: dict[str, Any], block: dict[str, Any]) -> None:
    name = block.get(claude_code_protocol.TOOL_NAME_FIELD)
    call_id = block.get(claude_code_protocol.BLOCK_ID)
    if name in COPIED_TOOLS and call_id not in seen_calls(scan) and call_id not in scan.get(PRIOR_CALLS, []):
        absorb_tool_use(scan, block, scan.get(REQUEST_AT))


def seen_calls(scan: dict[str, Any]) -> list[Any]:
    seen: list[Any] = scan.setdefault(SEEN_CALLS, [])
    return seen


def note_call(scan: dict[str, Any], name: object, call_id: object) -> None:
    seen = seen_calls(scan)
    if name in COPIED_TOOLS and call_id not in seen:
        seen.append(call_id)


def record_edit(scan: dict[str, Any], timestamp: Any, target: str | None) -> None:
    scan[EDITS] = [[at, edited] for at, edited in scan[EDITS] if edited != target] + [[timestamp, target]]


def judges(scan: dict[str, Any]) -> dict[str, list[str]]:
    held = scan.get(DROPPED_BY)
    if not isinstance(held, dict):
        held = scan[DROPPED_BY] = {}
    return held


def read_marks(scan: dict[str, Any]) -> dict[str, int]:
    marks = scan.get(READ_AT)
    if not isinstance(marks, dict):
        marks = scan[READ_AT] = {}
    return marks


def forget(scan: dict[str, Any], judge: str) -> None:
    judges(scan).pop(judge, None)
    read_marks(scan).pop(judge, None)


def joined(scan: dict[str, Any], judge: str, kept: int, advanced: bool) -> bool:
    held, marks = judges(scan), read_marks(scan)
    advances = int(scan.get(ADVANCES) or NO_ADVANCES) + (ONE_ADVANCE if advanced else NO_ADVANCES)
    scan[ADVANCES] = advances
    changed = marks.get(judge) != advances or judge not in held
    held[judge] = held.pop(judge, [])
    marks[judge] = advances
    for idle in [name for name in held if advances - marks.get(name, NO_ADVANCES) > JUDGE_ADVANCES_KEPT]:
        forget(scan, idle)
    while len(held) > kept:
        forget(scan, next(iter(held)))
    return changed


def needs_fresh_read(scan: dict[str, Any], judge: str) -> bool:
    return bool(scan.get(PRUNED)) and judge not in judges(scan)


def carry_judges(held: dict[str, Any], fresh: dict[str, Any]) -> None:
    fresh[DROPPED_BY] = judges(held)
    fresh[READ_AT] = read_marks(held)
    fresh[ADVANCES] = int(held.get(ADVANCES) or NO_ADVANCES)


def drop_calls(scan: dict[str, Any], calls: Iterable[str], judge: str) -> list[str]:
    held = judges(scan)
    mine = held.setdefault(judge, [])
    named = set(mine)
    mine.extend(call for call in dict.fromkeys(calls) if call not in named)
    agreed = set(mine).intersection(*(set(others) for others in held.values()))
    for call in agreed:
        scan[GATES].pop(call, None)
        scan[RESULTS].pop(call, None)
    for name, others in held.items():
        held[name] = [call for call in others if call not in agreed]
    scan[PRUNED] = bool(scan.get(PRUNED)) or bool(agreed)
    return sorted(agreed)


def absorb_edit(scan: dict[str, Any], tool_input: dict[str, Any], timestamp: Any) -> None:
    target = tool_input.get(claude_code_protocol.FILE_PATH) or tool_input.get(claude_code_protocol.NOTEBOOK_PATH)
    if isinstance(target, str) and not target.lower().endswith(workspace_names.MARKDOWN_SUFFIX):
        record_edit(scan, timestamp, target)


def editing_targets(command: str) -> list[str | None]:
    paths: list[str | None] = [quoted or bare for quoted, bare in RE_ABSOLUTE_ARGUMENT.findall(command)]
    return paths or [None]


def absorb_shell(scan: dict[str, Any], tool_input: dict[str, Any], call_id: object, timestamp: Any) -> None:
    command = tool_input.get(claude_code_protocol.COMMAND)
    if not isinstance(command, str):
        return
    if is_editing_command(command):
        for target in editing_targets(command):
            record_edit(scan, timestamp, target)
    elif isinstance(call_id, str):
        scan[GATES][call_id] = {
            claude_code_protocol.BLOCK_ID: call_id,
            claude_code_protocol.TIMESTAMP: timestamp,
            claude_code_protocol.COMMAND: command,
        }


def absorb_tool_use(scan: dict[str, Any], block: dict[str, Any], timestamp: Any) -> None:
    name = block.get(claude_code_protocol.TOOL_NAME_FIELD)
    tool_input = json_fields.mapping(block, claude_code_protocol.TOOL_INPUT_FIELD)
    call_id = block.get(claude_code_protocol.BLOCK_ID)
    task_id = tool_input.get(claude_code_protocol.TASK_ID)
    if name == claude_code_protocol.TASK_STOP and isinstance(task_id, str) and isinstance(call_id, str):
        scan.setdefault(STOP_CALLS, {})[call_id] = task_id
    note_call(scan, name, call_id)
    if name in EDIT_TOOLS:
        absorb_edit(scan, tool_input, timestamp)
    elif name in SHELL_TOOLS:
        absorb_shell(scan, tool_input, call_id, timestamp)
    elif name in AGENT_TOOLS and tool_input.get(claude_code_protocol.RUN_IN_BACKGROUND) and isinstance(call_id, str):
        description = json_fields.text(tool_input, claude_code_protocol.DESCRIPTION)
        scan[GATES][call_id] = {
            claude_code_protocol.BLOCK_ID: call_id,
            claude_code_protocol.TIMESTAMP: timestamp,
            claude_code_protocol.COMMAND: AGENT_COMMAND.format(tool=claude_code_protocol.AGENT, description=description)
            if description
            else claude_code_protocol.AGENT,
        }


def absorb_tool_result(scan: dict[str, Any], block: dict[str, Any], tool_use_result: object) -> None:
    call_id = block[claude_code_protocol.TOOL_USE_ID]
    stopped_task = scan.setdefault(STOP_CALLS, {}).pop(call_id, None)
    if stopped_task is not None and not block.get(claude_code_protocol.IS_ERROR):
        scan[STOPPED].append(stopped_task)
    if call_id not in scan[GATES]:
        return
    if hook_refused(block):
        scan[GATES].pop(call_id, None)
        return
    scan[RESULTS][call_id] = list(result_task(block, tool_use_result))


def result_task(block: dict[str, Any], tool_use_result: object) -> tuple[Any, str | None]:
    result = tool_use_result if isinstance(tool_use_result, dict) else {}
    task_id, written = result.get(claude_code_protocol.BACKGROUND_TASK_ID), output_file(block)
    agent_id = result.get(claude_code_protocol.RESULT_AGENT_ID)
    if task_id or not isinstance(agent_id, str) or not result.get(claude_code_protocol.IS_ASYNC):
        return task_id, written
    recorded = result.get(claude_code_protocol.OUTPUT_FILE)
    return agent_id, recorded if isinstance(recorded, str) and recorded.strip() else None


def scan_cache_file(cache_root: str, path: str, files: ports.RealPaths) -> str:
    digest = hashlib.sha256(transcript_index.transcript_identity(path, files).encode(text_lines.UTF8)).hexdigest()
    return checkpoints.key_file(cache_root, digest)


def load_scan(cache_root: str, path: str, head: str, size: int, *, scans: Scans) -> dict[str, Any] | None:
    def accept(text: str) -> dict[str, Any] | None:
        try:
            scan = json.loads(text)
        except ValueError as error:
            scans.record(error)
            return None
        if (
            not isinstance(scan, dict)
            or not all(key in scan for key in empty_scan())
            or scan.get(HEAD) != head
            or not isinstance(scan.get(OFFSET), int)
            or scan[OFFSET] > size
        ):
            return None
        return scan

    base = scan_cache_file(cache_root, path, scans.files)
    return checkpoints.newest(base, scans.files, scans.files.read_text, accept, scans.record)


def save_scan(cache_root: str, path: str, scan: dict[str, Any], *, scans: Scans) -> None:
    data = json.dumps(scan, separators=json_fields.COMPACT_SEPARATORS).encode(text_lines.UTF8)
    checkpoints.put(scan_cache_file(cache_root, path, scans.files), scan[OFFSET], data, scans.files, scans.record)


def seeded_from_index(scan: dict[str, Any], path: str, *, scans: Scans) -> None:
    if scans.indexes is None:
        return
    found = transcript_index.indexed_entries(path, SCAN_GROUPS, indexes=scans.indexes)
    if found is None:
        return
    if found.limit > scans.files.size(path):
        found.close()
        return
    for _offset, line in found.entries():
        absorb(scan, line.removesuffix(RECORD_BREAK).decode(text_lines.UTF8, errors=text_lines.REPLACE), scans.record)
    scan[OFFSET] = found.limit


def read_scan(path: str, cache_root: str, *, scans: Scans, fresh: bool = False) -> tuple[dict[str, Any], bool]:
    try:
        with transcript_index.opened_file(path, scans.files) as (handle, size, _):
            head = hashlib.sha256(handle.read(SCAN_HEAD_BYTES)).hexdigest()
            scan = None if fresh else load_scan(cache_root, path, head, size, scans=scans)
            built = not scan
            if not scan:
                scan = empty_scan(head)
                seeded_from_index(scan, path, scans=scans)
            handle.seek(scan[OFFSET])
            stop = transcript_index.claim(scan[OFFSET], size)
            data = handle.read() if stop is None else handle.read(stop - scan[OFFSET])
            transcript_index.settle_claim(stop, scan[OFFSET] + len(data))
            if scan[OFFSET] + len(data) < size:
                transcript_index.mark_behind(SCAN_KIND)
    except OSError as error:
        scans.record(error)
        return empty_scan(), False
    end = data.rfind(RECORD_BREAK) + len(RECORD_BREAK)
    for raw in data[:end].split(RECORD_BREAK) if end else []:
        if raw and not raw.startswith(claude_code_protocol.BOOKKEEPING_LINE_STARTS):
            absorb(scan, raw.decode(text_lines.UTF8, errors=text_lines.REPLACE), scans.record)
    scan[OFFSET] += end
    return scan, built or bool(end)
