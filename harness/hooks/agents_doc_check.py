import math
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from harness import ports
from harness.ports import ErrorRecorder
from harness.shared import env_names, messages, plain_words, session_home, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

NO_LINES = 0
SHOWN_FROM_GROUP = 1
SHOWN_TO_GROUP = 2

DENY = "deny"
DEFER = "defer"
REPO_SLOT = "{repo}"
PARTIAL_VIEW = "PARTIAL view"
SHOWING_LINES = "showing lines "
SPAN_DASH = "-"
LINES_OF = " of "
NUMBER = r"(\d+)"
RE_TRUNCATED = re.compile(
    re.escape(PARTIAL_VIEW)
    + r"[^\n]*?"
    + re.escape(SHOWING_LINES)
    + NUMBER
    + re.escape(SPAN_DASH)
    + NUMBER
    + re.escape(LINES_OF)
    + r"\d+"
)

REASON_TEMPLATE = messages.Message(
    "agents_doc_check.REASON_TEMPLATE",
    "Blocked: you are about to edit {path} but have not read {agents_doc}, the agent guide of {repo}, in this "
    "session. Read it in full first - Read the whole file, no limit and no offset. A grep is NOT a read: grepping "
    "for the wrong keyword returns 'No matches found', which says nothing about whether the file is useful, and "
    "treating that as permission to skip it is the exact failure this gate exists to stop. That file carries what "
    "an edit in the repo must know. Read {agents_doc} now, then retry this edit. Any change to this hook must be "
    "verified with tests/hooks/test_agents_doc_gate.py.",
)

type Range = tuple[int, int | None]


class DocFiles(ports.PathChecks, ports.FileChecks, Protocol):
    def read_lines(self, path: str, errors: str) -> list[str]: ...


@dataclass(frozen=True)
class Reads:
    files: DocFiles
    doc_reads: Callable[[handle.Session, str], list[session.FileRead] | session.Unavailable]
    record_error: ErrorRecorder


@dataclass(frozen=True)
class DocCheck:
    workspace: str
    reads: Reads
    guide: str | None = None


def split_repo(file_path: str | None, workspace_root: str | None) -> str | None:
    if not file_path or not workspace_root:
        return None
    try:
        relative = os.path.relpath(os.path.abspath(file_path), workspace_root)
    except ValueError:
        return None
    if relative.startswith(os.pardir):
        return None
    head = plain_words.before(relative, os.sep)
    if not head or head == os.curdir:
        return None
    return head


def find_workspace_root(file_path: str | None, cwd: str | None, workspace: str) -> str | None:
    for candidate in (file_path, cwd):
        if candidate and split_repo(candidate, workspace) is not None:
            return workspace
    return None


def shown_span(text: str | None) -> Range | None:
    match = RE_TRUNCATED.search(text) if text else None
    return (int(match.group(SHOWN_FROM_GROUP)), int(match.group(SHOWN_TO_GROUP))) if match else None


def count_lines(path: str, reads: Reads) -> int:
    try:
        return len(reads.files.read_lines(path, text_lines.REPLACE))
    except OSError as hook_error:
        reads.record_error(hook_error)
        return NO_LINES


def is_doc(read: str, agents_doc: str) -> bool:
    return os.path.normcase(os.path.abspath(read)) == os.path.normcase(agents_doc)


def read_ranges(found: list[session.FileRead]) -> list[Range]:
    return [shown_span(read.shown) or read_range(read.limit, read.offset) for read in found]


def read_range(limit: int | None, offset: int | None) -> Range:
    start = offset if offset else text_lines.FIRST_LINE
    return start, None if limit is None else start + limit - text_lines.ONE_LINE


def range_order(span: Range) -> tuple[int, float]:
    start, end = span
    return start, math.inf if end is None else end


def covers(ranges: list[Range], total: int) -> bool:
    reached = NO_LINES
    for start, end in sorted(ranges, key=range_order):
        if start > reached + text_lines.ONE_LINE:
            return False
        if end is None:
            return True
        reached = max(reached, end)
        if reached >= total:
            return True
    return reached >= total


def has_full_read(transcript: handle.Session, agents_doc: str, reads: Reads) -> bool:
    found = reads.doc_reads(transcript, agents_doc)
    if found is session.Unavailable.MISSING:
        return True
    ranges = read_ranges(session.otherwise(found, []))
    if not ranges:
        return False
    if any(end is None and start <= text_lines.FIRST_LINE for start, end in ranges):
        return True
    total = count_lines(agents_doc, reads)
    return total > NO_LINES and covers(ranges, total)


def guide_path(template: str, repo: str) -> str:
    return template.replace(REPO_SLOT, repo)


def evaluate(
    file_path: str, cwd: str | None, transcript: handle.Session, *, check: DocCheck | Adapters
) -> tuple[str, messages.Text | None]:
    check = built(check, process_check)
    files = check.reads.files
    workspace_root = find_workspace_root(file_path, cwd, check.workspace)
    repo = split_repo(file_path, workspace_root)
    if not workspace_root or not repo or not check.guide:
        return DEFER, None
    agents_doc = session_home.workspace_path(guide_path(check.guide, repo), workspace_root)
    if not agents_doc or not files.is_file(agents_doc):
        return DEFER, None
    if not transcript:
        return DEFER, None
    if has_full_read(transcript, agents_doc, check.reads):
        return DEFER, None
    return DENY, messages.text(REASON_TEMPLATE, path=file_path, repo=repo, agents_doc=agents_doc)


def process_reads(adapters: Adapters) -> Reads:
    def doc_reads(transcript: handle.Session, agents_doc: str) -> list[session.FileRead] | session.Unavailable:
        return session.file_reads_since_compaction(
            transcript, lambda read: is_doc(read, agents_doc), transcripts=adapters
        )

    return Reads(files=adapters.files, doc_reads=doc_reads, record_error=adapters.record)


def process_check(adapters: Adapters) -> DocCheck:
    return DocCheck(
        workspace=session_home.workspace_root(adapters.environ),
        reads=process_reads(adapters),
        guide=adapters.environ.get(env_names.HARNESS_REPO_GUIDE),
    )
