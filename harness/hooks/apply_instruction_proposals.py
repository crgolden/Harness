import difflib
import json
import re
from collections.abc import Iterable, Mapping
from typing import Any, Protocol

from harness.ports import RealPaths
from harness.shared import (
    allowed_paths,
    claude_code_protocol,
    exit_codes,
    path_parts,
    session_home,
    sha256_digest,
    text_lines,
)

NAME_GROUP = "name"
ONE_OCCURRENCE = 1
NO_OCCURRENCE = 0

READY = "READY"
STALE = "STALE"
SKIPPED = "SKIPPED"
AMBIGUOUS = "AMBIGUOUS"
BY_HAND = "BY-HAND"
MISSING = "MISSING"
NOT_FOUND = "NOT-FOUND"
OUTSIDE = "OUTSIDE"

KIND = "audit-edit"
KIND_FIELD = "kind"
SHA256 = "sha256"
TARGET = "target"
EDIT = "edit"
OLD = "old"
NEW = "new"
WHY = "why"
CRLF = "\r\n"
PERCENT = "%"
LIVE = "live"
PROPOSED = "proposed"
RE_VARIABLE = re.compile(r"%(?P<name>[^%]+)%")

NO_TARGET = "(no target)"
SKIPPED_DETAIL = "kind is {kind!r}"
OUTSIDE_DETAIL = "{target}: outside every folder a command may open"
STALE_DETAIL = "{target}: sha256 differs from the row's, so the file changed after the audit"
BY_HAND_DETAIL = "{target}: free-text edit: {edit}"
NOT_FOUND_DETAIL = "{target}: the old text does not occur"
AMBIGUOUS_DETAIL = "{target}: the old text occurs {count} times"
READY_DETAIL = "{target}: {why}"
ROW_LINE = "{verdict:<10} {doc_id}  {detail}"
NO_ROWS = "No exported rows under {folder}."
USAGE = "usage: apply_instruction_proposals_cli.py <folder of exported handoffs rows>"
USAGE_EXIT = 2
ARGUMENTS = 1


class ProposalFiles(RealPaths, Protocol):
    def is_dir(self, path: str) -> bool: ...

    def is_file(self, path: str) -> bool: ...

    def files_under(self, folder: str) -> list[str]: ...

    def read_text(self, path: str, *, errors: str = text_lines.STRICT) -> str: ...

    def read_bytes(self, path: str) -> bytes: ...


def expand_variables(text: str, environ: Mapping[str, str]) -> str:
    return RE_VARIABLE.sub(lambda found: environ.get(found[NAME_GROUP], found.group()), text)


def row_of(path: str, files: ProposalFiles) -> tuple[str, dict[str, Any]]:
    document = json.loads(files.read_text(path))
    row = (
        document.get(claude_code_protocol.DOCUMENT_DATA)
        if isinstance(document.get(claude_code_protocol.DOCUMENT_DATA), dict)
        else document
    )
    return path_parts.stem(path), row


def text_of(data: bytes) -> str:
    return data.decode(text_lines.UTF8, text_lines.REPLACE).replace(CRLF, text_lines.LINE_END)


def verdict(
    row: dict[str, Any], files: ProposalFiles, allowed: Iterable[str], environ: Mapping[str, str]
) -> tuple[str, str, list[str]]:
    if row.get(KIND_FIELD) != KIND:
        return SKIPPED, SKIPPED_DETAIL.format(kind=row.get(KIND_FIELD)), []
    given = row.get(TARGET)
    if not given:
        return MISSING, NO_TARGET, []
    named = expand_variables(str(given), environ)
    if PERCENT in named:
        return MISSING, named, []
    target = allowed_paths.payload_path_in(named, allowed, files)
    if target is None:
        return OUTSIDE, OUTSIDE_DETAIL.format(target=named), []
    if not files.is_file(target):
        return MISSING, target, []
    data = files.read_bytes(target)
    recorded = row.get(SHA256)
    if not recorded or sha256_digest.hex_of(data).lower() != str(recorded).lower():
        return STALE, STALE_DETAIL.format(target=target), []
    return edit_verdict(target, data, row)


def edit_verdict(target: str, data: bytes, row: dict[str, Any]) -> tuple[str, str, list[str]]:
    edit = row.get(EDIT)
    if not (isinstance(edit, dict) and isinstance(edit.get(OLD), str | None) and isinstance(edit.get(NEW), str)):
        return BY_HAND, BY_HAND_DETAIL.format(target=target, edit=edit), []
    live = text_of(data)
    given = edit.get(OLD)
    old, new = given.replace(CRLF, text_lines.LINE_END) if given else None, edit[NEW].replace(CRLF, text_lines.LINE_END)
    count = live.count(old) if old else ONE_OCCURRENCE
    if count == NO_OCCURRENCE:
        return NOT_FOUND, NOT_FOUND_DETAIL.format(target=target), []
    if count > ONE_OCCURRENCE:
        return AMBIGUOUS, AMBIGUOUS_DETAIL.format(target=target, count=count), []
    proposed = live.replace(old, new, ONE_OCCURRENCE) if old else live + new
    diff = list(difflib.unified_diff(live.splitlines(True), proposed.splitlines(True), fromfile=LIVE, tofile=PROPOSED))
    why = row.get(WHY)
    return READY, READY_DETAIL.format(target=target, why=why) if why else target, diff


def run(
    arguments: list[str], files: ProposalFiles, allowed: Iterable[str], environ: Mapping[str, str]
) -> tuple[int, list[str], str | None]:
    if len(arguments) != ARGUMENTS or not files.is_dir(next(iter(arguments))):
        return USAGE_EXIT, [], USAGE + text_lines.LINE_END
    folder = next(iter(arguments))
    paths = sorted(path for path in files.files_under(folder) if path.endswith(session_home.JSON_SUFFIX))
    if not paths:
        return exit_codes.SUCCEEDED, [NO_ROWS.format(folder=folder) + text_lines.LINE_END], None
    report = []
    for path in paths:
        doc_id, row = row_of(path, files)
        result, detail, diff = verdict(row, files, allowed, environ)
        report.append(ROW_LINE.format(verdict=result, doc_id=doc_id, detail=detail) + text_lines.LINE_END)
        report.extend(diff)
    return exit_codes.SUCCEEDED, report, None
