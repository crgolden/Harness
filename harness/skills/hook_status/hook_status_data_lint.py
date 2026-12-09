import fnmatch
import os
from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from harness.ports import FileChecks
from harness.shared import claude_code_protocol, workspace_names
from harness.skills.hook_status import hook_status

SKILL_FILE = "SKILL.md"
MODULE_SEPARATOR = "."
MODULE_SUFFIXES = (workspace_names.PYTHON_SUFFIX, workspace_names.POWERSHELL_SUFFIX)
HOOK_PREFIX = "invoke_"
CHECK_SUFFIX = "_check" + workspace_names.PYTHON_SUFFIX
LAUNCHER_PREFIX = "launch_"
ARROW = " -> "
CODE_MARK = "`"
SPACE = " "
MODULE_FIELD = "module"
HARNESS_FIELD = "harness"
LIST_SEPARATOR = ","
EVENT_FIELD = "event"
REQUIRED_EVENTS = (claude_code_protocol.STOP_EVENT, claude_code_protocol.SESSION_START)
SKILL_NAMES = ("scripts/hook_status.py", "tests/skills/hook_status/")
PAGE_NEEDLES = ("<title>Hook Gate Watch</title>", "html[data-theme=dark]", "html[data-theme=light]")
FLOWCHART = "flowchart TD\n"
DIAGRAM_LINK = "[diagrams/{0}](diagrams/{0})"
MISSING = "{what}: {needle}"
NO_DISPATCHER_CHECK = "the hook table names no dispatcher check"
NO_HOOK = "the hook table names no hook"
SKILL_NEVER_NAMES = "SKILL.md never names"
PAGE_NEVER_HOLDS = "page.html never holds"
GONE_MODULE = "the hook table names a module that is gone: {part}"
GONE_TEST = "the hook table names a test file no test file matches: {part}"
NO_EVENT_ROW = "the hook table has no {event} row"
NOT_TOP_DOWN = "the {title} diagram is no top-down flowchart"
UNLINKED_DIAGRAM = "the doc does not link the {title} diagram: {link}"
UNSIGNED_GATE = "the report names {label}, whose module holds no reason of at least {size} characters"


def missing(haystack: str, needles: Iterable[str], what: str) -> list[str]:
    return [MISSING.format(what=what, needle=needle) for needle in needles if needle not in haystack]


def module_file(dotted: str) -> str:
    return dotted.rsplit(MODULE_SEPARATOR, 1)[-1] + workspace_names.PYTHON_SUFFIX


def hook_modules(names: Iterable[str]) -> list[str]:
    return sorted(
        name
        for name in names
        if name.endswith(workspace_names.PYTHON_SUFFIX)
        and (name.startswith((HOOK_PREFIX, LAUNCHER_PREFIX)) or name.endswith(CHECK_SUFFIX))
    )


def table_parts(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    return sorted(
        {
            part
            for row in rows
            for part in str(row[MODULE_FIELD]).replace(ARROW, SPACE).replace(CODE_MARK, SPACE).split()
            if part.endswith(MODULE_SUFFIXES)
        }
    )


def table_problems(
    rows: Sequence[Mapping[str, Any]],
    gates: Iterable[str],
    hooks: Iterable[str],
    folders: Sequence[str],
    files: FileChecks,
) -> list[str]:
    parts = table_parts(rows)
    problems = missing(SPACE.join(parts), [module_file(gate) for gate in gates], NO_DISPATCHER_CHECK)
    problems += missing(SPACE.join(parts), hooks, NO_HOOK)
    problems += [
        GONE_MODULE.format(part=part)
        for part in parts
        if not any(files.is_file(os.path.join(folder, part)) for folder in folders)
    ]
    events = {row[EVENT_FIELD] for row in rows}
    return problems + [NO_EVENT_ROW.format(event=event) for event in REQUIRED_EVENTS if event not in events]


def harness_parts(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    return sorted(
        {
            os.path.basename(part)
            for row in rows
            if row.get(HARNESS_FIELD)
            for part in str(row[HARNESS_FIELD]).replace(LIST_SEPARATOR, SPACE).replace(CODE_MARK, SPACE).split()
            if part.endswith(workspace_names.PYTHON_SUFFIX)
        }
    )


def harness_problems(rows: Iterable[Mapping[str, Any]], test_files: Iterable[str]) -> list[str]:
    names = list(test_files)
    return [GONE_TEST.format(part=part) for part in harness_parts(rows) if not fnmatch.filter(names, part)]


def signature_problems(labels: Iterable[str], signatures: hook_status.Signatures) -> list[str]:
    signed = {label for label, _ in signatures}
    return [
        UNSIGNED_GATE.format(label=label, size=hook_status.SIGNATURE_MIN_CHARS)
        for label in labels
        if label not in signed
    ]


def doc_problems(doc: str, diagrams: Iterable[tuple[str, str]]) -> list[str]:
    files = dict(hook_status.DIAGRAMS)
    found = list(diagrams)
    problems = [NOT_TOP_DOWN.format(title=title) for title, source in found if not source.startswith(FLOWCHART)]
    problems += [
        UNLINKED_DIAGRAM.format(title=title, link=DIAGRAM_LINK.format(files[title]))
        for title, _ in found
        if DIAGRAM_LINK.format(files[title]) not in doc
    ]
    return problems
