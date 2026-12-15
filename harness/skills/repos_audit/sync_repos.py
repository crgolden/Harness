import argparse
import os
from typing import Any

from harness.shared import argparse_words, exit_codes
from harness.skills.repos_audit import common

NONE_BEHIND = 0

SYNCED = "SYNCED"
UP_TO_DATE = "UP-TO-DATE"
SKIPPED = "SKIPPED"
CURRENT = (SYNCED, UP_TO_DATE)

STATE = "state"
REASON = "reason"
BRANCH = "branch"
DEFAULT = "default"
HEAD = "head"
BEHIND = "behind"
DIRTY = "dirty"
AT = "at"

ORIGIN_PREFIX = "origin/"
SYMREF_PREFIX = "ref: refs/heads/"
SYMREF_SUFFIX = "\tHEAD"
FETCH = ("fetch", "--prune", "--quiet", "origin")
LS_REMOTE = ("ls-remote", "--symref", "origin", "HEAD")
HEAD_COMMIT = ("rev-parse", "HEAD")
BRANCH_NAME = ("rev-parse", "--abbrev-ref", "HEAD")
REV_LIST = ("rev-list", "--left-right", "--count")
STATUS = ("status", "--porcelain")
MERGE = ("merge", "--ff-only", "--quiet")
AHEAD_OF = "HEAD..."
STATUS_PATH_COLUMN = 3
ERROR_LIMIT = 300

FETCH_FAILED = "fetch failed: {error}"
NO_DEFAULT = "origin has no default branch (an empty remote, or HEAD unset)"
OTHER_BRANCH = "checked out on {branch}, not origin's default {default}"
NO_COMPARE = "cannot compare with origin/{default}: {error}"
LOCAL_COMMITS = "{ahead} local commit(s) not on origin/{default}"
DIRTY_BEHIND = "{dirty} uncommitted change(s) on a checkout {behind} commit(s) behind origin/{default}"
FF_FAILED = "fast-forward failed: {error}"
RECORDED = "{name}: {state}"
NO_ERROR_OUTPUT = "git printed no error"
REASON_NOTE = " ({reason})"
SYNCED_NOTE = " ({behind} commit(s))"
NO_MANIFEST = "no manifest.json in {run}"

RUN = "--run"
REPO = "--repo"
FAILED_EXIT = 1
REFUSED_EXIT = 2


def origin_default(audit: common.Audit, path: str) -> str | None:
    code, out, _ = common.git(audit, path, *LS_REMOTE)
    if code != exit_codes.SUCCEEDED or out is None:
        return None
    for line in out.splitlines():
        if line.startswith(SYMREF_PREFIX) and line.endswith(SYMREF_SUFFIX):
            return line[len(SYMREF_PREFIX) : -len(SYMREF_SUFFIX)]
    return None


def head(audit: common.Audit, path: str) -> str | None:
    code, out, _ = common.git(audit, path, *HEAD_COMMIT)
    return out.strip() if code == exit_codes.SUCCEEDED and out is not None else None


def cut(error: str | None) -> str:
    return error.strip()[:ERROR_LIMIT] if error else NO_ERROR_OUTPUT


def sync(audit: common.Audit, path: str) -> dict[str, Any]:
    result: dict[str, Any] = {
        STATE: SKIPPED,
        REASON: None,
        BRANCH: None,
        DEFAULT: None,
        HEAD: head(audit, path),
        BEHIND: NONE_BEHIND,
        DIRTY: [],
        AT: common.stamp(audit),
    }
    code, _, err = common.git(audit, path, *FETCH)
    if code != exit_codes.SUCCEEDED:
        result[REASON] = FETCH_FAILED.format(error=cut(err))
        return result
    default = origin_default(audit, path)
    result[DEFAULT] = default
    if not default:
        result[REASON] = NO_DEFAULT
        return result
    _, branch, _ = common.git(audit, path, *BRANCH_NAME)
    result[BRANCH] = branch.strip() if branch is not None else None
    if result[BRANCH] != default:
        result[REASON] = OTHER_BRANCH.format(branch=result[BRANCH], default=default)
        return result
    code, counts, err = common.git(audit, path, *REV_LIST, AHEAD_OF + ORIGIN_PREFIX + default)
    if code != exit_codes.SUCCEEDED or counts is None:
        result[REASON] = NO_COMPARE.format(default=default, error=cut(err))
        return result
    ahead, behind = (int(value) for value in counts.split())
    if ahead:
        result[REASON] = LOCAL_COMMITS.format(ahead=ahead, default=default)
        return result
    _, status, _ = common.git(audit, path, *STATUS)
    listed = status.splitlines() if status is not None else []
    result[DIRTY] = [line[STATUS_PATH_COLUMN:] for line in listed if line.strip()]
    if result[DIRTY] and behind:
        result[REASON] = DIRTY_BEHIND.format(dirty=len(result[DIRTY]), behind=behind, default=default)
        return result
    if behind:
        code, _, err = common.git(audit, path, *MERGE, ORIGIN_PREFIX + default)
        if code != exit_codes.SUCCEEDED:
            result[REASON] = FF_FAILED.format(error=cut(err))
            return result
        result.update({STATE: SYNCED, BEHIND: behind, HEAD: head(audit, path)})
        return result
    result[STATE] = UP_TO_DATE
    return result


def sync_note(outcome: dict[str, Any]) -> str | None:
    if outcome[REASON]:
        return REASON_NOTE.format(reason=outcome[REASON])
    return SYNCED_NOTE.format(behind=outcome[BEHIND]) if outcome[STATE] == SYNCED else None


def record(audit: common.Audit, run: str, name: str, path: str) -> tuple[dict[str, Any], str]:
    outcome = sync(audit, path)
    common.save_json(os.path.join(common.repo_dir(run, name, audit.files), common.SYNC_JSON), outcome, audit.files)
    line, note = RECORDED.format(name=name, state=outcome[STATE]), sync_note(outcome)
    return outcome, line + note if note is not None else line


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(RUN, required=True)
    found.add_argument(REPO, action=argparse_words.APPEND, default=[])
    return found


def run(options: argparse.Namespace, audit: common.Audit) -> tuple[int, list[str]]:
    manifest = common.load_json(os.path.join(options.run, common.MANIFEST_JSON), audit.files)
    if not manifest:
        return FAILED_EXIT, [NO_MANIFEST.format(run=options.run)]
    lines: list[str] = []
    failed = False
    try:
        for row in manifest[common.ROWS_KEY]:
            name = row[common.NAME_KEY]
            if row.get(common.MODE_KEY) == common.EXCLUDED or (options.repo and name not in options.repo):
                continue
            outcome, line = record(audit, options.run, name, row[common.PATH_KEY])
            lines.append(line)
            failed = failed or outcome[STATE] not in CURRENT
    except ValueError as refusal:
        return REFUSED_EXIT, [*lines, str(refusal)]
    return (FAILED_EXIT if failed else exit_codes.SUCCEEDED), lines
