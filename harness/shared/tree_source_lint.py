import os
import re
from collections.abc import Iterator

from harness import ports
from harness.shared import (
    claude_temp,
    env_names,
    markdown_read_lint,
    plain_words,
    pytest_args,
    session_home,
    text_lines,
    workspace_names,
)

BALANCED = 0
DEEPER = 1
SHALLOWER = -1
NO_STEP = 0
INCLUSIVE_END = 1
MATCH_LAST_CHARACTER = 1

COMMENT_MARK = "#"
SKIPPED_FOLDERS = frozenset(
    {
        session_home.DOT_GIT,
        claude_temp.CLAUDE_FOLDER,
        workspace_names.NODE_MODULES,
        workspace_names.PYTHON_CACHE,
        workspace_names.VIRTUAL_ENV,
        ".state",
    }
)
RESOLVER = os.path.join("harness", "shared", "claude_temp.py")
THIS_LINT = os.path.join("harness", "shared", "tree_source_lint.py")
TEMP_VARIABLES = (env_names.TEMP, env_names.TMP)
TEMP_CREATORS = (
    "mkdtemp",
    "mkstemp",
    "TemporaryDirectory",
    "NamedTemporaryFile",
    "TemporaryFile",
    "SpooledTemporaryFile",
)
SCOPED_ARGUMENT = "dir="
CALL_REACH = 600
OPEN_PAREN, CLOSE_PAREN = "(", ")"
WORKSPACE_WORDS = ("workspace", "ws")


ENVIRON = "environ"
GET_SUFFIX = ".get"
GETENV = "getenv"
GETTEMPDIR = "gettempdir"
TEMPFILE_MODULE = "tempfile"
OS_PATH_JOIN = "os.path.join"
RE_TMPDIR_READ = re.compile(
    ENVIRON
    + r"(?:"
    + re.escape(GET_SUFFIX)
    + rf")?\s*[\(\[]\s*['\"]{re.escape(env_names.CLAUDE_CODE_TMPDIR)}['\"]|"
    + GETENV
    + rf"\(\s*['\"]{re.escape(env_names.CLAUDE_CODE_TMPDIR)}['\"]",
    re.IGNORECASE,
)
RE_TEMP_CLAUDE = re.compile(
    r"(?:"
    + ENVIRON
    + r"(?:"
    + re.escape(GET_SUFFIX)
    + rf")?\s*[\(\[]\s*['\"](?:{plain_words.alternation(TEMP_VARIABLES)})['\"]|"
    + GETENV
    + rf"\(\s*['\"](?:{plain_words.alternation(TEMP_VARIABLES)})['\"]|"
    + GETTEMPDIR
    + rf"\(\))[^\n]*?[\\/'\"]{re.escape(claude_temp.CLAUDE_FOLDER)}(?=[\\/'\"]|$)",
    re.IGNORECASE,
)
RE_PY_CREATOR = re.compile(r"\b" + TEMPFILE_MODULE + rf"\.(?:{plain_words.alternation(TEMP_CREATORS)})\(")
RE_WORKSPACE_LITERAL = re.compile(
    re.escape(OS_PATH_JOIN) + rf"\(\s*\w*(?:{plain_words.alternation(WORKSPACE_WORDS)})\w*\s*,\s*['\"]",
    re.IGNORECASE,
)
TEMP_READ = "{path}:{line}: reads the temp root itself; only {resolver} does"
BARE_CREATOR = "{path}:{line}: creates a temp file outside the scratch root; pass dir="
WORKSPACE_LITERAL = "{path}:{line}: joins a literal onto the workspace root; a workspace path comes from a setting"
NO_SOURCE = "{resolver} is not under {root}, so the lint judged no real tree"

type Source = tuple[str, list[str]]


def python_sources(root: str, files: ports.TreeLines) -> Iterator[Source]:
    for folder, folders, names in files.walk(root):
        folders[:] = sorted(name for name in folders if name not in SKIPPED_FOLDERS)
        for name in sorted(names):
            if name.lower().endswith(workspace_names.PYTHON_SUFFIX):
                path = os.path.join(folder, name)
                yield os.path.relpath(path, root), list(files.stream_lines(path))


def code_lines(lines: list[str]) -> Iterator[tuple[int, str]]:
    for number, line in enumerate(lines, text_lines.FIRST_LINE):
        if not line.strip().startswith(COMMENT_MARK):
            yield number, line


def same(relative: str, *named: str) -> bool:
    return os.path.normcase(relative) in {os.path.normcase(name) for name in named}


def temp_reads(relative: str, lines: list[str]) -> list[str]:
    if os.path.basename(relative).startswith(pytest_args.TEST_PREFIX) or same(relative, RESOLVER, THIS_LINT):
        return []
    return [
        TEMP_READ.format(path=relative, line=number, resolver=RESOLVER)
        for number, line in code_lines(lines)
        if RE_TMPDIR_READ.search(line) or RE_TEMP_CLAUDE.search(line)
    ]


def call_text(text: str, start: int) -> str:
    depth = BALANCED
    for index in range(start, min(len(text), start + CALL_REACH)):
        depth += {OPEN_PAREN: DEEPER, CLOSE_PAREN: SHALLOWER}.get(text[index], NO_STEP)
        if depth == BALANCED and text[index] == CLOSE_PAREN:
            return text[start : index + INCLUSIVE_END]
    return text[start : start + CALL_REACH]


def bare_creators(relative: str, lines: list[str]) -> list[str]:
    if same(relative, RESOLVER, THIS_LINT):
        return []
    text = "\n".join(lines)
    offsets = [text_lines.FILE_START]
    for line in lines:
        offsets.append(next(reversed(offsets)) + len(line) + len(text_lines.LINE_END))
    return [
        BARE_CREATOR.format(path=relative, line=number)
        for number, line in code_lines(lines)
        for match in RE_PY_CREATOR.finditer(line)
        if SCOPED_ARGUMENT
        not in call_text(text, offsets[number - text_lines.FIRST_LINE] + match.end() - MATCH_LAST_CHARACTER)
    ]


def workspace_literals(relative: str, lines: list[str]) -> list[str]:
    return [
        WORKSPACE_LITERAL.format(path=relative, line=number)
        for number, line in code_lines(lines)
        if RE_WORKSPACE_LITERAL.search(line)
    ]


def root_file(root: str, name: str, files: ports.TreeLines) -> str | None:
    _, _, names = next(files.walk(root), (root, [], []))
    return "".join(files.stream_lines(os.path.join(root, name))) if name in names else None


def problems(root: str, files: ports.TreeLines) -> list[str]:
    found: list[str] = []
    texts: dict[str, str] = {}
    for relative, lines in python_sources(root, files):
        texts[relative] = "".join(lines)
        found += temp_reads(relative, lines) + bare_creators(relative, lines) + workspace_literals(relative, lines)
    if not any(same(relative, RESOLVER) for relative in texts):
        return [NO_SOURCE.format(resolver=RESOLVER, root=root)]
    manifest = root_file(root, markdown_read_lint.GATE_MANIFEST, files)
    return found + markdown_read_lint.markdown_reads(texts, manifest) + markdown_read_lint.control_problems()
