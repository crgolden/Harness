import argparse
import os
import re
from typing import Protocol

from harness.shared import exit_codes, text_lines, workspace_names

UNESCAPED = r"(?<!\\)"
TRAILING_SPACE = r"\s*$"

VALUE_GROUP = 1
QUOTE_WIDTH = 1
NEXT_LINE = 1
FRONTMATTER_GROUP = 1
MEMORY_NAME_GROUP = 1
NO_INDEX_BYTES = 0
MEMORY_HELP = "the memory folder holding MEMORY.md and its topic files"

MEMORY_ARGUMENT = "memory_dir"
INDEX_NAME = "MEMORY.md"
LINE_BUDGET = 200
BYTE_BUDGET = 25 * 1024
EM_DASH = "\u2014"
PROFILE_PREFIX = "C:\\Users\\"
FRONTMATTER_MARK = "---"
KEY_END = ":"
NAME_KEY = "name"
DESCRIPTION_KEY = "description"
TYPE_KEY = "type"
MODIFIED_KEY = "modified"
TYPES = ("user", "feedback", "project", "reference")
BLOCK_SCALARS = ("|", ">", "|-", ">-", "|+", ">+")
QUOTES = "\"'"

FRONTMATTER = re.compile(
    "^" + FRONTMATTER_MARK + r"\r?\n(.*?)\r?\n" + FRONTMATTER_MARK + r"\r?\n",
    re.S,
)
DESCRIPTION_LINE = re.compile("^" + DESCRIPTION_KEY + KEY_END + r"[^\S\n]*(\S.*)?$")
KEY_LINE = re.compile(r"^\S[\w.-]*" + KEY_END)
NAME = re.compile("^" + NAME_KEY + KEY_END + r"\s*(\S+)", re.M)
DESCRIPTION = re.compile("^" + DESCRIPTION_KEY + KEY_END + r"\s*\S", re.M)
TYPE = re.compile(r"^\s*" + TYPE_KEY + KEY_END + r"\s*(?:" + "|".join(TYPES) + r")\b", re.M)
MODIFIED = re.compile(r"^\s*" + MODIFIED_KEY + KEY_END + r"\s*\S", re.M)
INDEX_LINK = re.compile(r"\]\(([^)]+" + re.escape(workspace_names.MARKDOWN_SUFFIX) + r")\)")
WIKILINK = re.compile(r"\[\[([a-z0-9][a-z0-9-]*)\]\]")
PROFILE_PATH = re.compile(re.escape(PROFILE_PREFIX) + "[A-Za-z]+")

NO_INDEX = "NO INDEX: " + INDEX_NAME + " missing"
INDEX_GHOST = "INDEX GHOST: " + INDEX_NAME + " links {ghost}, no such file"
UNINDEXED = "UNINDEXED: {missing} has no " + INDEX_NAME + " line"
INDEX_EM_DASH = "EM-DASH: " + INDEX_NAME
DROPPED = "everything past the limit is dropped at session start"
OVER_LINES = "INDEX OVER LINE BUDGET: {lines} lines > {budget}; " + DROPPED
OVER_BYTES = "INDEX OVER BYTE BUDGET: {size} bytes > {budget}; " + DROPPED
NO_FRONTMATTER = "FRONTMATTER: {file} has none"
NO_NAME = "FRONTMATTER: {file} missing name"
NAME_MISMATCH = "NAME MISMATCH: {file} declares name {name}"
NO_DESCRIPTION = "FRONTMATTER: {file} missing description"
MULTI_LINE = "MULTI-LINE DESCRIPTION: {file} (a description is a one-line hook)"
NO_TYPE = "FRONTMATTER: {file} missing/invalid type"
NO_MODIFIED = (
    "NO MODIFIED STAMP: {file} (script writes bypass it; a memory with no "
    "freshness signal cannot warn a future session that it is stale)"
)
TOPIC_OVER_LINES = "OVER {budget} LINES: {file} ({lines}); split the theme"
DANGLING = "DANGLING LINK: {file} -> [[{link}]]"
TOPIC_EM_DASH = "EM-DASH: {file} ({count})"
PROFILE = "HARDCODED PROFILE PATH: {file} contains {hit}"
TOTALS = "{files} topic files, {size} bytes (index excluded)"
INDEX_SIZE = INDEX_NAME + " {size} bytes / {budget} ({share:.0%} of the session-load budget)"
OK = (
    "OK: all indexed, links resolve, frontmatter well-formed, one-line descriptions, "
    "modified stamped, no em-dashes, no profile paths, within session-load budget"
)


class MemoryFiles(Protocol):
    def list_dir(self, path: str) -> list[str]: ...

    def exists(self, path: str) -> bool: ...

    def read_bytes(self, path: str) -> bytes: ...

    def read_text(self, path: str, *, errors: str) -> str: ...

    def size(self, path: str) -> int: ...


def description_is_one_line(fm_lines: list[str]) -> bool:
    for number, line in enumerate(fm_lines):
        found = DESCRIPTION_LINE.match(line)
        if not found:
            continue
        value = found.group(VALUE_GROUP).strip() if found.group(VALUE_GROUP) else None
        if not value or value in BLOCK_SCALARS:
            return False
        opening, closing = value[:QUOTE_WIDTH], value[QUOTE_WIDTH:]
        if opening in QUOTES:
            return re.search(UNESCAPED + opening + TRAILING_SPACE, closing) is not None
        following = next((later for later in fm_lines[number + NEXT_LINE :] if later.strip()), None)
        return following is None or bool(KEY_LINE.match(following))
    return False


def index_problems(index_path: str, topics: list[str], files: MemoryFiles) -> list[str]:
    if not files.exists(index_path):
        return [NO_INDEX]
    raw = files.read_bytes(index_path)
    index = raw.decode(text_lines.UTF8, errors=text_lines.REPLACE)
    linked = set(INDEX_LINK.findall(index))
    problems = [INDEX_GHOST.format(ghost=ghost) for ghost in sorted(linked - set(topics))]
    problems += [UNINDEXED.format(missing=missing) for missing in sorted(set(topics) - linked)]
    if EM_DASH in index:
        problems.append(INDEX_EM_DASH)
    lines = len(index.splitlines())
    if lines > LINE_BUDGET:
        problems.append(OVER_LINES.format(lines=lines, budget=LINE_BUDGET))
    if len(raw) > BYTE_BUDGET:
        problems.append(OVER_BYTES.format(size=len(raw), budget=BYTE_BUDGET))
    return problems


def frontmatter_problems(topic: str, raw: str) -> list[str]:
    found = FRONTMATTER.match(raw)
    if not found:
        return [NO_FRONTMATTER.format(file=topic)]
    frontmatter = found.group(FRONTMATTER_GROUP)
    problems: list[str] = []
    name = NAME.search(frontmatter)
    if not name:
        problems.append(NO_NAME.format(file=topic))
    elif name.group(MEMORY_NAME_GROUP) != topic.removesuffix(workspace_names.MARKDOWN_SUFFIX):
        problems.append(NAME_MISMATCH.format(file=topic, name=name.group(MEMORY_NAME_GROUP)))
    if not DESCRIPTION.search(frontmatter):
        problems.append(NO_DESCRIPTION.format(file=topic))
    elif not description_is_one_line(frontmatter.splitlines()):
        problems.append(MULTI_LINE.format(file=topic))
    if not TYPE.search(frontmatter):
        problems.append(NO_TYPE.format(file=topic))
    if not MODIFIED.search(frontmatter):
        problems.append(NO_MODIFIED.format(file=topic))
    return problems


def body_problems(topic: str, raw: str, names: set[str]) -> list[str]:
    problems: list[str] = []
    lines = len(raw.splitlines())
    if lines > LINE_BUDGET:
        problems.append(TOPIC_OVER_LINES.format(budget=LINE_BUDGET, file=topic, lines=lines))
    problems += [DANGLING.format(file=topic, link=link) for link in sorted(set(WIKILINK.findall(raw)) - names)]
    if EM_DASH in raw:
        problems.append(TOPIC_EM_DASH.format(file=topic, count=raw.count(EM_DASH)))
    problems += [PROFILE.format(file=topic, hit=hit) for hit in PROFILE_PATH.findall(raw)]
    return problems


def run(memory_dir: str, files: MemoryFiles) -> tuple[int, list[str]]:
    topics = sorted(
        name
        for name in files.list_dir(memory_dir)
        if name.endswith(workspace_names.MARKDOWN_SUFFIX) and name != INDEX_NAME
    )
    names = {topic.removesuffix(workspace_names.MARKDOWN_SUFFIX) for topic in topics}
    index_path = os.path.join(memory_dir, INDEX_NAME)
    problems = index_problems(index_path, topics, files)
    for topic in topics:
        raw = files.read_text(os.path.join(memory_dir, topic), errors=text_lines.REPLACE)
        problems += frontmatter_problems(topic, raw) + body_problems(topic, raw, names)
    total = sum(files.size(os.path.join(memory_dir, topic)) for topic in topics)
    index_size = files.size(index_path) if files.exists(index_path) else NO_INDEX_BYTES
    lines = [
        TOTALS.format(files=len(topics), size=total),
        INDEX_SIZE.format(size=index_size, budget=BYTE_BUDGET, share=index_size / BYTE_BUDGET),
    ]
    return (exit_codes.FAILED, [*lines, *problems]) if problems else (exit_codes.SUCCEEDED, [*lines, OK])


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser()
    command.add_argument(MEMORY_ARGUMENT, help=MEMORY_HELP)
    return command
