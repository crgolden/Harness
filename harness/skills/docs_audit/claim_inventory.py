import argparse
import os
import re
import urllib.parse
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Protocol

from harness.ports import FolderChecks, PathChecks
from harness.shared import exit_codes, plain_words, session_home, text_lines, workspace_names, workspace_repos

TITLE_GROUP = 1
LAST_ROW = -1
CITE_PATH_GROUP = 1
CITE_LINE_GROUP = 2
CLAIM_NUMBER_START = 1

LOAD_BEARING = "load-bearing"
TELLS = (
    re.escape(LOAD_BEARING),
    r"\bhonest(?:ly)?\b",
    r"\bincident\b(?! logs?\b)",
    r"\bused to\b",
    r"\bpreviously\b",
    r"\bno longer\b",
    r"\bearlier\b",
    r"\bwhich is why\b",
    r"\bthis is why\b",
    r"\bearned\b",
    r"\bmeasured\b",
    r"\bverified\b",
    r"\bconfirmed\b",
    r"\bfound (?:that|by|the)\b",
    r"\bthe (?:founding|last|previous) (?:audit|session|pass|run)\b",
    r"\bin one (?:run|pass|session)\b",
)
BRITISH_WORDS = ("licence", "catalogue", "grey", "whilst", "defence", "centre", "programme", "judgement")
BRITISH = (
    *BRITISH_WORDS,
    r"behaviours?",
    r"colours?",
    r"honours?",
    r"favours?",
    r"\w+isation",
    r"\w+ise[sd]?\b",
    r"\w+ising\b",
    r"normalis\w*",
    r"fulfil\b",
    r"\w+yse[sd]?\b",
    r"\w+ysing\b",
)
BRITISH_ALLOW = (
    "promise",
    "promises",
    "promised",
    "exercise",
    "exercises",
    "precise",
    "concise",
    "noise",
    "raise",
    "raises",
    "raised",
    "rise",
    "rises",
    "advise",
    "advised",
    "advises",
    "revise",
    "revised",
    "wise",
    "otherwise",
    "likewise",
    "comprise",
    "comprises",
    "surprise",
    "arise",
    "arises",
    "expertise",
    "franchise",
    "premise",
    "premises",
    "compromise",
    "supervise",
    "devise",
    "disguise",
    "enterprise",
    "merchandise",
    "advertise",
    "advertises",
    "analyse",
    "analyses",
    "raising",
    "praising",
    "appraising",
    "rising",
    "arising",
    "advising",
    "revising",
    "promising",
    "surprising",
    "comprising",
    "devising",
    "supervising",
    "exercising",
)
UNITS = ("ms", "s", "min", "minutes?", "hours?", "days?", "KB", "MB", "GB", "%")

FENCE = re.compile(r"^\s*" + plain_words.FENCE_ALTERNATION)
HEADING = re.compile(r"^#{1,6}[^\S\n]+(\S.*)?$")
TABLE_SEP = re.compile(r"^\s*(?:\|\s*)?:?-{3,}")
LINK = re.compile(r"\[[^\[\]]*\]\(([^)\s][^)\s#]*(?:#(?=\)))?)(?:#([^)\s]+))?\)")
SAME_FILE_ANCHOR = re.compile(r"\]\(#([^)\s]+)\)")
TICK = re.compile(r"`([^`\s]{3,160})`")
PATHISH = re.compile(r"^[A-Za-z0-9_.@-][A-Za-z0-9_./\\@-]*\.[A-Za-z0-9]{1,8}$|^[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+$")
CITE = re.compile(r"`?([A-Za-z0-9_./\\-]+\.[a-z]{1,5}):(\d{1,5})`?")
DATE = re.compile(r"\b20\d{2}-\d{2}-\d{2}\b")
SHA = re.compile(r"\b[0-9a-f]{7,40}\b")
NUMBER_WITH_UNIT = re.compile(r"\b\d+(?:\.\d+)?\s*(?:" + "|".join(UNITS) + r")\b")
LONG_NUMBER_DIGITS = 3
LONG_NUMBER = re.compile(r"\b\d{" + str(LONG_NUMBER_DIGITS) + r",}\b")
CODE_SPAN = re.compile(r"`[^`]*`")
QUOTED = re.compile(r'"[^"]*"')
WORD = re.compile(r"[A-Za-z]+")
LIST_ITEM = re.compile(r"^\s*(?:[-*]|\d+\.)\s")
NOT_A_SLUG_CHARACTER = re.compile(r"[^\w\s-]")

PRUNE = (
    session_home.DOT_GIT,
    workspace_names.NODE_MODULES,
    workspace_names.VIRTUAL_ENV,
    workspace_names.PYTHON_CACHE,
    workspace_names.SYNC_VERSIONS,
    workspace_names.OBJ_FOLDER,
    workspace_names.BIN_FOLDER,
    workspace_names.DIST_FOLDER,
    workspace_names.ANGULAR_CACHE,
)
WEB_SCHEMES = ("http://", "https://")
TABLE_MARK = "|"
ANCHOR_MARK = "#"
SLASH = "/"
BACKSLASH = "\\"
DOT = "."
CURRENT = "./"
HYPHEN = "-"
EMPTY_QUOTES = '""'
TAB = "\t"
INDENTED_CODE = "    "
CLAIM_ID = "C{number}"

TABLE_ROW = "table-row"
BULLET = "bullet"
PROSE = "prose"

URL = "url:"
LINK_OK = "link-ok"
LINK_MISSING = "link-missing:"
ANCHOR_OK = "anchor-ok"
ANCHOR_MISSING = "anchor-missing:"
PATH_OK = "path-ok:"
PATH_UNRESOLVED = "path-unresolved:"
CITE_MECH = "cite:{path}:{line}"
DATE_MECH = "date"
SHA_MECH = "sha"
NUMBER_MECH = "number"
TELL = "tell:"
BRITISH_MECH = "british:"
REPO = "repo:"
MECH_SEPARATOR = ";"
DEFINITIVE = (LINK_MISSING.rstrip(":"), ANCHOR_MISSING.rstrip(":"))

HEADER = TAB.join(("id", "line", "kind", "mech", "text")) + text_lines.LINE_END
SUPERSEDED = "claims-superseded-{stamp}.tsv"
STAMP_FORMAT = "%Y%m%d-%H%M%S"
SUMMARY = "{rows} claim rows -> {out}; {flagged} carry mechanical findings; {definitive} definitive failures"
NO_DOCS_ROOT = "--docs-root is required: no workspace docs folder is configured"
MISSING_DOCS_ROOT = "{root} is no folder to resolve the doc's paths against; name one with --docs-root"
REFUSED_EXIT = 1

DOC = "doc"
WORKSPACE = "--workspace"
DOCS_ROOT = "--docs-root"
OUT = "--out"
GUIDES = "--guides"

type ClaimRow = tuple[str, int, str, str, str]


class InventoryFiles(FolderChecks, PathChecks, Protocol):
    def read_text(self, path: str) -> str: ...

    def stream_lines(self, path: str, errors: str = text_lines.STRICT) -> Iterator[str]: ...

    def list_dir(self, path: str) -> list[str]: ...

    def make_dirs(self, path: str) -> None: ...

    def modified(self, path: str) -> float: ...

    def replace(self, source: str, target: str) -> None: ...

    def write_bytes(self, path: str, data: bytes) -> None: ...


def strip_code(text: str) -> str:
    return CODE_SPAN.sub(plain_words.SPACE, text)


def strip_quotes(text: str) -> str:
    return QUOTED.sub(EMPTY_QUOTES, text)


def slug(heading: str) -> str:
    return NOT_A_SLUG_CHARACTER.sub("", heading.strip().lower()).replace(plain_words.SPACE, HYPHEN)


def headings_of(path: str, files: InventoryFiles) -> set[str]:
    found: set[str] = set()
    try:
        for line in files.stream_lines(path, errors=text_lines.REPLACE):
            match = HEADING.match(line)
            if match and match.group(TITLE_GROUP):
                found.add(slug(match.group(TITLE_GROUP).rstrip()))
    except OSError:
        return set()
    return found


def resolve_path(candidate: str, doc_dir: str, workspace: str, docs_root: str, files: InventoryFiles) -> bool:
    candidate = candidate.replace(BACKSLASH, SLASH).lstrip(CURRENT)
    roots = [doc_dir, docs_root, workspace]
    if workspace and files.is_dir(workspace):
        for name in files.list_dir(workspace):
            repo = os.path.join(workspace, name)
            if files.is_dir(repo) and name not in PRUNE:
                roots += [repo, os.path.join(repo, name)]
    return any(root and files.exists(os.path.join(root, candidate)) for root in roots)


def british_hits(text: str) -> list[str]:
    hits = []
    for word in WORD.findall(text):
        low = word.lower()
        if low not in BRITISH_ALLOW and any(re.fullmatch(spelling, low) for spelling in BRITISH):
            hits.append(low)
    return hits


def line_kind(raw: str) -> str:
    if raw.lstrip().startswith(TABLE_MARK):
        return TABLE_ROW
    return BULLET if LIST_ITEM.match(raw) else PROSE


def skipped(raw: str, number: int, lines: list[str]) -> bool:
    if not raw.strip() or HEADING.match(raw) or TABLE_SEP.match(raw):
        return True
    return raw.lstrip().startswith(TABLE_MARK) and number < len(lines) and bool(TABLE_SEP.match(lines[number]))


def anchor_mechanism(fragment: str, target: str, files: InventoryFiles) -> str:
    return ANCHOR_OK if fragment.lower() in headings_of(target, files) else ANCHOR_MISSING + fragment


def link_mechanisms(raw: str, doc: str, files: InventoryFiles) -> list[str]:
    found = []
    for target, fragment in LINK.findall(raw):
        if target.startswith(ANCHOR_MARK):
            continue
        if target.startswith(WEB_SCHEMES):
            found.append(URL + target)
            continue
        full = os.path.normpath(os.path.join(os.path.dirname(doc), urllib.parse.unquote(target)))
        if not files.exists(full):
            found.append(LINK_MISSING + target)
            continue
        found += [LINK_OK, *([anchor_mechanism(fragment, full, files)] if fragment else [])]
    return found + [anchor_mechanism(fragment, doc, files) for fragment in SAME_FILE_ANCHOR.findall(raw)]


def path_mechanisms(raw: str, doc_dir: str, workspace: str, docs_root: str, files: InventoryFiles) -> list[str]:
    tokens = [token for token in TICK.findall(raw) if not CITE.fullmatch(token) and PATHISH.match(token)]
    return [
        (PATH_OK if resolve_path(token, doc_dir, workspace, docs_root, files) else PATH_UNRESOLVED) + token
        for token in tokens
    ]


def prose_mechanisms(prose: str, repos: re.Pattern[str] | None) -> list[str]:
    found = [
        name
        for name, hit in (
            (DATE_MECH, DATE.search(prose)),
            (SHA_MECH, SHA.search(prose)),
            (NUMBER_MECH, NUMBER_WITH_UNIT.search(prose) or LONG_NUMBER.search(prose)),
        )
        if hit
    ]
    found += [TELL + match.group().lower() for match in (re.search(tell, prose, re.I) for tell in TELLS) if match]
    found += [BRITISH_MECH + word for word in british_hits(prose)]
    if repos:
        found += [REPO + name for name in dict.fromkeys(repos.findall(prose))]
    return found


def add_row(rows: list[ClaimRow], number: int, raw: str, found: list[str]) -> None:
    kind = line_kind(raw)
    if rows:
        claim, last_number, previous_kind, previous, text = rows[LAST_ROW]
        indented_code = raw.startswith(INDENTED_CODE) and previous_kind != BULLET
        if (
            kind == PROSE
            and previous_kind != TABLE_ROW
            and last_number == number - text_lines.ONE_LINE
            and not indented_code
        ):
            merged = MECH_SEPARATOR.join(part for part in (previous, MECH_SEPARATOR.join(found)) if part)
            rows[LAST_ROW] = (claim, number, previous_kind, merged, text + plain_words.SPACE + raw.strip())
            return
    rows.append((CLAIM_ID.format(number=number), number, kind, MECH_SEPARATOR.join(found), raw.strip()))


def inventory(
    doc: str,
    workspace: str,
    docs_root: str,
    files: InventoryFiles,
    guides: str | None = None,
    manifest: str | None = None,
) -> list[ClaimRow]:
    doc_dir = os.path.dirname(doc)
    guide_dir = os.path.join(workspace, *session_home.relative_parts(guides)) if guides else None
    under_repos = guide_dir is not None and os.path.normcase(doc_dir) == os.path.normcase(guide_dir)
    repos = None if under_repos else workspace_repos.pattern(workspace_repos.names_in(manifest, files))
    lines = files.read_text(doc).split(text_lines.LINE_END)
    rows: list[ClaimRow] = []
    in_fence = False
    for number, raw in enumerate(lines, start=text_lines.FIRST_LINE):
        if FENCE.match(raw):
            in_fence = not in_fence
        elif not in_fence and not skipped(raw, number, lines):
            found = (
                link_mechanisms(raw, doc, files)
                + [
                    CITE_MECH.format(path=match.group(CITE_PATH_GROUP), line=match.group(CITE_LINE_GROUP))
                    for match in CITE.finditer(raw)
                ]
                + path_mechanisms(raw, doc_dir, workspace, docs_root, files)
                + prose_mechanisms(strip_quotes(strip_code(raw)), repos)
            )
            add_row(rows, number, raw, found)
    return [(claim, int(claim[CLAIM_NUMBER_START:]), kind, found, text) for claim, _, kind, found, text in rows]


def write_tsv(rows: list[ClaimRow], out: str, files: InventoryFiles) -> None:
    folder = os.path.dirname(out)
    files.make_dirs(folder)
    if files.exists(out):
        stamp = datetime.fromtimestamp(files.modified(out), UTC).strftime(STAMP_FORMAT)
        archived = os.path.join(folder, SUPERSEDED.format(stamp=stamp))
        if not files.exists(archived):
            files.replace(out, archived)
    body = "".join(
        TAB.join(str(cell).replace(TAB, plain_words.SPACE) for cell in row) + text_lines.LINE_END for row in rows
    )
    files.write_bytes(out, (HEADER + body).encode())


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(DOC)
    found.add_argument(WORKSPACE)
    found.add_argument(DOCS_ROOT)
    found.add_argument(OUT, required=True)
    found.add_argument(GUIDES)
    return found


def run(options: argparse.Namespace, files: InventoryFiles) -> tuple[int, list[str]]:
    if options.docs_root is None:
        return REFUSED_EXIT, [NO_DOCS_ROOT]
    if not files.exists(options.docs_root):
        return REFUSED_EXIT, [MISSING_DOCS_ROOT.format(root=options.docs_root)]
    rows = inventory(options.doc, options.workspace, options.docs_root, files, options.guides, options.manifest)
    write_tsv(rows, options.out, files)
    flagged = len([found for _, _, _, found, _ in rows if found])
    definitive = len([found for _, _, _, found, _ in rows if any(mark in found for mark in DEFINITIVE)])
    return exit_codes.SUCCEEDED, [
        SUMMARY.format(rows=len(rows), out=options.out, flagged=flagged, definitive=definitive)
    ]
