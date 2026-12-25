import argparse
import html
import json
import math
import os
import re
from collections.abc import Iterable, Iterator
from typing import Any, Protocol

from harness.ports import PathChecks, RealPaths
from harness.shared import allowed_paths, exit_codes, plain_words, text_lines, workspace_names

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
TITLE = "<title>Docs Audit Ledger</title>"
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
CUSTOM_PROPERTY = re.compile(r"(--[\w-]+):")
MEDIA_RULE = "@media"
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


CSS = """
:root{
  --page:#f5f4ef; --surface:#fbfbf8; --ink:#14140f; --ink2:#4f4e46; --muted:#84837a;
  --grid:#e2e0d6; --ring:rgba(20,20,15,.11); --cell0:#edebe3;
  --accent:#0f6b5f; --verified:#0f6b5f; --false:#c8641a; --migrate:#6a55c4;
  --delete:#84837a; --unresolved:#b3243b; --open:#c9c7bc;
  --h0:#f0eee6;--h1:#d5e3de;--h2:#aecdc4;--h3:#82b4a8;--h4:#57998b;--h5:#2f7e6f;--h6:#0f6b5f;
}
@media (prefers-color-scheme: dark){
  :root:not([data-theme="light"]){
    --page:#100f0d; --surface:#1b1a17; --ink:#f7f6f1; --ink2:#c2c0b5; --muted:#8a8880;
    --grid:#2d2c28; --ring:rgba(255,255,255,.12); --cell0:#232220;
    --accent:#4cc0a9; --verified:#4cc0a9; --false:#e08b3f; --migrate:#9c86ef;
    --delete:#8a8880; --unresolved:#ef5f73; --open:#3a3935;
    --h0:#232220;--h1:#20403a;--h2:#215a4e;--h3:#237364;--h4:#2c8e7b;--h5:#3aa892;--h6:#4cc0a9;
  }
}
:root[data-theme="dark"]{
  --page:#100f0d; --surface:#1b1a17; --ink:#f7f6f1; --ink2:#c2c0b5; --muted:#8a8880;
  --grid:#2d2c28; --ring:rgba(255,255,255,.12); --cell0:#232220;
  --accent:#4cc0a9; --verified:#4cc0a9; --false:#e08b3f; --migrate:#9c86ef;
  --delete:#8a8880; --unresolved:#ef5f73; --open:#3a3935;
  --h0:#232220;--h1:#20403a;--h2:#215a4e;--h3:#237364;--h4:#2c8e7b;--h5:#3aa892;--h6:#4cc0a9;
}
body{background:var(--page);color:var(--ink);margin:0;line-height:1.5;
  font-family:"IBM Plex Sans",system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:1060px;margin:0 auto;padding-block:40px 72px;padding-left:16px;padding-right:16px}
.mono{font-family:"IBM Plex Mono",ui-monospace,Consolas,monospace;font-size:.92em}
.eyebrow{font-size:12px;letter-spacing:.13em;text-transform:uppercase;color:var(--muted);font-weight:500}
h1{font-family:"IBM Plex Serif",Georgia,serif;font-weight:500;font-size:42px;line-height:1.08;
  margin:6px 0 12px;text-wrap:balance}
h2{font-family:"IBM Plex Serif",Georgia,serif;font-weight:500;font-size:23px;margin:2px 0 6px;text-wrap:balance}
.dek{color:var(--ink2);max-width:66ch;font-size:17px;margin:0 0 30px}
.sub{color:var(--ink2);max-width:72ch;margin:0 0 16px;font-size:14.5px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin:0 0 48px}
.tile{background:var(--surface);border:1px solid var(--ring);border-radius:5px;padding:15px 17px}
.tile .v{font-family:"IBM Plex Serif",Georgia,serif;font-size:32px;line-height:1;margin:7px 0 5px;
  font-variant-numeric:tabular-nums}
.tile .v small{font-size:15px;color:var(--ink2);font-family:"IBM Plex Sans",sans-serif}
.tile .l{font-size:12.5px;color:var(--ink2)}
section{margin:0 0 54px}
figure{margin:0;background:var(--surface);border:1px solid var(--ring);border-radius:5px;
  padding:14px;overflow-x:auto}
figcaption{font-size:12.5px;color:var(--muted);margin-top:9px;max-width:72ch}
svg .axis{font-family:"IBM Plex Sans",system-ui,sans-serif;font-size:11.5px;fill:var(--ink2)}
svg .cellv{font-family:"IBM Plex Mono",monospace;font-size:11px;fill:#fbfbf8;font-variant-numeric:tabular-nums}
svg .cellv.dim{fill:var(--ink2)}
svg .cw{font-family:"IBM Plex Sans",system-ui,sans-serif;font-weight:500}
.cellr{transition:stroke .12s}
.cellr:hover{stroke:var(--ink);stroke-width:1.5}
.brow{display:grid;grid-template-columns:minmax(150px,260px) 1fr 132px;gap:12px;align-items:center;
  padding:4px 0;font-size:13px}
.blab{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:var(--ink2)}
.btrack{height:15px;background:var(--cell0);border-radius:3px;display:flex;overflow:hidden}
.seg{display:block;height:100%}
.seg.verified{background:var(--verified)}.seg.false{background:var(--false)}
.seg.migrate{background:var(--migrate)}.seg.delete{background:var(--delete)}
.seg.unresolved{background:var(--unresolved)}.seg.open{background:var(--open)}
.seg.code{background:var(--verified)}.seg.command{background:var(--migrate)}
.seg.url{background:var(--accent);opacity:.62}.seg.vendor{background:var(--false)}
.seg.doc{background:var(--unresolved)}
.bval{font-variant-numeric:tabular-nums;text-align:right;color:var(--ink2);font-size:12.5px}
.legend{display:flex;gap:16px;font-size:12.5px;color:var(--ink2);margin:12px 0 0;flex-wrap:wrap}
.legend i{display:inline-block;width:11px;height:11px;border-radius:2px;margin-right:6px;vertical-align:-1px}
ul.plain{list-style:none;padding:0;margin:0}
ul.plain li{padding:10px 0;border-top:1px solid var(--grid);font-size:13.5px}
ul.plain li:last-child{border-bottom:1px solid var(--grid)}
.cid{color:var(--muted);font-family:"IBM Plex Mono",monospace;font-size:12px;margin-right:8px}
.flag{background:var(--surface);border-left:3px solid var(--false);padding:12px 15px;margin:10px 0;
  font-size:13.5px;border-radius:0 4px 4px 0}
.flag.stop{border-left-color:var(--unresolved)}
code{font-family:"IBM Plex Mono",ui-monospace,monospace;font-size:.9em;background:var(--cell0);
  padding:1px 4px;border-radius:3px}
a{color:var(--accent)}
a:focus-visible,summary:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
@media (max-width:760px){.brow{grid-template-columns:1fr}.bval{text-align:left}}
@media (prefers-reduced-motion: reduce){.cellr{transition:none}}
"""


SEGMENT_CLASS = 'class="seg {kind}"'
OPEN_SEGMENT = "open"
FULL_SEGMENT = "<span " + SEGMENT_CLASS + ' style="width:100%"></span>'
PART_SEGMENT = "<span " + SEGMENT_CLASS + ' style="width:{width:.3f}%" title="{title}: {count}"></span>'


PERCENT = 100
BAR_ROW = (
    '<div class="brow"><div class="blab mono" title="{label}">{label}</div>'
    '<div class="btrack">{bar}</div><div class="bval">{suffix}</div></div>'
)
EMPTY_FIGURE = "<figure><p class='sub'>{text}</p></figure>"
HEATMAP_LEFT = 190
HEATMAP_TOP = 104
HEATMAP_CELL = 40
HEATMAP_GAP = 3
HEATMAP_PAD = 16
AXIS_OFFSET = 10
CELL_BASELINE = 0.64
HEATMAP_SVG = (
    '<svg viewBox="0 0 {width} {height}" width="100%" style="max-width:{width}px" role="img" '
    'aria-label="Findings per doc by detector class">'
)
COLUMN_LABEL = '<text x="{x:.1f}" y="{y}" transform="rotate(-90 {x:.1f},{y})" class="axis">{name}</text>'
ROW_LABEL = '<text x="{x}" y="{y:.1f}" text-anchor="end" class="axis">{name}</text>'
SVG_CLOSE = "</svg>"
HEATMAP_FIGURE = (
    "<figure>{svg}<figcaption>Darker is more lines carrying that class. "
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
    'fill="var(--h{band})" class="cellr"><title>{path} · {name}: {value}</title></rect>'
)
CELL_VALUE = '<text x="{x:.1f}" y="{y:.1f}" text-anchor="middle" class="{klass}">{value}</text>'
LIGHT_VALUE = "cellv"
DIM_VALUE = "cellv dim"
CLOUD_SVG = '<svg viewBox="0 0 {width} {height}" width="100%" role="img" aria-label="Vocabulary of the audited claims">'
CLOUD_BANDS = 6
CLOUD_CURVE = 0.6
FAINTEST_CLOUD_BAND = 2
CLOUD_WORD = (
    '<text x="{x:.1f}" y="{y:.1f}" font-size="{size:.1f}" text-anchor="middle" '
    'class="cw" fill="var(--h{band})"><title>{word}: {count}</title>{word}</text>'
)
LEAD_WORDS = 10
LEAD_SEPARATOR = ", "
LEAD_WORD = "{word} ({count})"
CLOUD_FIGURE = (
    "<figure>{svg}<figcaption>Content words across every claim line in the "
    "run, stopwords removed. Most frequent: {lead}.</figcaption></figure>"
)


def stacked_row(label: str, parts: dict[str, int], total: int, keys: Iterable[str], suffix: str) -> str:
    if total == NO_TALLY:
        bar = FULL_SEGMENT.format(kind=OPEN_SEGMENT)
    else:
        bar = "".join(
            PART_SEGMENT.format(
                kind=k,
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


def build(manifest: dict[str, Any], files: list[dict[str, Any]], run: str) -> str:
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
    verdict_legend = "".join(VERDICT_SWATCH.format(key=v.lower(), title=v.title()) for v in VERDICTS)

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
    evidence_legend = "".join(EVIDENCE_SWATCH.format(kind=esc(k)) for k in EVIDENCE_KINDS)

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

    return PAGE.format(
        title=TITLE,
        css=CSS,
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
OF_TOTAL = "{count} <small>of {total}</small>"
FILES_NOTE = "{count} inventoried; smallest first, fleet before REPOS/"
CLAIMS_TILE = "Claims settled"
CLAIMS_NOTE = "every line with a verdict and evidence behind it"
BYTES_TILE = "Bytes on audited files"
BYTES_VALUE = "{before:,} <small>&rarr; {after:,}</small>"
REWRITTEN_NOTE = "{count} rewritten"
NO_REWRITE_NOTE = "no rewrite yet"
FALSE_TILE = "False claims found"
UNRESOLVED_NOTE = "{count} unresolved, each with a settling probe"
TILE = '<div class="tile"><div class="l">{label}</div><div class="v">{value}</div><div class="l">{note}</div></div>'
CLAIMS_SUFFIX = "{count} claims"
VERDICT_SWATCH = '<span><i style="background:var(--{key})"></i>{title}</span>'
VERIFIED_SUFFIX = "{count} verified"
EVIDENCE_SWATCH = '<span><i class="seg {kind}" style="display:inline-block"></i>{kind}</span>'
SIZE_SUFFIX = "{before:,} &rarr; {after:,} ({change:+.1f}%)"
SIZE_SECTION = (
    "<section><div class='eyebrow'>Size delta</div><h2>What the rewrite removed</h2>"
    "<p class='sub'>Bytes before and after, per rewritten file. A small delta on an already-terse doc "
    "is a real outcome, not a failed audit.</p><figure>{rows}</figure></section>"
)
DOC_FLAG = (
    '<div class="flag"><strong>{count} verified claims lean on a '
    "markdown citation.</strong> That is legitimate only for a pointer line, where the "
    "claim is about the doc. {files} file(s) have a VERIFIED column with no code, "
    "command, URL or vendor evidence at all; on those, the audit could not tell proof "
    "from a second copy of the claim.</div>"
)
SHOWN_CLAIM = 190
SHOWN_EVIDENCE = 260
FALSE_ITEM = (
    '<li><span class="cid">{path} {cid}</span>{text}'
    '<div class="sub mono" style="margin:6px 0 0">{evidence}</div>'
    '<div class="sub" style="margin:4px 0 0;color:var(--verified)">{state}</div></li>'
)
REWRITTEN_STATE = "rewritten, and the new line re-verified"
NOT_REWRITTEN_STATE = "not yet rewritten"
NONE_YET = "<li>None yet.</li>"
UNRESOLVED_ITEM = (
    '<li><span class="cid">{path} {cid}</span>{text}<div class="sub mono" style="margin:6px 0 0">{evidence}</div></li>'
)
NONE_ITEM = "<li>None.</li>"
NOTHING_PENDING = "nothing, every file is done"
NO_VERIFIED = "<p class='sub'>No verified claims yet.</p>"
EMPTY_SUB = "<p class='sub'>{text}</p>"
NONE_EXCLUDED = "none"
PAGE = """{title}
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Serif:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500&display=swap">
<style>{css}</style>
<div class="wrap">
  <div class="eyebrow">docs-audit &middot; {run}</div>
  <h1>Docs Audit Ledger</h1>
  <p class="dek">Every asserting line in the audited files was inventoried, given a verdict with the
  evidence that produced it, and only then rewritten. The charts below are built from the run's own
  ledgers, so each one is checkable against <span class="mono">verdicts.tsv</span> rather than from a
  summary of the work.</p>

  <div class="tiles">{tiles}</div>

  <section>
    <div class="eyebrow">Evidence mix</div>
    <h2>What actually proved each verified claim</h2>
    <p class="sub">Every VERIFIED verdict split by the kind of evidence cited. Code means a
    <span class="mono">file:line</span> in a repo, command a <span class="mono">$</span> probe, vendor
    a read of the vendor's own source, doc an explicit <span class="mono">doc:</span> pointer. A doc is
    a second copy of a claim, never its proof, so a bar dominated by doc is the one to look at.</p>
    <figure>{evidence_rows}
      <div class="legend">{evidence_legend}</div>
    </figure>
    {doc_flags}
  </section>

  <section>
    <div class="eyebrow">Rot heat map</div>
    <h2>Which doc carried which kind of finding</h2>
    <p class="sub">Lines flagged by the inventory, per detector class, before the rewrite. Dates, SHAs
    and tells are criterion 3; a repo name in a cross-cutting file is a criterion 4 candidate; figures
    and unresolved paths are advisory and read one by one.</p>
    {heatmap}
  </section>

  <section>
    <div class="eyebrow">Dispositions</div>
    <h2>Where every claim landed</h2>
    <p class="sub">One bar per inventoried file. A file cannot be marked done while any claim is still
    open, so a grey segment means the file is mid-audit rather than finished.</p>
    <figure>{verdict_rows}
      <div class="legend">{verdict_legend}</div>
    </figure>
  </section>

  {size_sections}

  <section>
    <div class="eyebrow">Claim vocabulary</div>
    <h2>What the corpus keeps talking about</h2>
    {wordcloud}
  </section>

  <section>
    <div class="eyebrow">False claims</div>
    <h2>Disproved, with what disproved them</h2>
    <p class="sub">Read from the whole verdict history, not the latest verdict per claim. Step 8
    re-verifies the rewritten line, so a claim caught here ends the run marked VERIFIED; counting only
    the latest verdict would report the run's actual yield as zero.</p>
    <ul class="plain">{false_items}</ul>
  </section>

  <section>
    <div class="eyebrow">Unresolved</div>
    <h2>Open questions and the probe that settles each</h2>
    <p class="sub">Unresolved is a reportable state. It never blocks a file from being marked done and
    it never becomes a rewrite by inference.</p>
    <ul class="plain">{unresolved_items}</ul>
  </section>

  <section>
    <div class="eyebrow">Run state</div>
    <h2>Where this run stands</h2>
    <p class="sub">Docs root <span class="mono">{root}</span>. Excluded by name:
    <span class="mono">{excluded}</span>. Next file:
    <span class="mono">{next_up}</span>.</p>
  </section>
</div>
"""


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(RUN)
    found.add_argument(OUT, required=True)
    found.add_argument(DOCS_ROOT)
    return found


def run(options: argparse.Namespace, allowed: Iterable[str], files: ArtifactFiles) -> tuple[int, list[str]]:
    manifest, tallies = gather(options.run, options.docs_root, allowed, files)
    page = build(manifest, tallies, options.run)
    files.write_bytes(options.out, page.encode())
    done = len([tally for tally in tallies if tally[STATE_KEY] == DONE])
    claims = sum(tally[CLAIMS_KEY] for tally in tallies)
    return exit_codes.SUCCEEDED, [
        SUMMARY.format(out=options.out, size=len(page), done=done, files=len(tallies), claims=claims)
    ]
