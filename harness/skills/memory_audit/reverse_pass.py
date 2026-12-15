import argparse
import os
import re
from collections.abc import Iterator
from typing import Protocol
from urllib.parse import unquote

from harness.shared import claude_temp, exit_codes, plain_words, session_home, text_lines, workspace_names

DOC_TEXT_PART = 1
DOCS_HELP = "the docs tree to sweep"
INDEX_HELP = "each file a cold agent starts at"

DOCS_ARGUMENT = "docs_dir"
INDEX_ARGUMENT = "index_files"
SLASH = "/"
BACKSLASH = "\\"
PRUNE = {
    session_home.DOT_GIT,
    claude_temp.CLAUDE_FOLDER,
    workspace_names.PYTEST_CACHE,
    workspace_names.NODE_MODULES,
    workspace_names.VIRTUAL_ENV,
    workspace_names.PYTHON_CACHE,
}

AGENT_CONDUCT = "agent-conduct"
PREFERENCE = "preference"
MACHINE_NAME = "machine-name"
READ_FIRST_TRAP = "read-first-trap"
CONDUCT_WORDS = (
    "never ask",
    "do not ask",
    "don't ask",
    "stop and ask",
    "ask the user",
    "do not reopen",
    "don't reopen",
)
OPERATOR_SUBJECT = "the operator"
OPERATOR_VERBS = ("prefers", "settled", "decided", "ruled")
USER_PREFERENCE_WORDS = ("user prefers", "user preference")
OPERATOR_POSSESSIVE = "operator's"
OPERATOR_POSSESSIONS = ("call", "decision", "preference")
MACHINE_PREFIXES = ("DESKTOP", "WIN", "SERVER")
MACHINE_SEPARATOR = "-"
MACHINE_SUFFIX_MIN = 5
MACHINE_SUFFIX = "[A-Z0-9]{" + str(MACHINE_SUFFIX_MIN) + ",}"
READ_FIRST_WORDS = ("read this first", "read this before", "read it first", "read it before")
BEFORE_WORDS = ("before running ", "before relying on ")


SIGNALS = [
    (AGENT_CONDUCT, re.compile(r"\b" + plain_words.either(CONDUCT_WORDS) + r"\b", re.I)),
    (
        PREFERENCE,
        re.compile(
            r"\b(?:"
            + re.escape(OPERATOR_SUBJECT)
            + " "
            + plain_words.either(OPERATOR_VERBS)
            + "|"
            + plain_words.either(USER_PREFERENCE_WORDS)
            + "|"
            + re.escape(OPERATOR_POSSESSIVE)
            + " "
            + plain_words.either(OPERATOR_POSSESSIONS)
            + r")\b",
            re.I,
        ),
    ),
    (
        MACHINE_NAME,
        re.compile(r"\b" + plain_words.either(MACHINE_PREFIXES) + MACHINE_SEPARATOR + MACHINE_SUFFIX + r"\b"),
    ),
    (
        READ_FIRST_TRAP,
        re.compile(
            r"\b(?:" + plain_words.either(READ_FIRST_WORDS) + "|" + plain_words.either(BEFORE_WORDS) + ")", re.I
        ),
    ),
]
LINK = re.compile(r"\]\(([^)#]+" + re.escape(workspace_names.MARKDOWN_SUFFIX) + ")")
TICK = re.compile(r"`([^`\s]+" + re.escape(workspace_names.MARKDOWN_SUFFIX) + ")`")

GAPS = "INDEX GAPS ({count}): docs under {docs} not reachable from {indexes}"
NAME_SEPARATOR = ", "
LOAD_BEARING = "LOAD-BEARING"
UNREFERENCED = "unreferenced"
GAP = "  {marker}: {rel}"
REFERRED_BY = "  <- {referrers}"
SIGNALS_HEADING = "\nMEMORY-CANDIDATE SIGNALS (triage, not failures):"
SIGNAL = "  [{label}] {rel}:{number}: {line}"
SIGNAL_WIDTH = 160
NO_SIGNALS = "  none"

type Docs = dict[str, tuple[str, str]]


class DocTree(Protocol):
    def walk(self, root: str) -> Iterator[tuple[str, list[str], list[str]]]: ...

    def read_text(self, path: str, *, errors: str) -> str: ...


def forward(path: str) -> str:
    return path.replace(BACKSLASH, SLASH)


def docs_relative(path: str, docs_dir: str) -> str | None:
    try:
        return forward(os.path.relpath(path, docs_dir)).lower()
    except ValueError:
        return None


def md_refs(text: str) -> set[str]:
    return {forward(unquote(found)) for found in LINK.findall(text) + TICK.findall(text)}


def resolve(ref: str, referrer_dir: str, docs: Docs, by_basename: dict[str, list[str]]) -> list[str]:
    candidate = forward(os.path.normpath(os.path.join(referrer_dir, ref))).lower()
    if candidate in docs:
        return [candidate]
    return by_basename.get(os.path.basename(ref).lower(), [])


def read_docs(docs_dir: str, files: DocTree) -> Docs:
    docs: Docs = {}
    for folder, subfolders, names in files.walk(docs_dir):
        subfolders[:] = [name for name in subfolders if name not in PRUNE]
        for name in (name for name in names if name.endswith(workspace_names.MARKDOWN_SUFFIX)):
            path = os.path.join(folder, name)
            rel = forward(os.path.relpath(path, docs_dir)).lower()
            docs[rel] = (os.path.dirname(rel), files.read_text(path, errors=text_lines.REPLACE))
    return docs


def by_basenames(docs: Docs) -> dict[str, list[str]]:
    named: dict[str, list[str]] = {}
    for rel in docs:
        named.setdefault(os.path.basename(rel), []).append(rel)
    return named


def referrers(docs: Docs, by_basename: dict[str, list[str]]) -> dict[str, set[str]]:
    referenced_by: dict[str, set[str]] = {rel: set() for rel in docs}
    for rel, (rel_dir, text) in docs.items():
        for ref in md_refs(text):
            for target in (found for found in resolve(ref, rel_dir, docs, by_basename) if found != rel):
                referenced_by[target].add(rel)
    return referenced_by


def reachable_docs(
    docs_dir: str, index_files: list[str], docs: Docs, by_basename: dict[str, list[str]], files: DocTree
) -> set[str]:
    reachable: set[str] = set()
    frontier: list[tuple[str, str]] = []
    for index in index_files:
        text = files.read_text(index, errors=text_lines.REPLACE)
        index_rel = docs_relative(index, docs_dir)
        if index_rel is not None and index_rel in docs:
            reachable.add(index_rel)
            frontier.append((os.path.dirname(index_rel), text))
        else:
            frontier.append((os.curdir, text))
    while frontier:
        base_dir, text = frontier.pop()
        for ref in md_refs(text):
            for target in (found for found in resolve(ref, base_dir, docs, by_basename) if found not in reachable):
                reachable.add(target)
                frontier.append(docs[target])
    return reachable


def signal_lines(docs: Docs) -> list[str]:
    lines = []
    for rel in sorted(docs):
        for number, line in enumerate(docs[rel][DOC_TEXT_PART].splitlines(), text_lines.FIRST_LINE):
            label = next((label for label, pattern in SIGNALS if pattern.search(line)), None)
            if label is not None:
                lines.append(SIGNAL.format(label=label, rel=rel, number=number, line=line.strip()[:SIGNAL_WIDTH]))
    return lines or [NO_SIGNALS]


def run(docs_dir: str, index_files: list[str], files: DocTree) -> tuple[int, list[str]]:
    docs = read_docs(docs_dir, files)
    named = by_basenames(docs)
    referenced_by = referrers(docs, named)
    reachable = reachable_docs(docs_dir, index_files, docs, named, files)
    gaps = sorted(rel for rel in docs if rel not in reachable)
    indexes = NAME_SEPARATOR.join(sorted(os.path.basename(index).lower() for index in index_files))
    lines = [GAPS.format(count=len(gaps), docs=docs_dir, indexes=indexes)]
    for rel in gaps:
        refs = sorted(referenced_by[rel])
        gap = GAP.format(marker=LOAD_BEARING if refs else UNREFERENCED, rel=rel)
        if refs:
            gap += REFERRED_BY.format(referrers=NAME_SEPARATOR.join(refs))
        lines.append(gap)
    return (exit_codes.FAILED if gaps else exit_codes.SUCCEEDED), [*lines, SIGNALS_HEADING, *signal_lines(docs)]


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser()
    command.add_argument(DOCS_ARGUMENT, help=DOCS_HELP)
    command.add_argument(INDEX_ARGUMENT, nargs="+", help=INDEX_HELP)
    return command
