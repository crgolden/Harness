import json
import os
import re
from collections.abc import Callable, Iterable, Sequence
from typing import Protocol

from harness.ports import ErrorRecorder, FolderChecks, GitCalls, PathChecks, Ran
from harness.shared import (
    checkout_status,
    deferred_pattern,
    exit_codes,
    git_args,
    plain_words,
    session_home,
    sha256_digest,
    side_by_side,
    text_lines,
)

HEADER_LINE_END = 1
HEADER_FIELDS = 3
TYPE_FIELD = 1
SIZE_FIELD = 2
ONE_PART = 1
ONE_OWNER = 1

RE_FENCE_BODY = deferred_pattern.deferred(
    r"^\s*" + re.escape(plain_words.FENCE) + r"[^\n]*\n(.*?)^\s*" + re.escape(plain_words.FENCE),
    re.MULTILINE | re.DOTALL,
)
FILES_LABELS = ("files", "file", "touches", "covers")
LABEL_MARK = ":"
BULLETS = ("-", "*")
LIST_COMMA = ","
CODE_MARK = "`"
UNGATED_MARK = "UNGATED:"
SLASH = "/"
BACKSLASH = "\\"
PATH_EDGES = "." + SLASH
RENAME_ARROW = " -> "
PATH_QUOTE = '"'
BULLET_CLASS = "[" + "".join(re.escape(bullet) for bullet in BULLETS) + "]"
RE_PATH_TOKEN = deferred_pattern.deferred(r"^`?(?:[\w.@~+-]+[\\/])*[\w.@~+-]+`?,?$")
RE_PATH_SHAPED = deferred_pattern.deferred(r"[\\/]|\.\w{1,8}`?,?$|^`?\.\w+`?,?$")
RE_FILES_LABEL = deferred_pattern.deferred(
    r"^\s*(?:"
    + BULLET_CLASS
    + r"\s*)?(?:"
    + "|".join(re.escape(label) for label in FILES_LABELS)
    + r")\s*"
    + re.escape(LABEL_MARK)
    + r"\s*",
    re.IGNORECASE,
)
RE_BULLET = deferred_pattern.deferred("^" + BULLET_CLASS + r"\s+")
RE_LIST_SPLIT = deferred_pattern.deferred(r"[\s" + re.escape(LIST_COMMA) + "]+")

LANDED_HISTORY_DEPTH = 50
REPOS = "repos"
PATHS = "paths"
REPOS_SUFFIX = ".repos.json"
WRITTEN_SUFFIX = ".written.json"
STATUS = ("status", "--porcelain", "--untracked-files=all")
BATCH = ("cat-file", "--batch")
BLOB = b"blob"
HEAD_OBJECT = "HEAD:{path}"
STATUS_DID_NOT_START = "git status did not start in {checkout}"
BATCH_DID_NOT_START = "git cat-file --batch did not start in {checkout}"
BATCH_FAILED = "git cat-file --batch exited {code}: {stderr}"

type SessionPaths = dict[str, set[str] | None]
type RepoPaths = dict[str, list[str]]


class CommitFiles(FolderChecks, PathChecks, Protocol):
    def read_text(self, path: str) -> str: ...

    def write_text(self, path: str, text: str) -> None: ...

    def read_bytes(self, path: str) -> bytes: ...

    def born_at(self, path: str) -> float: ...


def written_since(record_path: str, *, files: CommitFiles) -> float | None:
    try:
        return files.born_at(record_path)
    except OSError:
        return None


class ByteRan(Protocol):
    @property
    def returncode(self) -> int | None: ...

    @property
    def stdout(self) -> bytes | None: ...

    @property
    def stderr(self) -> str | None: ...


class CommitGit(GitCalls, Protocol):
    def git_bytes(self, checkout: str, arguments: Sequence[str], input_bytes: bytes) -> ByteRan: ...


def repo_relative(path: str, workspace: str, *, files: FolderChecks, record: ErrorRecorder) -> tuple[str, str] | None:
    try:
        full = os.path.abspath(path)
        base = os.path.abspath(workspace)
        prefix = base + os.sep
        if not full.lower().startswith(prefix.lower()):
            return None
        repo, *rest = full[len(prefix) :].split(os.sep)
        if not rest or not repo:
            return None
        if not files.is_dir(os.path.join(base, repo, session_home.DOT_GIT)):
            return None
        return repo, SLASH.join(rest)
    except Exception as hook_error:
        record(hook_error)
        return None


def porcelain_paths(output: str | None) -> list[str]:
    paths = []
    for line in output.splitlines() if output is not None else []:
        if len(line) <= git_args.STATUS_PATH_START:
            continue
        entry = line[git_args.STATUS_PATH_START :].strip()
        if RENAME_ARROW in entry:
            entry = plain_words.after(entry, RENAME_ARROW)
        if len(entry) > len(PATH_QUOTE) and entry.startswith(PATH_QUOTE) and entry.endswith(PATH_QUOTE):
            entry = entry[len(PATH_QUOTE) : -len(PATH_QUOTE)]
        entry = entry.replace(BACKSLASH, SLASH).rstrip(SLASH)
        if entry:
            paths.append(entry)
    return paths


def dirty_paths(names: Iterable[str], workspace: str, *, git: GitCalls, record: ErrorRecorder) -> RepoPaths:
    names = sorted({n for n in names if n.strip()})
    if not names:
        return {}

    def check(name: str) -> tuple[str, list[str] | None]:
        checkout = os.path.join(workspace, name)
        try:
            out: Ran = checkout_status.read(checkout, lambda asked: git.git(asked, *checkout_status.ARGUMENTS))
            if out.returncode is None:
                raise OSError(STATUS_DID_NOT_START.format(checkout=checkout))
            paths = checkout_status.changed_paths(out)
            return name, None if paths is None else [path.rstrip(SLASH) for path in paths]
        except Exception as hook_error:
            record(hook_error)
            return name, None

    try:
        return {name: paths for name, paths in side_by_side.answers(check, names) if paths is not None}
    except Exception as hook_error:
        record(hook_error)
        return {}


def read_record(path: str, files: CommitFiles) -> object:
    if not files.exists(path):
        return None
    return json.loads(files.read_text(path).removeprefix(plain_words.BYTE_ORDER_MARK))


def remember_edited_paths(
    state_root: str, safe_id: str, touched: dict[str, set[str]], *, files: CommitFiles, record: ErrorRecorder
) -> SessionPaths:
    path = os.path.join(state_root, safe_id + REPOS_SUFFIX)
    repos: set[str] = set()
    paths: dict[str, set[str]] = {}
    try:
        stored = read_record(path, files)
        if isinstance(stored, dict):
            repos = set(stored.get(REPOS, []))
            paths = {r: set(v) for r, v in (stored.get(PATHS) or {}).items() if isinstance(v, list)}
    except Exception as hook_error:
        record(hook_error)
        repos, paths = set(), {}
    before = (set(repos), {r: set(v) for r, v in paths.items()})
    for repo, edited in touched.items():
        repos.add(repo)
        paths.setdefault(repo, set()).update(edited)
    if (repos, paths) != before:
        try:
            files.write_text(
                path,
                json.dumps(
                    {REPOS: sorted(repos), PATHS: {r: sorted(v) for r, v in paths.items()}}, separators=(",", ":")
                ),
            )
        except Exception as hook_error:
            record(hook_error)
    return {repo: paths.get(repo) for repo in repos}


def content_digest(data: bytes) -> str:
    return sha256_digest.hex_of(data.replace(b"\r\n", b"\n"))


def remember_written_digests(
    state_root: str,
    safe_id: str,
    digests: dict[str, dict[str, str | None]],
    *,
    files: CommitFiles,
    record: ErrorRecorder,
) -> dict[str, dict[str, str]]:
    path = os.path.join(state_root, safe_id + WRITTEN_SUFFIX)
    written: dict[str, dict[str, str]] = {}
    try:
        stored = read_record(path, files)
        if isinstance(stored, dict):
            written = {r: dict(v) for r, v in stored.items() if isinstance(v, dict)}
    except Exception as hook_error:
        record(hook_error)
        written = {}
    if digests:
        for repo, held in digests.items():
            entry = written.setdefault(repo, {})
            for rel, digest in held.items():
                if digest:
                    entry[rel] = digest
                else:
                    entry.pop(rel, None)
        try:
            files.write_text(path, json.dumps(written, separators=(",", ":")))
        except Exception as hook_error:
            record(hook_error)
    return written


type Landings = dict[str, list[tuple[str | None, str]]]
type LandingsRead = Callable[[str, list[str]], Landings]


class KeptLandings(Protocol):
    def __call__(self, checkout: str, name: str, asked: Sequence[str], read: LandingsRead) -> Landings: ...


KEPT_WRITES = "landed-writes"
KEPT_SINCE = KEPT_WRITES + "-{since}"


def kept_name(since: float | None) -> str:
    return KEPT_WRITES if since is None else KEPT_SINCE.format(since=int(since))


def superseded_after_landing(
    repo_path: str,
    digests: dict[str, str],
    since: float | None,
    *,
    files: CommitFiles,
    git: CommitGit,
    record: ErrorRecorder,
    kept: KeptLandings,
) -> set[str]:
    return set(landed_times(repo_path, digests, since, files=files, git=git, record=record, kept=kept))


def landed_times(
    repo_path: str,
    digests: dict[str, str],
    since: float | None,
    *,
    files: CommitFiles,
    git: CommitGit,
    record: ErrorRecorder,
    kept: KeptLandings,
) -> dict[str, str]:
    changed: list[str] = []
    for rel in sorted(digests):
        try:
            if content_digest(files.read_bytes(os.path.join(repo_path, *rel.split(SLASH)))) != digests[rel]:
                changed.append(rel)
        except Exception as hook_error:
            record(hook_error)
    if not changed:
        return {}

    def read(revision: str, rels: list[str]) -> Landings:
        return landings(repo_path, rels, since, revision, git)

    try:
        history = kept(repo_path, kept_name(since), changed, read)
    except Exception as hook_error:
        record(hook_error)
        return {}
    return {
        rel: picks_newest(history[rel])
        for rel in changed
        if digests[rel] in {digest for digest, _ in history.get(rel, [])}
    }


def landings(repo_path: str, rels: Sequence[str], since: float | None, revision: str, git: CommitGit) -> Landings:
    history = history_records(repo_path, rels, since, git, revision)
    objects = sorted({blob for records in history.values() for blob, _ in records})
    contents = batch_contents(repo_path, objects, git) if objects else []
    held = {blob: content_digest(body) for blob, body in zip(objects, contents, strict=True) if body is not None}
    return {rel: [(held.get(blob), committed) for blob, committed in records] for rel, records in history.items()}


def picks_newest(records: Sequence[tuple[str | None, str]]) -> str:
    _, committed = next(iter(records))
    return committed


class BatchFailed(Exception): ...


PATH_SEPARATOR = "\0"
RAW_LINE = ":"
RAW_FIELDS = 4
RAW_BLOB_FIELD = 3


COMMIT_TIME_MARK = "@"
HISTORY = ("log", "--format=" + COMMIT_TIME_MARK + "%cI", "--raw", "--no-abbrev", "--no-renames", "-z")
PATHSPEC_END = "--"
LANDED_SINCE_MARGIN_SECONDS = 86400


def history_command(rels: Sequence[str], since: float | None, revision: str = git_args.HEAD) -> tuple[str, ...]:
    bound = () if since is None else (git_args.SINCE_EPOCH.format(int(since) - LANDED_SINCE_MARGIN_SECONDS),)
    return (*HISTORY, *bound, revision, PATHSPEC_END, *rels)


def history_records(
    repo_path: str, rels: Sequence[str], since: float | None, git: GitCalls, revision: str = git_args.HEAD
) -> dict[str, list[tuple[str, str]]]:
    log = git.git(repo_path, *history_command(rels, since, revision))
    if log.returncode != exit_codes.SUCCEEDED or log.stdout is None:
        return {}
    found: dict[str, list[tuple[str, str]]] = {rel: [] for rel in rels}
    tokens = iter(token.lstrip(text_lines.LINE_END) for token in log.stdout.split(PATH_SEPARATOR))
    committed: str | None = None
    for token in tokens:
        if token.startswith(COMMIT_TIME_MARK):
            committed = token.removeprefix(COMMIT_TIME_MARK)
            continue
        if not token.startswith(RAW_LINE):
            continue
        path = next(tokens, None)
        kept = found.get(path) if path is not None else None
        fields = token.split()
        if committed is not None and len(fields) > RAW_FIELDS and kept is not None and len(kept) < LANDED_HISTORY_DEPTH:
            kept.append((fields[RAW_BLOB_FIELD], committed))
    return found


def batch_contents(repo_path: str, objects: list[str], git: CommitGit) -> list[bytes | None]:
    out = git.git_bytes(repo_path, list(BATCH), "".join(name + "\n" for name in objects).encode())
    if out.returncode is None or out.stdout is None:
        raise OSError(BATCH_DID_NOT_START.format(checkout=repo_path))
    if out.returncode != exit_codes.SUCCEEDED:
        raise BatchFailed(
            BATCH_FAILED.format(code=out.returncode, stderr=out.stderr.strip() if out.stderr is not None else None)
        )
    data, position = out.stdout, text_lines.FILE_START
    contents: list[bytes | None] = []
    for _ in objects:
        end = data.index(b"\n", position)
        header = data[position:end].split()
        position = end + HEADER_LINE_END
        if len(header) != HEADER_FIELDS or header[TYPE_FIELD] != BLOB:
            contents.append(None)
            continue
        size = int(header[SIZE_FIELD])
        contents.append(data[position : position + size])
        position += size + HEADER_LINE_END
    return contents


def landed_in_head(repo_path: str, digests: dict[str, str], *, git: CommitGit, record: ErrorRecorder) -> set[str]:
    rels = sorted(digests)
    if not rels:
        return set()
    try:
        contents = batch_contents(repo_path, [HEAD_OBJECT.format(path=r) for r in rels], git)
    except BatchFailed:
        return set()
    except Exception as hook_error:
        record(hook_error)
        return set()
    return {
        rel
        for rel, content in zip(rels, contents, strict=True)
        if content is not None and content_digest(content) == digests[rel]
    }


def same_file(a: str, b: str) -> bool:
    pa = [p for p in a.replace(BACKSLASH, SLASH).lower().strip(PATH_EDGES).split(SLASH) if p]
    pb = [p for p in b.replace(BACKSLASH, SLASH).lower().strip(PATH_EDGES).split(SLASH) if p]
    if not pa or not pb:
        return False
    short, long_ = (pa, pb) if len(pa) <= len(pb) else (pb, pa)
    return long_[-len(short) :] == short


def block_file_lines(text: str) -> list[str]:
    tokens: list[str] = []
    for body in RE_FENCE_BODY.findall(text):
        for line in body.split(text_lines.LINE_END):
            candidate = RE_BULLET.sub("", RE_FILES_LABEL.sub("", line.strip()))
            if not candidate:
                continue
            parts = [p for p in RE_LIST_SPLIT.split(candidate) if p]
            if all(RE_PATH_TOKEN.match(p) and RE_PATH_SHAPED.search(p) for p in parts):
                tokens.extend(p.strip(CODE_MARK + LIST_COMMA) for p in parts)
    return tokens


def block_subjects(text: str) -> list[str]:
    subjects = []
    for body in RE_FENCE_BODY.findall(text):
        lines = [line.strip() for line in body.split(text_lines.LINE_END) if line.strip()]
        if lines and next(iter(lines)).startswith(UNGATED_MARK):
            _, *lines = lines
        if lines:
            subjects.append(next(iter(lines)))
    return subjects


def has_commit_block(text: str) -> bool:
    return bool(block_subjects(text))


def resolve_named(named: Iterable[str], known: dict[str, set[str]]) -> tuple[RepoPaths, RepoPaths]:
    by_lower = {repo.lower(): repo for repo in known}
    claimed: dict[str, list[str]] = {repo: [] for repo in known}
    ambiguous: dict[str, list[str]] = {}
    for token in named:
        parts = [p for p in token.replace(BACKSLASH, SLASH).split(SLASH) if p]
        if len(parts) > ONE_PART and next(iter(parts)).lower() in by_lower:
            claimed[by_lower[next(iter(parts)).lower()]].append(token)
            continue
        owners = sorted(repo for repo, paths in known.items() if any(same_file(p, token) for p in paths))
        if len(owners) == ONE_OWNER:
            claimed[next(iter(owners))].append(token)
        elif owners:
            ambiguous[token] = owners
    return claimed, ambiguous


def owed_files(session_paths: SessionPaths, dirty: RepoPaths, landed: dict[str, set[str]]) -> RepoPaths:
    owed: RepoPaths = {}
    for repo, present in dirty.items():
        remembered = session_paths.get(repo)
        if remembered is None:
            files = sorted(present)
        else:
            done = landed.get(repo, ())
            files = sorted(
                p
                for p in present
                if any(same_file(p, s) for s in remembered) and not any(same_file(p, d) for d in done)
            )
        if files:
            owed[repo] = files
    return owed


def stale_listed(session_paths: SessionPaths, dirty: RepoPaths, claimed: RepoPaths) -> RepoPaths:
    stale: RepoPaths = {}
    for repo, present in dirty.items():
        remembered = session_paths.get(repo)
        if not remembered:
            continue
        gone = [s for s in sorted(remembered) if not any(same_file(s, p) for p in present)]
        hits = [s for s in gone if any(same_file(s, n) for n in claimed.get(repo, ()))]
        if hits:
            stale[repo] = hits
    return stale


def judge_commit_blocks(
    text: str,
    session_paths: SessionPaths,
    dirty: RepoPaths,
    landed: dict[str, set[str]] | None = None,
    parked: RepoPaths | None = None,
) -> tuple[RepoPaths, RepoPaths, list[str], RepoPaths]:
    owed = owed_files(session_paths, dirty, landed or {})
    known = {
        repo: set(remembered) if remembered is not None else set(dirty.get(repo, ()))
        for repo, remembered in session_paths.items()
    }
    claimed, ambiguous = resolve_named(block_file_lines(text), known)
    stale = stale_listed(session_paths, dirty, claimed)
    subjects = set(block_subjects(text))
    missing = [
        repo
        for repo, files in owed.items()
        if not subjects.intersection((parked or {}).get(repo, ()))
        and not any(same_file(f, n) for f in files for n in claimed.get(repo, ()))
    ]
    return owed, stale, missing, ambiguous
