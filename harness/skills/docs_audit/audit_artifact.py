import argparse
import html
import json
import math
import os
import re
from collections.abc import Iterable, Iterator
from typing import Any, Protocol

from harness.ports import PathChecks, RealPaths
from harness.shared import allowed_paths, exit_codes, plain_words, report_page, text_lines, workspace_names

MANIFEST_FILE = "manifest.json"
CLAIMS_FILE = "claims.tsv"
VERDICTS_FILE = "verdicts.tsv"
LEDGERS = "ledgers"
LEDGER_SEPARATOR = "__"
SLASH = "/"
ARCHIVE = ".zip"
TAB = "\t"
MECH_SEPARATOR = ";"
NAME_SEPARATOR = ":"
CLAIM_COLUMNS = 5
VERDICT_COLUMNS = 4
SHORTEST_WORD = 4
DONE = "done"
TITLE = "Docs Audit Ledger"
NOTHING_INVENTORIED = "Nothing inventoried yet."
NO_CLAIM_INVENTORY = "No claim inventory yet."
NO_CLAIM_WORDS = "No claim lines to count words in yet."
SUMMARY = "{out}: {size} bytes, {done}/{files} files done, {claims} claims charted"

ROOT_KEY = "docs_root"
FILES_KEY = "files"
EXCLUDED_KEY = "excluded"
PATH_KEY = "path"
ABS_KEY = "abs"
BYTES_KEY = "bytes"
STATE_KEY = "state"
AFTER_KEY = "after"
BEFORE_KEY = "before"
CLAIM_ID_KEY = "id"
KINDS_KEY = "kinds"
CLAIMS_KEY = "claims"
TEXT_KEY = "text"
COUNTS_KEY = "counts"
FALSE_KEY = "false"
CLASSES_KEY = "classes"
MECH_KEY = "mech"
UNRESOLVED_KEY = "unresolved"
WORDS_KEY = "words"
VERIFIED_KEY = "verified"
DELETE_KEY = "delete"

CLASSES = (
    "link-missing",
    "anchor-missing",
    "path-unresolved",
    "cite",
    "date",
    "sha",
    "number",
    "tell",
    "british",
    "repo",
)
VERIFIED = "VERIFIED"
FALSE = "FALSE"
UNRESOLVED = "UNRESOLVED"
OPEN = "OPEN"
VERDICTS = (VERIFIED, FALSE, "MIGRATE", "DELETE", UNRESOLVED, OPEN)
CODE = "code"
COMMAND = "command"
URL = "url"
VENDOR = "vendor"
DOC = "doc"
EVIDENCE_KINDS = (CODE, COMMAND, URL, VENDOR, DOC)
COMMAND_MARK = "$ "
DOC_PREFIX = "doc: "
VENDOR_PREFIX = "vendor:"
DOC_POINTER = re.compile(r"\b" + re.escape(DOC_PREFIX) + r"\S+\." + workspace_names.MARKDOWN_EXTENSION + r":\d+")
WEB_LINK = re.compile(r"https?://")
VENDOR_POINTER = re.compile(r"\b" + re.escape(VENDOR_PREFIX))
CODE_CITE = re.compile(r"[\w./\\-]+\.(?!" + workspace_names.MARKDOWN_EXTENSION + r"[:\b])[a-z0-9]{1,8}:\d+")
CLOUD_WIDTH = 1020
CLOUD_HEIGHT = 500
CLOUD_WORDS = 110

RUN = "run"
OUT = "--out"
DOCS_ROOT = "--docs-root"
STOP = {
    "a",
    "an",
    "and",
    "are",
    "as",
    "at",
    "be",
    "been",
    "but",
    "by",
    "for",
    "from",
    "had",
    "has",
    "have",
    "if",
    "in",
    "into",
    "is",
    "it",
    "its",
    "not",
    "of",
    "on",
    "or",
    "that",
    "the",
    "their",
    "then",
    "there",
    "these",
    "they",
    "this",
    "to",
    "was",
    "were",
    "what",
    "when",
    "which",
    "while",
    "who",
    "will",
    "with",
    "your",
    "you",
    "our",
    "one",
    "two",
    "three",
    "both",
    "each",
    "every",
    "any",
    "all",
    "no",
    "nor",
    "so",
    "than",
    "them",
    "thee",
    "it's",
    "we",
    "us",
    "can",
    "cannot",
    "may",
    "might",
    "must",
    "should",
    "would",
    "could",
    "does",
    "do",
    "done",
    "doing",
    "did",
    "only",
    "just",
    "also",
    "very",
    "much",
    "more",
    "most",
    "less",
    "least",
    "same",
    "other",
    "another",
    "such",
    "own",
    "too",
    "per",
    "via",
    "until",
    "unless",
    "because",
    "since",
    "about",
    "above",
    "below",
    "after",
    "before",
    "between",
    "under",
    "over",
    "again",
    "further",
    "once",
    "here",
    "how",
    "why",
    "where",
    "whom",
    "whose",
    "whether",
    "either",
    "neither",
    "few",
    "many",
    "several",
    "some",
    "none",
    "non",
    "never",
    "always",
    "often",
    "sometimes",
    "rarely",
    "seldom",
}
WORD = re.compile(r"[A-Za-z][A-Za-z0-9_.-]{2,}")


type Verdict = tuple[str, str]


class ArtifactFiles(PathChecks, RealPaths, Protocol):
    def read_text(self, path: str) -> str: ...

    def list_dir(self, path: str) -> list[str]: ...

    def size(self, path: str) -> int: ...

    def zip_sizes(self, path: str) -> list[tuple[str, int]]: ...

    def write_bytes(self, path: str, data: bytes) -> None: ...


def ledger_dir(run: str, rel: str, files: RealPaths) -> str:
    ledgers = os.path.join(run, LEDGERS)
    return allowed_paths.confined_in(os.path.join(ledgers, rel.replace(SLASH, LEDGER_SEPARATOR)), [ledgers], files)


def live_path(row: dict[str, Any], root: str, allowed: Iterable[str], files: RealPaths) -> str | None:
    try:
        return allowed_paths.confined_in(
            row.get(ABS_KEY) or os.path.join(root, row[PATH_KEY].replace(SLASH, os.sep)), allowed, files
        )
    except ValueError:
        return None


def ledger_rows(path: str, files: ArtifactFiles) -> list[list[str]]:
    if not files.exists(path):
        return []
    return [line.split(TAB) for line in files.read_text(path).split(text_lines.LINE_END)]


def claim_row(parts: list[str]) -> dict[str, str]:
    claim_id, _, _, mech, text, *_ = parts
    return {CLAIM_ID_KEY: claim_id, MECH_KEY: mech, TEXT_KEY: text}


def read_claims(folder: str, files: ArtifactFiles) -> list[dict[str, str]]:
    return [
        claim_row(parts)
        for parts in ledger_rows(os.path.join(folder, CLAIMS_FILE), files)[HEADER_ROWS:]
        if len(parts) >= CLAIM_COLUMNS
    ]


def read_verdicts(folder: str, files: ArtifactFiles) -> tuple[dict[str, Verdict], dict[str, list[Verdict]]]:
    latest: dict[str, Verdict] = {}
    history: dict[str, list[Verdict]] = {}
    for parts in ledger_rows(os.path.join(folder, VERDICTS_FILE), files):
        if len(parts) >= VERDICT_COLUMNS:
            _, claim_id, verdict, evidence, *_ = parts
            latest[claim_id] = (verdict, evidence)
            history.setdefault(claim_id, []).append((verdict, evidence))
    return latest, history


def evidence_kinds(evidence: str) -> set[str]:
    kinds: set[str] = set()
    if DOC_POINTER.search(evidence):
        kinds.add(DOC)
    if COMMAND_MARK in evidence:
        kinds.add(COMMAND)
    if WEB_LINK.search(evidence):
        kinds.add(URL)
    if VENDOR_POINTER.search(evidence):
        kinds.add(VENDOR)
    if CODE_CITE.search(DOC_POINTER.sub(" ", evidence)):
        kinds.add(CODE)
    return kinds


def classes_of(mech: str) -> dict[str, int]:
    found: dict[str, int] = {}
    for token in mech.split(MECH_SEPARATOR):
        name = plain_words.before(token.strip(), NAME_SEPARATOR)
        if name in CLASSES:
            found[name] = found.get(name, NO_TALLY) + ONE_HIT
    return found


def archived_sizes(run: str, files: ArtifactFiles) -> dict[str, int]:
    sizes: dict[str, int] = {}
    for name in sorted(files.list_dir(run)):
        if name.endswith(ARCHIVE):
            for entry, size in files.zip_sizes(os.path.join(run, name)):
                sizes.setdefault(entry, size)
    return sizes


def gather(
    run: str, docs_root: str | None, allowed: Iterable[str], files: ArtifactFiles
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    manifest = json.loads(files.read_text(os.path.join(run, MANIFEST_FILE)))
    root = docs_root or manifest[ROOT_KEY]
    archived = archived_sizes(run, files)
    return manifest, [file_tally(row, run, root, archived, allowed, files) for row in manifest[FILES_KEY]]


def file_tally(
    row: dict[str, Any], run: str, root: str, archived: dict[str, int], allowed: Iterable[str], files: ArtifactFiles
) -> dict[str, Any]:
    rel = row[PATH_KEY]
    folder = ledger_dir(run, rel, files)
    claims = read_claims(folder, files)
    verdicts, history = read_verdicts(folder, files)
    live = live_path(row, root, allowed, files)
    return {
        PATH_KEY: rel,
        STATE_KEY: row[STATE_KEY],
        CLAIMS_KEY: len(claims),
        BEFORE_KEY: archived.get(rel, row.get(BYTES_KEY)),
        AFTER_KEY: files.size(live) if live and files.exists(live) else None,
        **claim_tallies(claims, verdicts),
        UNRESOLVED_KEY: unresolved_claims(claims, verdicts),
        FALSE_KEY: false_claims(claims, verdicts, history),
    }


def unresolved_claims(claims: list[dict[str, str]], verdicts: dict[str, Verdict]) -> list[tuple[str, str, str]]:
    found = []
    for claim in claims:
        held = verdicts.get(claim[CLAIM_ID_KEY])
        if held is None:
            continue
        verdict, evidence = held
        if verdict == UNRESOLVED:
            found.append((claim[CLAIM_ID_KEY], evidence, claim[TEXT_KEY]))
    return found


def false_claims(
    claims: list[dict[str, str]], verdicts: dict[str, Verdict], history: dict[str, list[Verdict]]
) -> list[tuple[str, str, str, bool]]:
    found = []
    for claim in claims:
        disproved = [evidence for verdict, evidence in history.get(claim[CLAIM_ID_KEY], []) if verdict == FALSE]
        if disproved:
            latest, _ = verdicts[claim[CLAIM_ID_KEY]]
            found.append((claim[CLAIM_ID_KEY], next(iter(disproved)), claim[TEXT_KEY], latest != FALSE))
    return found


NO_TALLY = 0
ONE_HIT = 1
HEADER_ROWS = 1
CANVAS_MARGIN = 3
HALF = 2
FONT_SMALLEST = 12
FONT_RANGE = 42
FONT_CURVE = 0.78
GLYPH_WIDTH = 0.54
LINE_HEIGHT = 1.04
TURN_PER_WORD = 2.4
START_RADIUS = 6.0
SPIRAL_TRIES = 24000
VERTICAL_SQUASH = 0.58
BOX_PAD_X = 3
BOX_PAD_Y = 2
BASELINE = 0.78
ARC_LENGTH = 11.0
SMALLEST_RADIUS = 9.0
RADIUS_PER_TURN = 15.0


def claim_tallies(claims: list[dict[str, str]], verdicts: dict[str, Verdict]) -> dict[str, dict[str, int]]:
    counts = dict.fromkeys(VERDICTS, NO_TALLY)
    kinds = dict.fromkeys(EVIDENCE_KINDS, NO_TALLY)
    classes = dict.fromkeys(CLASSES, NO_TALLY)
    words: dict[str, int] = {}
    for claim in claims:
        verdict, evidence = verdicts.get(claim[CLAIM_ID_KEY], (OPEN, None))
        counts[verdict] = counts.get(verdict, NO_TALLY) + ONE_HIT
        for kind in evidence_kinds(evidence) if evidence is not None and verdict == VERIFIED else ():
            kinds[kind] += ONE_HIT
        for name, hits in classes_of(claim[MECH_KEY]).items():
            classes[name] += hits
        for word in WORD.findall(claim[TEXT_KEY].lower()):
            if word not in STOP and len(word) >= SHORTEST_WORD:
                words[word] = words.get(word, NO_TALLY) + ONE_HIT
    return {COUNTS_KEY: counts, KINDS_KEY: kinds, CLASSES_KEY: classes, WORDS_KEY: words}


def spiral_layout(
    items: list[tuple[str, int]], width: int, height: int
) -> Iterator[tuple[str, int, float, float, float]]:
    placed: list[tuple[float, float, float, float]] = []
    cx, cy = width / HALF, height / HALF
    top = next((count for _, count in items), ONE_HIT)
    for index, (word, count) in enumerate(items):
        size = FONT_SMALLEST + FONT_RANGE * (count / top) ** FONT_CURVE
        w, h = len(word) * size * GLYPH_WIDTH, size * LINE_HEIGHT
        angle, radius = index * TURN_PER_WORD, START_RADIUS
        for _ in range(SPIRAL_TRIES):
            x = cx + radius * math.cos(angle) - w / HALF
            y = cy + radius * math.sin(angle) * VERTICAL_SQUASH - h / HALF
            left, upper, right, lower = x - BOX_PAD_X, y - BOX_PAD_Y, x + w + BOX_PAD_X, y + h + BOX_PAD_Y
            if (
                left > CANVAS_MARGIN
                and upper > CANVAS_MARGIN
                and right < width - CANVAS_MARGIN
                and lower < height - CANVAS_MARGIN
                and not any(
                    left < other_right and other_left < right and upper < other_lower and other_upper < lower
                    for other_left, other_upper, other_right, other_lower in placed
                )
            ):
                placed.append((left, upper, right, lower))
                yield word, count, x + w / HALF, y + h * BASELINE, size
                break
            step = ARC_LENGTH / max(radius, SMALLEST_RADIUS)
            angle += step
            radius += RADIUS_PER_TURN * step / math.tau
        else:
            continue


def esc(text: object) -> str:
    return html.escape(str(text), quote=True)


OPEN_SEGMENT = "open"
SEGMENT_COLORS = {
    VERIFIED_KEY: "bg-done",
    FALSE_KEY: "bg-serious",
    "migrate": "bg-info",
    DELETE_KEY: "bg-muted",
    UNRESOLVED_KEY: "bg-critical",
    OPEN_SEGMENT: "bg-rule",
    CODE: "bg-done",
    COMMAND: "bg-info",
    URL: "bg-wait",
    VENDOR: "bg-serious",
    DOC: "bg-critical",
}
FULL_SEGMENT = '<span class="block h-full w-full {color}"></span>'
PART_SEGMENT = '<span class="block h-full w-[{width:.3f}%] {color}" title="{title}: {count}"></span>'


PERCENT = 100
BAR_ROW = report_page.styled(
    '<div class="grid gap-x-3 gap-y-1 items-center py-1 text-[0.82rem] text-ink-2 '
    'md:grid-cols-[minmax(150px,260px)_minmax(0,1fr)_170px]"><div class="{{mono}}">{label}</div>'
    '<div class="{{track}}">{bar}</div><div class="tabular-nums md:text-right">{suffix}</div></div>'
)
EMPTY_FIGURE = report_page.styled('<p class="{{empty}}">{text}</p>')
HEATMAP_LEFT = 190
HEATMAP_TOP = 104
HEATMAP_CELL = 40
HEATMAP_GAP = 3
HEATMAP_PAD = 16
AXIS_OFFSET = 10
CELL_BASELINE = 0.64
HEATMAP_SVG = (
    '<svg viewBox="0 0 {width} {height}" class="w-full max-w-[{width}px]" role="img" '
    'aria-label="Findings per doc by detector class">'
)
COLUMN_LABEL = (
    '<text x="{x:.1f}" y="{y}" transform="rotate(-90 {x:.1f},{y})" class="fill-ink-2 text-[11.5px]">{name}</text>'
)
ROW_LABEL = '<text x="{x}" y="{y:.1f}" text-anchor="end" class="fill-ink-2 text-[11.5px]">{name}</text>'
SVG_CLOSE = "</svg>"
HEATMAP_FIGURE = report_page.styled(
    '<figure class="{{figure}}">{svg}<figcaption class="{{muted}} mt-2">'
    "A stronger color is more lines carrying that class. "
    "Counts are lines flagged by the inventory before the rewrite, not lines deleted."
    "</figcaption></figure>"
)
NO_HEAT = 0
HOTTEST_BAND = 6
FIRST_HEAT_BAND = 1
HEAT_STEPS = 5
HEAT_CURVE = 0.55
LIGHT_TEXT_BAND = 4
HEAT_CELL = (
    '<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="3" '
    'class="fill-heat-{band}"><title>{path} · {name}: {value}</title></rect>'
)
CELL_VALUE = '<text x="{x:.1f}" y="{y:.1f}" text-anchor="middle" class="{klass}">{value}</text>'
LIGHT_VALUE = "fill-accent-ink font-mono text-[11px] tabular-nums"
DIM_VALUE = "fill-ink font-mono text-[11px] tabular-nums"
CLOUD_SVG = (
    '<svg viewBox="0 0 {width} {height}" class="w-full" role="img" aria-label="Vocabulary of the audited claims">'
)
CLOUD_BANDS = 6
CLOUD_CURVE = 0.6
FAINTEST_CLOUD_BAND = 4
CLOUD_WORD = (
    '<text x="{x:.1f}" y="{y:.1f}" font-size="{size:.1f}" text-anchor="middle" '
    'class="font-medium fill-heat-{band}"><title>{word}: {count}</title>{word}</text>'
)
LEAD_WORDS = 10
LEAD_SEPARATOR = ", "
LEAD_WORD = "{word} ({count})"
CLOUD_FIGURE = report_page.styled(
    '<figure class="{{figure}}">{svg}<figcaption class="{{muted}} mt-2">Content words across every claim line in the '
    "run, stopwords removed. Most frequent: {lead}.</figcaption></figure>"
)


def stacked_row(label: str, parts: dict[str, int], total: int, keys: Iterable[str], suffix: str) -> str:
    if total == NO_TALLY:
        bar = FULL_SEGMENT.format(color=SEGMENT_COLORS[OPEN_SEGMENT])
    else:
        bar = "".join(
            PART_SEGMENT.format(
                color=SEGMENT_COLORS[k],
                width=parts.get(k, NO_TALLY) / total * PERCENT,
                title=esc(k),
                count=parts.get(k, NO_TALLY),
            )
            for k in keys
            if parts.get(k, NO_TALLY)
        )
    return BAR_ROW.format(label=esc(label), bar=bar, suffix=esc(suffix))


def heatmap(files: list[dict[str, Any]]) -> str:
    rows = [f for f in files if f[CLAIMS_KEY]]
    if not rows:
        return EMPTY_FIGURE.format(text=NO_CLAIM_INVENTORY)
    peak = max((f[CLASSES_KEY][c] for f in rows for c in CLASSES), default=NO_TALLY) or ONE_HIT
    left, top, cell, gap = HEATMAP_LEFT, HEATMAP_TOP, HEATMAP_CELL, HEATMAP_GAP
    width = left + len(CLASSES) * (cell + gap) + HEATMAP_PAD
    height = top + len(rows) * (cell + gap) + HEATMAP_PAD
    out = [HEATMAP_SVG.format(width=width, height=height)]
    for i, name in enumerate(CLASSES):
        x = left + i * (cell + gap) + cell / HALF
        out.append(COLUMN_LABEL.format(x=x, y=top - AXIS_OFFSET, name=esc(name)))
    for r, row in enumerate(rows):
        y = top + r * (cell + gap)
        out.append(ROW_LABEL.format(x=left - AXIS_OFFSET, y=y + cell * CELL_BASELINE, name=esc(row[PATH_KEY])))
        for i, name in enumerate(CLASSES):
            out += heatmap_cell(row, name, peak, left + i * (cell + gap), y, cell)
    out.append(SVG_CLOSE)
    return HEATMAP_FIGURE.format(svg="".join(out))


def heatmap_cell(row: dict[str, Any], name: str, peak: int, x: int, y: int, cell: int) -> list[str]:
    value = row[CLASSES_KEY][name]
    band = NO_HEAT if not value else min(HOTTEST_BAND, FIRST_HEAT_BAND + int(HEAT_STEPS * (value / peak) ** HEAT_CURVE))
    parts = [HEAT_CELL.format(x=x, y=y, cell=cell, band=band, path=esc(row[PATH_KEY]), name=esc(name), value=value)]
    if value:
        klass = LIGHT_VALUE if band >= LIGHT_TEXT_BAND else DIM_VALUE
        parts.append(CELL_VALUE.format(x=x + cell / HALF, y=y + cell * CELL_BASELINE, klass=klass, value=value))
    return parts


def cloud_order(item: tuple[str, int]) -> tuple[int, str]:
    word, count = item
    return -count, word


def wordcloud(files: list[dict[str, Any]]) -> str:
    totals: dict[str, int] = {}
    for row in files:
        for word, count in row[WORDS_KEY].items():
            totals[word] = totals.get(word, NO_TALLY) + count
    items = sorted(totals.items(), key=cloud_order)[:CLOUD_WORDS]
    if not items:
        return EMPTY_FIGURE.format(text=NO_CLAIM_WORDS)
    width, height = CLOUD_WIDTH, CLOUD_HEIGHT
    out = [CLOUD_SVG.format(width=width, height=height)]
    _, top = next(iter(items))
    for word, count, x, y, size in spiral_layout(items, width, height):
        band = min(CLOUD_BANDS, int(CLOUD_BANDS * (count / top) ** CLOUD_CURVE))
        out.append(
            CLOUD_WORD.format(x=x, y=y, size=size, band=max(FAINTEST_CLOUD_BAND, band), word=esc(word), count=count)
        )
    out.append(SVG_CLOSE)
    lead = LEAD_SEPARATOR.join(LEAD_WORD.format(word=esc(w), count=c) for w, c in items[:LEAD_WORDS])
    return CLOUD_FIGURE.format(svg="".join(out), lead=lead)


def build(manifest: dict[str, Any], files: list[dict[str, Any]], run: str, head: str) -> str:
    done = [f for f in files if f[STATE_KEY] == DONE]
    inventoried = [f for f in files if f[CLAIMS_KEY]]
    rewritten = [f for f in done if f[BEFORE_KEY] and f[AFTER_KEY] and f[BEFORE_KEY] != f[AFTER_KEY]]
    total_claims = sum(f[CLAIMS_KEY] for f in files)
    settled = sum(f[COUNTS_KEY][v] for f in files for v in VERDICTS if v != OPEN)
    false_rows = [(f[PATH_KEY], *row) for f in files for row in f[FALSE_KEY]]
    unresolved_rows = [(f[PATH_KEY], *row) for f in files for row in f[UNRESOLVED_KEY]]
    before = sum(f[BEFORE_KEY] or NO_TALLY for f in done)
    after = sum(f[AFTER_KEY] or NO_TALLY for f in done)
    kinds_total = {k: sum(f[KINDS_KEY][k] for f in files) for k in EVIDENCE_KINDS}
    doc_only = len(
        [f for f in files if f[KINDS_KEY][DOC] and not any(f[KINDS_KEY][k] for k in EVIDENCE_KINDS if k != DOC)]
    )

    tiles = [
        (
            FILES_TILE,
            OF_TOTAL.format(count=len(done), total=len(files)),
            FILES_NOTE.format(count=len(inventoried)),
        ),
        (CLAIMS_TILE, OF_TOTAL.format(count=settled, total=total_claims), CLAIMS_NOTE),
        (
            BYTES_TILE,
            BYTES_VALUE.format(before=before, after=after),
            REWRITTEN_NOTE.format(count=len(rewritten)) if rewritten else NO_REWRITE_NOTE,
        ),
        (FALSE_TILE, str(len(false_rows)), UNRESOLVED_NOTE.format(count=len(unresolved_rows))),
    ]
    tile_html = "".join(TILE.format(label=esc(label), value=value, note=esc(note)) for label, value, note in tiles)

    verdict_rows = "".join(
        stacked_row(
            f[PATH_KEY],
            {k.lower(): v for k, v in f[COUNTS_KEY].items()},
            f[CLAIMS_KEY],
            [v.lower() for v in VERDICTS],
            CLAIMS_SUFFIX.format(count=f[CLAIMS_KEY]),
        )
        for f in inventoried
    )
    verdict_legend = "".join(SWATCH.format(color=SEGMENT_COLORS[v.lower()], label=v.title()) for v in VERDICTS)

    evidence_rows = "".join(
        stacked_row(
            f[PATH_KEY],
            f[KINDS_KEY],
            sum(f[KINDS_KEY].values()),
            EVIDENCE_KINDS,
            VERIFIED_SUFFIX.format(count=f[COUNTS_KEY][VERIFIED]),
        )
        for f in inventoried
        if sum(f[KINDS_KEY].values())
    )
    evidence_legend = "".join(SWATCH.format(color=SEGMENT_COLORS[k], label=esc(k)) for k in EVIDENCE_KINDS)

    size_rows = [
        stacked_row(
            f[PATH_KEY],
            {VERIFIED_KEY: f[AFTER_KEY], DELETE_KEY: max(NO_TALLY, f[BEFORE_KEY] - f[AFTER_KEY])},
            f[BEFORE_KEY],
            [VERIFIED_KEY, DELETE_KEY],
            SIZE_SUFFIX.format(
                before=f[BEFORE_KEY],
                after=f[AFTER_KEY],
                change=(f[AFTER_KEY] - f[BEFORE_KEY]) / f[BEFORE_KEY] * PERCENT,
            ),
        )
        for f in rewritten
    ]
    size_sections = [SIZE_SECTION.format(rows="".join(size_rows))] if size_rows else []

    doc_flags = [DOC_FLAG.format(count=kinds_total[DOC], files=doc_only)] if kinds_total[DOC] else []

    false_html = (
        "".join(
            FALSE_ITEM.format(
                path=esc(path),
                cid=esc(cid),
                text=esc(text[:SHOWN_CLAIM]),
                evidence=esc(evidence[:SHOWN_EVIDENCE]),
                state=REWRITTEN_STATE if fixed else NOT_REWRITTEN_STATE,
            )
            for path, cid, evidence, text, fixed in false_rows
        )
        or NONE_YET
    )
    unresolved_html = (
        "".join(
            UNRESOLVED_ITEM.format(
                path=esc(path), cid=esc(cid), text=esc(text[:SHOWN_CLAIM]), evidence=esc(evidence[:SHOWN_EVIDENCE])
            )
            for path, cid, evidence, text in unresolved_rows
        )
        or NONE_ITEM
    )

    pending = [f[PATH_KEY] for f in files if f[STATE_KEY] != DONE]
    next_up = next(iter(pending), NOTHING_PENDING)

    return report_page.opening(TITLE, head) + PAGE.format(
        run=esc(os.path.basename(run)),
        tiles=tile_html,
        evidence_rows=evidence_rows or NO_VERIFIED,
        evidence_legend=evidence_legend,
        doc_flags="".join(doc_flags),
        heatmap=heatmap(files),
        verdict_rows=verdict_rows or EMPTY_SUB.format(text=NOTHING_INVENTORIED),
        verdict_legend=verdict_legend,
        size_sections="".join(size_sections),
        wordcloud=wordcloud(files),
        false_items=false_html,
        unresolved_items=unresolved_html,
        root=esc(manifest[ROOT_KEY]),
        excluded=esc(LEAD_SEPARATOR.join(manifest[EXCLUDED_KEY]) or NONE_EXCLUDED),
        next_up=esc(next_up),
    )


FILES_TILE = "Files audited"
OF_TOTAL = '{count} <span class="text-[0.95rem] font-normal text-ink-2">of {total}</span>'
FILES_NOTE = "{count} inventoried; smallest first, fleet before REPOS/"
CLAIMS_TILE = "Claims settled"
CLAIMS_NOTE = "every line with a verdict and evidence behind it"
BYTES_TILE = "Bytes on audited files"
BYTES_VALUE = '{before:,} <span class="text-[0.95rem] font-normal text-ink-2">&rarr; {after:,}</span>'
REWRITTEN_NOTE = "{count} rewritten"
NO_REWRITE_NOTE = "no rewrite yet"
FALSE_TILE = "False claims found"
UNRESOLVED_NOTE = "{count} unresolved, each with a settling probe"
TILE = report_page.styled(
    '<div class="{{tile}}"><span class="{{label}}">{label}</span><span class="{{tile-value}}">{value}</span>'
    '<span class="{{muted}}">{note}</span></div>'
)
CLAIMS_SUFFIX = "{count} claims"
SWATCH = report_page.styled('<span><span class="{{swatch}} {color}"></span>{label}</span>')
VERIFIED_SUFFIX = "{count} verified"
SIZE_SUFFIX = "{before:,} to {after:,} ({change:+.1f}%)"
SIZE_SECTION = report_page.styled(
    '<section><h2>What the rewrite removed</h2><p class="{{lede}}">Bytes before and after, per rewritten file. A small '
    "delta on an already-terse doc is a real outcome, not a failed audit.</p>"
    '<figure class="{{figure}}">{rows}</figure></section>'
)
DOC_FLAG = report_page.styled(
    '<p class="{{notice}}"><strong>{count} verified claims lean on a '
    "markdown citation.</strong> That is legitimate only for a pointer line, where the "
    "claim is about the doc. {files} file(s) have a VERIFIED column with no code, "
    "command, URL or vendor evidence at all; on those, the audit could not tell proof "
    "from a second copy of the claim.</p>"
)
SHOWN_CLAIM = 190
SHOWN_EVIDENCE = 260
FALSE_ITEM = report_page.styled(
    '<li class="{{row}}"><span class="{{muted}} font-mono">{path} {cid}</span><p class="{{text}}">{text}</p>'
    '<p class="{{evidence}}">{evidence}</p><p class="{{muted}}">{state}</p></li>'
)
REWRITTEN_STATE = "rewritten, and the new line re-verified"
NOT_REWRITTEN_STATE = "not yet rewritten"
NONE_YET = report_page.styled('<li class="{{row}}">None yet.</li>')
UNRESOLVED_ITEM = report_page.styled(
    '<li class="{{row}}"><span class="{{muted}} font-mono">{path} {cid}</span><p class="{{text}}">{text}</p>'
    '<p class="{{evidence}}">{evidence}</p></li>'
)
NONE_ITEM = report_page.styled('<li class="{{row}}">None.</li>')
NOTHING_PENDING = "nothing, every file is done"
NO_VERIFIED = report_page.styled('<p class="{{muted}}">No verified claims yet.</p>')
EMPTY_SUB = report_page.styled('<p class="{{muted}}">{text}</p>')
NONE_EXCLUDED = "none"
PAGE = report_page.styled("""<div class="{{page}}">
  <header class="{{header}}">
    <span class="{{label}}">docs-audit &middot; {run}</span>
    <h1>Docs Audit Ledger</h1>
    <p class="{{lede}}">Every asserting line in the audited files was inventoried, given a verdict with the
    evidence that produced it, and only then rewritten. The charts below are built from the run's own
    ledgers, so each one is checkable against <code>verdicts.tsv</code> rather than from a
    summary of the work.</p>
  </header>

  <div class="{{tiles}}">{tiles}</div>

  <section>
    <h2>What actually proved each verified claim</h2>
    <p class="{{lede}}">Every VERIFIED verdict split by the kind of evidence cited. Code means a
    <code>file:line</code> in a repo, command a <code>$</code> probe, vendor
    a read of the vendor's own source, doc an explicit <code>doc:</code> pointer. A doc is
    a second copy of a claim, never its proof, so a bar dominated by doc is the one to look at.</p>
    <figure class="{{figure}}">{evidence_rows}
      <div class="{{legend}} mt-3">{evidence_legend}</div>
    </figure>
    {doc_flags}
  </section>

  <section>
    <h2>Which doc carried which kind of finding</h2>
    <p class="{{lede}}">Lines flagged by the inventory, per detector class, before the rewrite. Dates, SHAs
    and tells are criterion 3; a repo name in a cross-cutting file is a criterion 4 candidate; figures
    and unresolved paths are advisory and read one by one.</p>
    {heatmap}
  </section>

  <section>
    <h2>Where every claim landed</h2>
    <p class="{{lede}}">One bar per inventoried file. A file cannot be marked done while any claim is still
    open, so a grey segment means the file is mid-audit rather than finished.</p>
    <figure class="{{figure}}">{verdict_rows}
      <div class="{{legend}} mt-3">{verdict_legend}</div>
    </figure>
  </section>

  {size_sections}

  <section>
    <h2>What the corpus keeps talking about</h2>
    {wordcloud}
  </section>

  <section>
    <h2>Disproved, with what disproved them</h2>
    <p class="{{lede}}">Read from the whole verdict history, not the latest verdict per claim. Step 8
    re-verifies the rewritten line, so a claim caught here ends the run marked VERIFIED; counting only
    the latest verdict would report the run's actual yield as zero.</p>
    <ul class="{{rows}}">{false_items}</ul>
  </section>

  <section>
    <h2>Open questions and the probe that settles each</h2>
    <p class="{{lede}}">Unresolved is a reportable state. It never blocks a file from being marked done and
    it never becomes a rewrite by inference.</p>
    <ul class="{{rows}}">{unresolved_items}</ul>
  </section>

  <section>
    <h2>Where this run stands</h2>
    <p class="{{lede}}">Docs root <code>{root}</code>. Excluded by name:
    <code>{excluded}</code>. Next file: <code>{next_up}</code>.</p>
  </section>
</div>
""")


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(RUN)
    found.add_argument(OUT, required=True)
    found.add_argument(DOCS_ROOT)
    return found


def run(options: argparse.Namespace, allowed: Iterable[str], files: ArtifactFiles, head: str) -> tuple[int, list[str]]:
    manifest, tallies = gather(options.run, options.docs_root, allowed, files)
    page = build(manifest, tallies, options.run, head)
    files.write_bytes(options.out, page.encode())
    done = len([tally for tally in tallies if tally[STATE_KEY] == DONE])
    claims = sum(tally[CLAIMS_KEY] for tally in tallies)
    return exit_codes.SUCCEEDED, [
        SUMMARY.format(out=options.out, size=len(page), done=done, files=len(tallies), claims=claims)
    ]
