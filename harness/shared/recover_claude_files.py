import argparse
import json
import os
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, Protocol

from harness.ports import FolderChecks, RealPaths
from harness.shared import allowed_paths, claude_code_protocol, claude_temp, exit_codes, text_lines, workspace_names

HALF = 2
TOP_DEPTH = 0
ONE_LEVEL = 1
NO_TRANSCRIPTS = 0
ONE_TRANSCRIPT = 1
PROJECTS_HELP = "transcript root (default ~/.claude/projects)"
SOURCES_HELP = "report recovery surfaces and exit"
LIST_HELP = "list every recoverable file path"
FILTER_HELP = "substring filter for --list"
RECOVER_HELP = "recover paths containing this substring"
OUT_HELP = "output directory for --recover"
DRY_RUN_HELP = "with --recover, report without writing"

LINE_NUMBER_PREFIX = re.compile(r"^\s*\d+\t")
SEGMENT_SEPARATORS = re.compile(r"[\\/]+")
CONTENT_KEYS = (claude_code_protocol.CONTENT, claude_code_protocol.NEW_STRING)
PATH = "path"
PATH_KEYS = (claude_code_protocol.FILE_PATH, PATH, claude_code_protocol.NOTEBOOK_PATH)
TYPE = "type"
TEXT = "text"
DRIVE_COLON = ":"
SKIPPED_SEGMENTS = (os.curdir, os.pardir)
PARAGRAPH_BREAK = "\n\n"
PROJECTS = "projects"
FILE_HISTORY = "file-history"
RECORD_OPENING = "{"
ERROR_OPENING = "<tool_use_error>"
FALLBACK_NAME = "recovered.bin"
MIN_CAPTURE = 20
MAX_DEPTH = 16
SAMPLE_LINES = 25
MIN_NUMBERED = 3
DAY = timedelta(days=1)
HOUR = timedelta(hours=1)

PROJECTS_OPTION = "--projects"
SOURCES_OPTION = "--sources"
LIST_OPTION = "--list"
FILTER_OPTION = "--filter"
RECOVER_OPTION = "--recover"
OUT_OPTION = "--out"
DRY_RUN_OPTION = "--dry-run"
STORE_TRUE = "store_true"

NEEDS_OUT = "--recover requires --out (or --dry-run)"
SCANNED = "scanned {count} transcript(s); {paths} recoverable file path(s)"
LISTED = "  {size:>9} chars  {path}"
LIST_COUNT = "  {count} path(s)"
LIST_MATCHING = " matching {wanted!r}"
NO_MATCH = "  no recoverable path contains {wanted!r}"
WOULD_WRITE = "  would write {size:>9} chars  {path}"
WROTE = "  wrote {size:>9} chars  {path}"
SKIPPED = "  skipped {path}: it names a file outside {out}"
RECOVERED_COUNT = "  {count} file(s)"
AGE = "{oldest:%Y-%m-%d %H:%M} ({days}d {hours}h old)"
PRESENT = "present"
ABSENT = "ABSENT"
SOURCES_HEADING = "Recovery surfaces, best first"
TRANSCRIPTS_HEADING = "1. Session transcripts"
FOLDER_LINE = "   {folder}"
TRANSCRIPT_COUNT = "   {count} transcript(s)"
OLDEST = "   oldest {age}"
TRANSCRIPTS_AGE_OUT = "   Claude Code's cleanupPeriodDays setting ages these out."
HISTORY_HEADING = "2. Claude Code file-history (contents of files Claude edited)"
HISTORY_LINE = "   {folder}: {state}  (also age-pruned)"
VERSIONS_HEADING = "3. Syncthing .stversions (workspace files only, NOT ~/.claude)"
VERSIONS_LINE = "   {folder}: {state}"
OTHER_SURFACES = (
    "4. OneDrive online recycle bin - server side only, no local path.\n"
    "   Reachable via the web UI or Graph. 30 days personal / 93 days business.",
    "5. Windows Server Backup - CHECK THE VOLUME LIST FIRST.\n"
    "   When ~/.claude is a junction onto a drive the backup set leaves out, no backup\n"
    "   version holds any Claude Code artifact. Read the volume list with:\n"
    "     wbadmin get items -version:<id>",
    "6. Windows Recycle Bin - useless when the files were removed with Remove-Item -Force,\n"
    "   which bypasses it entirely.",
)


class RecoveryFiles(FolderChecks, RealPaths, Protocol):
    def walk(self, root: str) -> Iterator[tuple[str, list[str], list[str]]]: ...

    def read_bytes(self, path: str) -> bytes: ...

    def modified(self, path: str) -> float: ...

    def make_dirs(self, path: str) -> None: ...

    def write_bytes(self, path: str, data: bytes) -> None: ...


@dataclass(frozen=True)
class Places:
    profile: str
    workspace: str
    allowed: Sequence[str]

    @property
    def home(self) -> str:
        return os.path.join(self.profile, claude_temp.CLAUDE_FOLDER)


def transcript_files(root: str, files: RecoveryFiles) -> Iterator[str]:
    if not files.is_dir(root):
        return
    for folder, _, names in files.walk(root):
        for name in names:
            if name.endswith(claude_code_protocol.TRANSCRIPT_SUFFIX):
                yield os.path.join(folder, name)


def strip_line_numbers(text: str) -> str:
    lines = text.splitlines()
    sample = lines[:SAMPLE_LINES]
    hits = len([line for line in sample if LINE_NUMBER_PREFIX.match(line)])
    if hits >= max(MIN_NUMBERED, len(sample) // HALF):
        return "\n".join(LINE_NUMBER_PREFIX.sub("", line) for line in lines)
    return text


def result_text(node: dict[str, Any]) -> str | None:
    content = node.get(claude_code_protocol.CONTENT)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [text for part in content if isinstance(part, dict) and (text := part.get(TEXT))]
        return text_lines.LINE_END.join(parts) if parts else None
    return None


def harvest(node: object, ids: dict[str, str], found: dict[str, str], depth: int = TOP_DEPTH) -> None:
    if depth > MAX_DEPTH:
        return
    if isinstance(node, list):
        for item in node:
            harvest(item, ids, found, depth + ONE_LEVEL)
        return
    if not isinstance(node, dict):
        return
    kind = node.get(TYPE)
    if kind == claude_code_protocol.TOOL_USE:
        harvest_tool_use(node, ids, found)
    elif kind == claude_code_protocol.TOOL_RESULT:
        harvest_tool_result(node, ids, found)
    for value in node.values():
        harvest(value, ids, found, depth + ONE_LEVEL)


def harvest_tool_use(node: dict[str, Any], ids: dict[str, str], found: dict[str, str]) -> None:
    params = node.get(claude_code_protocol.TOOL_INPUT_FIELD) or {}
    path = next((params[key] for key in PATH_KEYS if isinstance(params.get(key), str)), None)
    if not path:
        return
    use_id = node.get(claude_code_protocol.BLOCK_ID)
    if use_id:
        ids[use_id] = path
    for key in CONTENT_KEYS:
        value = params.get(key)
        if isinstance(value, str) and len(value) > MIN_CAPTURE:
            keep(found, path, value)


def harvest_tool_result(node: dict[str, Any], ids: dict[str, str], found: dict[str, str]) -> None:
    tool_use_id = node.get(claude_code_protocol.TOOL_USE_ID)
    path = ids.get(tool_use_id) if isinstance(tool_use_id, str) else None
    if not path:
        return
    text = result_text(node)
    if text and len(text) > MIN_CAPTURE and not text.startswith(ERROR_OPENING):
        keep(found, path, strip_line_numbers(text))


def flatten(path: str) -> str:
    parts = [segment for segment in SEGMENT_SEPARATORS.split(path) if segment and segment not in SKIPPED_SEGMENTS]
    parts = [segment.removesuffix(DRIVE_COLON) for segment in parts]
    return os.path.join(*parts) if parts else FALLBACK_NAME


def keep(found: dict[str, str], path: str, text: str) -> None:
    previous = found.get(path)
    if previous is None or len(text) > len(previous):
        found[path] = text


def build_index(root: str, files: RecoveryFiles) -> tuple[dict[str, str], int]:
    ids: dict[str, str] = {}
    found: dict[str, str] = {}
    count = NO_TRANSCRIPTS
    for path in transcript_files(root, files):
        count += ONE_TRANSCRIPT
        try:
            raw = files.read_bytes(path).decode(text_lines.UTF8, text_lines.REPLACE)
        except OSError:
            continue
        for line in raw.splitlines():
            line = line.strip()
            if not line.startswith(RECORD_OPENING):
                continue
            try:
                harvest(json.loads(line), ids, found)
            except json.JSONDecodeError:
                continue
    return found, count


def describe_age(oldest: datetime, now: datetime) -> str:
    days, rest = divmod(now - oldest, DAY)
    return AGE.format(oldest=oldest, days=days, hours=rest // HOUR)


def presence(folder: str, files: RecoveryFiles) -> str:
    return PRESENT if files.is_dir(folder) else ABSENT


def source_paragraphs(places: Places, files: RecoveryFiles, now: datetime) -> list[str]:
    projects = os.path.join(places.home, PROJECTS)
    stamps = [files.modified(path) for path in transcript_files(projects, files)]
    transcripts = [TRANSCRIPTS_HEADING, FOLDER_LINE.format(folder=projects), TRANSCRIPT_COUNT.format(count=len(stamps))]
    if stamps:
        transcripts.append(OLDEST.format(age=describe_age(datetime.fromtimestamp(min(stamps), now.tzinfo), now)))
    transcripts.append(TRANSCRIPTS_AGE_OUT)
    history = os.path.join(places.home, FILE_HISTORY)
    versions = os.path.join(places.workspace, workspace_names.SYNC_VERSIONS)
    return [
        SOURCES_HEADING,
        text_lines.LINE_END.join(transcripts),
        text_lines.LINE_END.join(
            [HISTORY_HEADING, HISTORY_LINE.format(folder=history, state=presence(history, files))]
        ),
        text_lines.LINE_END.join(
            [VERSIONS_HEADING, VERSIONS_LINE.format(folder=versions, state=presence(versions, files))]
        ),
        *OTHER_SURFACES,
    ]


def list_paragraphs(found: dict[str, str], wanted: str | None) -> list[str]:
    rows = sorted((path, len(text)) for path, text in found.items() if not wanted or wanted.lower() in path.lower())
    listed = [text_lines.LINE_END.join(LISTED.format(size=size, path=path) for path, size in rows)] if rows else []
    count = LIST_COUNT.format(count=len(rows))
    return [*listed, count + LIST_MATCHING.format(wanted=wanted) if wanted else count]


def recover(
    found: dict[str, str], wanted: str, out: str | None, dry_run: bool, files: RecoveryFiles
) -> tuple[int, list[str]]:
    needle = wanted.lower()
    matches = {path: text for path, text in found.items() if needle in path.lower()}
    if not matches:
        return exit_codes.FAILED, [NO_MATCH.format(wanted=wanted)]
    lines: list[str] = []
    for path, text in sorted(matches.items()):
        flat = flatten(path)
        if dry_run or out is None:
            lines.append(WOULD_WRITE.format(size=len(text), path=flat))
        else:
            lines.append(write_recovered(out, flat, text, files))
    return exit_codes.SUCCEEDED, [text_lines.LINE_END.join(lines), RECOVERED_COUNT.format(count=len(matches))]


def write_recovered(out: str, flat: str, text: str, files: RecoveryFiles) -> str:
    try:
        target = allowed_paths.confined_in(os.path.join(out, flat), [out], files)
    except ValueError:
        return SKIPPED.format(path=flat, out=out)
    files.make_dirs(os.path.dirname(target))
    files.write_bytes(target, text.encode(text_lines.UTF8))
    return WROTE.format(size=len(text), path=target)


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(PROJECTS_OPTION, default=None, help=PROJECTS_HELP)
    found.add_argument(SOURCES_OPTION, action=STORE_TRUE, help=SOURCES_HELP)
    found.add_argument(LIST_OPTION, action=STORE_TRUE, help=LIST_HELP)
    found.add_argument(FILTER_OPTION, default=None, help=FILTER_HELP)
    found.add_argument(RECOVER_OPTION, default=None, help=RECOVER_HELP)
    found.add_argument(OUT_OPTION, default=None, help=OUT_HELP)
    found.add_argument(DRY_RUN_OPTION, action=STORE_TRUE, help=DRY_RUN_HELP)
    return found


def confine(command: argparse.ArgumentParser, value: str | None, places: Places, files: RecoveryFiles) -> str | None:
    if value is None:
        return None
    try:
        return allowed_paths.confined_in(value, places.allowed, files)
    except ValueError as refusal:
        command.error(str(refusal))


def run(arguments: Sequence[str], places: Places, files: RecoveryFiles, now: datetime) -> tuple[int, list[str]]:
    command = parser()
    options = command.parse_args(arguments)
    projects = confine(command, options.projects, places, files)
    out = confine(command, options.out, places, files)
    if options.sources:
        return exit_codes.SUCCEEDED, source_paragraphs(places, files, now)
    if options.recover and not out and not options.dry_run:
        command.error(NEEDS_OUT)
    found, scanned = build_index(projects or os.path.join(places.home, PROJECTS), files)
    summary = SCANNED.format(count=scanned, paths=len(found))
    if options.list:
        return exit_codes.SUCCEEDED, [summary, *list_paragraphs(found, options.filter)]
    if options.recover:
        code, recovered = recover(found, options.recover, out, options.dry_run, files)
        return code, [summary, *recovered]
    return exit_codes.SUCCEEDED, [summary, command.format_help()]
