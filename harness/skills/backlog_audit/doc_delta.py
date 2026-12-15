import argparse
import difflib
import os
import re
from collections import Counter
from typing import Protocol

from harness.ports import ListedTextFiles
from harness.shared import argparse_words, exit_codes, text_lines

INCLUSIVE_END = 1
TITLE_GROUP = 2
ONE_BASED = 1
FIRST_INDEX = 0
NO_LINES = 0

HEADING = re.compile(r"^(#{1,6})[^\S\n]+(\S.*)?$")
COMPLETION_TOKENS = (
    "DONE",
    "CLOSED",
    "BUILT",
    "SHIPPED",
    "FIXED",
    "REMOVED",
    "RENAMED",
    "RESOLVED",
    "COMPLETE",
    "LANDED",
    "DEPLOYED",
)
COMPLETION = re.compile(r"\b(" + "|".join(COMPLETION_TOKENS) + r")\b")

PREAMBLE = "(preamble)"
SNAPSHOT_SUFFIX = ".snap"
SNAPSHOT_NAME = "{base}.{number:03d}" + SNAPSHOT_SUFFIX
EQUAL = "equal"
REMOVING = ("replace", "delete")
ADDING = ("replace", "insert")
TOP_SECTIONS = 20
CANDIDATE_GROWTH = 15
NO_CONTEXT = 0
SHOWN_SECTION = 88

DOC = "doc"
PREVIOUS = "previous"
OUT = "--out"
SNAPSHOT = "--snapshot"
CHECK = "--check"
CONTEXT = "--context"

NEEDS_PREVIOUS = "need <previous>, or --snapshot <dir>"
NO_SNAPSHOT = "no snapshot to check against"
UNCHANGED = "UNCHANGED since {name}"
CHANGED = "CHANGED since {name}"
SNAPSHOT_WRITTEN = "snapshot -> {path}"
PREVIOUS_LINE = "previous: {path}  ({count} lines)"
CURRENT_LINE = "current:  {path}  ({count} lines)"
NET_LINE = "net: {net:+d} lines"
HUNK = "=== {tag}: prev[{first}:{last}] -> cur[{new_first}:{new_last}]"
REMOVED_LINE = "  - {line}"
ADDED_LINE = "  + {line}"
TOTAL_REMOVED = "TOTAL removed: {count}"
TOTAL_ADDED = "TOTAL added:   {count}"
GROWTH_HEADING = "growth by section (added lines / of which carry a completion marker):"
GROWTH_LINE = "  {added:5} / {marked:<3}  {section}"
UNTITLED = "(untitled)"
CANDIDATE = "  <-- completion-report candidate"
WROTE = "wrote {path}"


class DeltaFiles(ListedTextFiles, Protocol):
    def make_dirs(self, path: str) -> None: ...

    def copy_file(self, source: str, target: str) -> None: ...


def owning_section(lines: list[str], index: int) -> str:
    for line in reversed(lines[: index + INCLUSIVE_END]):
        heading = HEADING.match(line)
        if heading:
            title = heading.group(TITLE_GROUP)
            return title.strip() if title else UNTITLED
    return PREAMBLE


def snapshot(doc: str, folder: str, check: bool, files: DeltaFiles) -> tuple[int, list[str]]:
    files.make_dirs(folder)
    base = os.path.basename(doc)
    existing = sorted(
        name for name in files.list_dir(folder) if name.startswith(base + ".") and name.endswith(SNAPSHOT_SUFFIX)
    )
    if check:
        if not existing:
            return exit_codes.SUCCEEDED, [NO_SNAPSHOT]
        same = files.read_text(os.path.join(folder, next(reversed(existing)))) == files.read_text(doc)
        return (exit_codes.SUCCEEDED if same else exit_codes.FAILED), [
            (UNCHANGED if same else CHANGED).format(name=next(reversed(existing)))
        ]
    target = os.path.join(folder, SNAPSHOT_NAME.format(base=base, number=len(existing)))
    files.copy_file(doc, target)
    return exit_codes.SUCCEEDED, [SNAPSHOT_WRITTEN.format(path=target)]


def hunk_lines(opcode: tuple[str, int, int, int, int], old: list[str], new: list[str], context: int) -> list[str]:
    tag, first, last, new_first, new_last = opcode
    found = [
        HUNK.format(tag=tag, first=first + ONE_BASED, last=last, new_first=new_first + ONE_BASED, new_last=new_last)
    ]
    found += [REMOVED_LINE.format(line=line) for line in old[max(first - context, FIRST_INDEX) : last]]
    found += [ADDED_LINE.format(line=line) for line in new[max(new_first - context, FIRST_INDEX) : new_last]]
    return found


def growth_lines(growth: Counter[str], completion_growth: Counter[str]) -> list[str]:
    found = [GROWTH_HEADING]
    for section, added in growth.most_common(TOP_SECTIONS):
        marked = completion_growth[section]
        line = GROWTH_LINE.format(added=added, marked=marked, section=section[:SHOWN_SECTION])
        found.append(line + CANDIDATE if marked and added >= CANDIDATE_GROWTH else line)
    return found


def delta_paragraphs(previous: str, doc: str, old: list[str], new: list[str], context: int) -> list[str]:
    found = text_lines.paragraphs(
        [
            PREVIOUS_LINE.format(path=previous, count=len(old)),
            CURRENT_LINE.format(path=doc, count=len(new)),
            NET_LINE.format(net=len(new) - len(old)),
        ]
    )
    added = removed = NO_LINES
    growth: Counter[str] = Counter()
    completion_growth: Counter[str] = Counter()
    for tag, first, last, new_first, new_last in difflib.SequenceMatcher(None, old, new, autojunk=False).get_opcodes():
        if tag == EQUAL:
            continue
        if tag in REMOVING:
            removed += last - first
        if tag in ADDING:
            added += new_last - new_first
            section = owning_section(new, max(new_first - ONE_BASED, FIRST_INDEX))
            growth[section] += new_last - new_first
            completion_growth[section] += len([line for line in new[new_first:new_last] if COMPLETION.search(line)])
        found += text_lines.paragraphs(hunk_lines((tag, first, last, new_first, new_last), old, new, context))
    totals = [TOTAL_REMOVED.format(count=removed), TOTAL_ADDED.format(count=added)]
    return found + text_lines.paragraphs(totals, growth_lines(growth, completion_growth))


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(DOC)
    found.add_argument(PREVIOUS, nargs="?")
    found.add_argument(OUT)
    found.add_argument(SNAPSHOT)
    found.add_argument(CHECK, action=argparse_words.STORE_TRUE)
    found.add_argument(CONTEXT, type=int, default=NO_CONTEXT)
    return found


def run(command: argparse.ArgumentParser, options: argparse.Namespace, files: DeltaFiles) -> tuple[int, list[str]]:
    if options.snapshot:
        return snapshot(options.doc, options.snapshot, options.check, files)
    if not options.previous:
        command.error(NEEDS_PREVIOUS)
    old = files.read_text(options.previous).split(text_lines.LINE_END)
    new = files.read_text(options.doc).split(text_lines.LINE_END)
    report = delta_paragraphs(options.previous, options.doc, old, new, options.context)
    if options.out:
        files.write_text(options.out, text_lines.printed(report))
        return exit_codes.SUCCEEDED, [*report, WROTE.format(path=options.out)]
    return exit_codes.SUCCEEDED, report
