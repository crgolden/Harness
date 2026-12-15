import argparse
import itertools
import os
import re
from typing import Protocol

from harness.ports import PathChecks
from harness.shared import exit_codes, text_lines

ONE_ROW = 1
LINK_TARGET_GROUP = 1
NEXT_HEADING = 1
ONE_LINE = 1
SECTION_GROUP = 1

HEADING = re.compile(r"^(#{1,6})[^\S\n]+(\S.*)?$")
NUMBERED = re.compile(r"^#{1,6}\s+(\d+[a-z]*(?:-[a-z]+)?)\.")
SECTION_SIGN = "§"
CITATION = re.compile(SECTION_SIGN + r"(\d+[a-z]*(?:-[a-z]+)?)")
SECTION_NUMBER = re.compile(SECTION_SIGN + r"?\d+[a-z]*")
RELLINK = re.compile(r"\]\((?!https?:|#)([^)#]+?)(?:#[^)]*)?\)")
ANCHOR = re.compile(r"\]\(#([^)]+)\)")
SLUG_DROPPED = re.compile(r"[^\w\s-]")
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
CONTINUATION_WORDS = ("And", "But", "Then", "Also", "That", "Those", "These", "It", "They")
CONTINUATION = re.compile(r"^\s*(?:\*\*)?(?:" + "|".join(CONTINUATION_WORDS) + r")\b")
CONTINUATION_LENGTH = 40

PIPE = "|"
BOLD = "**"
HEADING_MARK = "#"
COMMENT = "#"
TAB = "\t"
GONE = "GONE"
PRESENT = "PRESENT"
SHOWN_TITLE = 60
SHOWN_MARKER = 110
SHOWN_RAW = 80
SHOWN_PHRASE = 90

DOC = "doc"
ASSERT = "--assert"
ASSERTIONS = "assertions"

RAGGED = "RAGGED TABLE ending line {line}"
BROKEN_LINK = "BROKEN LINK -> {target}"
BROKEN_ANCHOR = "BROKEN ANCHOR -> #{anchor}"
DANGLING = "DANGLING CITATION -> section {section} is cited but no heading defines it"
DEAD_ROW = "INDEX ROW line {line} names section {section}, which has no heading"
CONTINUATION_NOTE = (
    "ORPHAN? line {line}: section '{title}' opens with a continuation phrase - check a heading was not deleted above it"
)
BOLD_NOTE = "ORPHAN? line {line}: bolded paragraph immediately precedes a heading"
MARKER = "COMPLETION MARKER line {line}: {text}"
BAD_LINE = "BAD ASSERTION LINE (need kind<TAB>phrase): {raw}"
NUMBER_PHRASE = "BAD ASSERTION: '{phrase}' is a section number, not wording - assert on the stale phrase instead"
GONE_FAILED = "ASSERT GONE FAILED: still present -> {phrase}"
PRESENT_FAILED = "ASSERT PRESENT FAILED: missing -> {phrase}"
BAD_KIND = "BAD ASSERTION KIND: {kind}"
SUMMARY = "{name}: {lines} lines, {headings} headings, {numbered} numbered sections"
NOTES_HEADING = "notes (judgement, not failures):"
PROBLEMS_HEADING = "{count} problem(s):"
ITEM = "  {text}"
CLEAN = (
    "OK: tables aligned, links and anchors resolve, no dangling citations, no residual completion markers, "
    "assertions hold"
)

type Heading = tuple[int, str]


class ValidatedFiles(PathChecks, Protocol):
    def read_text(self, path: str) -> str: ...

    def read_lines(self, path: str) -> list[str]: ...


def slug(heading: str) -> str:
    return SLUG_DROPPED.sub("", heading.lstrip(HEADING_MARK).strip().lower()).replace(" ", "-")


def ragged_block(block: list[tuple[int, int]]) -> list[str]:
    if len(block) > ONE_ROW and len({width for _, width in block}) > ONE_ROW:
        last_line, _ = next(reversed(block))
        return [RAGGED.format(line=last_line)]
    return []


def ragged_tables(lines: list[str]) -> list[str]:
    problems: list[str] = []
    block: list[tuple[int, int]] = []
    for number, line in enumerate(lines, text_lines.FIRST_LINE):
        if line.startswith(PIPE):
            block.append((number, line.count(PIPE)))
            continue
        problems += ragged_block(block)
        block = []
    return problems + ragged_block(block)


def broken_links(text: str, path: str, headings: list[Heading], files: PathChecks) -> list[str]:
    folder = os.path.dirname(path)
    problems = [
        BROKEN_LINK.format(target=link.group(LINK_TARGET_GROUP))
        for link in RELLINK.finditer(text)
        if not files.exists(os.path.normpath(os.path.join(folder, link.group(LINK_TARGET_GROUP))))
    ]
    slugs = {slug(heading) for _, heading in headings}
    return problems + [BROKEN_ANCHOR.format(anchor=anchor) for anchor in ANCHOR.findall(text) if anchor not in slugs]


def dangling_citations(text: str, defined: set[str]) -> list[str]:
    return [DANGLING.format(section=section) for section in sorted(set(CITATION.findall(text)) - defined)]


def dead_index_rows(lines: list[str], defined: set[str]) -> list[str]:
    return [
        DEAD_ROW.format(line=number, section=section)
        for number, line in enumerate(lines, text_lines.FIRST_LINE)
        if line.startswith(PIPE)
        for section in CITATION.findall(line)
        if section not in defined
    ]


def continuation_orphans(lines: list[str], headings: list[Heading]) -> list[str]:
    notes = []
    for index, (start, heading) in enumerate(headings):
        next_start = next((line for line, _ in headings[index + NEXT_HEADING :]), None)
        end = next_start - ONE_LINE if next_start is not None else len(lines)
        body = [line for line in lines[start:end] if line.strip()]
        if body and CONTINUATION.match(next(iter(body))) and len(next(iter(body))) > CONTINUATION_LENGTH:
            title = heading.strip(HEADING_MARK + " ")[:SHOWN_TITLE]
            notes.append(CONTINUATION_NOTE.format(line=start + ONE_LINE, title=title))
    return notes


def bold_lead_in_orphans(lines: list[str]) -> list[str]:
    return [
        BOLD_NOTE.format(line=number)
        for number, (line, following) in enumerate(itertools.pairwise(lines), text_lines.FIRST_LINE)
        if line.startswith(BOLD) and HEADING.match(following)
    ]


def completion_markers(lines: list[str]) -> list[str]:
    return [
        MARKER.format(line=number, text=line.strip()[:SHOWN_MARKER])
        for number, line in enumerate(lines, text_lines.FIRST_LINE)
        if COMPLETION.search(line)
    ]


def assertion_problem(raw: str, text: str) -> str | None:
    if not raw.strip() or raw.lstrip().startswith(COMMENT):
        return None
    kind, separator, phrase = raw.partition(TAB)
    if not separator:
        return BAD_LINE.format(raw=raw[:SHOWN_RAW])
    kind = kind.strip().upper()
    if SECTION_NUMBER.fullmatch(phrase.strip()):
        return NUMBER_PHRASE.format(phrase=phrase.strip())
    present = phrase in text
    if kind == GONE and present:
        return GONE_FAILED.format(phrase=phrase[:SHOWN_PHRASE])
    if kind == PRESENT and not present:
        return PRESENT_FAILED.format(phrase=phrase[:SHOWN_PHRASE])
    if kind not in (GONE, PRESENT):
        return BAD_KIND.format(kind=kind)
    return None


def assertion_problems(lines: list[str], text: str) -> list[str]:
    return [problem for raw in lines if (problem := assertion_problem(raw.rstrip(text_lines.LINE_END), text))]


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(DOC)
    found.add_argument(ASSERT, dest=ASSERTIONS)
    return found


def run(options: argparse.Namespace, files: ValidatedFiles) -> tuple[int, list[str]]:
    text = files.read_text(options.doc)
    lines = text.split(text_lines.LINE_END)
    headings = [(number, line) for number, line in enumerate(lines, text_lines.FIRST_LINE) if HEADING.match(line)]
    defined = {match.group(SECTION_GROUP) for match in (NUMBERED.match(heading) for _, heading in headings) if match}
    assertions = files.read_lines(options.assertions) if options.assertions else []
    problems = (
        ragged_tables(lines)
        + broken_links(text, options.doc, headings, files)
        + dangling_citations(text, defined)
        + dead_index_rows(lines, defined)
        + completion_markers(lines)
        + assertion_problems(assertions, text)
    )
    notes = continuation_orphans(lines, headings) + bold_lead_in_orphans(lines)
    name = os.path.basename(options.doc)
    summary = [SUMMARY.format(name=name, lines=len(lines), headings=len(headings), numbered=len(defined))]
    noted = [NOTES_HEADING, *(ITEM.format(text=note) for note in notes)] if notes else []
    if problems:
        listed = [PROBLEMS_HEADING.format(count=len(problems)), *(ITEM.format(text=p) for p in problems)]
        return exit_codes.FAILED, text_lines.paragraphs(summary, noted, listed)
    return exit_codes.SUCCEEDED, text_lines.paragraphs(summary, noted, [CLEAN])
