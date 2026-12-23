import os
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from harness.hooks.doc_state_check import EXEMPT_PREFIXES, FENCE, state_roots_under, status_docs_in, under_root
from harness.hooks.invoke_comment_reminder import added_lines
from harness.ports import ErrorRecorder
from harness.shared import claude_code_protocol, claude_temp, json_fields, messages, text_lines, workspace_names
from harness.shared.adapter_set import Adapters, built

DOCS_AUDIT = "docs-audit"
PLANS = "plans"
EDIT_TOOLS = (claude_code_protocol.EDIT, claude_code_protocol.WRITE)

RULE_FILE = messages.Fixed("invoke_doc_prose_reminder.RULE_FILE", "skills/docs-audit/SKILL.md")

TRANSIENT_DIR_PARTS = {claude_code_protocol.MEMORY_FOLDER, claude_code_protocol.SCRATCHPAD_FOLDER}
TELL_LIMIT = 5
LINE_LIMIT = 120
ELLIPSIS = "..."
TELL_ROW = messages.Message("invoke_doc_prose_reminder.TELL_ROW", "  [{label}] {found}  <- {line}")

REMINDER = messages.Message(
    "invoke_doc_prose_reminder.REMINDER",
    "You just added {count} line(s) to {file}, a permanent doc. Permanent docs carry no anecdote, history or "
    'narrative: no dates or commit SHAs, no "used to", "was measured", "previously", no story of what a run, '
    'session or commit did, no status. Test each added line: strip every date, every "earlier" and every sentence '
    "about what happened; if the rule still reads, keep only that. Otherwise it is a violation of our standards "
    "(criterion 3 in {rule}): rewrite it as the rule or the trap, or delete it.\nProgress, findings and readings "
    "belong in your turn report or a transient doc (the scratchpad, a plan), never here.",
)
TELLS_HEADER = messages.Message(
    "invoke_doc_prose_reminder.TELLS_HEADER",
    "\nprose_lint.py tells in the added lines:\n{tells}",
)

type ScanLine = Callable[[str], Iterable[tuple[str, str]]]


@dataclass(frozen=True)
class Prose:
    transient: tuple[str, ...]
    status_docs: frozenset[str]


def process_prose(adapters: Adapters) -> Prose:
    account = claude_temp.account_root_of(adapters)
    return Prose(
        transient=(
            adapters.files.temp_dir(),
            claude_temp.temp_root_of(adapters),
            account,
            os.path.join(claude_temp.home_in(adapters.environ), claude_temp.CLAUDE_FOLDER, PLANS),
            *state_roots_under(account, claude_temp.gate_slot_root_of(adapters)),
        ),
        status_docs=status_docs_in(adapters.environ),
    )


def is_transient(file_path: str, prose: Prose) -> bool:
    if under_root(file_path, prose.transient):
        return True
    lowered = os.path.normcase(os.path.normpath(file_path))
    base = os.path.basename(lowered)
    if base in prose.status_docs or base.startswith(EXEMPT_PREFIXES):
        return True
    return bool(set(lowered.split(os.sep)) & TRANSIENT_DIR_PARTS)


def prose_lines(lines: Iterable[str]) -> Iterator[str]:
    in_fence = False
    for line in lines:
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence and line.strip():
            yield line


def load_lint(record: ErrorRecorder) -> ScanLine | None:
    try:
        from harness.skills.docs_audit import prose_lint

        scan_line: ScanLine = prose_lint.scan_line
        return scan_line
    except Exception as hook_error:
        record(hook_error)
        return None


def clip(text: str) -> str:
    return text if len(text) <= LINE_LIMIT else text[: LINE_LIMIT - len(ELLIPSIS)] + ELLIPSIS


def in_scope(payload: dict[str, Any], prose: Prose | Adapters) -> bool:
    if payload.get(claude_code_protocol.TOOL_NAME) not in EDIT_TOOLS:
        return False
    tool_input = json_fields.mapping(payload, claude_code_protocol.TOOL_INPUT)
    file_path = tool_input.get(claude_code_protocol.FILE_PATH)
    if not isinstance(file_path, str) or not file_path.lower().endswith(workspace_names.MARKDOWN_SUFFIX):
        return False
    return not is_transient(file_path, built(prose, process_prose))


def reminder(payload: dict[str, Any], scan_line: ScanLine | None, prose: Prose | Adapters) -> messages.Text | None:
    if not in_scope(payload, prose):
        return None
    file_path = payload[claude_code_protocol.TOOL_INPUT][claude_code_protocol.FILE_PATH]
    added = list(prose_lines(added_lines(payload)))
    if not added:
        return None
    message = messages.text(REMINDER, count=len(added), file=file_path, rule=RULE_FILE)
    tells = []
    if scan_line is not None:
        tells = [
            messages.text(TELL_ROW, label=label, found=found, line=clip(line.strip()))
            for line in added
            for label, found in scan_line(line)
        ]
    if not tells:
        return message
    listed = messages.joined(text_lines.LINE_END, tells[:TELL_LIMIT])
    return messages.concatenated(message, messages.text(TELLS_HEADER, tells=listed))
