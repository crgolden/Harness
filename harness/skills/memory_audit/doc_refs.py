import argparse
import os
import re
from collections.abc import Iterator
from typing import Protocol
from urllib.parse import unquote

from harness.shared import claude_temp, exit_codes, plain_words, session_home, text_lines, workspace_names

TEXT_START = 0
NEXT_CHARACTER = 1
NOT_FOUND = -1
HREF_GROUP = 1
FRAGMENT_GROUP = 2
PATH_GROUP = 1
DOCS_HELP = "the docs folder; its parent is the workspace"
EXTRA_HELP = "index files outside the docs folder to check too"

DOCS_ARGUMENT = "docs_dir"
EXTRA_ARGUMENT = "extra"
SLASH = "/"
BACKSLASH = "\\"
HYPHEN = "-"
FRAGMENT = "#"
SENTENCE_END = "."
ABSENCE_WINDOW = 300
WEB_PREFIXES = ("http://", "https://", "mailto:")
UNPATH_PREFIXES = ("http", "~", "%")
HIDDEN_PREFIXES = (".", "_")
PRUNE = frozenset(
    {
        session_home.DOT_GIT,
        workspace_names.NODE_MODULES,
        workspace_names.VIRTUAL_ENV,
        workspace_names.PYTHON_CACHE,
        workspace_names.SYNC_VERSIONS,
        workspace_names.OBJ_FOLDER,
        workspace_names.BIN_FOLDER,
        workspace_names.DIST_FOLDER,
        workspace_names.ANGULAR_CACHE,
        workspace_names.TEST_RESULTS,
    }
)
ROOTED_EXTRA = frozenset({workspace_names.GITHUB_FOLDER, claude_temp.CLAUDE_FOLDER})
NEGATION_WORDS = (
    "old",
    "former",
    "previous",
    "removed",
    "remove",
    "deleted",
    "delete",
    "dropped",
    "gone",
    "no longer",
    "replaced",
    "used to",
    "was",
    "were",
    "gitignored",
    "never",
)

LINK = re.compile(r"\[[^\[\]]*\]\(([^)\s][^)\s#]*(?:#(?=\)))?)(?:#([^)\s]+))?\)")
TICK = re.compile(r"`([A-Za-z0-9_.][A-Za-z0-9_./\\-]{2,120}\.[A-Za-z0-9]{1,8})`")
HEADING = re.compile(r"^#{1,6}[^\S\n]+(\S.*)?$", re.M)
NEGATION = re.compile(r"\b(?:" + "|".join(re.escape(word) for word in NEGATION_WORDS) + r")\b", re.I)
MARKUP = re.compile(r"[`*\[\]()]")
NOT_SLUG = re.compile(r"[^a-z0-9\s-]")

DOCS_SCANNED = "docs scanned: {count}"
RESOLVED = "resolved: {targets} link targets, {anchors} anchors, {paths} backticked paths"
CONTROL_FAILED = "CONTROL FAILED: a class resolved zero times, so the extractor is broken"
TARGETS_HEADING = "BROKEN LINK TARGETS ({count}) - definitive:"
ANCHORS_HEADING = "BROKEN ANCHORS ({count}) - definitive:"
PATHS_HEADING = "UNRESOLVED PATHS ({count}) - ADVISORY, verify before calling any of these broken:"
ROW = "  {doc}:{line}  -> {target}"
CANNOT_SEE = (
    "This check CANNOT see: whether a doc's prose path uses a convention it does not",
    "declare, or whether an existing file is the one the sentence actually means.",
)

type Ref = tuple[str, int, str]


class DocRefFiles(Protocol):
    def walk(self, root: str) -> Iterator[tuple[str, list[str], list[str]]]: ...

    def read_text(self, path: str, *, errors: str) -> str: ...

    def list_dir(self, path: str) -> list[str]: ...

    def is_dir(self, path: str) -> bool: ...

    def exists(self, path: str) -> bool: ...


def slug(text: str) -> str:
    return NOT_SLUG.sub("", MARKUP.sub("", text).strip().lower()).replace(plain_words.SPACE, HYPHEN)


def repo_roots(workspace: str, files: DocRefFiles) -> set[str]:
    return {
        name
        for name in files.list_dir(workspace)
        if files.is_dir(os.path.join(workspace, name)) and not name.startswith(HIDDEN_PREFIXES)
    }


def describes_absence(text: str, start: int) -> bool:
    earliest = max(TEXT_START, start - ABSENCE_WINDOW)
    left = text.rfind(SENTENCE_END, earliest, start)
    return NEGATION.search(text[left + NEXT_CHARACTER if left != NOT_FOUND else earliest : start]) is not None


def resolve(path: str, workspace: str, doc_repo: str | None, repos: set[str]) -> list[str]:
    head = plain_words.before(path, SLASH)
    candidates = [os.path.join(workspace, path)]
    if head in repos:
        candidates.append(os.path.join(workspace, head, path))
    if doc_repo:
        candidates.append(os.path.join(workspace, doc_repo, path))
        candidates.append(os.path.join(workspace, doc_repo, doc_repo, path))
    if head in ROOTED_EXTRA:
        candidates += [os.path.join(workspace, repo, path) for repo in sorted(repos)]
    return candidates


def doc_files(docs_dir: str, extra: list[str], files: DocRefFiles) -> list[str]:
    docs: list[str] = []
    for root, folders, names in files.walk(docs_dir):
        folders[:] = [folder for folder in folders if folder not in PRUNE]
        docs += [os.path.join(root, name) for name in names if name.endswith(workspace_names.MARKDOWN_SUFFIX)]
    return docs + [path for path in extra if files.exists(path)]


class RefCheck:
    def __init__(self, workspace: str, files: DocRefFiles, guides: str | None = None) -> None:
        self.workspace = workspace
        self.files = files
        self.guides = os.path.normcase(os.path.join(workspace, *guides.split(SLASH))) if guides else None
        self.repos = repo_roots(workspace, files)
        self.rooted = self.repos | ROOTED_EXTRA
        self.anchors: dict[str, frozenset[str]] = {}
        self.bad_target: list[Ref] = []
        self.bad_anchor: list[Ref] = []
        self.unresolved: list[Ref] = []
        self.resolved_targets: list[Ref] = []
        self.resolved_anchors: list[Ref] = []
        self.resolved_paths: list[Ref] = []

    def anchors_of(self, path: str) -> frozenset[str]:
        if path not in self.anchors:
            try:
                raw = self.files.read_text(path, errors=text_lines.REPLACE)
            except OSError:
                self.anchors[path] = frozenset()
                return self.anchors[path]
            self.anchors[path] = frozenset(slug(heading) for heading in HEADING.findall(raw) if heading)
        return self.anchors[path]

    def check_doc(self, doc: str) -> None:
        relative = os.path.relpath(doc, self.workspace)
        text = self.files.read_text(doc, errors=text_lines.REPLACE)
        named = os.path.basename(doc).removesuffix(workspace_names.MARKDOWN_SUFFIX)
        in_guides = self.guides is not None and os.path.normcase(os.path.dirname(doc)) == self.guides
        guide = in_guides and named in self.repos
        for found in LINK.finditer(text):
            self.check_link(doc, relative, text, found)
        for found in TICK.finditer(text):
            self.check_path(relative, text, named if guide else None, found)

    def check_link(self, doc: str, relative: str, text: str, found: re.Match[str]) -> None:
        href, fragment = unquote(found.group(HREF_GROUP)), found.group(FRAGMENT_GROUP)
        if href.startswith(WEB_PREFIXES):
            return
        line = text[: found.start()].count(text_lines.LINE_END) + text_lines.FIRST_LINE
        if href.startswith(FRAGMENT):
            self.check_anchor((relative, line, href), doc, href.removeprefix(FRAGMENT))
            return
        target = os.path.normpath(os.path.join(os.path.dirname(doc), href.replace(BACKSLASH, SLASH)))
        if not self.files.exists(target):
            self.bad_target.append((relative, line, href))
            return
        self.resolved_targets.append((relative, line, href))
        if fragment:
            self.check_anchor((relative, line, href + FRAGMENT + fragment), target, fragment)

    def check_anchor(self, ref: Ref, target: str, fragment: str) -> None:
        if not fragment or not target.endswith(workspace_names.MARKDOWN_SUFFIX):
            return
        if slug(fragment) in self.anchors_of(target):
            self.resolved_anchors.append(ref)
        else:
            self.bad_anchor.append(ref)

    def check_path(self, relative: str, text: str, doc_repo: str | None, found: re.Match[str]) -> None:
        path = found.group(PATH_GROUP).replace(BACKSLASH, SLASH)
        unpath = path.startswith(UNPATH_PREFIXES) or plain_words.SPACE in path or SLASH not in path
        if unpath or plain_words.before(path, SLASH) not in self.rooted:
            return
        candidates = resolve(path, self.workspace, doc_repo, self.repos)
        ref = (relative, text[: found.start()].count(text_lines.LINE_END) + text_lines.FIRST_LINE, path)
        if any(self.files.exists(candidate) for candidate in candidates) or describes_absence(text, found.start()):
            self.resolved_paths.append(ref)
            return
        self.unresolved.append(ref)


def scan(docs_dir: str, extra: list[str], files: DocRefFiles, guides: str | None = None) -> tuple[list[str], RefCheck]:
    check = RefCheck(os.path.dirname(docs_dir), files, guides)
    docs = doc_files(docs_dir, extra, files)
    for doc in docs:
        check.check_doc(doc)
    return docs, check


def section(heading: str, refs: list[Ref]) -> list[str]:
    rows = [ROW.format(doc=doc, line=line, target=target) for doc, line, target in refs]
    return [heading.format(count=len(refs)), *rows]


def run(docs_dir: str, extra: list[str], files: DocRefFiles, guides: str | None = None) -> tuple[int, list[str]]:
    docs, check = scan(docs_dir, extra, files, guides)
    counts = [
        DOCS_SCANNED.format(count=len(docs)),
        RESOLVED.format(
            targets=len(check.resolved_targets), anchors=len(check.resolved_anchors), paths=len(check.resolved_paths)
        ),
    ]
    if not (check.resolved_targets and check.resolved_anchors and check.resolved_paths):
        return exit_codes.FAILED, text_lines.paragraphs([*counts, CONTROL_FAILED])
    found = text_lines.paragraphs(
        counts,
        section(TARGETS_HEADING, check.bad_target),
        section(ANCHORS_HEADING, check.bad_anchor),
        section(PATHS_HEADING, check.unresolved),
        CANNOT_SEE,
    )
    return (exit_codes.FAILED if check.bad_target or check.bad_anchor else exit_codes.SUCCEEDED), found


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser()
    command.add_argument(DOCS_ARGUMENT, help=DOCS_HELP)
    command.add_argument(EXTRA_ARGUMENT, nargs="*", help=EXTRA_HELP)
    return command
