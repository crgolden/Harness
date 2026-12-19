import argparse
import json
import os
import re
import types
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, NoReturn, Protocol

from harness.hooks import transcript_index
from harness.ports import ErrorRecorder, OpenedFiles, RealPaths
from harness.shared import allowed_paths, claude_code_protocol, claude_temp, json_fields, text_lines

ONE_TRANSCRIPT = 1

INVOKE_STOP_GATE_PY = "stop_check.py"
GATE_MODULE = "stop_gate"
WORK_PREFIX = "misfire-"
FACTS_LOG = "facts.log"

SESSION_2 = "--session"
SIGNAL = "signal"
SESSION = "session"
WORKSPACE = "--workspace"
AHEAD_FIELD = "ahead"
PROJECTS_2 = "--projects"
FACTS = "--facts"
STAMP = "ts"
FIELDS = "f"
FILE_FIELD = "file"
SIZE_FIELD = "size"
AGE_FIELD = "age"
END = "end"
TAB = "\t"
EQUALS = "="
NEWLINE_BYTE = b"\n"
BLOCK_PREFIX = "block"
STATE_FOLDER = "state"
TEMP_FOLDER = "temp"
REPLAY_SESSION = "misfire-check"
REPLAY_BUDGET = 100
UNKNOWN_AGE = "?"
MIN_FIELDS = 4
FIELD_START = 3
LINE_WIDTH = 80
JUDGED_PREFIX = 60
STAMP_WIDTH = 23
SESSION_WIDTH = 36
RE_SLUG_CHARACTER = re.compile(r"[^A-Za-z0-9]")
SLUG_REPLACEMENT = "-"

TAIL = 8600000

NO_ACCEPTANCE = "a replay runs no acceptance check: it would judge today's live state, not the state at the stop"
NO_FACTS_LOG_ROWS_AT = "no facts.log rows at"
NO_ROWS_LINE = NO_FACTS_LOG_ROWS_AT + " {facts}"
SESSION_HELP = "only this session id"
WORKSPACE_HELP = "the workspace whose work-product declarations a replayed DONE: is judged against"
COUNTS_LINE = "facts.log rows: {rows}   blocked decisions: {blocks}"
TRANSCRIPTS_LINE = "transcripts    : {projects}"
DECISION_LINE = "{at}  {session}  {signal}"
REPLAY_LINE = "    replay now says : {signal}"
MISFIRE_MARK = "   <<< MISFIRE"
JUDGED_LINE = "    gate judged     : {judged!r}"
HOLDS_LINE = "    file now holds  : {latched!r}"
DRIFT_LINE = "    <<< DRIFT: the record at that offset is not what the gate read"
TRANSCRIPT_LINE = "    transcript      : {file} at {size} bytes"
AGE_LINE = "    age at decision : {age}"
CHECKED_LINE = "checked {checked} blocked decision(s), skipped {skipped}"
MISFIRES_LINE = "  replay as allow (misfires): {misfires}"
DRIFTED_LINE = "  judged text drifted       : {drifted}"
NOTHING_CHECKED = "  NOTHING CHECKED -- every blocked decision was skipped; is --projects the right folder?"
ALL_CLEAR = "  nothing to report -- every block still blocks, on the bytes the gate actually read."


class MisfireFiles(RealPaths, OpenedFiles, Protocol):
    def exists(self, path: str) -> bool: ...

    def stream_lines(self, path: str, errors: str = text_lines.STRICT) -> Iterator[str]: ...

    def size(self, path: str) -> int: ...

    def write_bytes(self, path: str, data: bytes) -> None: ...

    def remove_tree(self, path: str) -> None: ...


@dataclass(frozen=True)
class Options:
    facts: str
    projects: str
    session: str | None
    workspace: str | None


def projects_dir(workspace: str, profile: str) -> str:
    return os.path.join(
        profile,
        claude_temp.CLAUDE_FOLDER,
        claude_code_protocol.PROJECTS_FOLDER,
        RE_SLUG_CHARACTER.sub(SLUG_REPLACEMENT, workspace),
    )


def refuse_acceptance_checks(command: object, **kwargs: object) -> NoReturn:
    raise OSError(NO_ACCEPTANCE)


def parser(facts: str, projects: str) -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(FACTS, default=facts)
    found.add_argument(PROJECTS_2, default=projects)
    found.add_argument(SESSION_2, default=None, help=SESSION_HELP)
    found.add_argument(WORKSPACE, default=None, help=WORKSPACE_HELP)
    return found


def read_rows(path: str, files: MisfireFiles) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    if not files.exists(path):
        return rows
    for line in files.stream_lines(path, errors=text_lines.REPLACE):
        parts = line.rstrip(text_lines.LINE_END).split(TAB)
        if len(parts) < MIN_FIELDS:
            continue
        fields: dict[str, str] = {}
        for field in parts[FIELD_START:]:
            if EQUALS in field:
                key, _, value = field.partition(EQUALS)
                fields[key] = value
        stamp, session, signal, *_ = parts
        rows.append({STAMP: stamp, SESSION: session, SIGNAL: signal, FIELDS: fields})
    return rows


def byte_lines(data: bytes) -> list[bytes]:
    *ended, last = data.split(NEWLINE_BYTE)
    return [line + NEWLINE_BYTE for line in ended] + ([last] if last else [])


def newest_assistant_text_before(
    path: str, limit: int, files: MisfireFiles, record: ErrorRecorder
) -> dict[str, Any] | None:
    best = None
    pos = text_lines.FILE_START
    stop = transcript_index.claim(text_lines.FILE_START, limit)
    data = transcript_index.byte_range(path, text_lines.FILE_START, limit if stop is None else stop, files)
    transcript_index.settle_claim(stop, len(data))
    for raw in byte_lines(data):
        pos += len(raw)
        if pos > limit:
            break
        try:
            parsed = json.loads(raw.decode(text_lines.UTF8, text_lines.REPLACE))
        except ValueError as error:
            record(error)
            continue
        text = assistant_text(parsed)
        if text:
            best = {END: pos, STAMP: parsed.get(claude_code_protocol.TIMESTAMP), claude_code_protocol.TEXT: text}
    return best


def assistant_text(parsed: Any) -> str | None:
    if not isinstance(parsed, dict) or parsed.get(claude_code_protocol.TYPE) != claude_code_protocol.ASSISTANT:
        return None
    message = parsed.get(claude_code_protocol.MESSAGE)
    content = message.get(claude_code_protocol.CONTENT) if isinstance(message, dict) else None
    if not isinstance(content, list):
        return None
    return text_lines.LINE_END.join(
        part_text
        for block in content
        if json_fields.text(block, claude_code_protocol.TYPE) == claude_code_protocol.TEXT
        and (part_text := json_fields.text(block, claude_code_protocol.TEXT)) is not None
    ).strip()


def one_line(text: object, width: int = LINE_WIDTH) -> str:
    return " ".join(str(text).split())[:width]


def replay_source(row: dict[str, Any], projects: str, files: MisfireFiles) -> tuple[str, int] | None:
    name = row[FIELDS].get(FILE_FIELD)
    size = row[FIELDS].get(SIZE_FIELD)
    if not name or size is None or not size.isdigit():
        return None
    try:
        path = allowed_paths.confined_in(os.path.join(projects, name), [projects], files)
    except ValueError:
        return None
    if not files.exists(path) or files.size(path) < int(size):
        return None
    return path, int(size)


@dataclass(frozen=True)
class Replay:
    gate: types.ModuleType
    files: MisfireFiles
    work: str
    workspace: str | None
    record: ErrorRecorder
    adapters: object


def replay(run: Replay, name: str, path: str, size: int) -> tuple[str, str | None]:
    begin = max(text_lines.FILE_START, size - TAIL)
    cut = os.path.join(run.work, os.path.basename(name))
    stop = transcript_index.claim(begin, size)
    tail = transcript_index.byte_range(path, begin, size if stop is None else stop, run.files)
    transcript_index.settle_claim(stop, begin + len(tail))
    run.files.write_bytes(cut, tail)
    state = os.path.join(run.work, STATE_FOLDER)
    if run.files.exists(state):
        run.files.remove_tree(state)
    signal, output = run.gate.decide(
        {claude_code_protocol.SESSION_ID: REPLAY_SESSION},
        cut,
        state,
        REPLAY_BUDGET,
        machine=run.gate.MachineState(gate_workspace=run.workspace, temp_root=os.path.join(run.work, TEMP_FOLDER)),
        acceptance_runner=refuse_acceptance_checks,
        adapters=run.adapters,
    )
    said = str(output) if output is not None else None
    return str(signal), said if said and said.strip() else None


def replay_line(signal: str, output: str | None) -> str:
    line = REPLAY_LINE.format(signal=signal)
    return line + MISFIRE_MARK if output is None else line


def misfire_lines(
    row: dict[str, Any],
    signal: str,
    output: str | None,
    judged: str | None,
    latched_head: str | None,
    drift: bool,
    size: int,
) -> list[str]:
    lines = [
        DECISION_LINE.format(at=row[STAMP][:STAMP_WIDTH], session=row[SESSION][:SESSION_WIDTH], signal=row[SIGNAL]),
        replay_line(signal, output),
        JUDGED_LINE.format(judged=judged),
        HOLDS_LINE.format(latched=latched_head),
    ]
    if drift:
        lines.append(DRIFT_LINE)
    lines.append(TRANSCRIPT_LINE.format(file=row[FIELDS][FILE_FIELD], size=size))
    lines.append(AGE_LINE.format(age=row[FIELDS].get(AGE_FIELD, UNKNOWN_AGE)))
    return lines


NONE_COUNTED = 0


def replay_blocks(
    run: Replay, blocks: list[dict[str, Any]], projects: str
) -> tuple[tuple[int, int, int, int], list[list[str]]]:
    checked = skipped = misfires = drifted = NONE_COUNTED
    found: list[list[str]] = []
    for row in blocks:
        source = replay_source(row, projects, run.files)
        if source is None:
            skipped += ONE_TRANSCRIPT
            continue
        checked += ONE_TRANSCRIPT
        path, size = source
        signal, output = replay(run, row[FIELDS][FILE_FIELD], path, size)
        judged = row[FIELDS].get(AHEAD_FIELD)
        latched = newest_assistant_text_before(path, size, run.files, run.record)
        latched_head = one_line(latched[claude_code_protocol.TEXT]) if latched else None
        drift = bool(judged and latched_head and not latched_head.startswith(judged[:JUDGED_PREFIX]))
        if not output:
            misfires += ONE_TRANSCRIPT
        if drift:
            drifted += ONE_TRANSCRIPT
        if not output or drift:
            found.append(misfire_lines(row, signal, output, judged, latched_head, drift, size))
    return (checked, skipped, misfires, drifted), found


def summary_lines(blocks: list[dict[str, Any]], checked: int, skipped: int, misfires: int, drifted: int) -> list[str]:
    lines = [
        CHECKED_LINE.format(checked=checked, skipped=skipped),
        MISFIRES_LINE.format(misfires=misfires),
        DRIFTED_LINE.format(drifted=drifted),
    ]
    if blocks and not checked:
        lines.append(NOTHING_CHECKED)
    elif not misfires and not drifted:
        lines.append(ALL_CLEAR)
    return lines


def run(options: Options, run_with: Replay) -> list[str]:
    rows = read_rows(options.facts, run_with.files)
    if not rows:
        return [NO_ROWS_LINE.format(facts=options.facts)]
    blocks = [row for row in rows if row[SIGNAL].startswith(BLOCK_PREFIX)]
    if options.session:
        blocks = [row for row in blocks if row[SESSION] == options.session]
    heading = [
        COUNTS_LINE.format(rows=len(rows), blocks=len(blocks)),
        TRANSCRIPTS_LINE.format(projects=options.projects),
    ]
    counts, found = replay_blocks(run_with, blocks, options.projects)
    return text_lines.paragraphs(heading, *found, summary_lines(blocks, *counts))
