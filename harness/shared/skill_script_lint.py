import os
from collections.abc import Iterator

from harness import ports
from harness.shared import path_parts, text_lines, workspace_names

PYTHON_ANCHOR = "__file__"
PYTHON_RESOLVED = "os.path.realpath(" + PYTHON_ANCHOR + ")"
POWERSHELL_ANCHOR = "$PSScriptRoot"
POWERSHELL_RESOLVED = "ResolveLinkTarget("
ANCHORS = {
    workspace_names.PYTHON_SUFFIX: (PYTHON_ANCHOR, PYTHON_RESOLVED),
    workspace_names.POWERSHELL_SUFFIX: (POWERSHELL_ANCHOR, POWERSHELL_RESOLVED),
}
UNRESOLVED_ANCHOR = (
    "{path}:{line}: builds a path from {anchor} without {resolved}; a skill runs through its junction, "
    "so a path climbing from the unresolved script lands outside its clone"
)
NO_SCRIPTS = "no skill script under {root} was judged, so the lint proved nothing"


def anchor_problems(path: str, lines: Iterator[str]) -> list[str]:
    anchor, resolved = ANCHORS[path_parts.extension(path).lower()]
    return [
        UNRESOLVED_ANCHOR.format(path=path, line=number, anchor=anchor, resolved=resolved)
        for number, line in enumerate(lines, text_lines.FIRST_LINE)
        if anchor in line and resolved not in line
    ]


def scripts(root: str, files: ports.TreeLines) -> list[str]:
    return sorted(
        os.path.join(folder, name)
        for folder, _, names in files.walk(root)
        for name in names
        if path_parts.extension(name).lower() in ANCHORS
    )


def problems(root: str, files: ports.TreeLines) -> list[str]:
    found = scripts(root, files)
    if not found:
        return [NO_SCRIPTS.format(root=root)]
    return [problem for path in found for problem in anchor_problems(path, files.stream_lines(path))]
