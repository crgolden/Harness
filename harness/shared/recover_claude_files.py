import argparse
import os
import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Protocol

from harness.ports import FolderChecks, RealPaths
from harness.shared import allowed_paths, claude_code_protocol, exit_codes, text_lines, workspace_names
from harness.transcripts import session

HALF = 2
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
FILE_KEYS = session.FileKeys(PATH_KEYS, CONTENT_KEYS)
DRIVE_COLON = ":"
SKIPPED_SEGMENTS = (os.curdir, os.pardir)
PARAGRAPH_BREAK = "\n\n"
FILE_HISTORY = "file-history"
ERROR_OPENING = "<tool_use_error>"
FALLBACK_NAME = "recovered.bin"
MIN_CAPTURE = 20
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

    def stream_lines(self, path: str, errors: str = text_lines.STRICT) -> Iterator[str]: ...

    def modified(self, path: str) -> float: ...

    def make_dirs(self, path: str) -> None: ...

    def write_bytes(self, path: str, data: bytes) -> None: ...


@dataclass(frozen=True)
class Places:
    config: str
    projects: str
    workspace: str
    allowed: Sequence[str]


def strip_line_numbers(text: str) -> str:
    lines = text.splitlines()
    sample = lines[:SAMPLE_LINES]
    hits = len([line for line in sample if LINE_NUMBER_PREFIX.match(line)])
    if hits >= max(MIN_NUMBERED, len(sample) // HALF):
        return "\n".join(LINE_NUMBER_PREFIX.sub("", line) for line in lines)
    return text


def harvest(seen: session.FileSeen, found: dict[str, str]) -> None:
    if len(seen.text) <= MIN_CAPTURE:
        return
    if not seen.from_result:
        keep(found, seen.path, seen.text)
    elif not seen.text.startswith(ERROR_OPENING):
        keep(found, seen.path, strip_line_numbers(seen.text))


def flatten(path: str) -> str:
    parts = [segment for segment in SEGMENT_SEPARATORS.split(path) if segment and segment not in SKIPPED_SEGMENTS]
    parts = [segment.removesuffix(DRIVE_COLON) for segment in parts]
    return os.path.join(*parts) if parts else FALLBACK_NAME


def keep(found: dict[str, str], path: str, text: str) -> None:
    previous = found.get(path)
    if previous is None or len(text) > len(previous):
        found[path] = text


def build_index(root: str, files: RecoveryFiles) -> tuple[dict[str, str], int]:
    found: dict[str, str] = {}
    count = NO_TRANSCRIPTS
    for found_transcript in session.transcripts_under(root, files=files):
        count += ONE_TRANSCRIPT
        try:
            seen = session.files_seen(found_transcript.transcript, FILE_KEYS, files=files)
        except OSError:
            continue
        for each in seen:
            harvest(each, found)
    return found, count


def describe_age(oldest: datetime, now: datetime) -> str:
    days, rest = divmod(now - oldest, DAY)
    return AGE.format(oldest=oldest, days=days, hours=rest // HOUR)


def presence(folder: str, files: RecoveryFiles) -> str:
    return PRESENT if files.is_dir(folder) else ABSENT


def source_paragraphs(places: Places, files: RecoveryFiles, now: datetime) -> list[str]:
    stamps = [transcript.modified for transcript in session.transcripts_under(places.projects, files=files)]
    transcripts = [
        TRANSCRIPTS_HEADING,
        FOLDER_LINE.format(folder=places.projects),
        TRANSCRIPT_COUNT.format(count=len(stamps)),
    ]
    if stamps:
        transcripts.append(OLDEST.format(age=describe_age(min(stamps).astimezone(now.tzinfo), now)))
    transcripts.append(TRANSCRIPTS_AGE_OUT)
    history = os.path.join(places.config, FILE_HISTORY)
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
    found, scanned = build_index(projects or places.projects, files)
    summary = SCANNED.format(count=scanned, paths=len(found))
    if options.list:
        return exit_codes.SUCCEEDED, [summary, *list_paragraphs(found, options.filter)]
    if options.recover:
        code, recovered = recover(found, options.recover, out, options.dry_run, files)
        return code, [summary, *recovered]
    return exit_codes.SUCCEEDED, [summary, command.format_help()]
