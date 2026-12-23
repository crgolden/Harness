import argparse
import hashlib
import os
from collections.abc import Collection
from typing import Any

from harness.shared import argparse_words, exit_codes, run_manifest, run_output, session_home, verdict_ledger
from harness.skills.repos_audit import common, findings_ledger, sync_repos

NO_FILES = 0

INIT = "init"
STATUS = "status"
START = "start"
VERIFIED = "verified"
COMMANDS = (INIT, STATUS, START, VERIFIED)
COMMAND = "command"
NAME = "name"
RUN = "--run"
RUN_ID = "--run-id"
WORKSPACE = "--workspace"
REPO = "--repo"
REFUSED_EXIT = 1

VISIBILITY_KEY = "visibility"
WHY_KEY = "why"
FILES_KEY = "files"
CREATED_KEY = "created"
PENDING = "pending"
SHOWN_PUBLIC = "PUBLIC"
UNKNOWN = "UNKNOWN"

REMOTE_URL = ("remote", "get-url", "origin")
GH_VIEW = ("gh", "repo", "view")
GH_VISIBILITY = ("--json", "visibility", "--jq", ".visibility")
GH_TIMEOUT_SECONDS = 60
ERROR_LIMIT = 200

NO_ORIGIN = "no origin remote"
GH_FAILED = "gh repo view failed: {error}"
UNKNOWN_WHY = "visibility unknown ({reason}): held to every criterion until GitHub names it"
ISOLATION_WHY = "visibility {seen}: audited for isolation only"
EXCLUDED_REFUSAL = "refusing: {name} is excluded ({why})"
NOT_CURRENT = "refusing start: {name} is not on the latest commit of origin's default branch ({reason})"
INCOMPLETE = "refusing verified: the ledger for {name} is incomplete"
NO_INVENTORY = "refusing verified: no inventory.json for {name}; run inventory.py"
UNSYNCED_INVENTORY = "refusing verified: {name}'s inventory ran on an unsynced checkout ({unsynced})"
DOCS_CHANGED = (
    "refusing verified: a doc in {name} changed after its inventory; run inventory.py again and give every new "
    "finding a verdict"
)
EMPTY = "no git checkout under {workspace}; refusing to write an empty manifest"
WORKSPACE_LINE = "workspace: {workspace}"
ROW_LINE = "  {state:<9} {mode:<9} {visibility:<9} {name:<20}"
WHY_SUFFIX = " {why}"
NEXT_ROW = "next: {name}"
NEXT_NOTHING = "next: nothing, every repo in scope is verified"
RUN_LINE = "run: {run}"
RUN_REQUIRED = "--run <dir> or --run-id <id> is required"
WORKSPACE_REQUIRED = "--workspace <dir> is required"
REPO_REQUIRED = "a repo name is required"
NOTHING_PRINTED = "gh printed nothing"


def cut(error: str | None) -> str:
    return error.strip()[:ERROR_LIMIT] if error else NOTHING_PRINTED


def visibility(audit: common.Audit, path: str) -> tuple[str, str | None]:
    code, url, _ = common.git(audit, path, *REMOTE_URL)
    origin = url.strip() if code == exit_codes.SUCCEEDED and url is not None else None
    if not origin:
        return UNKNOWN, NO_ORIGIN
    done = audit.runs.run([*GH_VIEW, origin, *GH_VISIBILITY], timeout=GH_TIMEOUT_SECONDS)
    if done.returncode != exit_codes.SUCCEEDED:
        return UNKNOWN, GH_FAILED.format(error=cut(run_output.reported_text(done)))
    seen = run_output.stripped_output(done)
    return (seen.upper() if seen else UNKNOWN), None


def checkouts(workspace: str, files: common.RepoFiles) -> list[tuple[str, str]]:
    if not files.is_dir(workspace):
        return []
    found = []
    for name in sorted(files.list_dir(workspace)):
        path = os.path.join(workspace, name)
        if files.is_dir(path) and files.exists(os.path.join(path, session_home.DOT_GIT)):
            found.append((name, path))
    return found


def classify(seen: str, reason: str | None) -> tuple[str, str | None]:
    if seen == SHOWN_PUBLIC:
        return common.PUBLIC, None
    if seen == UNKNOWN:
        return common.PUBLIC, UNKNOWN_WHY.format(reason=reason)
    return common.ISOLATION, ISOLATION_WHY.format(seen=seen)


def doc_digests(audit: common.Audit, path: str) -> dict[str, str]:
    return {
        rel: hashlib.sha256(audit.files.read_bytes(os.path.join(path, rel))).hexdigest()
        for rel in common.tracked_files(audit, path)
        if common.is_markdown(rel)
    }


def in_scope(row: dict[str, Any]) -> None:
    if row[common.MODE_KEY] == common.EXCLUDED:
        raise run_manifest.Refused(EXCLUDED_REFUSAL.format(name=row[common.NAME_KEY], why=row[WHY_KEY]))


def start_guard(run: str, row: dict[str, Any], audit: common.Audit) -> None:
    in_scope(row)
    outcome, _ = sync_repos.record(audit, run, row[common.NAME_KEY], row[common.PATH_KEY])
    if outcome[sync_repos.STATE] not in sync_repos.CURRENT:
        raise run_manifest.Refused(NOT_CURRENT.format(name=row[common.NAME_KEY], reason=outcome[sync_repos.REASON]))


def ledger_check(folder: str, audit: common.Audit) -> tuple[bool, list[str]]:
    try:
        return True, findings_ledger.ledger(audit.files, audit.clock).check(folder)
    except verdict_ledger.Refused as refusal:
        return False, [*refusal.lines, str(refusal)]


def verified_guard(run: str, row: dict[str, Any], audit: common.Audit, lines: list[str]) -> None:
    in_scope(row)
    name = row[common.NAME_KEY]
    folder = common.repo_dir(run, name, audit.files)
    complete, checked = ledger_check(folder, audit)
    lines.extend(checked)
    if not complete:
        raise run_manifest.Refused(INCOMPLETE.format(name=name))
    receipt = common.load_json(os.path.join(folder, findings_ledger.INVENTORY_JSON), audit.files)
    if not isinstance(receipt, dict):
        raise run_manifest.Refused(NO_INVENTORY.format(name=name))
    if receipt.get(common.UNSYNCED_KEY):
        raise run_manifest.Refused(UNSYNCED_INVENTORY.format(name=name, unsynced=receipt[common.UNSYNCED_KEY]))
    if receipt.get(common.DOCS_KEY) != doc_digests(audit, row[common.PATH_KEY]):
        raise run_manifest.Refused(DOCS_CHANGED.format(name=name))


def manifest(audit: common.Audit, lines: list[str]) -> run_manifest.RunManifest:
    guards: dict[str, run_manifest.Guard] = {
        START: lambda run, _, row: start_guard(run, row, audit),
        VERIFIED: lambda run, _, row: verified_guard(run, row, audit, lines),
    }
    return run_manifest.RunManifest(common.ROWS_KEY, common.NAME_KEY, guards, clock=lambda: common.stamp(audit))


def repo_row(audit: common.Audit, name: str, path: str) -> dict[str, Any]:
    seen, reason = visibility(audit, path)
    mode, why = classify(seen, reason)
    try:
        size = len(common.tracked_files(audit, path))
    except RuntimeError as error:
        mode, why, size = common.EXCLUDED, cut(str(error)), NO_FILES
    return {
        common.NAME_KEY: name,
        common.PATH_KEY: path,
        VISIBILITY_KEY: seen,
        common.MODE_KEY: mode,
        WHY_KEY: why,
        FILES_KEY: size,
        run_manifest.STATE: common.EXCLUDED if mode == common.EXCLUDED else PENDING,
    }


def init(workspace: str, run: str, wanted: Collection[str], audit: common.Audit) -> list[str]:
    rows = [
        repo_row(audit, name, path) for name, path in checkouts(workspace, audit.files) if not wanted or name in wanted
    ]
    if not rows:
        raise run_manifest.Refused(EMPTY.format(workspace=workspace))
    rows.sort(key=lambda row: (row[common.MODE_KEY] == common.EXCLUDED, row[FILES_KEY]))
    data = {common.WORKSPACE_KEY: workspace, CREATED_KEY: common.stamp(audit), common.ROWS_KEY: rows}
    manifest(audit, []).save(run, data, audit.files)
    return status_lines(run, data, audit)


def load(run: str, audit: common.Audit) -> dict[str, Any]:
    return manifest(audit, []).load(run, audit.files)


def status_lines(run: str, data: dict[str, Any], audit: common.Audit) -> list[str]:
    held = manifest(audit, [])
    lines = [WORKSPACE_LINE.format(workspace=data[common.WORKSPACE_KEY]), held.counts(data)]
    for row in data[common.ROWS_KEY]:
        sync_path = os.path.join(common.repo_dir(run, row[common.NAME_KEY], audit.files), common.SYNC_JSON)
        sync = common.load_json(sync_path, audit.files, {})
        line = ROW_LINE.format(
            state=row[run_manifest.STATE],
            mode=row[common.MODE_KEY],
            visibility=row[VISIBILITY_KEY],
            name=row[common.NAME_KEY],
        )
        why = row[WHY_KEY] or sync.get(sync_repos.REASON) or sync.get(sync_repos.STATE)
        lines.append(line + WHY_SUFFIX.format(why=why) if why else line)
    following = held.next_row(data, {VERIFIED, common.EXCLUDED})
    lines.append(NEXT_ROW.format(name=following[common.NAME_KEY]) if following else NEXT_NOTHING)
    return lines


def status(run: str, audit: common.Audit) -> list[str]:
    return status_lines(run, load(run, audit), audit)


def transition(run: str, name: str, target: str, audit: common.Audit) -> list[str]:
    lines: list[str] = []
    try:
        moved = manifest(audit, lines).transition(run, name, target, audit.files)
    except run_manifest.Refused as refusal:
        raise run_manifest.Refused(str(refusal), lines=lines) from refusal
    return [*lines, *moved]


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(COMMAND, choices=COMMANDS)
    found.add_argument(NAME, nargs="?")
    found.add_argument(RUN)
    found.add_argument(RUN_ID)
    found.add_argument(WORKSPACE)
    found.add_argument(REPO, action=argparse_words.APPEND, default=[])
    return found


def run(options: argparse.Namespace, audit: common.Audit) -> tuple[int, list[str]]:
    try:
        if options.run is None:
            raise run_manifest.Refused(RUN_REQUIRED)
        if options.command == INIT:
            if options.workspace is None:
                raise run_manifest.Refused(WORKSPACE_REQUIRED)
            return exit_codes.SUCCEEDED, init(options.workspace, options.run, options.repo, audit)
        if options.command == STATUS:
            return exit_codes.SUCCEEDED, status(options.run, audit)
        if options.name is None:
            raise run_manifest.Refused(REPO_REQUIRED)
        return exit_codes.SUCCEEDED, transition(options.run, options.name, options.command, audit)
    except run_manifest.Refused as refusal:
        return REFUSED_EXIT, [*refusal.lines, str(refusal)]
    except ValueError as outside:
        return REFUSED_EXIT, [str(outside)]
