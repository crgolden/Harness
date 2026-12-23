import argparse
import os
import types
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any, NoReturn, Protocol

from harness.ports import ErrorRecorder, OpenedFiles, RealPaths
from harness.shared import claude_code_protocol, text_lines
from harness.shared.adapter_set import Adapters
from harness.transcripts import handle, session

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
TAB = "\t"
EQUALS = "="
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

    def read_byte_range(self, path: str, begin: int, end: int) -> bytes: ...

    def remove_tree(self, path: str) -> None: ...


@dataclass(frozen=True)
class Options:
    facts: str
    projects: str
    session: str | None
    workspace: str | None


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


def newest_assistant_text_before(transcript: handle.Session, limit: session.TranscriptMark, run: Replay) -> str | None:
    said = session.newest_said_before(transcript, limit, transcripts=run.adapters)
    if isinstance(said, session.Unavailable):
        run.record(OSError(said.value))
        return None
    return said


def one_line(text: object, width: int = LINE_WIDTH) -> str:
    return " ".join(str(text).split())[:width]


def replay_source(
    row: dict[str, Any], projects: str, files: MisfireFiles
) -> tuple[handle.Session, session.TranscriptMark] | None:
    session_id = row[FIELDS].get(FILE_FIELD)
    mark = session.persisted_mark(row[FIELDS].get(SIZE_FIELD))
    if not session_id or mark is None:
        return None
    transcript = session.in_project(projects, session_id, files=files)
    if not transcript:
        return None
    end = session.end_mark(transcript, files=files)
    if isinstance(end, session.Unavailable) or end < mark:
        return None
    return transcript, mark


@dataclass(frozen=True)
class Replay:
    gate: types.ModuleType
    files: MisfireFiles
    work: str
    workspace: str | None
    record: ErrorRecorder
    adapters: Adapters


def replay(run: Replay, transcript: handle.Session, size: session.TranscriptMark) -> tuple[str, str | None]:
    cut = session.write_tail_cut(transcript, size, run.work, files=run.files)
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
        transcript, size = source
        signal, output = replay(run, transcript, size)
        judged = row[FIELDS].get(AHEAD_FIELD)
        latched = newest_assistant_text_before(transcript, size, run)
        latched_head = one_line(latched) if latched else None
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
