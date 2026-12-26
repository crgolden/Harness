import functools
import ipaddress
import json
import os
import re
import shlex
import urllib.parse
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.hooks import shell_command_rules as shell_rules
from harness.hooks import triage_root
from harness.ports import ErrorRecorder
from harness.shared import (
    allowed_paths,
    claude_code_protocol,
    claude_temp,
    deferred_pattern,
    exit_codes,
    git_args,
    hook_errors,
    messages,
    plain_words,
    run_output,
    session_home,
    workspace_names,
)
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle

REPORT_TOOLS = (claude_code_protocol.STRUCTURED_OUTPUT,)
DIRECTORY = "directory"
LOCALHOST = "localhost"
PERMISSIONDECISION = "permissionDecision"
SERIES = "series"
DRAFT_REPO = "draft_repo"
DRAFT_ADDRESSES = "draft_addresses"
ISSUE_ID = "issue_id"
FINGERPRINT = "fingerprint"
REPORT = "report"
LS_FILES = "ls-files"
OUTPUT = "--output"
QUERY = "--query"
LIMIT = "--limit"
COMMAND = "command"
WEB_FETCH_HOSTS = "web_fetch_hosts"
TOOL_RESULTS_ROOT = "tool_results_root"
GIT_REPOS = "git_repos"
EDITABLE_REPOS = "editable_repos"
DENIED_ROOTS = "denied_roots"
ALLOWED_SKILLS = "allowed_skills"
ALLOWED_CLIS = "allowed_clis"
GCX = "gcx"
GH = "gh"
AZ = "az"
READ_CLIS = (GCX, GH, AZ)
ALLOWED_SCRIPTS = "allowed_scripts"
READ_ROOTS = "read_roots"
WORKTREES_ROOT = "worktrees_root"
TOOL_RESULTS = "tool-results"
TOOL_RESULT_SUFFIX = ".txt"
WORKTREES_ROOTS = "worktrees_roots"
EDITABLE_NAMES = "editable_names"
WORKTREE_ROOT = "worktree_root"
CWD = "cwd"
TOOL_RESULTS_ROOTS = "tool_results_roots"
GLOB_FIELD = "glob"
URL_FIELD = "url"
CAUSE = "cause"

type Config = dict[str, Any]
type Decision = tuple[str, messages.Text]
type Resolve = Callable[[str, None], list[Any]]


class TriageFiles(ports.RealPaths, ports.FileChecks, Protocol):
    def read_text(self, path: str) -> str: ...


@dataclass(frozen=True)
class Triage:
    files: TriageFiles
    runs: ports.ReportedRuns
    resolve: Resolve
    environ: Mapping[str, str]
    record: ErrorRecorder
    report_calls: Callable[[handle.Session], list[str] | None]
    shell: shell_rules.Shell
    judge_shell: Callable[..., tuple[str, Any, int]]
    catalog: Callable[[], Mapping[str, object]]


class Runs:
    def __init__(self, run: Callable[..., ports.Reported]) -> None:
        self.run = run


def process_triage(adapters: Adapters) -> Triage:
    from harness.transcripts import session

    def report_calls(transcript: handle.Session) -> list[str] | None:
        window = session.NewestCalls(REPORT_CALLS_READ)
        found = session.known_unless_missing(
            session.tool_calls(transcript, REPORT_TOOLS, window, transcripts=adapters), None
        )
        return None if found is None else [call.id for call in found]

    return Triage(
        files=adapters.files,
        runs=Runs(adapters.run),
        resolve=adapters.resolve,
        environ=adapters.environ,
        record=adapters.record,
        report_calls=report_calls,
        shell=shell_rules.process_shell(adapters),
        judge_shell=shell_rules.evaluate,
        catalog=functools.partial(messages.process_catalog, adapters),
    )


TRIAGE = "triage"

PATH_SEPARATOR = r"[\\/]"


ALLOW = "allow"
DENY = "deny"
GCX_PROFILES = "profiles"
LIST = "list"
GET = "get"
SEARCH = "search"
SHOW = "show"
WORD_END = r"(\s|$)"
GCX_QUERY_GROUPS = ("metrics", "traces", "logs", GCX_PROFILES)
GCX_QUERY_VERBS = ("query", GET, "metrics", "labels", "label-values", "series", SEARCH)
GCX_DATASOURCES = "datasources"
GCX_ALERT = "alert"
GCX_ALERT_KINDS = ("rules", "groups")
GCX_DASHBOARDS = "dashboards"
GCX_VERSION = "version"
GCX_TARGET_OPTIONS = ("server", "context", "config")
GCX_INSECURE_PREFIX = "insecure"
GH_RUN = "run"
GH_WORKFLOW_SHORT = "-w"
OUTPUT_SHORT = "-o"
GCX_PPROF = "pprof"
GH_READ_GROUPS = (GH_RUN, "pr", "issue", "release", "repo", "workflow")
GH_VIEW = "view"
GH_READ_VERBS = (LIST, GH_VIEW)
GH_API = "api"
GH_SHORT_WRITE_LETTERS = "XfF"
GH_SHORT_WRITE = "-[" + GH_SHORT_WRITE_LETTERS + "]"
GH_WRITE_OPTIONS = ("--method", "--field", "--raw-field", "--input")
GH_HOSTNAME_OPTION = "--hostname"
GH_GRAPHQL = "graphql"
HTTP_SCHEME = "http"
HTTPS_SCHEME = HTTP_SCHEME + "s"
AZ_SHOWN = ("webapp", "functionapp", "appservice plan", "servicebus namespace", "servicebus queue", "servicebus topic")
AZ_LISTED = ("monitor metrics", "monitor activity-log", "webapp deployment", "resource")
AZ_SECRET_OPTIONS = ("--show-secrets", "--include-secrets")
AZ_SECRET_WORDS = ("key", "secret", "password", "connection")
READ_CMDLETS = ("Get-ChildItem", "Get-Content", "Test-Path", "Resolve-Path", "Select-String")
GET_DATE = "Get-Date"
AS_UTC = "-AsUTC"
FORMAT = "-Format"


def spaced_group(phrases: Iterable[str]) -> str:
    spaced = plain_words.ALTERNATIVE.join(plain_words.spaced_phrase(phrase) for phrase in phrases)
    return plain_words.GROUP_OPEN + spaced + plain_words.GROUP_CLOSE


GCX_TARGET_NAME = "(?:" + plain_words.alternation(GCX_TARGET_OPTIONS) + "|" + GCX_INSECURE_PREFIX + r"[\w-]*)"
RE_GCX_READ = deferred_pattern.deferred(
    lambda: re.compile(
        "^"
        + GCX
        + plain_words.WHITESPACE_RUN
        + "(?:"
        + plain_words.either(GCX_QUERY_GROUPS)
        + plain_words.WHITESPACE_RUN
        + plain_words.either(GCX_QUERY_VERBS)
        + "|"
        + GCX_DATASOURCES
        + plain_words.WHITESPACE_RUN
        + plain_words.either((LIST, GET))
        + "|"
        + GCX_ALERT
        + plain_words.WHITESPACE_RUN
        + plain_words.either(GCX_ALERT_KINDS)
        + plain_words.WHITESPACE_RUN
        + plain_words.either((LIST, GET))
        + "|"
        + GCX_DASHBOARDS
        + plain_words.WHITESPACE_RUN
        + plain_words.either((LIST, GET, SEARCH))
        + "|"
        + GCX_VERSION
        + ")"
        + WORD_END,
        re.IGNORECASE,
    )
)

RE_GCX_TARGET_FLAG = deferred_pattern.deferred(
    lambda: re.compile(r"(^|\s)--?" + GCX_TARGET_NAME + r"(\s|=|$)", re.IGNORECASE)
)

RE_GH_READ = deferred_pattern.deferred(
    lambda: re.compile(
        "^"
        + GH
        + plain_words.WHITESPACE_RUN
        + "(?:"
        + plain_words.either(GH_READ_GROUPS)
        + plain_words.WHITESPACE_RUN
        + plain_words.either(GH_READ_VERBS)
        + "|"
        + GH_API
        + ")"
        + WORD_END,
        re.IGNORECASE,
    )
)
RE_GH_WRITE_FLAG = deferred_pattern.deferred(
    lambda: re.compile(
        r"(^|\s)("
        + GH_SHORT_WRITE
        + r"\S*|"
        + plain_words.alternation(GH_WRITE_OPTIONS)
        + "|"
        + GH_GRAPHQL
        + r")(\s|=|$)"
    )
)
RE_GH_URL = deferred_pattern.deferred(lambda: re.compile(r"(^|\s)" + HTTP_SCHEME + "s?:", re.IGNORECASE))

RE_AZ_READ = deferred_pattern.deferred(
    lambda: re.compile(
        "^"
        + AZ
        + plain_words.WHITESPACE_RUN
        + "(?:"
        + spaced_group(AZ_SHOWN)
        + plain_words.WHITESPACE_RUN
        + plain_words.either((SHOW, LIST))
        + "|"
        + spaced_group(AZ_LISTED)
        + plain_words.WHITESPACE_RUN
        + LIST
        + ")"
        + WORD_END,
        re.IGNORECASE,
    )
)
RE_AZ_SECRET_FLAG = deferred_pattern.deferred(
    lambda: re.compile(
        r"(^|\s)("
        + plain_words.alternation(AZ_SECRET_OPTIONS)
        + "|"
        + QUERY
        + r"\s+\S*"
        + plain_words.either(AZ_SECRET_WORDS)
        + ")",
        re.IGNORECASE,
    )
)

RE_READ_CMDLET = deferred_pattern.deferred(
    lambda: re.compile("^" + plain_words.either(READ_CMDLETS) + WORD_END, re.IGNORECASE)
)
RE_GET_DATE = deferred_pattern.deferred(lambda: re.compile("^" + re.escape(GET_DATE) + WORD_END, re.IGNORECASE))
RE_GET_DATE_FORMAT_VALUE = deferred_pattern.deferred(lambda: re.compile(r"^[A-Za-z0-9 _.:/'-]+$"))

RE_SCRIPT_CALL = deferred_pattern.deferred(
    lambda: re.compile(r"^&\s*(?P<path>\"[^\"]+\"|'[^']+'|[^\s\"']+)(?P<rest>(?:[\s\"'].*)?)$", re.IGNORECASE)
)
RE_PATH_TOKEN = deferred_pattern.deferred(lambda: re.compile(r"\"([^\"]*)\"|'([^']*)'|(\S+)"))
RE_ABSOLUTE = deferred_pattern.deferred(lambda: re.compile(r"^([a-zA-Z]:[\\/]|\\\\|//)"))
RE_DRIVE = deferred_pattern.deferred(lambda: re.compile(r"^[a-zA-Z]:"))
RE_LITERAL_TOKEN = deferred_pattern.deferred(lambda: re.compile(r"^[A-Za-z0-9_.\\/: *?~-]+$"))
RE_GIT_C_PATH = deferred_pattern.deferred(
    lambda: re.compile(r"^git\s+-C\s+(\"(?P<quoted>[^\"]+)\"|(?P<bare>[^\s\"]+))")
)
RE_PROVIDER_OR_VARIABLE = deferred_pattern.deferred(lambda: re.compile(r"^(?:\$|[A-Za-z][A-Za-z0-9]+:)|^[A-Za-z]:$"))
RE_LITERAL_ARGUMENT = deferred_pattern.deferred(lambda: re.compile(r"[A-Za-z0-9_.\\/:=+*?~#-]+"))
RE_GCX_TARGET_TOKEN = deferred_pattern.deferred(lambda: re.compile(r"^--?" + GCX_TARGET_NAME + r"(=|$)", re.IGNORECASE))
RE_GH_WRITE_TOKEN = deferred_pattern.deferred(
    lambda: re.compile(
        "^("
        + GH_SHORT_WRITE
        + ".*|"
        + plain_words.either((*GH_WRITE_OPTIONS, GH_HOSTNAME_OPTION))
        + "(=.*)?|"
        + GH_GRAPHQL
        + ")$"
    )
)
RE_GH_URL_TOKEN = deferred_pattern.deferred(lambda: re.compile("^" + HTTP_SCHEME + "s?:", re.IGNORECASE))
RE_AZ_SECRET_TOKEN = deferred_pattern.deferred(
    lambda: re.compile("^" + plain_words.either(AZ_SECRET_OPTIONS) + "(=|$)", re.IGNORECASE)
)
RE_AZ_SECRET_QUERY = deferred_pattern.deferred(
    lambda: re.compile(plain_words.alternation(AZ_SECRET_WORDS), re.IGNORECASE)
)
RE_PRINTABLE_ASCII = deferred_pattern.deferred(lambda: re.compile(r"^[\x20-\x7e]*$"))
MAX_COMMAND_LENGTH = 4000

TRIAGE_HEAD = "Triage hook: "
READ_ONLY_GIT_REASON = messages.Message("triage_check.READ_ONLY_GIT_REASON", "git read-only subcommand.")
GIT_TARGET_REASON = messages.Message(
    "triage_check.GIT_TARGET_REASON",
    'git runs only as `git -C "<worktrees root>/<Repo>" <status|log|show|diff|blame|ls-files|ls-tree|'
    "cat-file|rev-parse|describe|shortlog>` on a deployed app, with listed options in `--name=value` form, revisions "
    "limited to HEAD, an exact hash, origin/<branch> or triage/<job> (with ~n, ^n, A..B, :path), and paths after `--`.",
)
GCX_REASON = messages.Message("triage_check.GCX_REASON", "read-only gcx query.")
UNLISTED_CLI_REASON = messages.Message(
    "triage_check.UNLISTED_CLI_REASON", "{cli} is not in the hook config's allowed_clis, so none of its commands run."
)
GH_REASON = messages.Message("triage_check.GH_REASON", "read-only gh call.")
AZ_REASON = messages.Message("triage_check.AZ_REASON", "read-only az show/list.")
READ_CMDLET_REASON = messages.Message(
    "triage_check.READ_CMDLET_REASON", "read cmdlet whose every path is under a read root."
)
GET_DATE_REASON = messages.Message(
    "triage_check.GET_DATE_REASON", "Get-Date reads the clock (only -AsUTC and -Format)."
)
SCRIPT_REASON = messages.Message(
    "triage_check.SCRIPT_REASON", "a triage wrapper the hook config lists (allowed_scripts)."
)
SHELL_DENY_REASON = messages.Message(
    "triage_check.SHELL_DENY_REASON",
    "this command is not on the triage allow list. Allowed: read-only git, the read-only commands "
    "of the CLIs the hook config lists (allowed_clis), the read cmdlets on paths under a read root, and the "
    "listed triage wrappers. "
    "Every argument must be a plain word or a quoted literal: quote anything holding a comma, a space, "
    "parentheses or an operator (-Level 'Error,Warning', a PromQL or TraceQL query in single quotes). "
    "The runner gates your draft after this session; do not build or test here.",
)
EDIT_REASON = messages.Message("triage_check.EDIT_REASON", "edit inside a triage worktree.")
EDIT_DENY_REASON = messages.Message(
    "triage_check.EDIT_DENY_REASON",
    "edits are allowed only inside the triage worktrees, never in .git, and never through a "
    "path that resolves elsewhere (a junction or symlink). Describe the change in the report instead.",
)
WEB_REASON = messages.Message("triage_check.WEB_REASON", "web research is allowed (accepted risk).")
READ_TOOL_REASON = messages.Message(
    "triage_check.READ_TOOL_REASON", "read inside the worktrees or the folders the hook config's read_roots names."
)
READ_TOOL_DENY_REASON = messages.Message(
    "triage_check.READ_TOOL_DENY_REASON",
    "Read, Grep and Glob reach only the triage worktrees and the folders read_roots names, never a credential "
    "store, the state directory or anything outside them.",
)
SESSION_TOOL_REASON = messages.Message(
    "triage_check.SESSION_TOOL_REASON", "a session tool (deferred-tool loading or the structured report)."
)
UNLISTED_TOOL_REASON = messages.Message(
    "triage_check.UNLISTED_TOOL_REASON", "this tool is not on the triage allow list, so it is denied."
)
SKILL_REASON = messages.Message("triage_check.SKILL_REASON", "a read-only gcx investigation skill on the triage list.")
SKILL_DENY_REASON = messages.Message(
    "triage_check.SKILL_DENY_REASON",
    "only the listed skills load (allowed_skills, by exact plugin:skill name); a skill "
    "can carry instructions and an allowed-tools list, so any other is denied.",
)


def triaged(message: messages.Message, /, **values: object) -> messages.Text:
    return messages.concatenated(messages.Text(TRIAGE_HEAD), messages.text(message, **values))


def load_config(path: str, triage: Triage) -> Config:
    raw = json.loads(triage.files.read_text(path))
    files = triage.files
    return {
        TRIAGE: triage,
        WORKTREES_ROOTS: both_forms([raw[WORKTREES_ROOT]], files),
        READ_ROOTS: both_forms(raw.get(READ_ROOTS, []), files),
        ALLOWED_SCRIPTS: both_forms(raw.get(ALLOWED_SCRIPTS, []), files),
        ALLOWED_SKILLS: {name for name in raw.get(ALLOWED_SKILLS, []) if isinstance(name, str)},
        ALLOWED_CLIS: {name.lower() for name in raw.get(ALLOWED_CLIS, []) if isinstance(name, str)},
        DENIED_ROOTS: both_forms(raw.get(DENIED_ROOTS, []), files),
        EDITABLE_REPOS: {name.lower() for name in raw.get(EDITABLE_REPOS, []) if isinstance(name, str)},
        EDITABLE_NAMES: [name for name in raw.get(EDITABLE_REPOS, []) if isinstance(name, str)],
        WORKTREE_ROOT: raw[WORKTREES_ROOT],
        GIT_REPOS: {name.lower() for name in raw.get(GIT_REPOS, []) if isinstance(name, str)},
        CWD: raw.get(CWD) or raw[WORKTREES_ROOT],
        TOOL_RESULTS_ROOTS: both_forms([raw[TOOL_RESULTS_ROOT]], files) if raw.get(TOOL_RESULTS_ROOT) else [],
        WEB_FETCH_HOSTS: [
            host.lower().strip(".")
            for host in raw.get(WEB_FETCH_HOSTS, [])
            if isinstance(host, str) and host.strip(".")
        ],
    }


DOT = "."
DOT_DOT = ".."
DOT_PARTS = (DOT, DOT_DOT)
DRIVE_PREFIX_LENGTH = 2
HOSTILE_ENDINGS = (DOT, " ")
OPTION_NAME_START = 1
ONE_CHARACTER = 1
DOUBLED_QUOTE_LENGTH = 2
NOT_FOUND = -1
WHOLE_MATCH = 0
PROGRAM_INDEX = 0
SUBCOMMAND_INDEX = 1
VERB_INDEX = 2
OPTION_AND_VALUE = 2
SINGLE_SPLIT = 1
SCRIPT_PATH_GROUP = "path"
SCRIPT_REST_GROUP = "rest"
FEWEST_RANGE_ENDS = 1
MOST_RANGE_ENDS = 2
RE_REVISION_RANGE = deferred_pattern.deferred(lambda: re.compile(r"\.{2,3}"))
GIT_C_FIRST_ARGUMENT = 3
GIT_C_SHORTEST = 4
QUOTED_PATH_GROUP = "quoted"
BARE_PATH_GROUP = "bare"
REPO_PART = 0
UNREADABLE_GCX = ["gcx", "-"]
DECISION_PART = 0
SHORTEST_REPO_FILE = 2
TOOL_RESULT_FILE_DEPTH = 4
TOOL_RESULT_DEPTHS = (3, TOOL_RESULT_FILE_DEPTH)
TOOL_RESULTS_PART = 2
TOOL_RESULT_FILE_PART = 3
RE_GLOB_WILDCARD = deferred_pattern.deferred(lambda: re.compile(r"[*?\[{]"))
ZONE_MARK = "%"
ADDRESS_FIELD = 4
HOST_PART = 0
NO_DRAFT_REASON_START = 1
ONE_CALL = 1
CONFIG_PATH_ARGUMENT = 1


def hostile_component(path: str) -> bool:
    body = path[DRIVE_PREFIX_LENGTH:] if RE_DRIVE.match(path) else path
    if ":" in body:
        return True
    return any(
        bool(part) and part not in DOT_PARTS and part.endswith(HOSTILE_ENDINGS)
        for part in re.split(PATH_SEPARATOR, body)
    )


def files_of(config: Config) -> ports.RealPaths:
    files: ports.RealPaths = config[TRIAGE].files
    return files


def both_forms(paths: Iterable[str], files: ports.RealPaths) -> list[str]:
    forms: list[str] = []
    for p in paths:
        for form in (normalize(p), resolved(p, files)):
            if form not in forms:
                forms.append(form)
    return forms


def normalize(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


RE_UNC = deferred_pattern.deferred(lambda: re.compile(r"^[\\/]{2}"))


def is_unc(path: object) -> bool:
    return isinstance(path, str) and bool(RE_UNC.match(path))


def resolved(path: str, files: ports.RealPaths) -> str:
    if is_unc(path):
        return normalize(path)
    return os.path.normcase(files.real_path(path))


def under_any(path: str, roots: Iterable[str]) -> bool:
    return any(allowed_paths.within(path, root) for root in roots)


def path_allowed(path: str, roots: list[str], denied: list[str], files: ports.RealPaths) -> bool:
    if is_unc(path):
        return False
    requested = normalize(path)
    target = resolved(path, files)
    if under_any(requested, denied) or under_any(target, denied):
        return False
    return under_any(requested, roots) and under_any(target, roots)


def path_tokens(arguments: str) -> Iterator[str]:
    for match in RE_PATH_TOKEN.finditer(arguments):
        token = next(group for group in match.groups() if group is not None)
        if token.startswith("-"):
            _, separator, value = token.partition(":")
            if separator and value:
                yield value.strip("\"'")
            continue
        yield token


def token_allowed(token: str, config: Config) -> bool:
    if not RE_LITERAL_TOKEN.match(token):
        return False
    if token.startswith(("\\\\", "//", "~")) or hostile_component(token):
        return False
    if ".." in token.replace("\\", "/").split("/"):
        return False
    if RE_PROVIDER_OR_VARIABLE.match(token):
        return False
    if ":" in token or token.startswith(("\\", "/")):
        return bool(RE_ABSOLUTE.match(token)) and path_allowed(
            token, config[READ_ROOTS], config[DENIED_ROOTS], files_of(config)
        )
    if not any(ch in token for ch in "\\/.*?"):
        return True
    return path_allowed(os.path.join(config[CWD], token), config[READ_ROOTS], config[DENIED_ROOTS], files_of(config))


CHILD_ITEM, CONTENT, TEST_PATH, RESOLVE_PATH, SELECT_STRING = READ_CMDLETS
READ_CMDLET_PARAMETERS = {
    CHILD_ITEM.lower(): {
        "path",
        "literalpath",
        "filter",
        "include",
        "exclude",
        "recurse",
        "depth",
        "file",
        DIRECTORY,
        "name",
        "force",
    },
    CONTENT.lower(): {"path", "literalpath", "raw", "totalcount", "tail", "head", "encoding"},
    TEST_PATH.lower(): {"path", "literalpath", "pathtype"},
    RESOLVE_PATH.lower(): {"path", "literalpath"},
    SELECT_STRING.lower(): {
        "path",
        "literalpath",
        claude_code_protocol.PATTERN,
        "simplematch",
        "casesensitive",
        "context",
        "list",
        "quiet",
        "notmatch",
        "include",
        "exclude",
    },
}


def read_cmdlet_parameters_allowed(cmd: str) -> bool:
    name, _, arguments = cmd.partition(" ")
    allowed = READ_CMDLET_PARAMETERS.get(name.lower())
    if allowed is None:
        return False
    for match in RE_PATH_TOKEN.finditer(arguments):
        token = next(group for group in match.groups() if group is not None)
        name, _, _ = token[OPTION_NAME_START:].partition(":")
        if token.startswith("-") and name.lower() not in allowed:
            return False
    return True


def read_cmdlet_allowed(cmd: str, config: Config) -> bool:
    _, _, arguments = cmd.partition(" ")
    return read_cmdlet_parameters_allowed(cmd) and all(token_allowed(token, config) for token in path_tokens(arguments))


ARGUMENTS_START = 0


def literal_tokens(arguments: str) -> list[str] | None:
    tokens: list[str] = []
    current: str | None = None
    i, n = ARGUMENTS_START, len(arguments)
    while i < n:
        if arguments[i] == " ":
            if current is not None:
                tokens.append(current)
                current = None
            i += ONE_CHARACTER
            continue
        piece = literal_piece(arguments, i)
        if piece is None:
            return None
        text, i = piece
        current = text if current is None else current + text
    if current is not None:
        tokens.append(current)
    return tokens


def literal_piece(arguments: str, i: int) -> tuple[str, int] | None:
    if arguments[i] == "'":
        return single_quoted_piece(arguments, i)
    if arguments[i] == '"':
        end = arguments.find('"', i + ONE_CHARACTER)
        if end == NOT_FOUND or any(c in arguments[i + ONE_CHARACTER : end] for c in "$`"):
            return None
        return arguments[i + ONE_CHARACTER : end], end + ONE_CHARACTER
    match = RE_LITERAL_ARGUMENT.match(arguments, i)
    return (match.group(WHOLE_MATCH), match.end()) if match else None


def single_quoted_piece(arguments: str, i: int) -> tuple[str, int] | None:
    piece: list[str] = []
    i, n = i + ONE_CHARACTER, len(arguments)
    while i < n:
        if arguments[i] != "'":
            piece.append(arguments[i])
            i += ONE_CHARACTER
        elif i + ONE_CHARACTER < n and arguments[i + ONE_CHARACTER] == "'":
            piece.append("'")
            i += DOUBLED_QUOTE_LENGTH
        else:
            return "".join(piece), i + ONE_CHARACTER
    return None


def literal_arguments(arguments: str) -> bool:
    return literal_tokens(arguments) is not None


def get_date_allowed(cmd: str) -> bool:
    tokens = literal_tokens(cmd)
    if not tokens or tokens[PROGRAM_INDEX].lower() != GET_DATE.lower():
        return False
    index = SUBCOMMAND_INDEX
    while index < len(tokens):
        token = tokens[index].lower()
        if token == AS_UTC.lower():
            index += ONE_CHARACTER
        elif (
            token == FORMAT.lower()
            and index + ONE_CHARACTER < len(tokens)
            and not tokens[index + ONE_CHARACTER].startswith("-")
            and RE_GET_DATE_FORMAT_VALUE.match(tokens[index + ONE_CHARACTER])
        ):
            index += OPTION_AND_VALUE
        else:
            return False
    return True


def any_token_flags(tokens: Iterable[str], pattern: re.Pattern[str]) -> bool:
    return any(pattern.match(token) for token in tokens)


GH_FLAGS = {
    "--repo",
    "-R",
    "--workflow",
    GH_WORKFLOW_SHORT,
    LIMIT,
    "-L",
    "--json",
    "--jq",
    "-q",
    "--template",
    "--branch",
    "-b",
    "--status",
    "-s",
    "--event",
    "-e",
    "--user",
    "-u",
    "--log",
    "--log-failed",
    "--job",
    "-j",
    "--exit-status",
    "--paginate",
    "--comments",
    "--state",
    "--commit",
    "-c",
    "--created",
    "--cache",
}
GH_API_FLAGS = {"--paginate", "--jq", "-q", "--template"}
GCX_FLAGS = {
    "--agent",
    "--ancestor-depth",
    "--api-version",
    "--continue",
    "--datasource",
    "-d",
    "--deleted",
    "--error-on-empty",
    "--expr",
    "--filter",
    "--folder",
    "--from",
    "--group",
    "--help",
    "-h",
    "--jq",
    "--json",
    "--keep-hierarchy",
    "--label",
    "-l",
    LIMIT,
    "--llm",
    "--match",
    "-M",
    "--match-depth",
    "--max-nodes",
    "--metric",
    "--name",
    "--no-color",
    "--no-truncate",
    OUTPUT,
    OUTPUT_SHORT,
    "--profile-id",
    "--profile-type",
    "--prune",
    "--prune-group-by",
    "--prune-max-parent-depth",
    "--prune-min-spans",
    "--since",
    "--sort",
    "--span-id",
    "--stacktrace-selector",
    "--state",
    "--step",
    "--tag",
    "--time",
    "--to",
    "--trace-id",
    "--type",
    "-t",
    "--verbose",
    "-v",
}


def gcx_flags_allowed(tokens: list[str]) -> bool:
    arguments = tokens[SUBCOMMAND_INDEX:]
    for index, token in enumerate(arguments):
        if not token.startswith("-"):
            continue
        name, joined, value = token.partition("=")
        if name not in GCX_FLAGS:
            return False
        if name in (OUTPUT_SHORT, OUTPUT):
            format_value = value if joined else "".join(arguments[index + ONE_CHARACTER : index + OPTION_AND_VALUE])
            if format_value.strip().lower() == GCX_PPROF:
                return False
    return True


def gh_flags_allowed(tokens: list[str]) -> bool:
    if len(tokens) <= SUBCOMMAND_INDEX or tokens[PROGRAM_INDEX].lower() != GH:
        return False
    allowed = GH_API_FLAGS if tokens[SUBCOMMAND_INDEX].lower() == GH_API else GH_FLAGS
    run_list = (
        len(tokens) > VERB_INDEX and tokens[SUBCOMMAND_INDEX].lower() == GH_RUN and tokens[VERB_INDEX].lower() == LIST
    )
    for token in tokens[VERB_INDEX:]:
        flag, _, _ = token.partition("=")
        if token.startswith("-") and (flag not in allowed or (flag == GH_WORKFLOW_SHORT and not run_list)):
            return False
    return True


def az_query_reads_secrets(tokens: list[str]) -> bool:
    for index, token in enumerate(tokens):
        name, separator, value = token.partition("=")
        if name.lower() != QUERY:
            continue
        if not separator:
            if index + ONE_CHARACTER >= len(tokens):
                continue
            value = tokens[index + ONE_CHARACTER]
        if RE_AZ_SECRET_QUERY.search(value):
            return True
    return False


def script_allowed(cmd: str, config: Config) -> bool:
    match = RE_SCRIPT_CALL.match(cmd)
    if not match:
        return False
    script = match.group(SCRIPT_PATH_GROUP).strip("\"'")
    if not RE_ABSOLUTE.match(script):
        return False
    if not literal_arguments(match.group(SCRIPT_REST_GROUP)):
        return False
    return (
        normalize(script) in config[ALLOWED_SCRIPTS] and resolved(script, files_of(config)) in config[ALLOWED_SCRIPTS]
    )


GIT_LOG = "log"
GIT_REVISION_SUBCOMMANDS = {GIT_LOG, SHOW, "diff", "blame", "ls-tree", "cat-file", "rev-parse", "describe", "shortlog"}
GIT_PATH_SUBCOMMANDS = {git_args.STATUS, LS_FILES}
GIT_PATHS_MARK = "--"
GIT_SHORT_OPTION_LETTERS = "psuwbrtdlmoiMCe"
GIT_FLAG_OPTIONS = (
    "oneline",
    "stat",
    "shortstat",
    "numstat",
    "name-only",
    "name-status",
    "patch",
    "no-patch",
    "no-merges",
    "merges",
    "first-parent",
    "reverse",
    "graph",
    "decorate",
    "no-decorate",
    "follow",
    "ignore-all-space",
    "word-diff",
    "no-color",
    "abbrev-commit",
    "porcelain",
    "short",
    "branch",
    "tags",
    "always",
    "long",
    "verify",
    "show-toplevel",
    "is-inside-work-tree",
    "others",
    "exclude-standard",
    "cached",
    "modified",
    "deleted",
    "full-tree",
    "summary",
    "numbered",
    "email",
    "abbrev-ref",
)
GIT_VALUE_OPTIONS = (
    "max-count",
    "since",
    "until",
    "after",
    "before",
    "author",
    "committer",
    "grep",
    "format",
    "pretty",
    "date",
    "unified",
    "color",
    "abbrev",
    "untracked-files",
    "porcelain",
    "short",
)
GIT_PICKAXE_LETTERS = "SG"
GIT_HEAD = "HEAD"
GIT_ORIGIN = "origin/"
GIT_REMOTE_ORIGIN = "refs/remotes/origin/"
GIT_TRIAGE_BRANCH = "triage/"
RE_GIT_OPTION = deferred_pattern.deferred(
    lambda: re.compile(
        r"^(-\d+|-n\d+|-[" + GIT_SHORT_OPTION_LETTERS + r"]|-U\d+|-L\d+(,[+-]?\d+)?"
        r"|--"
        + plain_words.either(GIT_FLAG_OPTIONS)
        + r"|--"
        + plain_words.either(GIT_VALUE_OPTIONS)
        + r"=[^\"'`$@(){}\[\]<>|&;,]*)$"
    )
)
RE_GIT_LOG_PICKAXE = deferred_pattern.deferred(lambda: re.compile(r"^-[" + GIT_PICKAXE_LETTERS + r"].+$"))
GIT_SHORTEST_HASH = 7
GIT_LONGEST_HASH = 40
RE_GIT_REVISION_BASE = deferred_pattern.deferred(
    lambda: re.compile(
        "^("
        + GIT_HEAD
        + r"|[0-9a-f]{"
        + str(GIT_SHORTEST_HASH)
        + ","
        + str(GIT_LONGEST_HASH)
        + "}|"
        + GIT_ORIGIN
        + r"[A-Za-z0-9_./-]+|"
        + GIT_REMOTE_ORIGIN
        + r"[A-Za-z0-9_./-]+|"
        + GIT_TRIAGE_BRANCH
        + r"[A-Za-z0-9_.-]+)"
        r"([~^]\d*)*$"
    )
)
RE_GIT_RELATIVE_PATH = deferred_pattern.deferred(lambda: re.compile(r"^[A-Za-z0-9_.\\/ *?-]+$"))
POWERSHELL_ESCAPE = "`"
RE_GIT_UNSAFE_CHARS = deferred_pattern.deferred(lambda: re.compile(r"[$" + POWERSHELL_ESCAPE + r"@(){}\[\]<>|&;]"))


def git_tokens(cmd: str) -> list[str]:
    lexer = shlex.shlex(cmd, posix=True)
    lexer.whitespace_split = True
    lexer.escape = POWERSHELL_ESCAPE
    return list(lexer)


def git_path_allowed(token: str) -> bool:
    return (
        bool(RE_GIT_RELATIVE_PATH.match(token))
        and not token.startswith(("\\", "/"))
        and not hostile_component(token)
        and ".." not in re.split(PATH_SEPARATOR, token)
    )


def git_revision_allowed(token: str) -> bool:
    revision, separator, path = token.partition(":")
    if separator and not (path and git_path_allowed(path)):
        return False
    revision = revision.removeprefix("^")
    parts = RE_REVISION_RANGE.split(revision)
    return FEWEST_RANGE_ENDS <= len(parts) <= MOST_RANGE_ENDS and all(
        RE_GIT_REVISION_BASE.match(part) for part in parts
    )


def git_arguments_allowed(arguments: list[str]) -> bool:
    if not arguments:
        return False
    subcommand, *rest = arguments
    if subcommand not in GIT_REVISION_SUBCOMMANDS | GIT_PATH_SUBCOMMANDS:
        return False
    paths_only = subcommand in GIT_PATH_SUBCOMMANDS
    for token in rest:
        if token == GIT_PATHS_MARK:
            paths_only = True
        elif subcommand == GIT_LOG and not paths_only and RE_GIT_LOG_PICKAXE.match(token):
            continue
        elif token.startswith("-"):
            if not RE_GIT_OPTION.match(token):
                return False
        elif not (git_path_allowed(token) if paths_only else git_revision_allowed(token)):
            return False
    return True


def git_target_allowed(cmd: str, config: Config) -> bool:
    if RE_GIT_UNSAFE_CHARS.search(cmd):
        return False
    try:
        tokens = git_tokens(cmd)
    except ValueError:
        return False
    if (
        len(tokens) < GIT_C_SHORTEST
        or tokens[PROGRAM_INDEX] != git_args.GIT
        or tokens[SUBCOMMAND_INDEX] != LOCATED
        or not git_arguments_allowed(tokens[GIT_C_FIRST_ARGUMENT:])
    ):
        return False
    match = RE_GIT_C_PATH.match(cmd)
    if not match:
        return False
    target = match.group(QUOTED_PATH_GROUP) or match.group(BARE_PATH_GROUP)
    if not RE_ABSOLUTE.match(target) or hostile_component(target):
        return False
    if not path_allowed(target, config[WORKTREES_ROOTS], config[DENIED_ROOTS], files_of(config)):
        return False
    for candidate in (normalize(target), resolved(target, files_of(config))):
        parts = repo_relative_parts(candidate, config[WORKTREES_ROOTS])
        if not parts or parts[REPO_PART] not in config[GIT_REPOS]:
            return False
    return True


def triage_tail(cmd: str, config: Config) -> Decision:
    t = cmd.strip()
    if shell_rules.RE_GIT_READONLY.search(t) and not shell_rules.RE_GIT_DANGEROUS_FLAG.search(t):
        if git_target_allowed(t, config):
            return ALLOW, triaged(READ_ONLY_GIT_REASON)
        return DENY, triaged(GIT_TARGET_REASON)
    reason = cli_read_reason(t) or local_read_reason(t, config)
    return (ALLOW, triaged(reason)) if reason else (DENY, triaged(SHELL_DENY_REASON))


def cli_read_reason(t: str) -> messages.Message | None:
    if (
        RE_GCX_READ.search(t)
        and not RE_GCX_TARGET_FLAG.search(t)
        and gcx_flags_allowed(literal_tokens(t) or UNREADABLE_GCX)
    ):
        return GCX_REASON
    if (
        RE_GH_READ.search(t)
        and not RE_GH_WRITE_FLAG.search(t)
        and not RE_GH_URL.search(t)
        and gh_flags_allowed(literal_tokens(t) or [])
    ):
        return GH_REASON
    if RE_AZ_READ.search(t) and not RE_AZ_SECRET_FLAG.search(t) and literal_arguments(t):
        return AZ_REASON
    return None


def local_read_reason(t: str, config: Config) -> messages.Message | None:
    if RE_READ_CMDLET.search(t) and read_cmdlet_allowed(t, config):
        return READ_CMDLET_REASON
    if RE_GET_DATE.search(t) and get_date_allowed(t):
        return GET_DATE_REASON
    return SCRIPT_REASON if script_allowed(t, config) else None


def query_family_allowed(t: str) -> Decision | None:
    tokens = literal_tokens(t)
    if tokens is None:
        return None
    if RE_GCX_READ.search(t):
        refused = (
            RE_GCX_TARGET_FLAG.search(t)
            or any_token_flags(tokens, RE_GCX_TARGET_TOKEN)
            or not gcx_flags_allowed(tokens)
        )
        return (DENY, triaged(SHELL_DENY_REASON)) if refused else (ALLOW, triaged(GCX_REASON))
    if RE_GH_READ.search(t):
        refused = (
            RE_GH_WRITE_FLAG.search(t)
            or RE_GH_URL.search(t)
            or any_token_flags(tokens, RE_GH_WRITE_TOKEN)
            or any_token_flags(tokens, RE_GH_URL_TOKEN)
            or not gh_flags_allowed(tokens)
        )
        return (DENY, triaged(SHELL_DENY_REASON)) if refused else (ALLOW, triaged(GH_REASON))
    if RE_AZ_READ.search(t):
        secret = (
            RE_AZ_SECRET_FLAG.search(t) or any_token_flags(tokens, RE_AZ_SECRET_TOKEN) or az_query_reads_secrets(tokens)
        )
        return (DENY, triaged(SHELL_DENY_REASON)) if secret else (ALLOW, triaged(AZ_REASON))
    return None


RE_QUOTED_ARGUMENT = deferred_pattern.deferred(lambda: re.compile(r"'(?:[^']|'')*'|\"[^\"]*\""))
QUOTED_MASK = "'q'"


def mask_quoted(cmd: str) -> str:
    return RE_QUOTED_ARGUMENT.sub(QUOTED_MASK, cmd)


def unlisted_cli(command: str, config: Config) -> str | None:
    words = command.split(maxsplit=SINGLE_SPLIT)
    program = words[PROGRAM_INDEX].lower() if words else None
    return program if program in READ_CLIS and program not in config[ALLOWED_CLIS] else None


def evaluate_shell(cmd: str | None, config: Config) -> Decision:
    if not isinstance(cmd, str) or len(cmd) > MAX_COMMAND_LENGTH or not RE_PRINTABLE_ASCII.match(cmd):
        return DENY, triaged(SHELL_DENY_REASON)
    unlisted = unlisted_cli(cmd.strip(), config)
    if unlisted:
        return DENY, triaged(UNLISTED_CLI_REASON, cli=unlisted)
    quoted_query = query_family_allowed(cmd.strip())
    if quoted_query:
        if quoted_query[DECISION_PART] == ALLOW:
            decision, reason, _ = config[TRIAGE].judge_shell(mask_quoted(cmd), shell=config[TRIAGE].shell)
            if decision == shell_rules.DENY:
                return DENY, reason
        return quoted_query
    if script_allowed(cmd.strip(), config):
        return ALLOW, triaged(SCRIPT_REASON)
    decision, reason, _ = config[TRIAGE].judge_shell(cmd, shell=config[TRIAGE].shell)
    if decision == shell_rules.DENY:
        return DENY, reason
    if not cmd or shell_rules.RE_REDIRECT.search(cmd.strip()) or shell_rules.RE_PIP_INSTALL.search(cmd):
        return DENY, triaged(SHELL_DENY_REASON)
    return triage_tail(cmd, config)


PROTECTED_SEGMENTS = {session_home.DOT_GIT, claude_temp.CLAUDE_FOLDER}
PROTECTED_NAMES = {
    workspace_names.CLAUDE_MD.lower(),
    "claude.local.md",
    workspace_names.AGENTS_MD.lower(),
    claude_code_protocol.MCP_JSON,
}


def repo_relative_parts(path: str, roots: Iterable[str]) -> list[str] | None:
    for root in roots:
        if allowed_paths.beneath(path, root):
            return os.path.relpath(path, root).split(os.sep)
    return None


def evaluate_edit(file_path: object, config: Config) -> Decision:
    if (
        not isinstance(file_path, str)
        or is_unc(file_path)
        or not RE_ABSOLUTE.match(file_path)
        or hostile_component(file_path)
    ):
        return DENY, triaged(EDIT_DENY_REASON)
    if ".." in re.split(PATH_SEPARATOR, file_path):
        return DENY, triaged(EDIT_DENY_REASON)
    if not path_allowed(file_path, config[WORKTREES_ROOTS], config[DENIED_ROOTS], files_of(config)):
        return DENY, triaged(EDIT_DENY_REASON)
    for candidate in (normalize(file_path), resolved(file_path, files_of(config))):
        parts = repo_relative_parts(candidate, config[WORKTREES_ROOTS])
        if not parts or len(parts) < SHORTEST_REPO_FILE or parts[REPO_PART] not in config[EDITABLE_REPOS]:
            return DENY, triaged(EDIT_DENY_REASON)
        if PROTECTED_SEGMENTS.intersection(parts) or os.path.basename(candidate) in PROTECTED_NAMES:
            return DENY, triaged(EDIT_DENY_REASON)
    return ALLOW, triaged(EDIT_REASON)


def read_path_allowed(path: object, config: Config) -> bool:
    if not isinstance(path, str) or not path.strip() or hostile_component(path):
        return False
    if path.startswith(("\\\\", "//")):
        return False
    candidate = path if RE_ABSOLUTE.match(path) else os.path.join(config[CWD], path)
    return path_allowed(candidate, config[READ_ROOTS] + config[WORKTREES_ROOTS], config[DENIED_ROOTS], files_of(config))


def tool_result_path_allowed(path: object, config: Config, file_only: bool) -> bool:
    if not config[TOOL_RESULTS_ROOTS] or not isinstance(path, str) or is_unc(path) or not RE_ABSOLUTE.match(path):
        return False
    if hostile_component(path) or ".." in re.split(PATH_SEPARATOR, path):
        return False
    for candidate in (normalize(path), resolved(path, files_of(config))):
        if under_any(candidate, config[DENIED_ROOTS]):
            return False
        parts = repo_relative_parts(candidate, config[TOOL_RESULTS_ROOTS])
        depths = (TOOL_RESULT_FILE_DEPTH,) if file_only else TOOL_RESULT_DEPTHS
        if not parts or len(parts) not in depths or parts[TOOL_RESULTS_PART] != TOOL_RESULTS:
            return False
        if len(parts) == TOOL_RESULT_FILE_DEPTH and not parts[TOOL_RESULT_FILE_PART].endswith(TOOL_RESULT_SUFFIX):
            return False
    return True


def evaluate_read(tool_name: str, tool_input: dict[str, Any], config: Config) -> Decision:
    if tool_name == claude_code_protocol.READ:
        file_path = tool_input.get(claude_code_protocol.FILE_PATH)
        ok = read_path_allowed(file_path, config) or tool_result_path_allowed(file_path, config, True)
    else:
        path = tool_input.get(claude_code_protocol.SEARCH_PATH)
        ok = (
            path is None
            or read_path_allowed(path, config)
            or (tool_name == claude_code_protocol.GREP and tool_result_path_allowed(path, config, False))
        ) and search_scope_allowed(tool_name, tool_input, path, config)
    return (ALLOW, triaged(READ_TOOL_REASON)) if ok else (DENY, triaged(READ_TOOL_DENY_REASON))


def search_scope_allowed(tool_name: str, tool_input: dict[str, Any], path: object, config: Config) -> bool:
    if tool_name == claude_code_protocol.GREP:
        glob = tool_input.get(GLOB_FIELD)
        return glob is None or (isinstance(glob, str) and ".." not in re.split(PATH_SEPARATOR, glob))
    pattern = tool_input.get(claude_code_protocol.PATTERN)
    if not isinstance(pattern, str) or ".." in re.split(PATH_SEPARATOR, pattern):
        return False
    prefix, *_ = RE_GLOB_WILDCARD.split(pattern, maxsplit=SINGLE_SPLIT)
    base = path if isinstance(path, str) and path else str(config[CWD])
    return not prefix or read_path_allowed(os.path.join(base, prefix), config)


def evaluate(payload: dict[str, Any], config: Config) -> Decision:
    tool_name = payload.get(claude_code_protocol.TOOL_NAME)
    tool_input = payload.get(claude_code_protocol.TOOL_INPUT)
    if not isinstance(tool_input, dict):
        tool_input = {}
    if tool_name == claude_code_protocol.POWERSHELL:
        cmd = tool_input.get(COMMAND)
        return evaluate_shell(cmd if isinstance(cmd, str) else None, config)
    if tool_name in (claude_code_protocol.EDIT, claude_code_protocol.WRITE):
        return evaluate_edit(tool_input.get(claude_code_protocol.FILE_PATH), config)
    if tool_name in (claude_code_protocol.READ, claude_code_protocol.GREP, claude_code_protocol.GLOB):
        return evaluate_read(tool_name, tool_input, config)
    if tool_name in (claude_code_protocol.WEB_SEARCH, claude_code_protocol.WEB_FETCH):
        return evaluate_web(tool_name, tool_input, config)
    return evaluate_session_tool(payload, tool_name, tool_input, config)


def evaluate_web(tool_name: str, tool_input: dict[str, Any], config: Config) -> Decision:
    if tool_name == claude_code_protocol.WEB_SEARCH:
        return ALLOW, triaged(WEB_REASON)
    if web_fetch_allowed(tool_input.get(URL_FIELD), config[WEB_FETCH_HOSTS], config[TRIAGE].resolve):
        return ALLOW, triaged(WEB_REASON)
    return DENY, triaged(WEB_FETCH_DENY_REASON)


def evaluate_session_tool(
    payload: dict[str, Any], tool_name: object, tool_input: dict[str, Any], config: Config
) -> Decision:
    if tool_name == claude_code_protocol.STRUCTURED_OUTPUT:
        return evaluate_report(payload, tool_input, config)
    if tool_name in SESSION_TOOLS:
        return ALLOW, triaged(SESSION_TOOL_REASON)
    if tool_name == claude_code_protocol.SKILL:
        skill = tool_input.get(claude_code_protocol.SKILL_FIELD)
        return (
            (ALLOW, triaged(SKILL_REASON))
            if isinstance(skill, str) and skill in config[ALLOWED_SKILLS]
            else (DENY, triaged(SKILL_DENY_REASON))
        )
    return DENY, triaged(UNLISTED_TOOL_REASON)


WEB_FETCH_DENY_REASON = messages.Message(
    "triage_check.WEB_FETCH_DENY_REASON",
    "WebFetch reaches only the vendor documentation hosts the hook config lists (web_fetch_hosts) and "
    "their subdomains, over http(s), by name, and only while the name resolves to public addresses. Use WebSearch "
    "to find a page, then fetch it from one of those hosts; query this machine's services through the listed CLIs "
    "and wrappers.",
)
LOCAL_SUFFIXES = (".local", ".lan", ".internal", ".home.arpa", ".localhost", ".localdomain", ".intranet", ".corp")


def public_address(text: str) -> bool:
    try:
        host, _, _ = text.partition(ZONE_MARK)
        address = ipaddress.ip_address(host)
    except ValueError:
        return False
    return address.is_global and not address.is_multicast


def web_fetch_allowed(url: object, hosts: Iterable[str], resolve: Resolve) -> bool:
    host = fetch_host(url)
    if host is None or not listed_host(host, hosts):
        return False
    return resolves_public(host, resolve)


def fetch_host(url: object) -> str | None:
    if not isinstance(url, str) or not RE_PRINTABLE_ASCII.match(url):
        return None
    try:
        parts = urllib.parse.urlsplit(url)
    except ValueError:
        return None
    if not parts.hostname:
        return None
    host = parts.hostname.rstrip(".").lower()
    if parts.scheme.lower() not in (HTTP_SCHEME, HTTPS_SCHEME) or parts.username or parts.password or not host:
        return None
    return host


def listed_host(host: str, hosts: Iterable[str]) -> bool:
    if "." not in host or host == LOCALHOST or host.endswith(LOCAL_SUFFIXES):
        return False
    return any(host == listed or host.endswith("." + listed) for listed in hosts)


def resolves_public(host: str, resolve: Resolve) -> bool:
    try:
        ipaddress.ip_address(host)
        return False
    except ValueError:
        pass
    try:
        infos = resolve(host, None)
    except OSError, UnicodeError:
        return False
    addresses = {str(info[ADDRESS_FIELD][HOST_PART]) for info in infos}
    return bool(addresses) and all(public_address(address) for address in addresses)


SESSION_TOOLS = {claude_code_protocol.TOOL_SEARCH, claude_code_protocol.STRUCTURED_OUTPUT}
REPORT_MARKER = "TRIAGE REPORT HOOK:"
MAX_REPORT_DENIALS = 3
REPORT_CALLS_READ = MAX_REPORT_DENIALS + ONE_CALL
NO_DRAFT = "no draft"
NO_DRAFT_PHRASE = deferred_pattern.deferred(lambda: re.compile(r"\b" + NO_DRAFT + r"\b", re.IGNORECASE))
NO_DRAFT_REASON_WORDS = 5


def says_why_no_draft(report: str) -> bool:
    return any(
        len(report[found.end() + NO_DRAFT_REASON_START :].split()) >= NO_DRAFT_REASON_WORDS
        for found in NO_DRAFT_PHRASE.finditer(report)
    )


REPORT_FIELDS = (DRAFT_REPO, CAUSE, ISSUE_ID)
SERIES_TEXT_FIELDS = (CAUSE, ISSUE_ID)
LOCATED = "-C"
GIT_SAFE = ["-c", "core.fsmonitor=false", "-c", "core.hooksPath=NUL", "-c", "core.quotePath=false"]
GIT_STATUS_TIMEOUT_SECONDS = 20


def status_arguments(worktree: str) -> list[str]:
    return [git_args.GIT, LOCATED, worktree, *GIT_SAFE, git_args.STATUS, git_args.PORCELAIN]


def worktree_has_changes(worktree: str, runs: ports.ReportedRuns) -> bool | None:
    result = runs.run(status_arguments(worktree), timeout=GIT_STATUS_TIMEOUT_SECONDS)
    if result.returncode != exit_codes.SUCCEEDED:
        return None
    return bool(run_output.stripped_output(result))


NO_REPORT = messages.Message(
    "triage_check.NO_REPORT", "your StructuredOutput has no report. Call it again with the full plain-text report."
)
FIELD_NOT_TEXT = messages.Message(
    "triage_check.FIELD_NOT_TEXT",
    "your StructuredOutput's {field} must be a string or null. Call it again with every field.",
)
SERIES_NOT_LIST = messages.Message(
    "triage_check.SERIES_NOT_LIST",
    "your StructuredOutput's series must be a list: one entry per companion alert, or [] when the job "
    "carries none. Call it again with every field.",
)
SERIES_ENTRY_FIELDS = messages.Message(
    "triage_check.SERIES_ENTRY_FIELDS",
    "each entry of your StructuredOutput's series needs fingerprint (the companion's), cause and issue_id "
    "(string or null) and draft_addresses (true or false). Call it again with every field.",
)
NO_DRAFT_WHY = messages.Message(
    "triage_check.NO_DRAFT_WHY",
    "you drafted no fix while {repos} were editable, and your report does not say why. If the cause is in "
    'code or configuration there, draft the fix; otherwise put "No draft" and the reason in the '
    "report's Draft section, then call StructuredOutput again.",
)
DRAFT_NOT_EDITABLE = messages.Message(
    "triage_check.DRAFT_NOT_EDITABLE",
    "your draft_repo '{draft}' was not editable for this job ({repos}). Name the repo you drafted in, or null "
    "with the reason in the report.",
)
NO_EDITABLE_REPOS = messages.Message("triage_check.NO_EDITABLE_REPOS", "none")
DRAFT_UNCHANGED = messages.Message(
    "triage_check.DRAFT_UNCHANGED",
    "your draft_repo '{draft}' names a worktree with no changes. Write the draft there, or give "
    "draft_repo null and say in the report why no fix can be drafted.",
)
REPO_JOIN = ", "


def report_series_problem(series: object) -> messages.Text | None:
    if not isinstance(series, list):
        return messages.text(SERIES_NOT_LIST)
    for entry in series:
        if (
            not isinstance(entry, dict)
            or not isinstance(entry.get(FINGERPRINT), str)
            or not entry[FINGERPRINT].strip()
            or any(
                field not in entry or not (entry[field] is None or isinstance(entry[field], str))
                for field in SERIES_TEXT_FIELDS
            )
            or not isinstance(entry.get(DRAFT_ADDRESSES), bool)
        ):
            return messages.text(SERIES_ENTRY_FIELDS)
    return None


def report_problem(
    output: dict[str, Any], editable_repos: list[str], has_changes: Callable[[str], bool | None]
) -> messages.Text | None:
    report = output.get(REPORT)
    if not isinstance(report, str) or not report.strip():
        return messages.text(NO_REPORT)
    problem = report_fields_problem(output) or report_series_problem(output.get(SERIES))
    if problem:
        return problem
    draft = output[DRAFT_REPO]
    if isinstance(draft, str) and draft.strip():
        return draft_problem(draft, editable_repos, has_changes)
    if editable_repos and not says_why_no_draft(report):
        return messages.text(NO_DRAFT_WHY, repos=REPO_JOIN.join(editable_repos))
    return None


def report_fields_problem(output: dict[str, Any]) -> messages.Text | None:
    for field in REPORT_FIELDS:
        if field not in output or not (output[field] is None or isinstance(output[field], str)):
            return messages.text(FIELD_NOT_TEXT, field=field)
    return None


def draft_problem(
    draft: str, editable_repos: list[str], has_changes: Callable[[str], bool | None]
) -> messages.Text | None:
    editable = {name.lower(): name for name in editable_repos}
    if draft.lower() not in editable:
        repos = messages.Text(REPO_JOIN.join(editable_repos)) if editable_repos else messages.text(NO_EDITABLE_REPOS)
        return messages.text(DRAFT_NOT_EDITABLE, draft=draft, repos=repos)
    if has_changes(editable[draft.lower()]) is False:
        return messages.text(DRAFT_UNCHANGED, draft=draft)
    return None


def earlier_report_calls(transcript: handle.Session, tool_use_id: object, triage: Triage) -> int | None:
    if not transcript:
        return None
    ids = triage.report_calls(transcript)
    return None if ids is None else sum(ONE_CALL for found in ids if found != tool_use_id)


def evaluate_report(payload: dict[str, Any], tool_input: dict[str, Any], config: Config) -> Decision:
    triage: Triage = config[TRIAGE]
    transcript = handle.of(payload)
    earlier = earlier_report_calls(transcript, payload.get(claude_code_protocol.TOOL_USE_ID), triage)
    if earlier is None or earlier >= MAX_REPORT_DENIALS:
        return ALLOW, triaged(SESSION_TOOL_REASON)

    def has_changes(repo: str) -> bool | None:
        return worktree_has_changes(os.path.join(config[WORKTREE_ROOT], repo), triage.runs)

    reason = report_problem(tool_input, config[EDITABLE_NAMES], has_changes)
    if reason is None:
        return ALLOW, triaged(SESSION_TOOL_REASON)
    return DENY, messages.concatenated(messages.Text(REPORT_MARKER + plain_words.SPACE), reason)


FAILURE_REASON = messages.Message(
    "triage_check.FAILURE_REASON", "the hook could not read its config or the call, so this call is denied."
)
FAILED_ON = " ({error})"


def failed_on(error: BaseException, triage: Triage | Adapters) -> messages.Text:
    return messages.concatenated(
        triaged(FAILURE_REASON), messages.Text(FAILED_ON.format(error=error_text(error, triage)))
    )


def decide(raw: str, config_path: str | None, *, triage: Triage | Adapters) -> Decision:
    try:
        payload = json.loads(raw)
    except Exception as error:
        return DENY, failed_on(error, triage)
    if not isinstance(payload, dict):
        return DENY, triaged(FAILURE_REASON)
    try:
        place = built(triage, process_triage)
        confined_path = allowed_paths.payload_path_in(config_path, triage_root.roots_in(place.environ), place.files)
        if confined_path is None:
            return DENY, triaged(FAILURE_REASON)
        config = load_config(confined_path, place)
        return evaluate(payload, config)
    except Exception as error:
        return DENY, failed_on(error, triage)


def error_text(error: BaseException, triage: Triage | Adapters) -> str:
    recorded = triage.record(error)
    return recorded if isinstance(recorded, str) else hook_errors.summary(error)


def catalog_of(triage: Triage | Adapters) -> Mapping[str, object]:
    try:
        return built(triage, process_triage).catalog()
    except Exception as error:
        triage.record(error)
        return {}


def respond(raw: str, argv: list[str], triage: Triage | Adapters) -> str:
    config_path = argv[CONFIG_PATH_ARGUMENT] if len(argv) > CONFIG_PATH_ARGUMENT else None
    decision, reason = decide(raw, config_path, triage=triage)
    output = {
        claude_code_protocol.HOOK_EVENT_NAME_OUTPUT: claude_code_protocol.PRE_TOOL_USE,
        PERMISSIONDECISION: decision,
        claude_code_protocol.PERMISSION_DECISION_REASON: messages.rendered_value(reason, catalog_of(triage)),
    }
    return json.dumps({claude_code_protocol.HOOK_SPECIFIC_OUTPUT: output}, separators=(",", ":"))
