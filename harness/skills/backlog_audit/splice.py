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
DOC_ARGUMENT = "doc"
STORE_TRUE = "store_true"
ANCHORS_HELP = "file whose line 1 is the first anchor and line 2 the last"
ANCHORS_EXCLUSIVE = "--anchors is mutually exclusive with --first/--last"
ANCHOR_LINES = "{anchors} needs two lines: the first anchor, then the last"
NEED_ANCHORS = "need --anchors <file>, or both --first and --last"
NEED_ACTION = "need --new-file <path> or --delete"
ACTIONS_EXCLUSIVE = "--delete and --new-file are mutually exclusive"
ANCHOR_ROWS = 2
ONE_MATCH = 1
LAST_ROW = -1
INCLUSIVE_END = 1


@dataclass(frozen=True)
class Outcome:
    code: int
    lines: list[str]


class Refused(Exception):
    pass


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser()
    ap.add_argument(DOC_ARGUMENT)
    ap.add_argument(FIRST)
    ap.add_argument(LAST)
    ap.add_argument(ANCHORS, help=ANCHORS_HELP)
    ap.add_argument(NEW_FILE)
    ap.add_argument(DELETE, action=STORE_TRUE)
    ap.add_argument(DRY_RUN, action=STORE_TRUE)
    return ap


def anchors(ap: argparse.ArgumentParser, a: argparse.Namespace, files: TextFiles) -> tuple[str, str]:
    if a.anchors:
        if a.first or a.last:
            ap.error(ANCHORS_EXCLUSIVE)
        rows = files.read_text(a.anchors).split(text_lines.LINE_END)
        if len(rows) >= ANCHOR_ROWS:
            first_row, last_row, *_ = rows
            return first_row.rstrip(), last_row.rstrip()
        ap.error(ANCHOR_LINES.format(anchors=a.anchors))
    if a.first and a.last:
        return a.first.rstrip(), a.last.rstrip()
    ap.error(NEED_ANCHORS)


def anchored_span(stripped: list[str], first: str, last: str) -> tuple[int, int, list[str]]:
    starts = [i for i, line in enumerate(stripped) if line == first]
    if not starts:
        raise Refused(FIRST_NOT_FOUND.format(first=first))
    if len(starts) > ONE_MATCH:
        raise Refused(FIRST_AMBIGUOUS.format(count=len(starts), lines=[i + text_lines.FIRST_LINE for i in starts]))
    (start,) = starts
    ends = [i for i, line in enumerate(stripped) if line == last and i >= start]
    if not ends:
        raise Refused(LAST_NOT_FOUND.format(line=start + text_lines.FIRST_LINE, last=last))
    end, *_ = ends
    notes = [LAST_AMBIGUOUS.format(count=len(ends), line=end + text_lines.FIRST_LINE)] if len(ends) > ONE_MATCH else []
    return start, end, notes


def run(ap: argparse.ArgumentParser, a: argparse.Namespace, files: TextFiles) -> Outcome:
    if not a.delete and not a.new_file:
        ap.error(NEED_ACTION)
    if a.delete and a.new_file:
        ap.error(ACTIONS_EXCLUSIVE)
    first, last = anchors(ap, a, files)

    lines = files.read_text(a.doc).split(text_lines.LINE_END)
    stripped = [line.rstrip() for line in lines]
    try:
        start, end, notes = anchored_span(stripped, first, last)
    except Refused as refusal:
        return Outcome(REFUSED_EXIT, [str(refusal)])

    new_lines = [] if a.delete else files.read_text(a.new_file).split(text_lines.LINE_END)
    if new_lines and not new_lines[LAST_ROW]:
        new_lines.pop()

    span = end - start + INCLUSIVE_END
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

    lines[start : end + INCLUSIVE_END] = new_lines
    files.write_text(a.doc, text_lines.LINE_END.join(lines))
    return Outcome(SPLICED_EXIT, [*report, WROTE_LINE.format(doc=a.doc)])
