import os
import re
from collections.abc import Iterable

from harness import ports
from harness.shared import path_parts, pytest_args, text_lines, workspace_names

NO_HARNESSES = 0

JUDGED_SUFFIXES = (workspace_names.PYTHON_SUFFIX, workspace_names.POWERSHELL_SUFFIX)
POWERSHELL_HARNESS_PREFIX = "Test-"
STEP_MARKER = "GATE-STEP:"
COMMENT_MARK = "#"
MARKER_LINES = 5
REMOVE_ITEM = "Remove-Item"
RECURSE = "-Recurse"
ERROR_ACTION = "-ErrorAction"
SILENTLY_CONTINUE = "SilentlyContinue"
RMTREE = "rmtree"
IGNORE_ERRORS = "ignore_errors"
TRUE = "True"
RE_HARNESS_NAME = re.compile(
    rf"^(?:{re.escape(POWERSHELL_HARNESS_PREFIX)}[^.]+(?:{re.escape(workspace_names.POWERSHELL_SUFFIX)}|{re.escape(workspace_names.PYTHON_SUFFIX)})"
    rf"|{re.escape(pytest_args.TEST_PREFIX)}\w+{re.escape(workspace_names.PYTHON_SUFFIX)})$"
)
RE_STEP_MARKER = re.compile(rf"^(?:{re.escape(COMMENT_MARK)}\s*)?{re.escape(STEP_MARKER)}")
RE_SILENT_TEARDOWN = re.compile(
    rf"\b{re.escape(REMOVE_ITEM)}\b[^#\r\n]*{re.escape(RECURSE)}\b[^#\r\n]*{re.escape(ERROR_ACTION)}\s+"
    rf"{re.escape(SILENTLY_CONTINUE)}"
    rf"|\b{re.escape(RMTREE)}\([^#\r\n]*\b{re.escape(IGNORE_ERRORS)}\s*=\s*{re.escape(TRUE)}"
)
SILENT_TEARDOWN = (
    "{path}:{line}: a harness deletes its fixture tree silently ({text}); a delete that fails must fail the run, "
    "so the leftover is seen"
)
NO_HARNESS = "no harness under {roots} was judged, so the lint proved nothing"


def is_harness(path: str, head: Iterable[str]) -> bool:
    return bool(RE_HARNESS_NAME.match(os.path.basename(path))) or any(RE_STEP_MARKER.match(line) for line in head)


def teardown_problems(path: str, lines: list[str]) -> list[str]:
    if not is_harness(path, lines[:MARKER_LINES]):
        return []
    return [
        SILENT_TEARDOWN.format(path=path, line=number, text=line.strip())
        for number, line in enumerate(lines, text_lines.FIRST_LINE)
        if not line.lstrip().startswith(COMMENT_MARK) and RE_SILENT_TEARDOWN.search(line)
    ]


def judged(roots: list[str], files: ports.TreeLines) -> list[str]:
    return sorted(
        os.path.join(folder, name)
        for root in roots
        for folder, _, names in files.walk(root)
        for name in names
        if path_parts.extension(name).lower() in JUDGED_SUFFIXES
    )


def problems(roots: list[str], files: ports.TreeLines) -> list[str]:
    found = []
    harnesses = NO_HARNESSES
    for path in judged(roots, files):
        lines = list(files.stream_lines(path))
        harnesses += is_harness(path, lines[:MARKER_LINES])
        found.extend(teardown_problems(path, lines))
    return found if harnesses else [NO_HARNESS.format(roots=roots)]
