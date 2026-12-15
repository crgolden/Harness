import argparse
import re
from collections import Counter
from collections.abc import Iterator

from harness.ports import TextFiles
from harness.shared import argparse_words, text_lines, utc_marks

TITLE_GROUP = 2

DEEPEST_HEADING = 6
HEADING = re.compile(r"^(#{1," + str(DEEPEST_HEADING) + r"})[^\S\n]+(\S.*)?$")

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
    "WRITTEN",
    "DEPLOYED",
)
COMPLETION = re.compile(r"\b(" + "|".join(COMPLETION_TOKENS) + r")\b")

SOFT_LEADS = ("is", "are", "was", "were", "now", "already", "has been", "have been")
SOFT_STATES = (
    "closed",
    "shipped",
    "deleted",
    "removed",
    "renamed",
    "consolidated",
    "implemented",
    "deployed",
    "applied",
)
COMPLETION_SOFT = re.compile(
    r"(?i)\b(?:" + "|".join(SOFT_LEADS) + r")\s+(?:been\s+)?(?:" + "|".join(SOFT_STATES) + r")\b"
)

HEDGED_WORDS = ("uncommitted", "unpushed", "working tree", "worktree", "sitting in a", "blocked on a")
HEDGED_PATTERNS = (
    r"not (?:yet )?(?:committed|merged|deployed|shipped|pushed)",
    r"pending (?:the )?(?:operator|review|merge|deploy)",
    r"awaiting (?:review|a human|an operator)",
    r"on the `?[\w./-]+`? branch",
    r"gated on a? ?(?:deploy|migration|apply)",
)
HEDGED = re.compile(r"(?i)(" + "|".join([*map(re.escape, HEDGED_WORDS), *HEDGED_PATTERNS]) + ")")

NARRATIVE_WORDS = (
    "proven both ways",
    "proven to discriminate",
    "planted",
    "earned itself",
    "an earlier version of this entry",
    "the record was off by one",
    "was recorded as",
    "this pass could not commit",
)
NARRATIVE_PATTERNS = (
    r"proved? (?:it )?red",
    r"discriminates? (?:three|two|both)",
    r"plant(?:ing)? a",
    r"correcting (?:this|a) (?:entry|claim|bullet)",
    r"this entry'?s own",
    r"measured,? not assumed",
    r"verified by (?:reverting|commenting|removing)",
    r"the diff is \d+",
    r"\b\d+/\d+ (?:unit )?tests? green",
    r"all \d+ tests? (?:updated|pass)",
    r"deliberately not (?:implemented|actioned|refactored)",
)
NARRATIVE = re.compile(r"(?i)(" + "|".join([*map(re.escape, NARRATIVE_WORDS), *NARRATIVE_PATTERNS]) + ")")

PART_OF = "of"
THOUSANDS_SEPARATOR = ","
THOUSANDS_GROUP = 3
MEASUREMENT = re.compile(
    r"("
    + utc_marks.CENTURY
    + r"\d\d"
    + utc_marks.DATE_SEPARATOR
    + r"\d\d"
    + utc_marks.DATE_SEPARATOR
    + r"\d\d)|(\b\d{1,"
    + str(THOUSANDS_GROUP)
    + r"}(?:"
    + THOUSANDS_SEPARATOR
    + r"\d{"
    + str(THOUSANDS_GROUP)
    + r"})+\b)|(\b\d+\s+"
    + PART_OF
    + r"\s+[\d"
    + THOUSANDS_SEPARATOR
    + r"]+\b)|(\b\d+(?:\.\d+)?%)"
)

SECTION_SIGN = "§"
CITATION = re.compile(SECTION_SIGN + r"(\d+[a-z]*(?:-[a-z]+)?)")

PREAMBLE = "(preamble)"
UNTITLED = "(untitled)"
COMPLETION_CLASS = "completion"
SOFT_CLASS = "completion-soft"
HEDGED_CLASS = "hedged"
NARRATIVE_CLASS = "narrative"
MEASUREMENT_CLASS = "measurement"
CITATION_CLASS = "citation"
CLASSES = (COMPLETION_CLASS, SOFT_CLASS, HEDGED_CLASS, NARRATIVE_CLASS, MEASUREMENT_CLASS, CITATION_CLASS)
ACTIONABLE = (COMPLETION_CLASS, SOFT_CLASS, NARRATIVE_CLASS, HEDGED_CLASS)
SHOWN = (COMPLETION_CLASS, HEDGED_CLASS, NARRATIVE_CLASS)
TOP_SECTIONS = 12
SHOWN_SECTION = 96
SHOWN_CLAIM = 150

DOC = "doc"
OUT = "--out"
QUIET = "--quiet"

TAB = "\t"
TSV_HEADER = "class\tline\tsection\ttext"
TSV_ROW = "{cls}\t{no}\t{section}\t{text}"
SUMMARY = "{doc}: {lines} lines, {headings} headings"
BY_CLASS = "claims by class:"
CLASS_COUNT = "  {cls:16} {count}"
BY_SECTION = "top sections by actionable claims (completion + hedged + narrative):"
SECTION_COUNT = "  {count:4}  {section}"
CLASS_HEADING = "=== {cls} ({count}) ==="
CLAIM_LINE = "{no:6}  {text}"
WROTE = "wrote {count} rows -> {out}"

type Claim = tuple[str, int, str, str]


def sections(lines: list[str]) -> Iterator[tuple[int, str, str]]:
    current = PREAMBLE
    for number, line in enumerate(lines, text_lines.FIRST_LINE):
        heading = HEADING.match(line)
        if heading:
            title = heading.group(TITLE_GROUP)
            current = title.strip() if title else UNTITLED
        yield number, line, current


def classify(line: str) -> list[str]:
    found = []
    if COMPLETION.search(line):
        found.append(COMPLETION_CLASS)
    elif COMPLETION_SOFT.search(line):
        found.append(SOFT_CLASS)
    if HEDGED.search(line):
        found.append(HEDGED_CLASS)
    if NARRATIVE.search(line):
        found.append(NARRATIVE_CLASS)
    if MEASUREMENT.search(line):
        found.append(MEASUREMENT_CLASS)
    if CITATION.search(line):
        found.append(CITATION_CLASS)
    return found


def claims(lines: list[str]) -> list[Claim]:
    return [
        (cls, number, section, line.strip())
        for number, line, section in sections(lines)
        if line.strip()
        for cls in classify(line)
    ]


def summary_paragraphs(doc: str, lines: list[str], rows: list[Claim]) -> list[str]:
    per_class = Counter(kind for kind, _, _, _ in rows)
    per_section = Counter(section for kind, _, section, _ in rows if kind in ACTIONABLE)
    headings = len([line for line in lines if HEADING.match(line)])
    counted = [CLASS_COUNT.format(cls=cls, count=per_class[cls]) for cls in CLASSES]
    top = [
        SECTION_COUNT.format(count=count, section=section[:SHOWN_SECTION])
        for section, count in per_section.most_common(TOP_SECTIONS)
    ]
    return text_lines.paragraphs(
        [SUMMARY.format(doc=doc, lines=len(lines), headings=headings)], [BY_CLASS, *counted], [BY_SECTION, *top]
    )


def actionable_paragraphs(rows: list[Claim]) -> list[str]:
    found: list[str] = []
    for cls in SHOWN:
        hits = [(kind, number, section, text) for kind, number, section, text in rows if kind == cls]
        if hits:
            listed = [CLAIM_LINE.format(no=number, text=text[:SHOWN_CLAIM]) for _, number, _, text in hits]
            found += text_lines.paragraphs([CLASS_HEADING.format(cls=cls.upper(), count=len(hits)), *listed])
    return found


def tsv(rows: list[Claim]) -> str:
    body = [
        TSV_ROW.format(cls=cls, no=number, section=section, text=text.replace(TAB, " "))
        for cls, number, section, text in rows
    ]
    return text_lines.LINE_END.join([TSV_HEADER, *body]) + text_lines.LINE_END


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(DOC)
    found.add_argument(OUT)
    found.add_argument(QUIET, action=argparse_words.STORE_TRUE)
    return found


def run(options: argparse.Namespace, files: TextFiles) -> list[str]:
    lines = files.read_text(options.doc).split(text_lines.LINE_END)
    rows = claims(lines)
    found = summary_paragraphs(options.doc, lines, rows)
    if not options.quiet:
        found += actionable_paragraphs(rows)
    if options.out:
        files.write_text(options.out, tsv(rows))
        found.append(WROTE.format(count=len(rows), out=options.out))
    return found
