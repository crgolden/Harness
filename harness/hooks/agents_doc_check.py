import json
import math
import os
import re
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.ports import ErrorRecorder
from harness.shared import claude_code_protocol, env_names, messages, plain_words, session_home, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import folding, store

NO_LINES = 0
SHOWN_FROM_GROUP = 1
SHOWN_TO_GROUP = 2

DENY = "deny"
DEFER = "defer"
BLOCK_NAME = "name"
BLOCK_INPUT = "input"
LIMIT = "limit"
OFFSET = "offset"
PART_TEXT = "text"
PART_JOIN = " "
REPO_SLOT = "{repo}"
RANGES = "ranges"
WHOLE = "whole"
FOLD_KIND = "doc reads\0"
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

type Record = dict[str, Any]
type Range = tuple[int, int | None]
type Step = Callable[[dict[str, Any], Record], dict[str, Any]]
type Fold = Callable[[str, str, Sequence[bytes], Callable[[], dict[str, Any]], Step], dict[str, Any]]


class DocFiles(ports.PathChecks, ports.FileChecks, Protocol):
    def read_lines(self, path: str, errors: str) -> list[str]: ...


@dataclass(frozen=True)
class Reads:
    files: DocFiles
    fold: Fold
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


def is_compaction_boundary(record: Record) -> bool:
    return record.get(claude_code_protocol.IS_COMPACT_SUMMARY) is True


COMPACT_NEEDLE = claude_code_protocol.IS_COMPACT_SUMMARY.encode(text_lines.UTF8)
SUMMARIES = store.Query(is_compact_summary=True)
DOC_READS = store.Query(either=(store.Query(tool_names=frozenset({claude_code_protocol.READ})), SUMMARIES))


def starts_after_compaction(line: bytes) -> bool:
    try:
        record = json.loads(line.decode(text_lines.UTF8, errors=text_lines.REPLACE))
    except ValueError:
        return False
    return isinstance(record, dict) and is_compaction_boundary(record)


COMPACTION_BOUNDARY = store.Boundary(SUMMARIES, starts_after_compaction)


def content_blocks(record: Record) -> list[Any]:
    message = record.get(claude_code_protocol.MESSAGE)
    content = message.get(claude_code_protocol.CONTENT) if isinstance(message, dict) else None
    return content if isinstance(content, list) else []


def iter_tool_uses(record: Record) -> Iterator[dict[str, Any]]:
    for block in content_blocks(record):
        if isinstance(block, dict) and block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_USE:
            yield block


def result_text(body: object) -> str | None:
    if isinstance(body, str):
        return body
    parts = body if isinstance(body, list) else []
    texts = [part[PART_TEXT] for part in parts if isinstance(part, dict) and isinstance(part.get(PART_TEXT), str)]
    return PART_JOIN.join(texts) if texts else None


def truncated_results(record: Record) -> Iterator[tuple[Any, tuple[int, int]]]:
    for block in content_blocks(record):
        if not isinstance(block, dict) or block.get(claude_code_protocol.TYPE) != claude_code_protocol.TOOL_RESULT:
            continue
        text = result_text(block.get(claude_code_protocol.CONTENT))
        match = RE_TRUNCATED.search(text) if text else None
        if match:
            yield (
                block.get(claude_code_protocol.TOOL_USE_ID),
                (int(match.group(SHOWN_FROM_GROUP)), int(match.group(SHOWN_TO_GROUP))),
            )


def count_lines(path: str, reads: Reads) -> int:
    try:
        return len(reads.files.read_lines(path, text_lines.REPLACE))
    except OSError as hook_error:
        reads.record_error(hook_error)
        return NO_LINES


def as_int(value: object) -> int | None:
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def no_reads() -> dict[str, Any]:
    return {RANGES: [], WHOLE: {}}


def read_step(agents_doc: str) -> Step:
    def step(state: dict[str, Any], record: Record) -> dict[str, Any]:
        if is_compaction_boundary(record):
            return no_reads()
        ranges, whole = state[RANGES], state[WHOLE]
        for tool_id, shown in truncated_results(record):
            if str(tool_id) in whole:
                ranges[whole.pop(str(tool_id))] = list(shown)
        for tool_id, covered, whole_file in doc_reads(record, agents_doc):
            if whole_file:
                whole[str(tool_id)] = len(ranges)
            ranges.append(list(covered))
        return state

    return step


def read_ranges(transcript_path: str, agents_doc: str, reads: Reads) -> list[Range]:
    needles = (os.path.basename(agents_doc).encode(text_lines.UTF8), COMPACT_NEEDLE)
    kind = FOLD_KIND + os.path.normcase(os.path.abspath(agents_doc))
    folded = reads.fold(transcript_path, kind, needles, no_reads, read_step(agents_doc))
    return [(int(start), None if end is None else int(end)) for start, end in folded[RANGES]]


def doc_reads(record: Record, agents_doc: str) -> list[tuple[Any, Range, bool]]:
    found = []
    for block in iter_tool_uses(record):
        tool_input = doc_read_input(block, agents_doc)
        if tool_input is not None:
            whole_file = as_int(tool_input.get(LIMIT)) is None and as_int(tool_input.get(OFFSET)) is None
            found.append((block.get(claude_code_protocol.BLOCK_ID), read_range(tool_input), whole_file))
    return found


def doc_read_input(block: dict[str, Any], agents_doc: str) -> dict[str, Any] | None:
    tool_input = block.get(BLOCK_INPUT) if block.get(BLOCK_NAME) == claude_code_protocol.READ else None
    if not isinstance(tool_input, dict) or not isinstance(tool_input.get(claude_code_protocol.FILE_PATH), str):
        return None
    read = os.path.normcase(os.path.abspath(tool_input[claude_code_protocol.FILE_PATH]))
    return tool_input if read == os.path.normcase(agents_doc) else None


def read_range(tool_input: dict[str, Any]) -> Range:
    limit, offset = as_int(tool_input.get(LIMIT)), as_int(tool_input.get(OFFSET))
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


def has_full_read(transcript_path: str, agents_doc: str, reads: Reads) -> bool:
    ranges = read_ranges(transcript_path, agents_doc, reads)
    if not ranges:
        return False
    if any(end is None and start <= text_lines.FIRST_LINE for start, end in ranges):
        return True
    total = count_lines(agents_doc, reads)
    return total > NO_LINES and covers(ranges, total)


def guide_path(template: str, repo: str) -> str:
    return template.replace(REPO_SLOT, repo)


def evaluate(
    file_path: str, cwd: str | None, transcript_path: str | None, *, check: DocCheck | Adapters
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
    if not transcript_path or not files.is_file(transcript_path):
        return DEFER, None
    if has_full_read(transcript_path, agents_doc, check.reads):
        return DEFER, None
    return DENY, messages.text(REASON_TEMPLATE, path=file_path, repo=repo, agents_doc=agents_doc)


def process_reads(adapters: Adapters) -> Reads:
    def fold(
        path: str, kind: str, needles: Sequence[bytes], initial: Callable[[], dict[str, Any]], step: Step
    ) -> dict[str, Any]:
        result = folding.fold(
            path, kind, DOC_READS, needles, initial, step, transcripts=adapters, boundary=COMPACTION_BOUNDARY
        )
        return initial() if result is None else result

    return Reads(files=adapters.files, fold=fold, record_error=adapters.record)


def process_check(adapters: Adapters) -> DocCheck:
    return DocCheck(
        workspace=session_home.workspace_root(adapters.environ),
        reads=process_reads(adapters),
        guide=adapters.environ.get(env_names.HARNESS_REPO_GUIDE),
    )
