import argparse
import os
import re
from collections.abc import Iterator
from typing import Protocol

from harness.ports import FolderChecks, PathChecks
from harness.shared import exit_codes, plain_words, session_home, text_lines, workspace_names

TITLE_GROUP = 1
NOT_FOUND = -1
QUOTED_SECTION_GROUP = 1
BARE_SECTION_GROUP = 2

HEADING = re.compile(r"^#{1,6}[^\S\n]+(\S.*)?$")
LINK = re.compile(r"\[[^\[\]]*\]\(([^)\s][^)\s#]*(?:#(?=\)))?)(?:#([^)\s]+))?\)")
LINK_SPAN = re.compile(r"\[[^\]]*\]\([^)]*\)")
MARKDOWN_MENTION = re.compile(r"[\w./\\-]*\.md", re.I)
NOT_A_SLUG_CHARACTER = re.compile(r"[^\w\s-]")
SECTION_RX = re.compile(r"§\s*\"([^\"]+)\"|§\s*([A-Z][^.;,:)\]\[(]{3,80})")
QUOTED_RX = re.compile(r"\"([^\"]{4,120})\"")
HEADING_WORDS = ("section", "heading")
SECTION_MARK = "§"
PLURAL = "s?"
HEADING_WORD_RX = re.compile(
    r"\b(?:" + "|".join([*(word + PLURAL for word in HEADING_WORDS), SECTION_MARK]) + r")\b", re.I
)
BARE_BEFORE = r"(?<![\w/\\.])"
BARE_AFTER = r"(?![\w/\\])"
ANCHOR_AFTER = r"#([^)\s]+)"

REPO_TOP_LEVEL = ("ARCHITECTURE.md", "TESTING.md", "README.md", "DESIGN.md", workspace_names.AGENTS_MD, "SEEDING.md")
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
HYPHEN = "-"
TEXT_WIDTH = 160

ANCHOR = "anchor:"
SECTION = "section:"
QUOTED_HEADING = "quoted-heading:"
PROBLEM_SEPARATOR = ", "
OK = "ok"
UNRESOLVED = "UNRESOLVED {problems}"
ROW = "{path}:{number}: {flag}"
ROW_TEXT = "    {text}"
SUMMARY = "{rows} citing lines, {unresolved} unresolved"
RECEIPT_NAME = "citers.ok"
RECEIPT = "{rows} citing lines resolved\n"
RECORDED = "recorded citers.ok in {record}"
UNRESOLVED_EXIT = 1

DOC = "doc"
DOCS_ROOT = "--docs-root"
WORKSPACE = "--workspace"
RECORD = "--record"

type CitingRow = tuple[str, int, list[str], str]


class CiterFiles(FolderChecks, PathChecks, Protocol):
    def walk(self, root: str) -> Iterator[tuple[str, list[str], list[str]]]: ...

    def list_dir(self, path: str) -> list[str]: ...

    def stream_lines(self, path: str, errors: str = text_lines.STRICT) -> Iterator[str]: ...

    def make_dirs(self, path: str) -> None: ...

    def write_bytes(self, path: str, data: bytes) -> None: ...


def slug(heading: str) -> str:
    return NOT_A_SLUG_CHARACTER.sub("", heading.strip().lower()).replace(plain_words.SPACE, HYPHEN)


def headings(doc: str, files: CiterFiles) -> dict[str, str]:
    found: dict[str, str] = {}
    for line in files.stream_lines(doc, errors=text_lines.REPLACE):
        match = HEADING.match(line)
        if match and match.group(TITLE_GROUP):
            title = match.group(TITLE_GROUP).rstrip()
            found[slug(title)] = title
    return found


def same_path(left: str, right: str) -> bool:
    return os.path.normcase(os.path.normpath(left)) == os.path.normcase(os.path.normpath(right))


def candidate_files(docs_root: str, workspace: str | None, files: CiterFiles) -> Iterator[str]:
    for base, folders, names in files.walk(docs_root):
        folders[:] = [folder for folder in folders if folder not in PRUNE]
        yield from (
            os.path.join(base, name) for name in names if name.lower().endswith(workspace_names.MARKDOWN_SUFFIX)
        )
    if workspace:
        for name in sorted(files.list_dir(workspace)):
            yield from workspace_entry_files(workspace, name, docs_root, files)


def workspace_entry_files(workspace: str, name: str, docs_root: str, files: CiterFiles) -> list[str]:
    if name.lower().endswith(workspace_names.MARKDOWN_SUFFIX):
        return [os.path.join(workspace, name)]
    repo = os.path.join(workspace, name)
    if not files.is_dir(repo) or name in PRUNE or same_path(repo, docs_root):
        return []
    return [full for full in (os.path.join(repo, top) for top in REPO_TOP_LEVEL) if files.exists(full)]


def local_targets(line: str) -> Iterator[tuple[str, str]]:
    return ((target, fragment) for target, fragment in LINK.findall(line) if not target.startswith(WEB_SCHEMES))


def cites_this_doc(line: str, doc: str, citing_dir: str, base: str) -> bool:
    if any(same_path(os.path.join(citing_dir, target), doc) for target, _ in local_targets(line)):
        return True
    bare = re.compile(BARE_BEFORE + re.escape(base) + BARE_AFTER, re.I)
    return bool(bare.search(LINK_SPAN.sub(plain_words.SPACE, line)))


def section_belongs_to_doc(line: str, position: int, base: str) -> bool:
    nearest_doc = nearest_other = NOT_FOUND
    for match in MARKDOWN_MENTION.finditer(line):
        if match.start() >= position:
            break
        if match.group().lower().endswith(base.lower()):
            nearest_doc = match.start()
        else:
            nearest_other = match.start()
    return nearest_doc > NOT_FOUND and nearest_doc > nearest_other


def anchors_on_this_doc(line: str, doc: str, citing_dir: str, base: str, anchor_rx: re.Pattern[str]) -> list[str]:
    fragments: list[str] = []
    other_file = False
    for target, fragment in local_targets(line):
        if same_path(os.path.join(citing_dir, target), doc):
            fragments += [fragment] if fragment else []
        elif os.path.basename(target).lower() == base.lower():
            other_file = True
    if not other_file:
        fragments.extend(anchor_rx.findall(LINK_SPAN.sub(plain_words.SPACE, line)))
    return fragments


def heading_known(phrase: str, known: dict[str, str], known_text: dict[str, str]) -> bool:
    low = phrase.lower()
    if low in known_text or slug(phrase) in known:
        return True
    return any(low in text for text in known_text)


class CitedDoc:
    def __init__(self, doc: str, files: CiterFiles) -> None:
        self.doc = doc
        self.files = files
        self.base = os.path.basename(doc)
        self.anchor_rx = re.compile(re.escape(self.base) + ANCHOR_AFTER, re.I)
        self.known = headings(doc, files)
        self.known_text = {title.lower(): key for key, title in self.known.items()}

    def file_rows(self, path: str) -> list[CitingRow]:
        citing_dir = os.path.dirname(path)
        return [
            (path, number, self.line_problems(line, citing_dir), line.strip())
            for number, line in enumerate(
                self.files.stream_lines(path, errors=text_lines.REPLACE), text_lines.FIRST_LINE
            )
            if self.base.lower() in line.lower() and cites_this_doc(line, self.doc, citing_dir, self.base)
        ]

    def line_problems(self, line: str, citing_dir: str) -> list[str]:
        problems = [
            ANCHOR + fragment
            for fragment in anchors_on_this_doc(line, self.doc, citing_dir, self.base, self.anchor_rx)
            if fragment.lower() not in self.known
        ]
        for match in SECTION_RX.finditer(line):
            named = match.group(QUOTED_SECTION_GROUP) or match.group(BARE_SECTION_GROUP)
            text = named.strip() if named else None
            if text and section_belongs_to_doc(line, match.start(), self.base) and not self.heading_known(text):
                problems.append(SECTION + text)
        names_a_heading = bool(HEADING_WORD_RX.search(line))
        problems += [
            QUOTED_HEADING + phrase
            for phrase in QUOTED_RX.findall(line)
            if not self.heading_known(phrase) and names_a_heading and any(letter.isupper() for letter in phrase)
        ]
        return problems

    def heading_known(self, phrase: str) -> bool:
        return heading_known(phrase, self.known, self.known_text)


def citations(doc: str, docs_root: str, workspace: str | None, files: CiterFiles) -> list[CitingRow]:
    cited = CitedDoc(doc, files)
    return [
        row
        for path in candidate_files(docs_root, workspace, files)
        if not same_path(path, doc)
        for row in cited.file_rows(path)
    ]


def row_lines(rows: list[CitingRow]) -> list[str]:
    lines: list[str] = []
    for path, number, problems, text in rows:
        flag = UNRESOLVED.format(problems=PROBLEM_SEPARATOR.join(problems)) if problems else OK
        lines += [ROW.format(path=path, number=number, flag=flag), ROW_TEXT.format(text=text[:TEXT_WIDTH])]
    return lines


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(DOC)
    found.add_argument(DOCS_ROOT, required=True)
    found.add_argument(WORKSPACE)
    found.add_argument(RECORD)
    return found


def run(options: argparse.Namespace, files: CiterFiles) -> tuple[int, list[str]]:
    rows = citations(options.doc, options.docs_root, options.workspace, files)
    unresolved = len([problems for _, _, problems, _ in rows if problems])
    lines = [*row_lines(rows), SUMMARY.format(rows=len(rows), unresolved=unresolved)]
    if unresolved:
        return UNRESOLVED_EXIT, lines
    if options.record:
        files.make_dirs(options.record)
        files.write_bytes(os.path.join(options.record, RECEIPT_NAME), RECEIPT.format(rows=len(rows)).encode())
        lines.append(RECORDED.format(record=options.record))
    return exit_codes.SUCCEEDED, lines
