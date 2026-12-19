import json
import os
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from harness import ports
from harness.hooks import goal_pin
from harness.shared import claude_code_protocol, claude_temp, path_parts, session_home, text_lines, utc_marks
from harness.shared.adapter_set import Adapters, built
from harness.shared.safe_names import safe_name

SWEPT_JSON = ".swept.json"
LOCAL_COMMAND = "local_command"
SUBTYPE = "subtype"
EVENTS_SUFFIX = ".events.jsonl"
IDS_SUFFIX = ".ids.json"
STANDING_SUFFIX = ".standing.json"
BUGGED_FOLDER = "bugged"
COMMAND_NAME = (
    claude_code_protocol.opening(claude_code_protocol.COMMAND_NAME_TAG)
    + claude_code_protocol.GOAL_COMMAND
    + claude_code_protocol.closing(claude_code_protocol.COMMAND_NAME_TAG)
)
COMMAND_MESSAGE = (
    claude_code_protocol.opening(claude_code_protocol.COMMAND_MESSAGE_TAG)
    + claude_code_protocol.GOAL_COMMAND_NAME
    + claude_code_protocol.closing(claude_code_protocol.COMMAND_MESSAGE_TAG)
)
ARGS_OPEN = claude_code_protocol.opening(claude_code_protocol.COMMAND_ARGS_TAG)
ARGS_CLOSE = claude_code_protocol.closing(claude_code_protocol.COMMAND_ARGS_TAG)
CLEAR_ARGUMENT = "clear"
COMMAND_ARGS = ARGS_OPEN + CLEAR_ARGUMENT + ARGS_CLOSE
CLEAR_NEEDLE = COMMAND_ARGS.encode()
SPACE = r"\s*"
RE_GOAL_CLEAR = re.compile(
    "^" + SPACE + SPACE.join(re.escape(part) for part in (COMMAND_NAME, COMMAND_MESSAGE, COMMAND_ARGS)) + SPACE + "$"
)
LATCH_SUFFIX = ".goal-cleared.json"
LATCH_AT = "at"
MARKER_TRANSCRIPT = "transcript"
MARKER_OFFSET = "offset"
MARKER_CLEARED_AT = "clearedAt"
SWEEP_MARGIN_BYTES = 262144
ERRORS_LOG = "errors.log"
LOG_FIELDS = "\t"
LOG_SOURCE = "goal-clear"
MARKER_NOT_WRITTEN = "swept marker not written: "
LATCH_NOT_WRITTEN = "latch not written: "
WRITE_FAILED = "{path}: {error}"

CLEAR_KIND = "goal clear"
NEWEST_CLEAR = "newest"

type Record = dict[str, Any]
type Step = Callable[[Record, Record], Record]
type Fold = Callable[[str | None, str, Sequence[bytes], Callable[[], Record], Step], Record]


class SweepFiles(ports.TreeRemoval, Protocol):
    def is_file(self, path: str) -> bool: ...

    def remove(self, path: str) -> None: ...

    def modified(self, path: str) -> float: ...

    def size(self, path: str) -> int: ...

    def read_text(self, path: str) -> str: ...

    def write_text(self, path: str, text: str) -> None: ...

    def make_dirs(self, path: str) -> None: ...

    def append_text(self, path: str, text: str) -> None: ...


@dataclass(frozen=True)
class Sweep:
    root: str
    local_root: str
    files: SweepFiles
    fold: Fold
    now: Callable[[], datetime]
    platform: str = os.name


def is_goal_clear(record: object) -> bool:
    return (
        isinstance(record, dict)
        and record.get(claude_code_protocol.TYPE) == claude_code_protocol.SYSTEM
        and record.get(SUBTYPE) == LOCAL_COMMAND
        and isinstance(record.get(claude_code_protocol.CONTENT), str)
        and bool(RE_GOAL_CLEAR.match(record[claude_code_protocol.CONTENT]))
    )


def no_clear() -> Record:
    return {NEWEST_CLEAR: None}


def kept_clear(state: Record, record: Record) -> Record:
    return {NEWEST_CLEAR: record} if is_goal_clear(record) else state


def newest_clear(transcript_path: str, place: Sweep) -> Record | None:
    newest = place.fold(transcript_path, CLEAR_KIND, (CLEAR_NEEDLE,), no_clear, kept_clear).get(NEWEST_CLEAR)
    return newest if isinstance(newest, dict) else None


def session_names(session_id: str | None, transcript_path: str) -> list[str]:
    stem = path_parts.stem(transcript_path)
    names = [safe_name(name) for name in (session_id, stem) if name]
    return list(dict.fromkeys(names))


def goal_bound_paths(root: str, name: str, local_root: str) -> list[str]:
    stop_gate = os.path.join(local_root, claude_temp.CLAUDE_STOPGATE)
    cadence = os.path.join(local_root, claude_temp.GATE_CADENCE_CACHE)
    return [
        os.path.join(root, claude_temp.WORK_PRODUCTS, name + session_home.JSON_SUFFIX),
        os.path.join(root, claude_temp.WORK_PRODUCTS, name + session_home.JSON_SUFFIX + EVENTS_SUFFIX),
        os.path.join(cadence, claude_temp.WORK_PRODUCTS, name + session_home.JSON_SUFFIX),
        os.path.join(cadence, claude_temp.WORK_PRODUCTS, name + IDS_SUFFIX),
        os.path.join(cadence, claude_temp.WORK_PRODUCTS, name + STANDING_SUFFIX),
        os.path.join(cadence, name + goal_pin.GOAL_JSON),
        os.path.join(stop_gate, name + session_home.JSON_SUFFIX),
        os.path.join(stop_gate, name + session_home.QUESTION_SUFFIX),
        os.path.join(stop_gate, name + goal_pin.GOAL_JSON),
        os.path.join(stop_gate, BUGGED_FOLDER, name + session_home.JSON_SUFFIX),
        audit_folder(root, name),
    ]


def audit_folder(root: str, name: str) -> str:
    return os.path.join(root, claude_temp.AUDITS, claude_temp.SESSION_AUDIT, name)


def latch_path(root: str, name: str) -> str:
    return os.path.join(root, claude_temp.CLAUDE_STOPGATE, name + LATCH_SUFFIX)


def swept_marker(path: str, files: SweepFiles) -> Any:
    try:
        latch = json.loads(files.read_text(path))
    except OSError, ValueError:
        return None
    return latch.get(claude_code_protocol.UUID) if isinstance(latch, dict) else None


def remove(path: str, place: Sweep) -> bool:
    files = place.files
    try:
        if files.is_dir(path) and not files.is_link(path):
            if claude_temp.remove_tree_with(path, files, place.platform):
                files.remove_tree(path)
            return not files.entry_exists(path)
        files.remove(path)
    except FileNotFoundError:
        return True
    except OSError:
        return False
    return True


def clear_seconds(clear: Record) -> float | None:
    stamp = clear.get(claude_code_protocol.TIMESTAMP)
    if not isinstance(stamp, str):
        return None
    try:
        return datetime.fromisoformat(stamp.replace(utc_marks.ZULU, utc_marks.UTC_OFFSET)).timestamp()
    except ValueError:
        return None


def written_after(path: str, seconds: float | None, files: SweepFiles) -> bool:
    if seconds is None:
        return False
    for name in files.files_under(path) if files.is_dir(path) else [path]:
        try:
            if files.modified(name) > seconds:
                return True
        except OSError:
            continue
    return False


def write_json(path: str, value: object, files: SweepFiles) -> str | None:
    try:
        files.make_dirs(os.path.dirname(path))
        files.write_text(path, json.dumps(value))
    except OSError as error:
        return WRITE_FAILED.format(path=path, error=error)
    return None


def write_latch(path: str, clear: Record, files: SweepFiles) -> str | None:
    return write_json(
        path,
        {
            claude_code_protocol.UUID: clear.get(claude_code_protocol.UUID),
            LATCH_AT: clear.get(claude_code_protocol.TIMESTAMP),
        },
        files,
    )


def log_error(place: Sweep, name: str, text: str) -> None:
    folder = os.path.join(place.local_root, claude_temp.CLAUDE_STOPGATE)
    line = LOG_FIELDS.join((place.now().astimezone().isoformat(), name, LOG_SOURCE, text))
    try:
        place.files.make_dirs(folder)
        place.files.append_text(os.path.join(folder, ERRORS_LOG), line + text_lines.LINE_END)
    except OSError:
        return


def audit_swept_marker(place: Sweep, name: str, transcript_path: str, clear: Record) -> tuple[str, Record]:
    try:
        offset = max(text_lines.FILE_START, place.files.size(transcript_path) - SWEEP_MARGIN_BYTES)
    except OSError:
        offset = text_lines.FILE_START
    return (
        audit_folder(place.root, name) + SWEPT_JSON,
        {
            MARKER_TRANSCRIPT: transcript_path,
            MARKER_OFFSET: offset,
            MARKER_CLEARED_AT: clear.get(claude_code_protocol.TIMESTAMP),
        },
    )


def removed_paths(place: Sweep, names: Iterable[str], cleared_at: float | None) -> tuple[list[str], list[str]]:
    removed: list[str] = []
    left: list[str] = []
    for name in names:
        for path in goal_bound_paths(place.root, name, place.local_root):
            if place.files.entry_exists(path) and not written_after(path, cleared_at, place.files):
                (removed if remove(path, place) else left).append(path)
    return removed, left


def sweep(session_id: str | None, transcript_path: str | None, place: Sweep | Adapters) -> list[str]:
    place = built(place, process_sweep)
    if not transcript_path or not place.files.is_file(transcript_path):
        return []
    clear = newest_clear(transcript_path, place)
    if clear is None or not clear.get(claude_code_protocol.UUID):
        return []
    names = session_names(session_id, transcript_path)
    if swept_marker(latch_path(place.local_root, next(iter(names))), place.files) == clear[claude_code_protocol.UUID]:
        return []
    removed, left = removed_paths(place, names, clear_seconds(clear))
    record_sweep(place, next(iter(names)), transcript_path, clear, removed, all_removed=not left)
    return removed


def record_sweep(
    place: Sweep, name: str, transcript_path: str, clear: Record, removed: list[str], all_removed: bool
) -> None:
    if audit_folder(place.root, name) in removed:
        failed = write_json(*audit_swept_marker(place, name, transcript_path, clear), place.files)
        if failed:
            log_error(place, name, MARKER_NOT_WRITTEN + failed)
    if all_removed:
        failed = write_latch(latch_path(place.local_root, name), clear, place.files)
        if failed:
            log_error(place, name, LATCH_NOT_WRITTEN + failed)


def process_sweep(adapters: Adapters) -> Sweep:
    from harness.transcripts import folding, queries

    def fold(
        transcript_path: str | None, kind: str, needles: Sequence[bytes], initial: Callable[[], Record], step: Step
    ) -> Record:
        folded = folding.fold(transcript_path, kind, queries.PROMPTS, needles, initial, step, transcripts=adapters)
        return initial() if folded is None else folded

    root = claude_temp.account_root_of(adapters)
    return Sweep(root=root, local_root=root, files=adapters.files, fold=fold, now=lambda: datetime.now(UTC))
