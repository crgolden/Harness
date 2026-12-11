import argparse
from dataclasses import dataclass

from harness.ports import TextFiles
from harness.shared import text_lines

FIRST = "--first"
LAST = "--last"
ANCHORS = "--anchors"
NEW_FILE = "--new-file"
DELETE = "--delete"
DRY_RUN = "--dry-run"
FIRST_NOT_FOUND = "REFUSED: first anchor not found: {first!r}"
FIRST_AMBIGUOUS = "REFUSED: first anchor is ambiguous, {count} matches at lines {lines} - lengthen it"
LAST_NOT_FOUND = "REFUSED: last anchor not found at or after line {line}: {last!r}"
LAST_AMBIGUOUS = "note: last anchor matches {count} times; using the first at line {line}"
SPAN_LINE = "lines {start}-{end} ({span} lines) -> {new} lines ({delta:+d})"
FIRST_LINE = "  first: {text}"
LAST_LINE = "  last:  {text}"
DRY_RUN_LINE = "dry run, nothing written"
WROTE_LINE = "wrote {doc}"
SHOWN_WIDTH = 100
SPLICED_EXIT = 0
REFUSED_EXIT = 1


@dataclass(frozen=True)
class Outcome:
    code: int
    lines: list[str]


class Refused(Exception):
    pass


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser()
    ap.add_argument("doc")
    ap.add_argument(FIRST)
    ap.add_argument(LAST)
    ap.add_argument(ANCHORS, help="file whose line 1 is the first anchor and line 2 the last")
    ap.add_argument(NEW_FILE)
    ap.add_argument(DELETE, action="store_true")
    ap.add_argument(DRY_RUN, action="store_true")
    return ap


def anchors(ap: argparse.ArgumentParser, a: argparse.Namespace, files: TextFiles) -> tuple[str, str]:
    if a.anchors:
        if a.first or a.last:
            ap.error("--anchors is mutually exclusive with --first/--last")
        rows = files.read_text(a.anchors).split("\n")
        if len(rows) >= 2:
            return rows[0].rstrip(), rows[1].rstrip()
        ap.error(f"{a.anchors} needs two lines: the first anchor, then the last")
    if a.first and a.last:
        return a.first.rstrip(), a.last.rstrip()
    ap.error("need --anchors <file>, or both --first and --last")


def anchored_span(stripped: list[str], first: str, last: str) -> tuple[int, int, list[str]]:
    starts = [i for i, line in enumerate(stripped) if line == first]
    if not starts:
        raise Refused(FIRST_NOT_FOUND.format(first=first))
    if len(starts) > 1:
        raise Refused(FIRST_AMBIGUOUS.format(count=len(starts), lines=[i + text_lines.FIRST_LINE for i in starts]))
    start = starts[0]
    ends = [i for i, line in enumerate(stripped) if line == last and i >= start]
    if not ends:
        raise Refused(LAST_NOT_FOUND.format(line=start + text_lines.FIRST_LINE, last=last))
    notes = [LAST_AMBIGUOUS.format(count=len(ends), line=ends[0] + text_lines.FIRST_LINE)] if len(ends) > 1 else []
    return start, ends[0], notes


def run(ap: argparse.ArgumentParser, a: argparse.Namespace, files: TextFiles) -> Outcome:
    if not a.delete and not a.new_file:
        ap.error("need --new-file <path> or --delete")
    if a.delete and a.new_file:
        ap.error("--delete and --new-file are mutually exclusive")
    first, last = anchors(ap, a, files)

    lines = files.read_text(a.doc).split("\n")
    stripped = [line.rstrip() for line in lines]
    try:
        start, end, notes = anchored_span(stripped, first, last)
    except Refused as refusal:
        return Outcome(REFUSED_EXIT, [str(refusal)])

    new_lines = [] if a.delete else files.read_text(a.new_file).split("\n")
    if new_lines and new_lines[-1] == "":
        new_lines.pop()

    span = end - start + 1
    report = [
        *notes,
        SPAN_LINE.format(
            start=start + text_lines.FIRST_LINE,
            end=end + text_lines.FIRST_LINE,
            span=span,
            new=len(new_lines),
            delta=len(new_lines) - span,
        ),
        FIRST_LINE.format(text=stripped[start][:SHOWN_WIDTH]),
        LAST_LINE.format(text=stripped[end][:SHOWN_WIDTH]),
    ]
    if a.dry_run:
        return Outcome(SPLICED_EXIT, [*report, DRY_RUN_LINE])

    lines[start : end + 1] = new_lines
    files.write_text(a.doc, "\n".join(lines))
    return Outcome(SPLICED_EXIT, [*report, WROTE_LINE.format(doc=a.doc)])
