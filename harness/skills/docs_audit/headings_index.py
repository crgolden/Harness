import os
import re
from collections.abc import Iterable, Iterator

from harness.ports import TreeLines
from harness.shared import plain_words, session_home, text_lines, workspace_names

LEVEL_GROUP = 1
TEXT_GROUP = 2
OPTION_VALUE = 1

HEADING = re.compile(r"^(#{1,6})[^\S\n]+(\S.*)$")
FENCE = re.compile(r"^\s*" + plain_words.FENCE_ALTERNATION)
PRUNE = {
    session_home.DOT_GIT,
    workspace_names.NODE_MODULES,
    workspace_names.VIRTUAL_ENV,
    workspace_names.PYTHON_CACHE,
    workspace_names.SYNC_VERSIONS,
}
GREP = "--grep"
ROW = "{rel}\t{level}\t{text}"
COUNT = "{count} headings"


def index(docs_root: str, files: TreeLines) -> Iterator[tuple[str, str, str]]:
    for base, dirs, names in files.walk(docs_root):
        dirs[:] = [d for d in dirs if d not in PRUNE]
        for name in sorted(names):
            if name.lower().endswith(workspace_names.MARKDOWN_SUFFIX):
                path = os.path.join(base, name)
                rel = os.path.relpath(path, docs_root).replace("\\", "/")
                lines = files.stream_lines(path, errors=text_lines.REPLACE)
                yield from ((rel, level, text) for level, text in line_headings(lines))


def line_headings(lines: Iterable[str]) -> Iterator[tuple[str, str]]:
    in_fence = False
    for line in lines:
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        m = HEADING.match(line)
        if m and not in_fence:
            yield m.group(LEVEL_GROUP), m.group(TEXT_GROUP).rstrip()


def run(argv: list[str], files: TreeLines) -> list[str]:
    docs_root = next(iter(argv))
    pattern = re.compile(argv[argv.index(GREP) + OPTION_VALUE], re.I) if GREP in argv else None
    rows = [
        ROW.format(rel=rel, level=level, text=text)
        for rel, level, text in index(docs_root, files)
        if pattern is None or pattern.search(text)
    ]
    return [*rows, COUNT.format(count=len(rows))]
