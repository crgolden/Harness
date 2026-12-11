import argparse
import html
import json
import math
import os
import re
from collections.abc import Iterable, Iterator
from typing import Any, Protocol

from harness.ports import PathChecks, RealPaths
from harness.shared import allowed_paths, exit_codes, text_lines, workspace_names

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


def read_claims(folder: str, files: ArtifactFiles) -> list[dict[str, str]]:
    return [
        {CLAIM_ID_KEY: parts[0], MECH_KEY: parts[3], TEXT_KEY: parts[4]}
        for parts in ledger_rows(os.path.join(folder, CLAIMS_FILE), files)[1:]
        if len(parts) >= CLAIM_COLUMNS
    ]


def read_verdicts(folder: str, files: ArtifactFiles) -> tuple[dict[str, Verdict], dict[str, list[Verdict]]]:
    latest: dict[str, Verdict] = {}
    history: dict[str, list[Verdict]] = {}
    for parts in ledger_rows(os.path.join(folder, VERDICTS_FILE), files):
        if len(parts) >= VERDICT_COLUMNS:
            latest[parts[1]] = (parts[2], parts[3])
            history.setdefault(parts[1], []).append((parts[2], parts[3]))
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
        name = token.strip().split(NAME_SEPARATOR, 1)[0]
        if name in CLASSES:
            found[name] = found.get(name, 0) + 1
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
        UNRESOLVED_KEY: [
            (c[CLAIM_ID_KEY], verdicts[c[CLAIM_ID_KEY]][1], c[TEXT_KEY])
            for c in claims
            if c[CLAIM_ID_KEY] in verdicts and verdicts[c[CLAIM_ID_KEY]][0] == UNRESOLVED
        ],
        FALSE_KEY: [
            (
                c[CLAIM_ID_KEY],
                next(e for v, e in history[c[CLAIM_ID_KEY]] if v == FALSE),
                c[TEXT_KEY],
                verdicts[c[CLAIM_ID_KEY]][0] != FALSE,
            )
            for c in claims
            if any(v == FALSE for v, _ in history.get(c[CLAIM_ID_KEY], []))
        ],
    }


NO_TALLY = 0
CANVAS_MARGIN = 3


def claim_tallies(claims: list[dict[str, str]], verdicts: dict[str, Verdict]) -> dict[str, dict[str, int]]:
    counts = dict.fromkeys(VERDICTS, NO_TALLY)
    kinds = dict.fromkeys(EVIDENCE_KINDS, NO_TALLY)
    classes = dict.fromkeys(CLASSES, NO_TALLY)
    words: dict[str, int] = {}
    for claim in claims:
        verdict, evidence = verdicts.get(claim[CLAIM_ID_KEY], (OPEN, None))
        counts[verdict] = counts.get(verdict, NO_TALLY) + 1
        for kind in evidence_kinds(evidence) if evidence is not None and verdict == VERIFIED else ():
            kinds[kind] += 1
        for name, hits in classes_of(claim[MECH_KEY]).items():
            classes[name] += hits
        for word in WORD.findall(claim[TEXT_KEY].lower()):
            if word not in STOP and len(word) >= SHORTEST_WORD:
                words[word] = words.get(word, NO_TALLY) + 1
    return {COUNTS_KEY: counts, KINDS_KEY: kinds, CLASSES_KEY: classes, WORDS_KEY: words}


def spiral_layout(
    items: list[tuple[str, int]], width: int, height: int
) -> Iterator[tuple[str, int, float, float, float]]:
    placed: list[tuple[float, float, float, float]] = []
    cx, cy = width / 2, height / 2
    top = items[0][1] if items else 1
    for index, (word, count) in enumerate(items):
        size = 12 + 42 * (count / top) ** 0.78
        w, h = len(word) * size * 0.54, size * 1.04
        angle, radius = index * 2.4, 6.0
        for _ in range(24000):
            x = cx + radius * math.cos(angle) - w / 2
            y = cy + radius * math.sin(angle) * 0.58 - h / 2
            box = (x - 3, y - 2, x + w + 3, y + h + 2)
            if (
                box[0] > CANVAS_MARGIN
                and box[1] > CANVAS_MARGIN
                and box[2] < width - CANVAS_MARGIN
                and box[3] < height - CANVAS_MARGIN
                and not any(box[0] < p[2] and p[0] < box[2] and box[1] < p[3] and p[1] < box[3] for p in placed)
            ):
                placed.append(box)
                yield word, count, x + w / 2, y + h * 0.78, size
                break
            step = 11.0 / max(radius, 9.0)
            angle += step
            radius += 15.0 * step / (2 * math.pi)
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


def stacked_row(label: str, parts: dict[str, int], total: int, keys: Iterable[str], suffix: str) -> str:
    if total == NO_TALLY:
        bar = FULL_SEGMENT.format(kind=OPEN_SEGMENT)
    else:
        bar = "".join(
            PART_SEGMENT.format(kind=k, width=parts.get(k, 0) / total * 100, title=esc(k), count=parts.get(k, 0))
            for k in keys
            if parts.get(k, 0)
        )
    return (
        f'<div class="brow"><div class="blab mono" title="{esc(label)}">{esc(label)}</div>'
        f'<div class="btrack">{bar}</div><div class="bval">{esc(suffix)}</div></div>'
    )


def heatmap(files: list[dict[str, Any]]) -> str:
    rows = [f for f in files if f[CLAIMS_KEY]]
    if not rows:
        return f"<figure><p class='sub'>{NO_CLAIM_INVENTORY}</p></figure>"
    peak = max((f[CLASSES_KEY][c] for f in rows for c in CLASSES), default=0) or 1
    left, top, cell, gap = 190, 104, 40, 3
    width = left + len(CLASSES) * (cell + gap) + 16
    height = top + len(rows) * (cell + gap) + 16
    out = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" style="max-width:{width}px" role="img" '
        f'aria-label="Findings per doc by detector class">'
    ]
    for i, name in enumerate(CLASSES):
        x = left + i * (cell + gap) + cell / 2
        out.append(
            f'<text x="{x:.1f}" y="{top - 10}" transform="rotate(-90 {x:.1f},{top - 10})" '
            f'class="axis">{esc(name)}</text>'
        )
    for r, row in enumerate(rows):
        y = top + r * (cell + gap)
        out.append(
            f'<text x="{left - 10}" y="{y + cell * 0.64:.1f}" text-anchor="end" class="axis">'
            f"{esc(row[PATH_KEY])}</text>"
        )
        for i, name in enumerate(CLASSES):
            out += heatmap_cell(row, name, peak, left + i * (cell + gap), y, cell)
    out.append("</svg>")
    return (
        "<figure>"
        + "".join(out)
        + (
            "<figcaption>Darker is more lines carrying that class. "
            "Counts are lines flagged by the inventory before the rewrite, not lines deleted."
            "</figcaption></figure>"
        )
    )


def heatmap_cell(row: dict[str, Any], name: str, peak: int, x: int, y: int, cell: int) -> list[str]:
    value = row[CLASSES_KEY][name]
    band = 0 if not value else min(6, 1 + int(5 * (value / peak) ** 0.55))
    parts = [
        f'<rect x="{x}" y="{y}" width="{cell}" height="{cell}" rx="3" '
        f'fill="var(--h{band})" class="cellr"><title>{esc(row[PATH_KEY])} · '
        f"{esc(name)}: {value}</title></rect>"
    ]
    if value:
        klass = "cellv" if band >= 4 else "cellv dim"
        parts.append(
            f'<text x="{x + cell / 2:.1f}" y="{y + cell * 0.64:.1f}" '
            f'text-anchor="middle" class="{klass}">{value}</text>'
        )
    return parts


def wordcloud(files: list[dict[str, Any]]) -> str:
    totals: dict[str, int] = {}
    for row in files:
        for word, count in row[WORDS_KEY].items():
            totals[word] = totals.get(word, 0) + count
    items = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))[:CLOUD_WORDS]
    if not items:
        return f"<figure><p class='sub'>{NO_CLAIM_WORDS}</p></figure>"
    width, height = CLOUD_WIDTH, CLOUD_HEIGHT
    out = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" role="img" aria-label="Vocabulary of the audited claims">'
    ]
    top = items[0][1]
    for word, count, x, y, size in spiral_layout(items, width, height):
        band = min(6, int(6 * (count / top) ** 0.6))
        out.append(
            f'<text x="{x:.1f}" y="{y:.1f}" font-size="{size:.1f}" text-anchor="middle" '
            f'class="cw" fill="var(--h{max(2, band)})"><title>{esc(word)}: {count}</title>'
            f"{esc(word)}</text>"
        )
    out.append("</svg>")
    lead = ", ".join(f"{esc(w)} ({c})" for w, c in items[:10])
    return (
        "<figure>" + "".join(out) + f"<figcaption>Content words across every claim line in the "
        f"run, stopwords removed. Most frequent: {lead}.</figcaption></figure>"
    )


def build(manifest: dict[str, Any], files: list[dict[str, Any]], run: str) -> str:
    done = [f for f in files if f[STATE_KEY] == DONE]
    inventoried = [f for f in files if f[CLAIMS_KEY]]
    rewritten = [f for f in done if f[BEFORE_KEY] and f[AFTER_KEY] and f[BEFORE_KEY] != f[AFTER_KEY]]
    total_claims = sum(f[CLAIMS_KEY] for f in files)
    settled = sum(f[COUNTS_KEY][v] for f in files for v in VERDICTS if v != OPEN)
    false_rows = [(f[PATH_KEY], *row) for f in files for row in f[FALSE_KEY]]
    unresolved_rows = [(f[PATH_KEY], *row) for f in files for row in f[UNRESOLVED_KEY]]
    before = sum(f[BEFORE_KEY] or 0 for f in done)
    after = sum(f[AFTER_KEY] or 0 for f in done)
    kinds_total = {k: sum(f[KINDS_KEY][k] for f in files) for k in EVIDENCE_KINDS}
    doc_only = sum(
        1 for f in files if f[KINDS_KEY][DOC] and not any(f[KINDS_KEY][k] for k in EVIDENCE_KINDS if k != DOC)
    )

    tiles = [
        (
            "Files audited",
            f"{len(done)} <small>of {len(files)}</small>",
            f"{len(inventoried)} inventoried; smallest first, fleet before REPOS/",
        ),
        (
            "Claims settled",
            f"{settled} <small>of {total_claims}</small>",
            "every line with a verdict and evidence behind it",
        ),
        (
            "Bytes on audited files",
            f"{before:,} <small>&rarr; {after:,}</small>",
            f"{len(rewritten)} rewritten" if rewritten else "no rewrite yet",
        ),
        ("False claims found", f"{len(false_rows)}", f"{len(unresolved_rows)} unresolved, each with a settling probe"),
    ]
    tile_html = "".join(
        f'<div class="tile"><div class="l">{esc(label)}</div><div class="v">{value}</div>'
        f'<div class="l">{esc(note)}</div></div>'
        for label, value, note in tiles
    )

    verdict_rows = "".join(
        stacked_row(
            f[PATH_KEY],
            {k.lower(): v for k, v in f[COUNTS_KEY].items()},
            f[CLAIMS_KEY],
            [v.lower() for v in VERDICTS],
            f"{f[CLAIMS_KEY]} claims",
        )
        for f in inventoried
    )
    verdict_legend = "".join(f'<span><i style="background:var(--{v.lower()})"></i>{v.title()}</span>' for v in VERDICTS)

    evidence_rows = "".join(
        stacked_row(
            f[PATH_KEY], f[KINDS_KEY], sum(f[KINDS_KEY].values()), EVIDENCE_KINDS, f"{f[COUNTS_KEY][VERIFIED]} verified"
        )
        for f in inventoried
        if sum(f[KINDS_KEY].values())
    )
    evidence_legend = "".join(
        f'<span><i class="seg {k}" style="display:inline-block"></i>{esc(k)}</span>' for k in EVIDENCE_KINDS
    )

    size_rows = [
        stacked_row(
            f[PATH_KEY],
            {VERIFIED_KEY: f[AFTER_KEY], DELETE_KEY: max(0, f[BEFORE_KEY] - f[AFTER_KEY])},
            f[BEFORE_KEY],
            ["verified", "delete"],
            f"{f[BEFORE_KEY]:,} &rarr; {f[AFTER_KEY]:,} ({(f[AFTER_KEY] - f[BEFORE_KEY]) / f[BEFORE_KEY] * 100:+.1f}%)",
        )
        for f in rewritten
    ]
    size_sections = (
        [
            "<section><div class='eyebrow'>Size delta</div><h2>What the rewrite removed</h2>"
            "<p class='sub'>Bytes before and after, per rewritten file. A small delta on an already-terse doc "
            "is a real outcome, not a failed audit.</p><figure>" + "".join(size_rows) + "</figure></section>"
        ]
        if size_rows
        else []
    )

    doc_flags = (
        [
            f'<div class="flag"><strong>{kinds_total[DOC]} verified claims lean on a '
            f"markdown citation.</strong> That is legitimate only for a pointer line, where the "
            f"claim is about the doc. {doc_only} file(s) have a VERIFIED column with no code, "
            f"command, URL or vendor evidence at all; on those, the gate could not tell proof "
            f"from a second copy of the claim.</div>"
        ]
        if kinds_total[DOC]
        else []
    )

    false_html = (
        "".join(
            f'<li><span class="cid">{esc(path)} {esc(cid)}</span>{esc(text[:190])}'
            f'<div class="sub mono" style="margin:6px 0 0">{esc(evidence[:260])}</div>'
            f'<div class="sub" style="margin:4px 0 0;color:var(--verified)">'
            f"{'rewritten, and the new line re-verified' if fixed else 'not yet rewritten'}</div></li>"
            for path, cid, evidence, text, fixed in false_rows
        )
        or "<li>None yet.</li>"
    )
    unresolved_html = (
        "".join(
            f'<li><span class="cid">{esc(path)} {esc(cid)}</span>{esc(text[:190])}'
            f'<div class="sub mono" style="margin:6px 0 0">{esc(evidence[:260])}</div></li>'
            for path, cid, evidence, text in unresolved_rows
        )
        or "<li>None.</li>"
    )

    pending = [f[PATH_KEY] for f in files if f[STATE_KEY] != DONE]
    next_up = pending[0] if pending else "nothing, every file is done"

    return f"""{TITLE}
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Serif:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600&family=IBM+Plex+Mono:wght@400;500&display=swap">
<style>{CSS}</style>
<div class="wrap">
  <div class="eyebrow">docs-audit &middot; {esc(os.path.basename(run))}</div>
  <h1>Docs Audit Ledger</h1>
  <p class="dek">Every asserting line in the audited files was inventoried, given a verdict with the
  evidence that produced it, and only then rewritten. The charts below are built from the run's own
  ledgers, so each one is checkable against <span class="mono">verdicts.tsv</span> rather than from a
  summary of the work.</p>

  <div class="tiles">{tile_html}</div>

  <section>
    <div class="eyebrow">Evidence mix</div>
    <h2>What actually proved each verified claim</h2>
    <p class="sub">Every VERIFIED verdict split by the kind of evidence cited. Code means a
    <span class="mono">file:line</span> in a repo, command a <span class="mono">$</span> probe, vendor
    a read of the vendor's own source, doc an explicit <span class="mono">doc:</span> pointer. A doc is
    a second copy of a claim, never its proof, so a bar dominated by doc is the one to look at.</p>
    <figure>{evidence_rows or "<p class='sub'>No verified claims yet.</p>"}
      <div class="legend">{evidence_legend}</div>
    </figure>
    {"".join(doc_flags)}
  </section>

  <section>
    <div class="eyebrow">Rot heat map</div>
    <h2>Which doc carried which kind of finding</h2>
    <p class="sub">Lines flagged by the inventory, per detector class, before the rewrite. Dates, SHAs
    and tells are criterion 3; a repo name in a cross-cutting file is a criterion 4 candidate; figures
    and unresolved paths are advisory and read one by one.</p>
    {heatmap(files)}
  </section>

  <section>
    <div class="eyebrow">Dispositions</div>
    <h2>Where every claim landed</h2>
    <p class="sub">One bar per inventoried file. A file cannot be marked done while any claim is still
    open, so a grey segment means the file is mid-audit rather than finished.</p>
    <figure>{verdict_rows or f"<p class='sub'>{NOTHING_INVENTORIED}</p>"}
      <div class="legend">{verdict_legend}</div>
    </figure>
  </section>

  {"".join(size_sections)}

  <section>
    <div class="eyebrow">Claim vocabulary</div>
    <h2>What the corpus keeps talking about</h2>
    {wordcloud(files)}
  </section>

  <section>
    <div class="eyebrow">False claims</div>
    <h2>Disproved, with what disproved them</h2>
    <p class="sub">Read from the whole verdict history, not the latest verdict per claim. Step 8
    re-verifies the rewritten line, so a claim caught here ends the run marked VERIFIED; counting only
    the latest verdict would report the run's actual yield as zero.</p>
    <ul class="plain">{false_html}</ul>
  </section>

  <section>
    <div class="eyebrow">Unresolved</div>
    <h2>Open questions and the probe that settles each</h2>
    <p class="sub">Unresolved is a reportable state. It never blocks a file from being marked done and
    it never becomes a rewrite by inference.</p>
    <ul class="plain">{unresolved_html}</ul>
  </section>

  <section>
    <div class="eyebrow">Run state</div>
    <h2>Where this run stands</h2>
    <p class="sub">Docs root <span class="mono">{esc(manifest[ROOT_KEY])}</span>. Excluded by name:
    <span class="mono">{esc(", ".join(manifest[EXCLUDED_KEY]) or "none")}</span>. Next file:
    <span class="mono">{esc(next_up)}</span>.</p>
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
    done = sum(1 for tally in tallies if tally[STATE_KEY] == DONE)
    claims = sum(tally[CLAIMS_KEY] for tally in tallies)
    return exit_codes.SUCCEEDED, [
        SUMMARY.format(out=options.out, size=len(page), done=done, files=len(tallies), claims=claims)
    ]
