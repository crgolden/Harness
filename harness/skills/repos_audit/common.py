import json
import os
import re
import time
from collections.abc import Callable, Collection
from dataclasses import dataclass
from typing import Any, Protocol

from harness.ports import FileChecks, FolderListing, RealPaths, ReplacedFiles, ReportedGit, ReportedRuns
from harness.shared import allowed_paths, exit_codes, plain_words, run_output, text_lines, workspace_names
from harness.skills.repos_audit.findings_ledger import FindingFiles

ALL_BUT_LAST = -1
WORD_START = r"(?<![\w-])(?:"
WORD_END = r")(?![\w-])"

GIT_NEVER_STARTED = -1
NUL = "\0"
NUL_BYTE = b"\0"
SLASH = "/"
JSON_INDENT = 2
BINARY_PROBE_BYTES = 8192

REPOS = "repos"
REPOS_AUDIT = "repos-audit"
MANIFEST_JSON = "manifest.json"
SYNC_JSON = "sync.json"
DEFINITIVE = "definitive"
ADVISORY = "advisory"
MISSING_DOC = "missing-doc"

ROWS_KEY = "repos"
NAME_KEY = "name"
PATH_KEY = "path"
MODE_KEY = "mode"
WORKSPACE_KEY = "workspace"
PUBLIC = "public"
ISOLATION = "isolation"
EXCLUDED = "excluded"
DOCS_KEY = "docs"
UNSYNCED_KEY = "unsynced"

QUOTE_PATH = ("-c", "core.quotePath=false")
LS_FILES = ("ls-files", "-z", "--cached", "--others", "--exclude-standard")
GIT_FAILED = "git {command} failed in {path}: {error}"

VENDORED_PARTS = {
    workspace_names.NODE_MODULES,
    workspace_names.BIN_FOLDER,
    workspace_names.OBJ_FOLDER,
    workspace_names.DIST_FOLDER,
    "vendor",
    workspace_names.PACKAGES_FOLDER,
    workspace_names.ANGULAR_CACHE,
    workspace_names.COVERAGE_OUTPUT,
    workspace_names.TEST_RESULTS,
}
VENDORED_PREFIXES = ("wwwroot/lib/",)
TEXT_LIMIT_BYTES = 2_000_000
STAMP = "%Y-%m-%dT%H:%M:%SZ"


class RepoFiles(ReplacedFiles, FindingFiles, FolderListing, FileChecks, RealPaths, Protocol):
    def entry_exists(self, path: str) -> bool: ...

    def size(self, path: str) -> int: ...

    def read_bytes(self, path: str) -> bytes: ...

    def write_bytes(self, path: str, data: bytes) -> None: ...


@dataclass(frozen=True)
class Audit:
    files: RepoFiles
    git: ReportedGit
    runs: ReportedRuns
    clock: Callable[[], time.struct_time]
    scratch: str


def stamp(audit: Audit) -> str:
    return time.strftime(STAMP, audit.clock())


def git(audit: Audit, path: str, *arguments: str, check: bool = False) -> tuple[int, str | None, str | None]:
    done = audit.git.git(path, *QUOTE_PATH, *arguments)
    if check and done.returncode != exit_codes.SUCCEEDED:
        error = run_output.stripped_error(done)
        raise RuntimeError(GIT_FAILED.format(command=plain_words.SPACE.join(arguments), path=path, error=error))
    return (GIT_NEVER_STARTED if done.returncode is None else done.returncode), done.stdout, done.stderr


def tracked_files(audit: Audit, path: str) -> list[str]:
    _, out, _ = git(audit, path, *LS_FILES, check=True)
    names = set(out.split(NUL)) if out is not None else set()
    return sorted(name for name in names if name and audit.files.entry_exists(os.path.join(path, name)))


def vendored(rel: str) -> bool:
    parts = rel.split(SLASH)
    return (
        any(part in VENDORED_PARTS for part in parts[:ALL_BUT_LAST])
        or rel.startswith(VENDORED_PREFIXES)
        or any((SLASH + prefix) in (SLASH + rel) for prefix in VENDORED_PREFIXES)
    )


def decoded(raw: bytes) -> str | None:
    if NUL_BYTE in raw[:BINARY_PROBE_BYTES]:
        return None
    return raw.decode(text_lines.UTF8, errors=text_lines.REPLACE)


def read_text(path: str, files: RepoFiles) -> str | None:
    try:
        if files.size(path) > TEXT_LIMIT_BYTES:
            return None
        raw = files.read_bytes(path)
    except OSError:
        return None
    return decoded(raw)


def is_markdown(rel: str) -> bool:
    return rel.lower().endswith(workspace_names.MARKDOWN_SUFFIX)


def load_json(path: str, files: RepoFiles, default: Any = None) -> Any:
    try:
        return json.loads(files.read_text(path).removeprefix(plain_words.BYTE_ORDER_MARK))
    except OSError, ValueError:
        return default


def save_json(path: str, data: Any, files: RepoFiles) -> None:
    files.make_dirs(os.path.dirname(path))
    files.write_bytes(path, (json.dumps(data, indent=JSON_INDENT) + text_lines.LINE_END).encode(text_lines.UTF8))


def repo_dir(run: str, repo: str, files: RepoFiles) -> str:
    repos = os.path.join(run, REPOS)
    return allowed_paths.confined_in(os.path.join(repos, repo), [repos], files)


def word_pattern(words: Collection[str]) -> re.Pattern[str] | None:
    return (
        re.compile(WORD_START + "|".join(re.escape(word) for word in sorted(words, key=len, reverse=True)) + WORD_END)
        if words
        else None
    )
