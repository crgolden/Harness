import functools
import json
import os
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from harness import ports
from harness.hooks import goal_pin, stop_bugged
from harness.shared import claude_temp, session_home, text_lines, utc_marks
from harness.shared.adapter_set import Adapters, built
from harness.shared.safe_names import safe_name
from harness.transcripts import handle, session

SWEPT_JSON = ".swept.json"
LATCH_SUFFIX = ".goal-cleared.json"
LATCH_UUID = "uuid"
LATCH_AT = "at"
MARKER_OFFSET = "offset"
MARKER_CLEARED_AT = "clearedAt"
ERRORS_LOG = "errors.log"
LOG_FIELDS = "\t"
LOG_SOURCE = "goal-clear"
MARKER_NOT_WRITTEN = "swept marker not written: "
LATCH_NOT_WRITTEN = "latch not written: "
WRITE_FAILED = "{path}: {error}"

type Record = dict[str, Any]


class SweepFiles(ports.TreeRemoval, Protocol):
    def is_file(self, path: str) -> bool: ...

    def remove(self, path: str) -> None: ...

    def modified(self, path: str) -> float: ...

    def read_text(self, path: str) -> str: ...

    def write_text(self, path: str, text: str) -> None: ...

    def make_dirs(self, path: str) -> None: ...

    def append_text(self, path: str, text: str) -> None: ...


@dataclass(frozen=True)
class Sweep:
    root: str
    local_root: str
    files: SweepFiles
    newest_clear: Callable[[handle.Session], session.LocalCommand | None]
    mark: Callable[[handle.Session], session.TranscriptMark]
    now: Callable[[], datetime]
    platform: str = os.name


def newest_clear(transcript: handle.Session, place: Sweep) -> session.LocalCommand | None:
    return place.newest_clear(transcript)


def session_names(session_id: str | None, transcript: handle.Session) -> list[str]:
    names = [safe_name(name) for name in (session_id, session.known_session_id(transcript)) if name]
    return list(dict.fromkeys(names))


def goal_bound_paths(root: str, name: str, local_root: str) -> list[str]:
    stop_hook = os.path.join(local_root, claude_temp.CLAUDE_STOP_HOOK)
    cadence = os.path.join(local_root, claude_temp.GATE_CADENCE_CACHE)
    return [
        os.path.join(root, claude_temp.WORK_PRODUCTS, name + session_home.JSON_SUFFIX),
        os.path.join(root, claude_temp.WORK_PRODUCTS, name + session_home.JSON_SUFFIX + claude_temp.EVENTS_SUFFIX),
        os.path.join(cadence, claude_temp.WORK_PRODUCTS, name + claude_temp.STANDING_SUFFIX),
        os.path.join(stop_hook, name + session_home.JSON_SUFFIX),
        os.path.join(stop_hook, name + session_home.QUESTION_SUFFIX),
        os.path.join(stop_hook, name + goal_pin.GOAL_JSON),
        stop_bugged.verdict_path(stop_hook, name),
        audit_folder(root, name),
    ]


def audit_folder(root: str, name: str) -> str:
    return os.path.join(root, claude_temp.AUDITS, claude_temp.SESSION_AUDIT, name)


def latch_path(root: str, name: str) -> str:
    return os.path.join(root, claude_temp.CLAUDE_STOP_HOOK, name + LATCH_SUFFIX)


def swept_marker(path: str, files: SweepFiles) -> Any:
    try:
        latch = json.loads(files.read_text(path))
    except OSError, ValueError:
        return None
    return latch.get(LATCH_UUID) if isinstance(latch, dict) else None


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


def clear_seconds(clear: session.LocalCommand) -> float | None:
    return None if clear.at is None else clear.at.timestamp()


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


def cleared_stamp(clear: session.LocalCommand) -> str | None:
    return None if clear.at is None else utc_marks.record_stamp(clear.at)


def write_latch(path: str, clear: session.LocalCommand, files: SweepFiles) -> str | None:
    return write_json(path, {LATCH_UUID: clear.uuid, LATCH_AT: cleared_stamp(clear)}, files)


def log_error(place: Sweep, name: str, text: str) -> None:
    folder = os.path.join(place.local_root, claude_temp.CLAUDE_STOP_HOOK)
    line = LOG_FIELDS.join((place.now().astimezone().isoformat(), name, LOG_SOURCE, text))
    try:
        place.files.make_dirs(folder)
        place.files.append_text(os.path.join(folder, ERRORS_LOG), line + text_lines.LINE_END)
    except OSError:
        return


def audit_swept_marker(
    place: Sweep, name: str, transcript: handle.Session, clear: session.LocalCommand
) -> tuple[str, Record]:
    return (
        audit_folder(place.root, name) + SWEPT_JSON,
        {
            MARKER_OFFSET: place.mark(transcript),
            MARKER_CLEARED_AT: cleared_stamp(clear),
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


def sweep(session_id: str | None, transcript: handle.Session, place: Sweep | Adapters) -> list[str]:
    place = built(place, process_sweep)
    if not transcript:
        return []
    clear = newest_clear(transcript, place)
    if clear is None:
        return []
    names = session_names(session_id, transcript)
    if swept_marker(latch_path(place.local_root, next(iter(names))), place.files) == clear.uuid:
        return []
    removed, left = removed_paths(place, names, clear_seconds(clear))
    record_sweep(place, next(iter(names)), transcript, clear, removed, all_removed=not left)
    return removed


def record_sweep(
    place: Sweep,
    name: str,
    transcript: handle.Session,
    clear: session.LocalCommand,
    removed: list[str],
    all_removed: bool,
) -> None:
    if audit_folder(place.root, name) in removed:
        marker, swept = audit_swept_marker(place, name, transcript, clear)
        failed = write_json(marker, swept, place.files)
        if failed:
            log_error(place, name, MARKER_NOT_WRITTEN + failed)
    if all_removed:
        failed = write_latch(latch_path(place.local_root, name), clear, place.files)
        if failed:
            log_error(place, name, LATCH_NOT_WRITTEN + failed)


def process_sweep(adapters: Adapters) -> Sweep:
    def found_clear(transcript: handle.Session) -> session.LocalCommand | None:
        return session.known_unless_missing(session.newest_goal_clear(transcript, transcripts=adapters), None)

    root = claude_temp.account_root_of(adapters)
    return Sweep(
        root=root,
        local_root=root,
        files=adapters.files,
        newest_clear=found_clear,
        mark=functools.partial(session.sweep_mark, transcripts=adapters),
        now=lambda: datetime.now(UTC),
    )
