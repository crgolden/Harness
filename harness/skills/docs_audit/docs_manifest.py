import argparse
import os
import time
from collections.abc import Callable, Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from harness.ports import FileChecks, FolderListing, ReplacedFiles
from harness.shared import (
    allowed_paths,
    argparse_words,
    exit_codes,
    run_manifest,
    session_home,
    verdict_ledger,
    workspace_names,
)
from harness.skills.docs_audit import claim_ledger

TOP_LEVEL_PARTS = 1

INIT = "init"
STATUS = "status"
START = "start"
DONE = "done"
REFRESH = "refresh"
COMMANDS = (INIT, STATUS, START, DONE, REFRESH)
COMMAND = "command"
RUN = "--run"
DOCS_ROOT = "--docs-root"
EXCLUDE = "--exclude"
ALSO = "--also"
DOC = "doc"
REFUSED_EXIT = 1

BEFORE_SNAPSHOT = "before.md"
LINT_OK = "lint.ok"
CITERS_OK = "citers.ok"
LINT_PRODUCER = "prose_lint.py --record"
CITERS_PRODUCER = "citers.py --record"
RECEIPTS = ((LINT_OK, LINT_PRODUCER), (CITERS_OK, CITERS_PRODUCER))
PRUNE = frozenset({workspace_names.SYNC_VERSIONS, workspace_names.NODE_MODULES, session_home.DOT_GIT})
ALSO_PREFIX = "ALSO/"
SLASH = "/"
BACKSLASH = "\\"
SYNC_CONFLICT_MARKER = ".sync-conflict-"
SNAPSHOT_PREFIX = "docs-"
SNAPSHOT_SUFFIX = ".zip"
LEDGERS = "ledgers"
LEDGER_SEPARATOR = "__"
REPOS_GROUP = "repos"
ALSO_GROUP = -1
TOP_GROUP = 0
REPOS_GROUP_RANK = 1
OTHER_GROUP = 2
PAIR = "="
PAIR_SEPARATOR = ", "
DELETE_ONLY = frozenset({claim_ledger.DELETE})
LIST_SEPARATOR = ", "
NONE_EXCLUDED = "none"

ROWS_KEY = "files"
PATH_KEY = "path"
ABS_KEY = "abs"
BYTES_KEY = "bytes"
PENDING = "pending"
DOCS_ROOT_KEY = "docs_root"
CREATED_KEY = "created"
EXCLUDED_KEY = "excluded"

NOT_A_FILE = "--also {path} is not a file"
NO_SNAPSHOT = "refusing: no docs-*.zip snapshot in {run}; run snapshot.py first"
BEFORE_DIFFERS = (
    "NOTE: {rel} differs from the before.md taken at the first start; the first copy is kept as the reversal path"
)
BEFORE_WRITTEN = "before.md written for {rel} ({size} bytes)"
NOT_IN_SNAPSHOT = (
    "refusing start: {rel} is not in the newest snapshot, so a rewrite would be unrecoverable; run snapshot.py first"
)
UNINDEXED_REFUSAL = "refusing done: unindexed files exist; snapshot again and run docs_manifest.py refresh"
INCOMPLETE_LEDGER = "refusing done: the ledger for {rel} is incomplete"
GONE_WITH_CLAIMS = "refusing done: {rel} is gone, but its ledger keeps claims a removal does not settle"
NO_RECEIPT = "refusing done: no {receipt} in {folder}; run {producer}"
STALE_RECEIPT = "refusing done: {receipt} predates the doc's last edit; re-run {producer}"
EMPTY_MANIFEST = "no markdown under {docs_root}; refusing to write an empty manifest"
DOCS_ROOT_LINE = "docs root: {docs_root}"
EXCLUDED_LINE = "excluded: {excluded}"
ROW_LINE = "  {state:<8} {size:>7}  {rel}"
WHERE = "  -> {path}"
UNINDEXED_LINE = "  UNINDEXED {size:>7}  {rel}  (appeared after init; snapshot again, then docs_manifest.py refresh)"
CONFLICT_LINE = (
    "  CONFLICT COPY  {rel}  (a Syncthing conflict copy: an edit that lost a sync; compare it with the doc it "
    "shadows, keep what is still true, then remove it)"
)
NEXT_UNINDEXED = "next: {count} unindexed file(s) above must be snapshotted and refreshed into the manifest"
NEXT_ROW = "next: {rel}"
NEXT_NOTHING = "next: nothing, every indexed file is done and no file is unindexed"
NOTHING_TO_REFRESH = "nothing to refresh"
REFRESH_ABSENT = "refusing refresh: not in the newest snapshot, run snapshot.py first: {paths}"
ADDED = "added {rel}"
DOC_REQUIRED = "doc path required"
DOCS_ROOT_REQUIRED = "--docs-root is required"


class ManifestFiles(ReplacedFiles, claim_ledger.ClaimFiles, FileChecks, FolderListing, Protocol):
    def walk(self, root: str) -> Iterator[tuple[str, list[str], list[str]]]: ...

    def size(self, path: str) -> int: ...

    def zip_names(self, path: str) -> list[str]: ...

    def read_bytes(self, path: str) -> bytes: ...

    def write_bytes(self, path: str, data: bytes) -> None: ...

    def real_path(self, path: str) -> str: ...


@dataclass(frozen=True)
class Docs:
    files: ManifestFiles
    allowed: Sequence[str]
    stamp: run_manifest.Clock
    now: Callable[[], time.struct_time]
    lines: list[str] = field(default_factory=list)


def is_conflict_copy(name: str) -> bool:
    return SYNC_CONFLICT_MARKER in name.lower()


def also_label(path: str) -> str:
    return ALSO_PREFIX + os.path.basename(os.path.dirname(path)) + SLASH + os.path.basename(path)


def doc_path(data: dict[str, Any], row: dict[str, Any]) -> str:
    absolute = row.get(ABS_KEY)
    if isinstance(absolute, str) and absolute:
        return absolute
    return os.path.join(str(data[DOCS_ROOT_KEY]), str(row[PATH_KEY]))


def group_of(rel: str) -> int:
    parts = rel.replace(BACKSLASH, SLASH).split(SLASH)
    if rel.startswith(ALSO_PREFIX):
        return ALSO_GROUP
    if len(parts) == TOP_LEVEL_PARTS:
        return TOP_GROUP
    if next(iter(parts)).lower() == REPOS_GROUP:
        return REPOS_GROUP_RANK
    return OTHER_GROUP


def pending(rel: str, size: int) -> dict[str, Any]:
    return {PATH_KEY: rel, BYTES_KEY: size, run_manifest.STATE: PENDING}


def also_rows(paths: Iterable[str], files: ManifestFiles) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for path in paths:
        if not files.is_file(path):
            raise run_manifest.Refused(NOT_A_FILE.format(path=path))
        rows.append(
            {PATH_KEY: also_label(path), ABS_KEY: path, BYTES_KEY: files.size(path), run_manifest.STATE: PENDING}
        )
    return rows


def walk_markdown(docs_root: str, docs: Docs) -> Iterator[tuple[str, str]]:
    try:
        docs_root = allowed_paths.confined_in(docs_root, docs.allowed, docs.files)
    except ValueError as refusal:
        raise run_manifest.Refused(str(refusal)) from refusal
    for base, folders, names in docs.files.walk(docs_root):
        folders[:] = [folder for folder in folders if folder not in PRUNE]
        for name in names:
            if name.lower().endswith(workspace_names.MARKDOWN_SUFFIX):
                yield os.path.relpath(os.path.join(base, name), docs_root).replace(BACKSLASH, SLASH), name


def walk_docs(docs_root: str, exclude: Collection[str], docs: Docs) -> Iterator[tuple[str, int]]:
    for rel, name in walk_markdown(docs_root, docs):
        if name.lower() not in exclude and not is_conflict_copy(name):
            yield rel, docs.files.size(os.path.join(docs_root, rel))


def conflict_copies(docs_root: str, docs: Docs) -> list[str]:
    return [rel for rel, name in walk_markdown(docs_root, docs) if is_conflict_copy(name)]


def unindexed(data: dict[str, Any], docs: Docs) -> list[tuple[str, int]]:
    known = {row[PATH_KEY] for row in data[ROWS_KEY]}
    found = walk_docs(data[DOCS_ROOT_KEY], set(data[EXCLUDED_KEY]), docs)
    return [(rel, size) for rel, size in found if rel not in known]


def newest_snapshot_names(run: str, files: ManifestFiles) -> set[str]:
    archives = sorted(
        name for name in files.list_dir(run) if name.startswith(SNAPSHOT_PREFIX) and name.endswith(SNAPSHOT_SUFFIX)
    )
    if not archives:
        raise run_manifest.Refused(NO_SNAPSHOT.format(run=run))
    return set(files.zip_names(os.path.join(run, next(reversed(archives)))))


def ledger_dir(run: str, rel: str) -> str:
    return os.path.join(run, LEDGERS, rel.replace(SLASH, LEDGER_SEPARATOR))


def keep_before_copy(run: str, rel: str, live_path: str, files: ManifestFiles) -> list[str]:
    folder = ledger_dir(run, rel)
    files.make_dirs(folder)
    before = os.path.join(folder, BEFORE_SNAPSHOT)
    live = files.read_bytes(live_path)
    if files.exists(before):
        return [BEFORE_DIFFERS.format(rel=rel)] if files.read_bytes(before) != live else []
    files.write_bytes(before, live)
    return [BEFORE_WRITTEN.format(rel=rel, size=len(live))]


def start_guard(run: str, data: dict[str, Any], row: dict[str, Any], docs: Docs) -> None:
    if row[PATH_KEY] not in newest_snapshot_names(run, docs.files):
        raise run_manifest.Refused(NOT_IN_SNAPSHOT.format(rel=row[PATH_KEY]))
    docs.lines.extend(keep_before_copy(run, row[PATH_KEY], doc_path(data, row), docs.files))


def verdict_counts(line: str) -> dict[str, int]:
    pairs = (pair.partition(PAIR) for pair in line.split(PAIR_SEPARATOR) if PAIR in pair)
    return {key: int(value) for key, _, value in pairs}


def ledger_check(folder: str, docs: Docs) -> tuple[bool, list[str]]:
    try:
        return True, claim_ledger.ledger(docs.files, docs.now).check(folder)
    except verdict_ledger.Refused as refusal:
        return False, [*refusal.lines, str(refusal)]


def done_guard(run: str, data: dict[str, Any], row: dict[str, Any], docs: Docs) -> None:
    if unindexed(data, docs):
        docs.lines.extend(status_lines(data, docs))
        raise run_manifest.Refused(UNINDEXED_REFUSAL)
    folder = ledger_dir(run, row[PATH_KEY])
    complete, checked = ledger_check(folder, docs)
    docs.lines.extend(checked)
    if not complete:
        raise run_manifest.Refused(INCOMPLETE_LEDGER.format(rel=row[PATH_KEY]))
    path = doc_path(data, row)
    if not docs.files.exists(path):
        if verdict_counts(next(iter(checked))).keys() != DELETE_ONLY:
            raise run_manifest.Refused(GONE_WITH_CLAIMS.format(rel=row[PATH_KEY]))
        return
    doc_mtime = docs.files.modified(path)
    for receipt, producer in RECEIPTS:
        receipt_path = os.path.join(folder, receipt)
        if not docs.files.exists(receipt_path):
            raise run_manifest.Refused(NO_RECEIPT.format(receipt=receipt, folder=folder, producer=producer))
        if docs.files.modified(receipt_path) < doc_mtime:
            raise run_manifest.Refused(STALE_RECEIPT.format(receipt=receipt, producer=producer))


def manifest(docs: Docs) -> run_manifest.RunManifest:
    guards: dict[str, run_manifest.Guard] = {
        START: lambda run, data, row: start_guard(run, data, row, docs),
        DONE: lambda run, data, row: done_guard(run, data, row, docs),
    }
    return run_manifest.RunManifest(ROWS_KEY, PATH_KEY, guards, clock=docs.stamp)


def init(docs_root: str, run: str, exclude: Collection[str], also: Iterable[str], docs: Docs) -> list[str]:
    rows = also_rows(also, docs.files) + [pending(rel, size) for rel, size in walk_docs(docs_root, exclude, docs)]
    if not rows:
        raise run_manifest.Refused(EMPTY_MANIFEST.format(docs_root=docs_root))
    rows.sort(key=lambda row: (group_of(row[PATH_KEY]), row[BYTES_KEY]))
    data = {DOCS_ROOT_KEY: docs_root, CREATED_KEY: docs.stamp(), EXCLUDED_KEY: sorted(exclude), ROWS_KEY: rows}
    manifest(docs).save(run, data, docs.files)
    return status_lines(data, docs)


def status_lines(data: dict[str, Any], docs: Docs) -> list[str]:
    held = manifest(docs)
    lines = [
        DOCS_ROOT_LINE.format(docs_root=data[DOCS_ROOT_KEY]),
        EXCLUDED_LINE.format(excluded=LIST_SEPARATOR.join(data[EXCLUDED_KEY]) or NONE_EXCLUDED),
        held.counts(data),
    ]
    for row in data[ROWS_KEY]:
        line = ROW_LINE.format(state=row[run_manifest.STATE], size=row[BYTES_KEY], rel=row[PATH_KEY])
        lines.append(line + WHERE.format(path=row[ABS_KEY]) if ABS_KEY in row else line)
    missing = unindexed(data, docs)
    lines += [UNINDEXED_LINE.format(size=size, rel=rel) for rel, size in missing]
    lines += [CONFLICT_LINE.format(rel=rel) for rel in conflict_copies(data[DOCS_ROOT_KEY], docs)]
    following = held.next_row(data, {DONE})
    if missing:
        lines.append(NEXT_UNINDEXED.format(count=len(missing)))
    else:
        lines.append(NEXT_ROW.format(rel=following[PATH_KEY]) if following else NEXT_NOTHING)
    return lines


def status(run: str, docs: Docs) -> list[str]:
    return status_lines(manifest(docs).load(run, docs.files), docs)


def refresh(run: str, also: Iterable[str], docs: Docs) -> list[str]:
    held = manifest(docs)
    data = held.load(run, docs.files)
    known = {row[PATH_KEY] for row in data[ROWS_KEY]}
    extra = [row for row in also_rows(also, docs.files) if row[PATH_KEY] not in known]
    missing = [pending(rel, size) for rel, size in unindexed(data, docs)] + extra
    if not missing:
        return [NOTHING_TO_REFRESH]
    names = newest_snapshot_names(run, docs.files)
    absent = [row[PATH_KEY] for row in missing if row[PATH_KEY] not in names]
    if absent:
        raise run_manifest.Refused(REFRESH_ABSENT.format(paths=LIST_SEPARATOR.join(absent)))
    data[ROWS_KEY].extend(missing)
    held.save(run, data, docs.files)
    return [ADDED.format(rel=row[PATH_KEY]) for row in missing]


def transition(run: str, rel: str, target: str, docs: Docs) -> list[str]:
    del docs.lines[:]
    try:
        moved = manifest(docs).transition(run, rel, target, docs.files)
    except run_manifest.Refused as refusal:
        raise run_manifest.Refused(str(refusal), lines=list(docs.lines)) from refusal
    return [*docs.lines, *moved]


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(COMMAND, choices=COMMANDS)
    found.add_argument(DOC, nargs="?")
    found.add_argument(RUN, required=True)
    found.add_argument(DOCS_ROOT)
    found.add_argument(EXCLUDE, action=argparse_words.APPEND, default=[])
    found.add_argument(ALSO, action=argparse_words.APPEND, default=[])
    return found


def run(options: argparse.Namespace, docs: Docs) -> tuple[int, list[str]]:
    try:
        if options.command == INIT:
            if options.docs_root is None:
                raise run_manifest.Refused(DOCS_ROOT_REQUIRED)
            exclude = {name.lower() for name in options.exclude}
            return exit_codes.SUCCEEDED, init(options.docs_root, options.run, exclude, options.also, docs)
        if options.command == STATUS:
            return exit_codes.SUCCEEDED, status(options.run, docs)
        if options.command == REFRESH:
            return exit_codes.SUCCEEDED, refresh(options.run, options.also, docs)
        if options.doc is None:
            raise run_manifest.Refused(DOC_REQUIRED)
        return exit_codes.SUCCEEDED, transition(options.run, options.doc, options.command, docs)
    except run_manifest.Refused as refusal:
        return REFUSED_EXIT, [*refusal.lines, str(refusal)]
