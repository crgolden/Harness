import argparse
import json
import os
from dataclasses import dataclass
from typing import Any, Protocol

from harness.ports import FolderChecks, GitCalls, PathChecks, RealPaths
from harness.shared import exit_codes, plain_words, session_home, text_lines

SCOPE_FIELD = 0
KEY_FIELD = 2

GITHUB_SECRET = "github-secret"
GITHUB_VAR = "github-var"
APPSETTING = "appsetting"
KEYVAULT = "keyvault"
REPO_FILE = "repo-file"
LOCAL_SECRET_FILE = "local-secret-file"
CULLABLE_SCOPES = (GITHUB_SECRET, GITHUB_VAR, APPSETTING, KEYVAULT)
SCOPES = (*CULLABLE_SCOPES, REPO_FILE, LOCAL_SECRET_FILE)

LOCAL_SECRET_NAMES = ("local.settings.json", "secrets.json")
ENV_FILE = ".env"
USER_SECRETS_FOLDER = "usersecrets"
KEY_SEPARATOR = ":"
BACKSLASH = "\\"
SLASH = "/"
TAB = "\t"
COMMENT = "#"
FIELDS = 3

CHECK_IGNORE = ("check-ignore", "-q")
LS_FILES = ("ls-files", "--error-unmatch")

BLOCK = "BLOCK"
ALLOW = "ALLOW"
UNRESOLVED = "UNRESOLVED"
NO_RULE = "-"
RULE_NULL_PLACEHOLDER = "1"
RULE_LOCAL_SECRET = "2"
RULE_USER_SECRETS = "4"
RULE_SCOPE = "scope"

UNKNOWN_SCOPE = "unrecognized scope '{scope}'"
CULLABLE = "cullable source, no in-repo role"
USER_SECRETS = "under a User Secrets path; no history to restore from"
LOCAL_SECRET = "local secret store; deletion is unrecoverable"
FILE_NOT_FOUND = "file not found: {path}"
NO_GIT_ROOT = "no git repository above {path}"
CHECK_IGNORE_FAILED = "git check-ignore did not run"
GITIGNORED = "gitignored; invisible to git status, no checkout to restore"
LS_FILES_FAILED = "git ls-files did not run"
UNTRACKED = "untracked; deletion could not be reverted from git"
UNPARSABLE_LEAD = "could not parse: "
UNPARSABLE = UNPARSABLE_LEAD + "{error}"
KEY_ABSENT = "key '{key}' is not present in the file"
NULL_PLACEHOLDER = "null-valued key in a tracked repo file; it is the documentation"
CONCRETE = "concrete value, not a placeholder"

RULE_LABEL = "rule {rule}"
VERDICT_LINE = "{status:<10} {rule:<7} {scope:<{width}}  {target}  [{key}]"
REASON_LINE = "{gap:<10} {gap:<7} {reason}"
MALFORMED = "{status:<10} {rule:<7} line {number} is not scope<TAB>target<TAB>key: {line!r}"
SCOPE_WIDTH = 10
SUMMARY = "{blocked} blocked, {unresolved} unresolved, {allowed} allowed, {rows} rows"
GUARD_BROKEN = (
    "GUARD BROKEN: expected {expected} blocked rows, got {blocked}. Every BLOCK row in the fixture is a deletion that "
    "had to be undone; if one of them now passes, the guard is wrong, not the fixture."
)
NO_PLAN = "no such plan: {path}"

BLOCKED_EXIT = 1
UNRESOLVED_EXIT = 2
BROKEN_EXIT = 3

PLAN = "plan"
REPO_ROOT = "--repo-root"
EXPECT_BLOCKED = "--expect-blocked"
CURRENT_FOLDER = "."

type Row = tuple[str, ...]


class DeletionFiles(PathChecks, FolderChecks, RealPaths, Protocol):
    def read_text(self, path: str) -> str: ...


@dataclass(frozen=True)
class Verdict:
    row: Row
    status: str
    rule: str
    reason: str


def is_local_secret_path(path: str) -> bool:
    name = os.path.basename(path).lower()
    return name in LOCAL_SECRET_NAMES or name == ENV_FILE or name.startswith(ENV_FILE + ".")


def is_user_secrets_path(path: str) -> bool:
    return USER_SECRETS_FOLDER in [part.lower() for part in os.path.normpath(path).split(os.sep)]


def same_path(left: str, right: str) -> bool:
    return os.path.normcase(os.path.normpath(left)) == os.path.normcase(os.path.normpath(right))


def find_git_root(path: str, ceiling: str, files: DeletionFiles) -> str | None:
    current = path if files.is_dir(path) else os.path.dirname(path)
    ceiling = files.real_path(ceiling)
    while True:
        if files.exists(os.path.join(current, session_home.DOT_GIT)):
            return current
        parent = os.path.dirname(current)
        if same_path(current, ceiling) or same_path(parent, current):
            return None
        current = parent


def lookup(document: Any, key: str) -> tuple[bool, Any]:
    node = document
    for segment in key.split(KEY_SEPARATOR):
        if not isinstance(node, dict) or segment not in node:
            return False, None
        node = node[segment]
    return True, node


def tracked_verdict(row: Row, path: str, git_root: str, git: GitCalls) -> Verdict | None:
    relative = os.path.relpath(path, git_root).replace(BACKSLASH, SLASH)
    ignored = git.git(git_root, *CHECK_IGNORE, relative).returncode
    if ignored is None:
        return Verdict(row, UNRESOLVED, NO_RULE, CHECK_IGNORE_FAILED)
    if ignored == exit_codes.SUCCEEDED:
        return Verdict(row, BLOCK, RULE_LOCAL_SECRET, GITIGNORED)
    tracked = git.git(git_root, *LS_FILES, relative).returncode
    if tracked is None:
        return Verdict(row, UNRESOLVED, NO_RULE, LS_FILES_FAILED)
    if tracked != exit_codes.SUCCEEDED:
        return Verdict(row, UNRESOLVED, NO_RULE, UNTRACKED)
    return None


def value_verdict(row: Row, path: str, files: DeletionFiles) -> Verdict:
    key = row[KEY_FIELD]
    try:
        document = json.loads(files.read_text(path).removeprefix(plain_words.BYTE_ORDER_MARK))
    except (OSError, ValueError) as error:
        return Verdict(row, UNRESOLVED, NO_RULE, UNPARSABLE.format(error=error))
    found, value = lookup(document, key)
    if not found:
        return Verdict(row, UNRESOLVED, NO_RULE, KEY_ABSENT.format(key=key))
    if value is None:
        return Verdict(row, BLOCK, RULE_NULL_PLACEHOLDER, NULL_PLACEHOLDER)
    return Verdict(row, ALLOW, NO_RULE, CONCRETE)


def classify(row: Row, repo_root: str, files: DeletionFiles, git: GitCalls) -> Verdict:
    scope, target, _ = row
    if scope not in SCOPES:
        return Verdict(row, UNRESOLVED, RULE_SCOPE, UNKNOWN_SCOPE.format(scope=scope))
    if scope in CULLABLE_SCOPES:
        return Verdict(row, ALLOW, NO_RULE, CULLABLE)
    path = target if os.path.isabs(target) else os.path.join(repo_root, target)
    if is_user_secrets_path(path):
        return Verdict(row, BLOCK, RULE_USER_SECRETS, USER_SECRETS)
    if scope == LOCAL_SECRET_FILE or is_local_secret_path(path):
        return Verdict(row, BLOCK, RULE_LOCAL_SECRET, LOCAL_SECRET)
    if not files.exists(path):
        return Verdict(row, UNRESOLVED, NO_RULE, FILE_NOT_FOUND.format(path=path))
    git_root = find_git_root(path, repo_root, files)
    if git_root is None:
        return Verdict(row, UNRESOLVED, NO_RULE, NO_GIT_ROOT.format(path=path))
    return tracked_verdict(row, path, git_root, git) or value_verdict(row, path, files)


def read_plan(text: str) -> tuple[list[Row], list[tuple[int, str]]]:
    rows: list[Row] = []
    malformed: list[tuple[int, str]] = []
    for number, line in enumerate(text.splitlines(), text_lines.FIRST_LINE):
        stripped = line.strip()
        if not stripped or stripped.startswith(COMMENT):
            continue
        fields = line.split(TAB)
        if len(fields) != FIELDS:
            malformed.append((number, line))
            continue
        rows.append(tuple(field.strip() for field in fields))
    return rows, malformed


def report_lines(verdicts: list[Verdict], malformed: list[tuple[int, str]]) -> list[str]:
    width = max((len(verdict.row[SCOPE_FIELD]) for verdict in verdicts), default=SCOPE_WIDTH)
    found: list[str] = []
    for verdict in verdicts:
        scope, target, key = verdict.row
        rule = RULE_LABEL.format(rule=verdict.rule) if verdict.rule != NO_RULE else NO_RULE
        found += [
            VERDICT_LINE.format(status=verdict.status, rule=rule, scope=scope, width=width, target=target, key=key),
            REASON_LINE.format(gap=plain_words.SPACE, reason=verdict.reason),
        ]
    found += [MALFORMED.format(status=UNRESOLVED, rule=NO_RULE, number=number, line=line) for number, line in malformed]
    return found


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(PLAN)
    found.add_argument(REPO_ROOT, default=CURRENT_FOLDER)
    found.add_argument(EXPECT_BLOCKED, type=int)
    return found


def run(options: argparse.Namespace, files: DeletionFiles, git: GitCalls) -> tuple[int, list[str]]:
    if not files.exists(options.plan):
        return BROKEN_EXIT, [NO_PLAN.format(path=options.plan)]
    rows, malformed = read_plan(files.read_text(options.plan))
    verdicts = [classify(row, options.repo_root, files, git) for row in rows]
    blocked = [verdict for verdict in verdicts if verdict.status == BLOCK]
    unresolved = [verdict for verdict in verdicts if verdict.status == UNRESOLVED]
    allowed = [verdict for verdict in verdicts if verdict.status == ALLOW]
    summary = SUMMARY.format(
        blocked=len(blocked),
        unresolved=len(unresolved) + len(malformed),
        allowed=len(allowed),
        rows=len(verdicts) + len(malformed),
    )
    report = report_lines(verdicts, malformed)
    if options.expect_blocked is not None and len(blocked) != options.expect_blocked:
        guard = GUARD_BROKEN.format(expected=options.expect_blocked, blocked=len(blocked))
        return BROKEN_EXIT, text_lines.paragraphs(report, [summary, guard])
    paragraphs = text_lines.paragraphs(report, [summary])
    if blocked:
        return BLOCKED_EXIT, paragraphs
    if unresolved or malformed:
        return UNRESOLVED_EXIT, paragraphs
    return exit_codes.SUCCEEDED, paragraphs
