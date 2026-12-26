import functools
import os
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Protocol

from harness.ports import ErrorRecorder
from harness.shared import (
    allowed_paths,
    claude_code_protocol,
    claude_temp,
    deferred_pattern,
    env_names,
    messages,
    plain_words,
    text_lines,
    workspace_names,
)
from harness.shared.adapter_set import Adapters, built

FENCE_PAIR = 2
UNPAIRED_FENCE = 1
NOT_FOUND_INDEX = -1

DENY = "deny"
DEFER = "defer"
BACKSLASH = "\\"
SLASH = "/"
LINE_LIMIT = 200
DETAIL_LIMIT = 200

FENCE = deferred_pattern.deferred(
    lambda: re.compile(r"^\s*(?:" + "|".join(map(re.escape, plain_words.FENCE_MARKS)) + ")")
)
CODE_MARK = "`"
INLINE_CODE = deferred_pattern.deferred(
    lambda: re.compile(re.escape(CODE_MARK) + "[^" + re.escape(CODE_MARK) + "]*" + re.escape(CODE_MARK))
)
QUOTE_PAIRS = (
    (plain_words.DOUBLE_QUOTE, plain_words.DOUBLE_QUOTE),
    (plain_words.APOSTROPHE, plain_words.APOSTROPHE),
    (plain_words.CURLY_OPEN, plain_words.CURLY_CLOSE),
)
QUOTED = deferred_pattern.deferred(
    lambda: re.compile(
        "|".join(
            re.escape(opening) + "[^" + re.escape(closing) + "]*" + re.escape(closing)
            for opening, closing in QUOTE_PAIRS
        )
    )
)

DATE_DASH = "-"
DATE_SLASH = "/"
DAY_COMMA = ","
MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
SLASH_FIELD_WIDTHS = (1, 2)
SLASH_YEAR_WIDTHS = (2, 4)
SLASH_FIELD = r"\d{" + str(SLASH_FIELD_WIDTHS[0]) + "," + str(SLASH_FIELD_WIDTHS[-1]) + "}"
SLASH_YEAR = r"\d{" + str(SLASH_YEAR_WIDTHS[0]) + "," + str(SLASH_YEAR_WIDTHS[-1]) + "}"
DATE = deferred_pattern.deferred(
    lambda: re.compile(
        r"(?:\d{4}" + DATE_DASH + r"\d{2}" + DATE_DASH + r"\d{2}"
        r"|"
        + SLASH_FIELD
        + DATE_SLASH
        + SLASH_FIELD
        + DATE_SLASH
        + SLASH_YEAR
        + r"|(?:"
        + "|".join(MONTHS)
        + r")[a-z]*\s+\d{1,2}"
        + DAY_COMMA
        + r"?\s+\d{4})"
    )
)


def either(alternatives: Iterable[str]) -> str:
    return r"\b(?:" + "|".join(alternatives) + r")\b"


def spaced(phrase: str) -> str:
    return plain_words.WHITESPACE_RUN.join(map(re.escape, phrase.split()))


SHOUTED_STATUS_WORDS = ("DONE", "SHIPPED", "NOT SHIPPED", "STILL OPEN", "HAS OPENED", "NOT YET SHIPPED")
SHOUTED_STATUS = deferred_pattern.deferred(lambda: re.compile(either(map(re.escape, SHOUTED_STATUS_WORDS))))

STATE_PHRASES = (
    "has not shipped",
    "have not shipped",
    "not yet shipped",
    "not yet landed",
    "is now deployed",
    "is now live",
    "live in production",
    "uncommitted working tree",
    "pending commit",
    "already shipped",
    "already landed",
    "is currently failing",
    "is currently broken",
    "is currently down",
)
STATE_PHRASE = deferred_pattern.deferred(lambda: re.compile(either(map(spaced, STATE_PHRASES)), re.I))

HEADING_MARK = "#"
HEADING_DEPTH_LIMIT = 6
HEADING_INDENT_LIMIT = 3
HEADING_ONLY_WORDS = ("COMPLETE", "FIXED and live", "are still on")
HEADING_STATUS_WORDS = (*SHOUTED_STATUS_WORDS, *HEADING_ONLY_WORDS)
CURRENTLY = "is currently"
HEADING_STATUS_PATTERNS = (spaced(CURRENTLY) + r"\s+\w+",)
HEADING_STATUS = deferred_pattern.deferred(
    lambda: re.compile(
        r"^\s{0,"
        + str(HEADING_INDENT_LIMIT)
        + "}"
        + re.escape(HEADING_MARK)
        + "{1,"
        + str(HEADING_DEPTH_LIMIT)
        + r"}\s.*"
        + either([*map(re.escape, HEADING_STATUS_WORDS), *HEADING_STATUS_PATTERNS])
    )
)

HEADER_NAMES = ("Last-Modified", "ETag")
HEADER_SEPARATOR = ":"
PASTED_HEADER = deferred_pattern.deferred(
    lambda: re.compile(
        r"\b(?:" + "|".join(map(re.escape, HEADER_NAMES)) + r")\s*" + re.escape(HEADER_SEPARATOR) + r"\s*\S", re.I
    )
)

DATED_STATUS = "dated-status"
GIT_DEPLOY_STATE = "git-deploy-state"
HEADING_STATUS_FINDING = "heading-status"
PASTED_HEADER_FINDING = "pasted-header"
DATED_STATUS_WHAT = messages.Message("doc_state_check.DATED_STATUS_WHAT", "a status word beside a date")
DATED_STATUS_REMEDY = messages.Message(
    "doc_state_check.DATED_STATUS_REMEDY",
    "State what is true regardless of when it was read, or delete the line. If the reader needs "
    "the current state, give them the command that re-derives it.",
)
GIT_DEPLOY_WHAT = messages.Message("doc_state_check.GIT_DEPLOY_WHAT", "your own git or deploy state")
GIT_DEPLOY_REMEDY = messages.Message(
    "doc_state_check.GIT_DEPLOY_REMEDY",
    "This is false the moment someone commits or deploys. Describe the behavior, and point at "
    "the live source or the command that shows the state.",
)
HEADING_STATUS_WHAT = messages.Message("doc_state_check.HEADING_STATUS_WHAT", "a heading asserting a present condition")
HEADING_STATUS_REMEDY = messages.Message(
    "doc_state_check.HEADING_STATUS_REMEDY",
    "A heading cannot survive its own fix, and it is what a future reader greps. Name the subject, not its status.",
)
PASTED_HEADER_WHAT = messages.Message("doc_state_check.PASTED_HEADER_WHAT", "a pasted HTTP response header")
PASTED_HEADER_REMEDY = messages.Message(
    "doc_state_check.PASTED_HEADER_REMEDY",
    "That is a reading from one request. Keep the method that produced it, never the value.",
)
FINDINGS = {
    DATED_STATUS: (DATED_STATUS_WHAT, DATED_STATUS_REMEDY),
    GIT_DEPLOY_STATE: (GIT_DEPLOY_WHAT, GIT_DEPLOY_REMEDY),
    HEADING_STATUS_FINDING: (HEADING_STATUS_WHAT, HEADING_STATUS_REMEDY),
    PASTED_HEADER_FINDING: (PASTED_HEADER_WHAT, PASTED_HEADER_REMEDY),
}

AUDIT_CATALOGS = "audit-catalogs"
EXEMPT_PREFIXES = ("changelog", "example-")
EXEMPT_DIR_PARTS = {
    "retired",
    "coverage",
    AUDIT_CATALOGS,
    claude_code_protocol.MEMORY_FOLDER,
    claude_code_protocol.SCRATCHPAD_FOLDER,
}

SESSION_STATE_FOLDERS = (claude_temp.AUDITS, claude_temp.PARKING_LOT, claude_temp.WORK_PRODUCTS)

REASON_TEMPLATE = messages.Message(
    "doc_state_check.REASON_TEMPLATE",
    "Blocked: this edit to {path} writes {what} into a permanent doc.\n\n  {line}\n\n{remedy}\n\nOperational state "
    "(a reading, a date, a ship/deploy state) goes stale without anything detecting it, and reads as fact to the "
    "next agent. Readings belong in what you tell the operator this turn, not in a file. Write the METHOD and the "
    "TRAP, never the reading.\n\nIf this doc's CONTENT is genuinely status - a backlog, an audit ledger, a review "
    "round - its name belongs in the HARNESS_STATUS_DOCS setting, which is a deliberate decision for the operator "
    "to make, not a workaround to reach for.",
)
WIDENING_FAILED = messages.Message(
    "doc_state_check.WIDENING_FAILED",
    "Blocked: the work-product check could not run ({kind}: {detail}), so this change to a declaration is "
    "unjudged. Do not retry it through another tool; tell the operator that "
    "gate_cadence_check.work_product_edit_problem raised this error, and go on with work that does not edit the "
    "declaration.",
)

type Verdict = tuple[str, messages.Text | None]
type Widening = Callable[[object], messages.Text | None]


class DocFiles(Protocol):
    def is_file(self, path: str) -> bool: ...

    def read_text(self, path: str, *, errors: str) -> str: ...


@dataclass(frozen=True)
class Docs:
    files: DocFiles
    state_roots: Callable[[], tuple[str, ...]]
    widening: Widening
    record: ErrorRecorder
    status_docs: frozenset[str]


def status_docs_in(environ: Mapping[str, str]) -> frozenset[str]:
    setting = environ.get(env_names.HARNESS_STATUS_DOCS)
    named = setting.split(os.pathsep) if setting else []
    return frozenset(name.strip().lower() for name in named if name.strip())


def state_roots_under(account: str, gate_root: str) -> tuple[str, ...]:
    return (*(os.path.join(account, name) for name in SESSION_STATE_FOLDERS), gate_root)


def state_roots_of(adapters: Adapters) -> tuple[str, ...]:
    return state_roots_under(claude_temp.account_root_of(adapters), claude_temp.gate_slot_root_of(adapters))


def live_widening(file_path: object, *, adapters: Adapters) -> messages.Text | None:
    from harness.hooks import gate_cadence_check

    products = functools.partial(gate_cadence_check.work_products_directories, adapters)
    return gate_cadence_check.work_product_edit_problem(file_path, products=products)


def process_docs(adapters: Adapters) -> Docs:
    return Docs(
        adapters.files,
        functools.partial(state_roots_of, adapters),
        functools.partial(live_widening, adapters=adapters),
        adapters.record,
        status_docs_in(adapters.environ),
    )


def under_root(file_path: str, roots: Iterable[str]) -> bool:
    normalized = os.path.normcase(os.path.normpath(file_path))
    return any(allowed_paths.beneath(normalized, os.path.normcase(os.path.normpath(root))) for root in roots)


def is_exempt(file_path: str, state_roots: Iterable[str], status_docs: frozenset[str]) -> bool:
    if under_root(file_path, state_roots):
        return True
    lowered = file_path.lower()
    base = os.path.basename(lowered)
    if base in status_docs or base.startswith(EXEMPT_PREFIXES):
        return True
    parts = set(lowered.replace(SLASH, os.sep).split(os.sep))
    return bool(parts & EXEMPT_DIR_PARTS)


def opens_unclosed_fence(text: str) -> bool:
    return len([line for line in text.splitlines() if FENCE.match(line)]) % FENCE_PAIR == UNPAIRED_FENCE


def starts_inside_fence(file_path: str, old_string: str | None, docs: Docs) -> bool:
    if not old_string or not docs.files.is_file(file_path):
        return False
    try:
        body = docs.files.read_text(file_path, errors=text_lines.REPLACE)
    except OSError as error:
        docs.record(error)
        return False
    index = body.find(old_string)
    if index == NOT_FOUND_INDEX:
        return False
    return opens_unclosed_fence(body[:index])


def scannable_lines(text: str) -> Iterator[tuple[str, str]]:
    in_fence = False
    for line in text.splitlines():
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        yield QUOTED.sub("", INLINE_CODE.sub("", line)), line


def find_violation(text: str) -> tuple[str, str] | tuple[None, None]:
    for stripped, original in scannable_lines(text):
        if not stripped.strip():
            continue
        if HEADING_STATUS.search(stripped):
            return HEADING_STATUS_FINDING, original
        if PASTED_HEADER.search(stripped):
            return PASTED_HEADER_FINDING, original
        if SHOUTED_STATUS.search(stripped) and DATE.search(stripped):
            return DATED_STATUS, original
        if STATE_PHRASE.search(stripped):
            return GIT_DEPLOY_STATE, original
    return None, None


def work_product_widening(file_path: object, docs: Docs) -> messages.Text | None:
    if claude_temp.WORK_PRODUCTS not in str(file_path).replace(BACKSLASH, SLASH).lower():
        return None
    try:
        return docs.widening(file_path)
    except Exception as error:
        docs.record(error)
        return messages.text(WIDENING_FAILED, kind=type(error).__name__, detail=str(error)[:DETAIL_LIMIT])


def evaluate(
    file_path: str | None, new_text: object, old_string: str | None = None, *, docs: Docs | Adapters
) -> Verdict:
    if not file_path:
        return DEFER, None
    docs = built(docs, process_docs)
    widened = work_product_widening(file_path, docs)
    if widened:
        return DENY, widened
    if not isinstance(new_text, str) or not new_text.strip():
        return DEFER, None
    if not file_path.lower().endswith(workspace_names.MARKDOWN_SUFFIX):
        return DEFER, None
    if is_exempt(file_path, docs.state_roots(), docs.status_docs):
        return DEFER, None
    if starts_inside_fence(file_path, old_string, docs):
        return DEFER, None
    finding, line = find_violation(new_text)
    if finding is None or line is None:
        return DEFER, None
    what, remedy = FINDINGS[finding]
    shown = line.strip()[:LINE_LIMIT]
    reason = messages.text(
        REASON_TEMPLATE, path=file_path, what=messages.text(what), line=shown, remedy=messages.text(remedy)
    )
    return DENY, reason
