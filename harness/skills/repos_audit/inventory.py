import argparse
import base64
import collections
import hashlib
import itertools
import json
import os
import posixpath
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import urlparse

from harness.ports import Reported
from harness.shared import (
    argparse_words,
    exit_codes,
    plain_words,
    pytest_args,
    run_output,
    session_home,
    text_lines,
    workspace_names,
)
from harness.skills.repos_audit import common, findings_ledger, repos_manifest, sync_repos

ARCHITECTURE_DOC = "ARCHITECTURE.md"
TESTING_DOC = "TESTING.md"
UI_DOC = "DESIGN.md"
REQUIRED_DOCS = (workspace_names.README_MD, ARCHITECTURE_DOC, TESTING_DOC)
RUN_LOCALLY = "run locally"
CONFIGURATION_ROLE = "configuration"
TECHNOLOGIES_ROLE = "technologies"
PREREQUISITES_ROLE = "prerequisites"
TESTS_ROLE = "tests"
GATE_ROLE = "gate"
CI_ROLE = "ci"
CLONE_TOPIC = "clone"
WORKSPACE_PHRASES = ("workspace-level", "workspace root", "workspace folder")
REPO_WORDS = ("repo", "repository")
AGENT_FILE_NAMES = (workspace_names.CLAUDE_MD, workspace_names.AGENTS_MD, ".cursorrules")
WORKSPACE_AGENT_FILES = (workspace_names.AGENTS_MD, workspace_names.CLAUDE_MD)
AGENT_FOLDERS = (".claude/", ".cursor/")
PYTHON_GENERATOR_PREFIX = "new_"
QUOTE_CLASS = r"[\"']"
JOIN_PATH_COMMAND = "Join-Path"
PYTHON_PATH_JOIN = "os.path.join("
REDACTED = "[redacted]"
COMMENT = "#"
ANCHOR = "#"
BACKSLASH = "\\"
PARENT = ".."
WORKSPACE_VARIABLE_WORDS = ("workspace", "fleet", "ws")
HIDDEN = "."
REPO_ROOT = "."
DETAIL_LIMIT = 200
DETAIL_JOIN = "; "
SAID_LIMIT = 160
NOTHING_SAID = "the command printed nothing"
LOCATION_SAID_LIMIT = 120
COMMIT_LIMIT = 12
ID_LIMIT = 8
CONTENT_LIMIT = 16
MORE_LINES_LIMIT = 12
ONE_LINE = 1
HEADING_TEXT_GROUP = 1
REMOTE_OWNER_GROUP = 1
REMOTE_NAME_GROUP = 2
LINE_START = 0
LINK_TARGET_GROUP = 1
SECTION_TITLE_GROUP = 1
UI_EVIDENCE_LIMIT = 5
UI_SHOWN = 3
SOURCES_LIMIT = 8
GENERATORS_LIMIT = 6
FINDING_PREFIX = "F"
SECRET_PREFIX = "secret:"
PRIVATE_PREFIX = "private:"

DESIGN_WITHOUT_UI = "design-without-ui"
README_TOPIC = "readme-topic"
UNLINKED_DOC = "unlinked-doc"
AGENT_FILE = "agent-file"
NESTED_DOC = "nested-doc"
PRIVATE_DOC_REF = "private-doc-ref"
WORKSPACE_REF_KIND = "workspace-ref"
CROSS_APP_NAME = "cross-app-name"
CROSS_APP_LINK = "cross-app-link"
CROSS_APP_HOST = "cross-app-host"
OUTSIDE_LINK = "outside-link"
DEAD_LINK = "dead-link"
UNCOVERED_PART = "uncovered-part"
SENSITIVE_FILE = "sensitive-file"
PRIVATE_TERM = PRIVATE_PREFIX + "term"
CONSUMER_PATH = "consumer-path"
CONSUMER_NAME = "consumer-name"
SECRET_SCANNING_DISABLED = "secret-scanning-disabled"
SECRET_SCAN_UNAVAILABLE = "secret-scan-unavailable"
GITHUB_ALERT = SECRET_PREFIX + "github-alert"
HISTORY_NOT_SCANNED = "history-not-scanned"
HISTORY_SECRET = SECRET_PREFIX + "history"
TOKEN = "token"
KEY_LIKE_HEX = "key-like-hex"
PRIVATE_KEY = "private-key"
ACCOUNT_KEY = "account-key"
PASSWORD_LITERAL = "password-literal"
JWT = "jwt"
LAN_ADDRESS = "lan-address"
USER_PROFILE_PATH = "user-profile-path"

LINES_KEY = "lines"
REPO_KEY = "repo"
AT_KEY = "at"
HEAD_KEY = "head"
FILES_KEY = "files"
COUNTS_KEY = "counts"
UI_KEY = "ui"
REQUIRED_KEY = "required"
PRESENT_KEY = "present"
SOURCES_KEY = "sources"
PARTS_KEY = "parts"
SECTIONS_KEY = "sections"
GENERATORS_KEY = "generators"
UNCHECKED_KEY = "unchecked_names"
QUOTED_GROUP = "quoted"
BARE_GROUP = "bare"
SAMPLE_SUBJECT = "1234567890"
SAMPLE_NAME = "John Doe"
SUBJECT_CLAIM = "sub"
NAME_CLAIM = "name"
LEAK_FILE = "File"
LEAK_LINE = "StartLine"
LEAK_RULE = "RuleID"
LEAK_COMMIT = "Commit"
LEAK_FINGERPRINT = "Fingerprint"
UNKNOWN = "?"

REQUIRED_AT_ROOT = "{name} is required at the repo root"
UI_EVIDENCE = " (UI evidence: {files})"
EVIDENCE_SEPARATOR = "; "
NO_UI = "no UI file or UI package found in the tracked tree"
TOPICS_UNCOVERED = "no heading or command covers: {topics}"
LIST_SEPARATOR = ", "
README_UNLINKED = "README.md does not link it"
AGENT_FILE_UNLINKED = "an agent instruction file is tracked and README.md does not link it; it is public too"
NESTED = "a doc below the root breaks one-layer disclosure"
FOLDER_UNNAMED = "no root doc names this folder"
PROJECT_UNNAMED = "no root doc names this project"
SENSITIVE = "a file of a kind that holds keys or secrets is tracked"
MORE_LINES = " (+{count} more line(s): {numbers})"
NUMBER_SEPARATOR = ","
NOT_GITHUB = "origin is not a GitHub remote"
SCANNING_DISABLED = "GitHub secret scanning is disabled on this public repo: {said}"
DISABLED_SIGN = "secret scanning is disabled"
ALERTS_FAILED = "gh api secret-scanning/alerts failed: {said}"
LOCATIONS_FAILED = "alert #{number} ({kind}) locations failed: {said}"
ALERT = "alert #{number} ({kind})"
UNREAD_LOCATION = "(location unread)"
HISTORY_PLACE = "(history)"
NO_LINE_NUMBER = 0
NO_LINE = str(NO_LINE_NUMBER)
UNKNOWN_FILE = "(unknown file)"
NO_GITLEAKS = (
    "gitleaks was not found, so the full commit history was not scanned; the tracked tree and GitHub's own alerts were"
)
GITLEAKS_FAILED = "gitleaks failed: {said}"
NO_REPORT = "gitleaks wrote no readable report: {error}"
NOT_A_LIST = "the report is not a list of findings"
LEAK = "rule {rule} in commit {commit}, fingerprint {fingerprint}"
NOT_AUDITED = "{name} is not an audited repo in this run"
NOT_LATEST = "refusing: {name} is not the latest commit of origin's default branch: {stale}"
NO_SYNC = "no sync.json: run repos_manifest.py start first"
SYNC_NOT_CURRENT = "its sync was {state} ({reason})"
HEAD_MOVED = "HEAD moved after the sync"
SUMMARY = "{name}: {count} finding(s) ({definitive} definitive) -> {path}"
COUNT_LINE = "  {kind:<24} {count}"
REFUSED_EXIT = 1

GH_API = ("gh", "api")
PAGINATE = "--paginate"
JQ = "--jq"
ALERTS_PATH = "repos/{repo}/secret-scanning/alerts?state=open"
ALERTS_JQ = ".[] | [.number, .secret_type] | @tsv"
LOCATIONS_PATH = "repos/{repo}/secret-scanning/alerts/{number}/locations"
LOCATIONS_JQ = '.[] | [.details.path // "", .details.start_line // 0] | @tsv'
GITHUB_REPO = "{owner}/{name}"
GITLEAKS_GIT = "git"
GITLEAKS_OPTIONS = ("--log-opts=--all", "--redact", "--report-format", "json", "--report-path")
GITLEAKS_TAIL = ("--exit-code", "0", "--no-banner")
GITHUB_HOST = "github.com"
GIT_SUFFIX = ".git"
GITHUB_REMOTE = re.compile(r"github\.com[/:]([^/]+)/([^/\s]+?)(?:\.git)?$")
URL_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.IGNORECASE)
HOST_PARTS = re.compile(r"[.-]")

UI_EXTENSIONS = (
    ".cshtml",
    ".razor",
    ".html",
    ".tsx",
    ".jsx",
    ".vue",
    ".astro",
    ".svelte",
    ".css",
    ".scss",
    ".component.ts",
)
INLINE_CODE = re.compile(r"`[^`]*`")
FENCED = re.compile(
    "^(" + "|".join(re.escape(mark) for mark in plain_words.FENCE_MARKS) + r").*?^\1[^\n]*$",
    re.MULTILINE | re.DOTALL,
)
README_TOPICS = {
    TECHNOLOGIES_ROLE: r"\btech|\bstack\b|\bbuilt with\b|\bcomponents?\b|\barchitecture\b|\boverview\b|\bwhat it is\b",
    PREREQUISITES_ROLE: r"\bprereq|\brequirements?\b|\binstall|\bdependenc|\byou need\b|\btooling\b",
    CLONE_TOPIC: r"\bclone\b|\bget(?:ting)? started\b|\bsetup\b|\bset up\b|\bquick ?start\b",
    CONFIGURATION_ROLE: r"\bconfig|\bsecrets?\b|\benvironment\b|\bsettings\b|\bvariables?\b",
    RUN_LOCALLY: r"\brun(?:ning)?\b|\blocal(?:ly)?\b|\bdevelop(?:ment)?\b",
    TESTS_ROLE: r"\btests?\b|\btesting\b",
    GATE_ROLE: r"\bgates?\b",
}
APPSETTINGS_STEM = "appsettings"
RUN_COMMANDS = ("dotnet run", "ng serve", "uvicorn")
README_TOPIC_COMMANDS = {
    CLONE_TOPIC: r"\bgit clone\b",
    CONFIGURATION_ROLE: r"(?:^|[\s`])\.env(?:\.[\w-]+)?\b|\buser[- ]secrets\b|\bdotnet user-secrets\b|\b"
    + re.escape(APPSETTINGS_STEM)
    + r"\.",
    RUN_LOCALLY: r"\b"
    + plain_words.either(RUN_COMMANDS)
    + r"\b|\bnpm (?:start|run (?:serve|start|dev)\S*)|\bpython \S*server\.py\b",
    TESTS_ROLE: r"\bdotnet test\b|\bvitest\b|\bpytest\b|\bnpm (?:run )?(?:test|e2e)\S*|\bplaywright test\b",
    GATE_ROLE: r"\bgate\.ps1\b",
}
NEVER_MATCHES = r"(?!)"
HEADING_SEPARATOR = " | "
PROJECT_EXTENSIONS = ("csproj", "fsproj", "sln", "slnx")
PROJECT_FILE_NAMES = ("package.json", "pyproject.toml", "Dockerfile")
PROJECT_FILE = r"[^/]+\." + plain_words.either(PROJECT_EXTENSIONS) + "|" + plain_words.alternation(PROJECT_FILE_NAMES)
PATH_SEGMENT_GROUP = r"(?:^|/)(?:"
PROJECT_FILES = re.compile(
    PATH_SEGMENT_GROUP + PROJECT_FILE + r"|docker-compose[^/]*\.ya?ml)$|^\.github/workflows/[^/]+\.ya?ml$",
    re.IGNORECASE,
)
PROJECT_STEMS_IGNORED = {"package", "dockerfile"}
INLINE_LINK = re.compile(r"\[[^\]]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
REFERENCE_LINK = re.compile(r"\s*\[[^\]]+\]:\s*(\S+)")
URL = re.compile(r"https?://[^\s)\]>\"'`]+")
HEADING = re.compile(r"^#{1,6}[^\S\n]+(\S.*)?$", re.MULTILINE)
PRIVATE_DOC = [
    (
        PRIVATE_DOC_REF,
        common.DEFINITIVE,
        re.compile(r"~[\\/]\.claude|%USERPROFILE%[\\/]\.claude|\$env:USERPROFILE[\\/]\.claude", re.IGNORECASE),
    ),
    (PRIVATE_DOC_REF, common.ADVISORY, re.compile(r"(?<![\w-])CLAUDE\.md|(?<![\w.-])\.claude[\\/]")),
]
WORKSPACE_REF = re.compile(
    r"\b(?:" + "|".join(re.escape(phrase).replace(r"\ ", r"\s+") for phrase in WORKSPACE_PHRASES) + r")\b",
    re.IGNORECASE,
)
AT_LEAST = "{{{},}}"
EXACTLY = "{{{}}}"
GITHUB_TOKEN_PREFIXES = ("ghp_", "gho_", "ghu_", "ghs_", "ghr_")
GITHUB_TOKEN_LENGTH = 36
FINE_GRAINED_PREFIX = "github_pat_"
FINE_GRAINED_LENGTH = 50
AWS_KEY_PREFIX = "AKIA"
AWS_KEY_LENGTH = 16
SLACK_PREFIXES = ("xoxa-", "xoxb-", "xoxp-", "xoxr-", "xoxs-")
SLACK_LENGTH = 10
OPENAI_PREFIX = "sk-"
OPENAI_KINDS = ("proj-", "svcacct-", "admin-")
OPENAI_LENGTH = 32
LIVE_KEY_PREFIXES = ("sk_live_", "rk_live_")
LIVE_KEY_LENGTH = 20
GOOGLE_KEY_PREFIX = "AIza"
GOOGLE_KEY_LENGTH = 35
TOKEN_SHAPES = (
    plain_words.either(GITHUB_TOKEN_PREFIXES) + "[A-Za-z0-9]" + AT_LEAST.format(GITHUB_TOKEN_LENGTH),
    re.escape(FINE_GRAINED_PREFIX) + "[A-Za-z0-9_]" + AT_LEAST.format(FINE_GRAINED_LENGTH),
    re.escape(AWS_KEY_PREFIX) + "[0-9A-Z]" + EXACTLY.format(AWS_KEY_LENGTH) + plain_words.WORD_EDGE,
    plain_words.either(SLACK_PREFIXES) + "[A-Za-z0-9-]" + AT_LEAST.format(SLACK_LENGTH),
    re.escape(OPENAI_PREFIX) + plain_words.either(OPENAI_KINDS) + "?[A-Za-z0-9_-]" + AT_LEAST.format(OPENAI_LENGTH),
    plain_words.either(LIVE_KEY_PREFIXES) + "[A-Za-z0-9]" + AT_LEAST.format(LIVE_KEY_LENGTH),
    re.escape(GOOGLE_KEY_PREFIX) + "[0-9A-Za-z_-]" + EXACTLY.format(GOOGLE_KEY_LENGTH),
)
HEX_KEY_OWNERS = ("api", "subscription", "access", "account", "primary")
HEX_KEY_WORD = "key"
SECRET_WORD = "secret"
HEX_KEY_LENGTH = 32
PEM_BEGIN = "-----BEGIN "
PEM_END = "-----END "
PEM_KINDS = ("RSA ", "EC ", "OPENSSH ", "DSA ", "ENCRYPTED ")
PEM_TAIL = "PRIVATE KEY-----"
ACCOUNT_KEY_NAMES = ("AccountKey", "SharedAccessKey")
ACCOUNT_KEY_LENGTH = 20
SETTING_EQUALS = "="
PASSWORD_WORDS = ("password", "pwd")
PASSWORD_LENGTH = 6
JWT_HEAD = "eyJ"
JWT_PART_LENGTH = 10
JWT_PART = re.escape(JWT_HEAD) + "[A-Za-z0-9_-]" + AT_LEAST.format(JWT_PART_LENGTH)
SECRETS = [
    (TOKEN, common.DEFINITIVE, re.compile("|".join(plain_words.WORD_EDGE + shape for shape in TOKEN_SHAPES))),
    (
        KEY_LIKE_HEX,
        common.ADVISORY,
        re.compile(
            "(?:"
            + plain_words.either(HEX_KEY_OWNERS)
            + "[-_]?"
            + re.escape(HEX_KEY_WORD)
            + "|"
            + re.escape(SECRET_WORD)
            + r")[\"']?\s*[=:]\s*[\"']?[0-9a-f]"
            + EXACTLY.format(HEX_KEY_LENGTH)
            + "(?![0-9a-f])",
            re.IGNORECASE,
        ),
    ),
    (
        PRIVATE_KEY,
        common.DEFINITIVE,
        re.compile(re.escape(PEM_BEGIN) + plain_words.either(PEM_KINDS) + "?" + re.escape(PEM_TAIL)),
    ),
    (
        ACCOUNT_KEY,
        common.DEFINITIVE,
        re.compile(
            plain_words.either(ACCOUNT_KEY_NAMES)
            + re.escape(SETTING_EQUALS)
            + "[A-Z0-9+/]"
            + AT_LEAST.format(ACCOUNT_KEY_LENGTH)
            + "={0,2}",
            re.IGNORECASE,
        ),
    ),
    (
        PASSWORD_LITERAL,
        common.ADVISORY,
        re.compile(
            r"[\"']?\b\w*"
            + plain_words.either(PASSWORD_WORDS)
            + r"\w*[\"']?\s*[=:]\s*[\"'](?![$<{%*`])(?P<quoted>[^\"'\s]"
            + AT_LEAST.format(PASSWORD_LENGTH)
            + r")[\"']|(?:^|[;\"'])"
            + plain_words.either(PASSWORD_WORDS)
            + r"=(?![\"'$<{%*`\s])(?P<bare>[^;\"'\s]"
            + AT_LEAST.format(PASSWORD_LENGTH)
            + ")",
            re.IGNORECASE,
        ),
    ),
    (
        JWT,
        common.ADVISORY,
        re.compile(
            plain_words.WORD_EDGE + JWT_PART + r"\." + JWT_PART + r"\.[A-Za-z0-9_-]" + AT_LEAST.format(JWT_PART_LENGTH)
        ),
    ),
]
NO_ADDRESS_BEFORE = r"(?<![\d.])"
NO_ADDRESS_AFTER = r"(?![\d.])"
OCTET = r"\d{1,3}"
OCTET_JOIN = "."
CLASS_A_NETWORK = "10."
HOME_NETWORK_PREFIX = "192.168."
CLASS_B_NETWORK = "172."
CLASS_B_SECOND_OCTETS = r"(?:1[6-9]|2\d|3[01])"
PROFILES_FOLDER = "Users"
SHARED_PROFILES = ("Public", "Default")
HOME_FOLDER = "home"
RUNNER_ACCOUNT = "runner"
SHARED_MAC_PROFILE = "Shared"
ESCAPED_OCTET_JOIN = re.escape(OCTET_JOIN)
MARKERS = [
    (
        LAN_ADDRESS,
        common.ADVISORY,
        re.compile(
            NO_ADDRESS_BEFORE
            + re.escape(CLASS_A_NETWORK)
            + ESCAPED_OCTET_JOIN.join((OCTET, OCTET, OCTET))
            + NO_ADDRESS_AFTER
        ),
    ),
    (
        LAN_ADDRESS,
        common.ADVISORY,
        re.compile(
            NO_ADDRESS_BEFORE
            + re.escape(HOME_NETWORK_PREFIX)
            + ESCAPED_OCTET_JOIN.join((OCTET, OCTET))
            + NO_ADDRESS_AFTER
        ),
    ),
    (
        LAN_ADDRESS,
        common.ADVISORY,
        re.compile(
            NO_ADDRESS_BEFORE
            + re.escape(CLASS_B_NETWORK)
            + ESCAPED_OCTET_JOIN.join((CLASS_B_SECOND_OCTETS, OCTET, OCTET))
            + NO_ADDRESS_AFTER
        ),
    ),
    (
        USER_PROFILE_PATH,
        common.DEFINITIVE,
        re.compile(
            r"\b[A-Z]:\\"
            + re.escape(PROFILES_FOLDER)
            + r"\\(?!"
            + "|".join(re.escape(name) + r"\\" for name in SHARED_PROFILES)
            + r"|<|%|\{|\$|\.\.\.)[^\\\s\"'`]+",
            re.IGNORECASE,
        ),
    ),
    (
        USER_PROFILE_PATH,
        common.ADVISORY,
        re.compile(
            r"(?<![\w/.-])/"
            + re.escape(HOME_FOLDER)
            + "/(?!"
            + re.escape(RUNNER_ACCOUNT)
            + r"/|<|\$|\{)[a-z_][\w-]*/|(?<![\w/.-])/"
            + re.escape(PROFILES_FOLDER)
            + "/(?!"
            + re.escape(SHARED_MAC_PROFILE)
            + r"/|<|\$|\{)[^/\s]+/"
        ),
    ),
]
FINDING_KINDS = (
    common.MISSING_DOC,
    DESIGN_WITHOUT_UI,
    README_TOPIC,
    UNLINKED_DOC,
    AGENT_FILE,
    NESTED_DOC,
    PRIVATE_DOC_REF,
    WORKSPACE_REF_KIND,
    CROSS_APP_NAME,
    CROSS_APP_LINK,
    CROSS_APP_HOST,
    OUTSIDE_LINK,
    DEAD_LINK,
    UNCOVERED_PART,
    SENSITIVE_FILE,
    PRIVATE_TERM,
    CONSUMER_PATH,
    CONSUMER_NAME,
    SECRET_SCANNING_DISABLED,
    SECRET_SCAN_UNAVAILABLE,
    GITHUB_ALERT,
    HISTORY_NOT_SCANNED,
    HISTORY_SECRET,
    *(SECRET_PREFIX + name for name, _, _ in SECRETS),
    *(PRIVATE_PREFIX + name for name, _, _ in MARKERS),
)
PEM_KEY_END = re.compile(re.escape(PEM_END) + "[A-Z ]*" + re.escape(PEM_TAIL))
PEM_ESCAPED_NEWLINE = re.compile(r"\\n|`n")
PEM_NON_BASE64 = re.compile(r"[^A-Za-z0-9+/=]")
PEM_STUB_BODY_MAX = 64
JWT_PART_SEPARATOR = "."
BASE64_PAD = "="
BASE64_BLOCK = 4
MAC_ADDRESS = re.compile(r"(?<![\w:-])[0-9A-F]{2}(?:[:-][0-9A-F]{2}){5}(?![\w:-])", re.IGNORECASE)
LOCKFILE_NAMES = (
    "package-lock.json",
    "npm-shrinkwrap.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "packages.lock.json",
    "poetry.lock",
    "uv.lock",
    "Pipfile.lock",
)
PATH_START = "(?:^|/)"
LOCKFILE = re.compile(PATH_START + plain_words.either(LOCKFILE_NAMES) + "$", re.IGNORECASE)
NAMES_A_PASSWORD = re.compile(r"pass(?:word)?|pwd", re.IGNORECASE)
ENV_FILE = ".env"
ENV_SAMPLE_SUFFIXES = ("example", "sample", "template", "defaults")
SENSITIVE_FILE_NAMES = ("id_rsa", "id_ed25519", "secrets.json", "local.settings.json")
SENSITIVE_EXTENSIONS = ("pfx", "p12", "pem", "key", "jks", "keystore", "publishsettings")
SENSITIVE_NAME = re.compile(
    PATH_START
    + "(?:"
    + re.escape(ENV_FILE)
    + r"(?:\.(?!"
    + "|".join(re.escape(suffix) + "$" for suffix in ENV_SAMPLE_SUFFIXES)
    + r")[\w.-]+)?|"
    + plain_words.alternation(SENSITIVE_FILE_NAMES)
    + r")$|\."
    + plain_words.either(SENSITIVE_EXTENSIONS)
    + "$",
    re.IGNORECASE,
)
AGENT_FILES = re.compile(
    PATH_SEGMENT_GROUP
    + "|".join(re.escape(name) for name in AGENT_FILE_NAMES)
    + r")$|^(?:"
    + "|".join(re.escape(folder) for folder in AGENT_FOLDERS)
    + r")",
    re.IGNORECASE,
)
SOURCE_ROLES = {
    TECHNOLOGIES_ROLE: re.compile(PATH_SEGMENT_GROUP + PROJECT_FILE + ")$"),
    PREREQUISITES_ROLE: re.compile(
        r"(?:^|/)(?:global\.json|\.nvmrc|\.node-version|\.python-version|pyproject\.toml"
        r"|package\.json|\.tool-versions)$"
    ),
    CONFIGURATION_ROLE: re.compile(
        PATH_SEGMENT_GROUP + re.escape(APPSETTINGS_STEM) + r"[^/]*\.json|\.env\.(?:example|sample|template)|"
        r"local\.settings\.sample\.json|settings\.(?:ts|js|py))$",
        re.IGNORECASE,
    ),
    RUN_LOCALLY: re.compile(r"(?:^|/)(?:launchSettings\.json|package\.json|Procfile|docker-compose[^/]*\.ya?ml)$"),
    TESTS_ROLE: re.compile(
        r"(?:^|/)(?:[^/]*Tests?[^/]*\.csproj|playwright\.config\.\w+|vitest\.config\.\w+|"
        r"karma\.conf\.\w+|pytest\.ini|conftest\.py)$",
        re.IGNORECASE,
    ),
    GATE_ROLE: re.compile(r"(?:^|/)gate\.(?:ps1|sh|py)$", re.IGNORECASE),
    CI_ROLE: re.compile(r"^\.github/workflows/[^/]+\.ya?ml$"),
}
SECTION = re.compile(r"^##[^\S\n]+(\S.*)?$", re.MULTILINE)
SECTION_NUMBER = re.compile(r"^\d+[.)]\s*")
SECTION_PUNCTUATION = re.compile(r"[^a-z0-9 ]+")
SPACES = re.compile(r"\s+")
TEST_FOLDERS = ("tests", "test", "__tests__", "e2e")
TEST_PATH = re.compile(
    PATH_SEGMENT_GROUP
    + "|".join(re.escape(folder) for folder in TEST_FOLDERS)
    + r"|[^/]*\.Tests?(?:\.[^/]+)?)/|\.(?:spec|test)\.\w+$|(?:^|/)"
    + re.escape(pytest_args.TEST_PREFIX)
    + r"[^/]+\.py$",
    re.IGNORECASE,
)
GENERATOR = re.compile(
    r"^\s*(?:def\s+(" + re.escape(PYTHON_GENERATOR_PREFIX) + r"\w+)|public\s+static\s+\w+[\w<>\[\], ]*\s+(New\w+)\s*\(|"
    r"(?:export\s+)?function\s+(new[A-Z]\w*)\s*\(|static\s+class\s+(Generated)\b)"
)
GENERATOR_ROW = "{rel}:{number} {name}"
CSHARP = ".cs"
SCRIPT_FILES = re.compile(r"\.(?:ps1|psm1|sh|bash|cmd|bat|py|js|mjs|cjs|ts)$", re.IGNORECASE)


class LineMatcher(Protocol):
    def search(self, line: str) -> bool: ...


class Scrub(Protocol):
    def __call__(self, text: str) -> str: ...


@dataclass(frozen=True)
class Tree:
    path: str
    tracked: list[str]
    files: common.RepoFiles

    def text(self, rel: str) -> str | None:
        return common.read_text(os.path.join(self.path, rel), self.files)

    def has(self, rel: str) -> bool:
        return self.files.exists(os.path.join(self.path, rel))


class Findings:
    def __init__(self, scrub: Scrub, tree: Tree | None = None) -> None:
        self.rows: dict[tuple[str, str], dict[str, Any]] = {}
        self.scrub = scrub
        self.tree = tree

    def content(self, row: dict[str, Any]) -> str:
        text = None
        if self.tree is not None and row[LINES_KEY]:
            body = self.tree.text(row[findings_ledger.FILE_COLUMN])
            if body is not None:
                lines = body.splitlines()
                text = text_lines.LINE_END.join(
                    lines[number - text_lines.FIRST_LINE].strip()
                    for number in row[LINES_KEY]
                    if text_lines.FIRST_LINE <= number <= len(lines)
                )
        chosen = text if text is not None else row[findings_ledger.DETAIL_COLUMN]
        digest = hashlib.sha256()
        if chosen:
            digest.update(chosen.encode(text_lines.UTF8))
        return digest.hexdigest()[:CONTENT_LIMIT]

    def add(self, kind: str, severity: str, rel: str, line: int, detail: str | None = None) -> None:
        row = self.rows.setdefault(
            (kind, rel),
            {
                findings_ledger.KIND_COLUMN: kind,
                findings_ledger.SEVERITY_COLUMN: severity,
                findings_ledger.FILE_COLUMN: rel,
                LINES_KEY: [],
                findings_ledger.DETAIL_COLUMN: None,
            },
        )
        if severity == common.DEFINITIVE:
            row[findings_ledger.SEVERITY_COLUMN] = common.DEFINITIVE
        if line and line not in row[LINES_KEY]:
            row[LINES_KEY].append(line)
        if not detail:
            return
        scrubbed, held = self.scrub(detail), row[findings_ledger.DETAIL_COLUMN]
        if not held:
            row[findings_ledger.DETAIL_COLUMN] = scrubbed[:DETAIL_LIMIT]
        elif scrubbed not in held.split(DETAIL_JOIN):
            row[findings_ledger.DETAIL_COLUMN] = (held + DETAIL_JOIN + scrubbed)[:DETAIL_LIMIT]

    def table(self) -> tuple[str, list[dict[str, Any]]]:
        ordered = sorted(
            self.rows.values(),
            key=lambda row: (
                row[findings_ledger.SEVERITY_COLUMN] != common.DEFINITIVE,
                row[findings_ledger.KIND_COLUMN],
                row[findings_ledger.FILE_COLUMN],
            ),
        )
        lines = [findings_ledger.FINDINGS_HEADER]
        for row in ordered:
            row[findings_ledger.ID_COLUMN] = finding_id(
                row[findings_ledger.KIND_COLUMN], row[findings_ledger.FILE_COLUMN]
            )
            row[findings_ledger.CONTENT_KEY] = self.content(row)
            first, *more = row[LINES_KEY] or [NO_LINE_NUMBER]
            extra = (
                MORE_LINES.format(
                    count=len(more),
                    numbers=NUMBER_SEPARATOR.join(str(number) for number in more[: MORE_LINES_LIMIT - ONE_LINE]),
                )
                if more
                else None
            )
            detail = (
                "".join(part for part in (row[findings_ledger.DETAIL_COLUMN], extra) if part)
                .replace(findings_ledger.COLUMN_SEPARATOR, common.SPACE)
                .replace(text_lines.LINE_END, common.SPACE)
            )
            lines.append(
                findings_ledger.COLUMN_SEPARATOR.join(
                    [
                        row[findings_ledger.ID_COLUMN],
                        row[findings_ledger.KIND_COLUMN],
                        row[findings_ledger.SEVERITY_COLUMN],
                        row[findings_ledger.FILE_COLUMN],
                        str(first),
                        detail,
                    ]
                )
            )
        return text_lines.LINE_END.join(lines) + text_lines.LINE_END, ordered


def finding_id(kind: str, rel: str) -> str:
    return (
        FINDING_PREFIX
        + hashlib.sha256((kind + findings_ledger.COLUMN_SEPARATOR + rel).encode(text_lines.UTF8)).hexdigest()[:ID_LIMIT]
    )


def load_terms(path: str | None, files: common.RepoFiles) -> list[str]:
    if not path:
        return []
    return [line.strip() for line in files.read_lines(path) if line.strip() and not line.lstrip().startswith(COMMENT)]


def scrubber(terms: Iterable[str]) -> Scrub:
    patterns = (
        [pattern for _, _, pattern in SECRETS + MARKERS]
        + [MAC_ADDRESS]
        + [re.compile(re.escape(term), re.IGNORECASE) for term in terms]
    )

    def scrub(text: str) -> str:
        for pattern in patterns:
            text = pattern.sub(REDACTED, text)
        return text

    return scrub


def numbered(text: str) -> Iterator[tuple[int, str]]:
    return enumerate(text.splitlines(), text_lines.FIRST_LINE)


def readme_missing_topics(readme: str) -> list[str]:
    headings = HEADING_SEPARATOR.join(
        match.group(HEADING_TEXT_GROUP) for match in HEADING.finditer(readme) if match.group(HEADING_TEXT_GROUP)
    ).lower()
    text = readme.lower()
    return [
        topic
        for topic, pattern in README_TOPICS.items()
        if not re.search(pattern, headings) and not re.search(README_TOPIC_COMMANDS.get(topic, NEVER_MATCHES), text)
    ]


def ui_evidence(tracked: Iterable[str]) -> list[str]:
    found = [rel for rel in tracked if not common.vendored(rel) and rel.lower().endswith(UI_EXTENSIONS)]
    return found[:UI_EVIDENCE_LIMIT]


def github_repo(audit: common.Audit, path: str) -> tuple[str, str] | None:
    _, url, _ = common.git(audit, path, *repos_manifest.REMOTE_URL)
    match = GITHUB_REMOTE.search(url.strip()) if url is not None else None
    if match is None:
        return None
    owner, name = match.group(REMOTE_OWNER_GROUP, REMOTE_NAME_GROUP)
    return owner.lower(), name.lower()


def prose_only(text: str) -> str:
    def blank(match: re.Match[str]) -> str:
        return text_lines.LINE_END * match.group().count(text_lines.LINE_END)

    return INLINE_CODE.sub(blank, FENCED.sub(blank, text))


def link_targets(text: str) -> Iterator[tuple[int, str]]:
    for number, line in numbered(prose_only(text)):
        start = LINE_START
        reference = REFERENCE_LINK.match(line)
        if reference:
            yield number, reference.group(LINK_TARGET_GROUP)
            start = reference.end()
        for match in INLINE_LINK.finditer(line, start):
            yield number, match.group(LINK_TARGET_GROUP)


def root_markdown(tracked: Iterable[str]) -> list[str]:
    return [rel for rel in tracked if common.is_markdown(rel) and common.SLASH not in rel]


@dataclass(frozen=True)
class PrivateDocs:
    folder: str
    guides: str | None


PRIVATE_DOCS_KEY = "privateDocs"
PRIVATE_FOLDER_KEY = "folder"
PRIVATE_GUIDES_KEY = "guides"
PRIVATE_DOCS_UNJUDGED = "{name}: no workspace docs folder is configured, so no reference to it was judged"
PRIVATE_FOLDER_REFERENCE = r"(?<![\w.-]){folder}"
PRIVATE_GUIDE_REFERENCE = r"(?<![\w-]){guides}[\w.-]+{suffix}"
SIBLING_REPO = r"\b(?:{names})\s+(?:{words})\b"


def private_docs_of(folder: str | None, guides: str | None) -> PrivateDocs | None:
    if not folder:
        return None
    return PrivateDocs(folder, plain_words.after_last(guides, common.SLASH) if guides else None)


def private_docs_in(receipt: dict[str, Any]) -> PrivateDocs | None:
    found = receipt.get(PRIVATE_DOCS_KEY)
    if not isinstance(found, dict) or not isinstance(found.get(PRIVATE_FOLDER_KEY), str):
        return None
    guides = found.get(PRIVATE_GUIDES_KEY)
    return PrivateDocs(found[PRIVATE_FOLDER_KEY], guides if isinstance(guides, str) else None)


def private_docs_record(private: PrivateDocs) -> dict[str, str | None]:
    return {PRIVATE_FOLDER_KEY: private.folder, PRIVATE_GUIDES_KEY: private.guides}


def private_reference(private: PrivateDocs) -> re.Pattern[str]:
    named = [PRIVATE_FOLDER_REFERENCE.format(folder=re.escape(private.folder + common.SLASH))]
    if private.guides:
        named.append(
            PRIVATE_GUIDE_REFERENCE.format(
                guides=re.escape(private.guides + common.SLASH), suffix=re.escape(workspace_names.MARKDOWN_SUFFIX)
            )
        )
    return re.compile(WORKSPACE_ALTERNATION.join(named))


@dataclass(frozen=True)
class Context:
    owner: str | None
    own_name: str | None
    siblings: set[str]
    named_repo: re.Pattern[str] | None
    private_docs: re.Pattern[str] | None = None


def context_of(siblings: list[str], origin: tuple[str, str] | None, private: PrivateDocs | None = None) -> Context:
    named = (
        re.compile(
            SIBLING_REPO.format(
                names=WORKSPACE_ALTERNATION.join(re.escape(name) for name in siblings),
                words=WORKSPACE_ALTERNATION.join(REPO_WORDS),
            )
        )
        if siblings
        else None
    )
    owner, own_name = origin if origin else (None, None)
    reference = private_reference(private) if private else None
    return Context(owner, own_name, {name.lower() for name in siblings}, named, reference)


def doc_criteria(
    tree: Tree,
    siblings: list[str],
    origin: tuple[str, str] | None,
    findings: Findings,
    private: PrivateDocs | None = None,
) -> tuple[list[str], list[str]]:
    root_docs = root_markdown(tree.tracked)
    ui = ui_evidence(tree.tracked)
    required = list(REQUIRED_DOCS) + ([UI_DOC] if ui else [])
    presence_findings(root_docs, ui, required, findings)
    linked = readme_findings(tree, root_docs, findings)
    disclosure_findings(tree.tracked, root_docs, linked, findings)
    context = context_of(siblings, origin, private)
    for rel in tree.tracked:
        text = tree.text(rel) if common.is_markdown(rel) and not common.vendored(rel) else None
        if text:
            for number, line in numbered(text):
                line_findings(rel, number, line, context, findings)
            for number, target in link_targets(text):
                link_finding(tree, rel, number, target, findings)
    return ui, required


def presence_findings(root_docs: list[str], ui: list[str], required: list[str], findings: Findings) -> None:
    for name in required:
        if name not in root_docs:
            detail = REQUIRED_AT_ROOT.format(name=name)
            if name == UI_DOC:
                detail += UI_EVIDENCE.format(files=EVIDENCE_SEPARATOR.join(ui[:UI_SHOWN]))
            findings.add(common.MISSING_DOC, common.DEFINITIVE, name, NO_LINE_NUMBER, detail)
    if UI_DOC in root_docs and not ui:
        findings.add(DESIGN_WITHOUT_UI, common.ADVISORY, UI_DOC, NO_LINE_NUMBER, NO_UI)


def readme_findings(tree: Tree, root_docs: list[str], findings: Findings) -> set[str]:
    if workspace_names.README_MD not in root_docs:
        return set()
    readme = tree.text(workspace_names.README_MD)
    if readme is None:
        return set()
    missing = readme_missing_topics(readme)
    if missing:
        detail = TOPICS_UNCOVERED.format(topics=LIST_SEPARATOR.join(missing))
        findings.add(README_TOPIC, common.ADVISORY, workspace_names.README_MD, NO_LINE_NUMBER, detail)
    return {posixpath.normpath(plain_words.before(target, ANCHOR)) for _, target in link_targets(readme)}


def disclosure_findings(tracked: list[str], root_docs: list[str], linked: set[str], findings: Findings) -> None:
    for rel in root_docs:
        if rel != workspace_names.README_MD and rel not in linked:
            findings.add(UNLINKED_DOC, common.DEFINITIVE, rel, NO_LINE_NUMBER, README_UNLINKED)
    for rel in tracked:
        if AGENT_FILES.search(rel) and rel not in linked:
            findings.add(AGENT_FILE, common.ADVISORY, rel, NO_LINE_NUMBER, AGENT_FILE_UNLINKED)
    for rel in tracked:
        if common.is_markdown(rel) and common.SLASH in rel and not common.vendored(rel):
            findings.add(NESTED_DOC, common.ADVISORY, rel, NO_LINE_NUMBER, NESTED)


def line_findings(rel: str, number: int, line: str, context: Context, findings: Findings) -> None:
    if context.private_docs is not None and context.private_docs.search(line):
        findings.add(PRIVATE_DOC_REF, common.DEFINITIVE, rel, number, line.strip())
    for kind, severity, pattern in PRIVATE_DOC:
        if pattern.search(line):
            findings.add(kind, severity, rel, number, line.strip())
    if WORKSPACE_REF.search(line):
        findings.add(WORKSPACE_REF_KIND, common.ADVISORY, rel, number, line.strip())
    if context.named_repo is not None and context.named_repo.search(line):
        findings.add(CROSS_APP_NAME, common.ADVISORY, rel, number, line.strip())
    for url in URL.findall(line):
        link_kind = url_kind(url, context)
        if link_kind:
            severity = common.DEFINITIVE if link_kind == CROSS_APP_LINK else common.ADVISORY
            findings.add(link_kind, severity, rel, number, url)


def url_kind(url: str, context: Context) -> str | None:
    parsed = urlparse(url)
    owner, repo, *_ = [*(part for part in parsed.path.split(common.SLASH) if part), None, None]
    if (
        parsed.netloc.lower() == GITHUB_HOST
        and owner is not None
        and repo is not None
        and context.owner
        and owner.lower() == context.owner
        and repo.lower().removesuffix(GIT_SUFFIX) != context.own_name
    ):
        return CROSS_APP_LINK
    if any(name in HOST_PARTS.split(parsed.netloc.lower()) for name in context.siblings):
        return CROSS_APP_HOST
    return None


def link_finding(tree: Tree, rel: str, number: int, target: str, findings: Findings) -> None:
    if URL_SCHEME.match(target) or target.startswith(ANCHOR):
        return
    bare = plain_words.before(target, ANCHOR)
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(rel), bare.replace(BACKSLASH, common.SLASH)))
    if resolved.startswith(PARENT):
        findings.add(OUTSIDE_LINK, common.DEFINITIVE, rel, number, target)
    elif bare and resolved not in tree.tracked and not tree.has(resolved):
        findings.add(DEAD_LINK, common.DEFINITIVE, rel, number, target)


def sources(tracked: Iterable[str]) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for rel in tracked:
        if common.vendored(rel):
            continue
        for role, pattern in SOURCE_ROLES.items():
            if pattern.search(rel):
                found.setdefault(role, []).append(rel)
    return {role: names[:SOURCES_LIMIT] for role, names in found.items()}


def section_names(text: str) -> list[str]:
    names: list[str] = []
    for match in SECTION.finditer(prose_only(text)):
        title = match.group(SECTION_TITLE_GROUP)
        if not title:
            continue
        name = SECTION_NUMBER.sub("", title.lower())
        name = SPACES.sub(common.SPACE, SECTION_PUNCTUATION.sub(common.SPACE, name)).strip()
        if name and name not in names:
            names.append(name)
    return names


def doc_sections(tree: Tree) -> dict[str, list[str]]:
    texts = {rel: tree.text(rel) for rel in root_markdown(tree.tracked)}
    return {rel: section_names(text) if text else [] for rel, text in texts.items()}


def generator_source(tree: Tree, rel: str) -> str | None:
    is_code = bool(SCRIPT_FILES.search(rel)) or rel.endswith(CSHARP)
    if common.vendored(rel) or not TEST_PATH.search(rel) or not is_code:
        return None
    return tree.text(rel)


def generator_rows(tree: Tree) -> Iterator[str]:
    for rel in tree.tracked:
        text = generator_source(tree, rel)
        for number, line in numbered(text) if text else ():
            match = GENERATOR.search(line)
            if match:
                name = next(group for group in match.groups() if group)
                yield GENERATOR_ROW.format(rel=rel, number=number, name=name)


def test_data_generators(tree: Tree) -> list[str]:
    return list(itertools.islice(generator_rows(tree), GENERATORS_LIMIT))


def top_folders(tracked: Iterable[str]) -> list[str]:
    return sorted(
        {
            plain_words.before(rel, common.SLASH)
            for rel in tracked
            if common.SLASH in rel and not rel.startswith(HIDDEN) and not common.vendored(rel)
        }
    )


def parts(tracked: list[str]) -> list[str]:
    folders = [folder + common.SLASH for folder in top_folders(tracked)]
    projects = sorted(rel for rel in tracked if PROJECT_FILES.search(rel) and not common.vendored(rel))
    return folders + [rel for rel in projects if rel not in folders]


def coverage(tree: Tree, findings: Findings) -> None:
    texts = (tree.text(rel) for rel in root_markdown(tree.tracked))
    corpus = common.SPACE.join(text for text in texts if text).lower()
    for part in top_folders(tree.tracked):
        if part.lower() not in corpus:
            findings.add(UNCOVERED_PART, common.ADVISORY, part + common.SLASH, NO_LINE_NUMBER, FOLDER_UNNAMED)
    for rel in tree.tracked:
        if PROJECT_FILES.search(rel) and not common.vendored(rel) and common.SLASH in rel:
            stem, _ = posixpath.splitext(posixpath.basename(rel))
            named = {stem.lower(), posixpath.basename(posixpath.dirname(rel)).lower()}
            names = {name for name in named if name and name not in PROJECT_STEMS_IGNORED}
            if names and not any(name in corpus for name in names):
                findings.add(UNCOVERED_PART, common.ADVISORY, rel, NO_LINE_NUMBER, PROJECT_UNNAMED)


def sample_jwt(text: str) -> bool:
    try:
        _, payload, *_ = text.split(JWT_PART_SEPARATOR)
        claims = json.loads(base64.urlsafe_b64decode(payload + BASE64_PAD * (-len(payload) % BASE64_BLOCK)))
    except ValueError:
        return False
    return (
        isinstance(claims, dict)
        and claims.get(SUBJECT_CLAIM) == SAMPLE_SUBJECT
        and claims.get(NAME_CLAIM) == SAMPLE_NAME
    )


def stub_private_key(name: str, match: re.Match[str], line: str) -> bool:
    if name != PRIVATE_KEY:
        return False
    end = PEM_KEY_END.search(line, match.end())
    if end is None:
        return False
    body = PEM_NON_BASE64.sub("", PEM_ESCAPED_NEWLINE.sub("", line[match.end() : end.start()]))
    return len(body) < PEM_STUB_BODY_MAX


def password_name(name: str, match: re.Match[str], rel: str) -> bool:
    if name == JWT:
        return sample_jwt(match.group())
    if name != PASSWORD_LITERAL:
        return False
    value = match.group(QUOTED_GROUP) or match.group(BARE_GROUP)
    return bool(LOCKFILE.search(rel) or (value and NAMES_A_PASSWORD.search(value)))


def file_criteria(tree: Tree, terms: list[str], findings: Findings, markers: bool) -> None:
    term_pattern = re.compile("|".join(re.escape(term) for term in terms), re.IGNORECASE) if terms and markers else None
    for rel in tree.tracked:
        if SENSITIVE_NAME.search(rel):
            findings.add(SENSITIVE_FILE, common.DEFINITIVE, rel, NO_LINE_NUMBER, SENSITIVE)
        text = None if common.vendored(rel) else tree.text(rel)
        for number, line in numbered(text) if text is not None else ():
            line_criteria(rel, number, line, findings, markers, term_pattern)


def line_criteria(
    rel: str, number: int, line: str, findings: Findings, markers: bool, term_pattern: re.Pattern[str] | None
) -> None:
    for name, severity, pattern in SECRETS + (MARKERS if markers else []):
        if any(
            not password_name(name, match, rel) and not stub_private_key(name, match, line)
            for match in pattern.finditer(line)
        ):
            prefix = SECRET_PREFIX if (name, severity, pattern) in SECRETS else PRIVATE_PREFIX
            findings.add(prefix + name, severity, rel, number)
    if term_pattern is not None and term_pattern.search(line):
        findings.add(PRIVATE_TERM, common.DEFINITIVE, rel, number)


WORKSPACE_ALTERNATION = "|"
PRIVATE_FOLDER_PATH = r"{folder}(?:[\\/][^'\"]*)?"
QUOTED_NAMES = r"{quote}(?:{names}){quote}"
PATH_HOLDER = r"(?:\w*_|\w*(?-i:[a-z0-9])(?-i:(?=[A-Z])))?(?:{words})(?:(?:_|(?-i:[A-Z0-9]))\w*)?(?!\w)"
JOINED_PATHS = r"|{join_command}\s+\${holder}\s+{literal}|{python_join}\s*{holder}\s*,\s*{literal}"
WORKSPACE_PATH = (
    r"source[\\/]+repos[\\/]+{word}|[\"']repos[\"']\s*,\s*[\"']{word}{quote}"
    r"|(?<![\w/-]){word}[\\/]+\.(?:claude|codex|stversions|stfolder)\b"
)
SIBLING_PATH = r"|(?:[\\/'\"]|\.\.[\\/])(?-i:{names})[\\/]"
OWNER_USE_PATTERNS = (
    r"{word}\\?\.(?:com|vault\.azure\.net)\b",
    r"{word}@",
    r"/home/{word}\b",
    r"(?:--repo\s+|github\.com/|repos/){word}/",
    r"\bOWNER\s*=\s*[\"']{word}{quote}",
    r"(?:\$\w*(?:ResourceGroup|Vault|StorageAccount|AppInsights)\w*\s*=\s*|(?:-g|--resource-group|--app|"
    r"-ResourceGroup|-Vault)\s+)[\"']?{word}\b",
    r"LOCALAPPDATA|AppData[\\/]+Local",
    r"getSiblingDB\(\s*[\"']{word}[\"']|\bdb:\s*[\"']{word}{quote}",
    r"{word}\.(?:get|create|grant|update)\w*\(",
    r"\b(?:role|user|created|updated|defined) in {word}\b|\btouches {word}\b|\bread {word} or\b",
    r"{word}:{word}\b|{word}`?-owned|{word}'s password",
    r"{word}`?\*?\*?\s+(?:uid|user\b|home directory|is in the docker group|can manage|database)",
    r"(?:user=|passwd\s+(?:-S\s+)?|VmUser\s*=\s*[\"']|Guest user\W+){word}",
    r"\bdefault:?\s*[\"'`]?{word}\b",
    r"/(?:components|resourceGroups|vaults)/{word}\b|--vault-name\s+{word}\b",
    r"[\"']?(?:resourceGroup|owner|organization)[\"']?\s*:\s*[\"']?{word}\b",
    r"^\s*[\"']{word}[\"'],?\s*$|tags[\"']?\s*:\s*\[\s*[\"']{word}[\"']|^\s*- name: {word}\s*$",
    r"{word}:[a-z_]+|{word}\.rules\.yml|file provider `{word}`",
    r"\[{word}\]|\bcom\.{word}\.|@{word}:registry",
    r"run_check\(\s*[\"']{word}[\"']|f[\"']{word}/\{{|audit {word}</title>",
    r"name\s*=\s*'{word}'\s*\}}",
    r"DefaultWorkspace in {word}\b|[\"']{word}: \$\{{|[A-Z0-9-]{{6,}} \({word}\)",
    r"\bdefault is `?{word}\b|'{word}' \(exit \d+\)",
    r"{python_join}\s*local\w*\s*,\s*[\"']{word}{quote}",
)
WORKSPACE_PROSE = r"\bworkspace\b|<{word} root>|{word}[\\/]"
OWNER_LABEL = (
    r"`?{word}`?(?:'s)?\s+(?:Azure|App Insights|Application Insights|apps?\b|applications"
    r"|alert|credential store|dashboards|fleet|GitHub|homelab|hooks|Identity|Key Vault"
    r"|properties|repos\b|repositor|resource group|rule|service|SonarCloud|subscription"
    r"|unattended|Web App)"
)
WHOLE_WORD = r"(?<![\w-]){word}(?![\w-])"


def workspace_literal(private: PrivateDocs | None) -> str:
    folder = [PRIVATE_FOLDER_PATH.format(folder=re.escape(private.folder))] if private else []
    named = [*folder, *(re.escape(name) for name in WORKSPACE_AGENT_FILES)]
    literal = QUOTED_NAMES.format(quote=QUOTE_CLASS, names=WORKSPACE_ALTERNATION.join(named))
    holder = PATH_HOLDER.format(words=WORKSPACE_ALTERNATION.join(WORKSPACE_VARIABLE_WORDS))
    return JOINED_PATHS.format(
        join_command=re.escape(JOIN_PATH_COMMAND),
        python_join=re.escape(PYTHON_PATH_JOIN),
        holder=holder,
        literal=literal,
    )


def workspace_patterns(
    workspace_name: str, names: list[str], private: PrivateDocs | None = None
) -> tuple[re.Pattern[str], re.Pattern[str], LineMatcher]:
    word = re.escape(workspace_name)
    workspace_path = WORKSPACE_PATH.format(word=word, quote=QUOTE_CLASS)
    if names:
        workspace_path += SIBLING_PATH.format(names=WORKSPACE_ALTERNATION.join(re.escape(name) for name in names))
    owner_uses = re.compile(
        WORKSPACE_ALTERNATION.join(
            pattern.format(word=word, quote=QUOTE_CLASS, python_join=re.escape(PYTHON_PATH_JOIN))
            for pattern in OWNER_USE_PATTERNS
        ),
        re.IGNORECASE | re.MULTILINE,
    )
    workspace_prose = re.compile(WORKSPACE_PROSE.format(word=word), re.IGNORECASE)
    owner_label = re.compile(OWNER_LABEL.format(word=word), re.IGNORECASE)

    class OwnerUses:
        @staticmethod
        def search(line: str) -> bool:
            return bool(owner_uses.search(line)) or (
                owner_label.search(line) is not None and not workspace_prose.search(line)
            )

    return (
        re.compile(workspace_path + workspace_literal(private), re.IGNORECASE),
        re.compile(WHOLE_WORD.format(word=word), re.IGNORECASE),
        OwnerUses,
    )


def isolation(
    tree: Tree, workspace_name: str, siblings: list[str], findings: Findings, private: PrivateDocs | None = None
) -> list[str]:
    own_dirs = {plain_words.before(rel, common.SLASH).lower() for rel in tree.tracked if common.SLASH in rel}
    names = [name for name in siblings if name.lower() not in own_dirs]
    path_pattern, word_pattern, owner_uses = workspace_patterns(workspace_name, names, private)
    for rel in tree.tracked:
        if common.vendored(rel):
            continue
        text = tree.text(rel)
        if text is None:
            continue
        for number, line in numbered(text):
            if path_pattern.search(line):
                findings.add(CONSUMER_PATH, common.DEFINITIVE, rel, number, line.strip())
            elif word_pattern.search(line) and not owner_uses.search(line):
                findings.add(CONSUMER_NAME, common.ADVISORY, rel, number, line.strip())
    return sorted(set(siblings) - set(names))


def workspace_name(workspace: str) -> str:
    return posixpath.basename(posixpath.normpath(workspace.replace(BACKSLASH, common.SLASH)))


def unsynced_reason(audit: common.Audit, run: str, name: str, path: str) -> str | None:
    sync = common.load_json(os.path.join(common.repo_dir(run, name, audit.files), common.SYNC_JSON), audit.files)
    if not sync:
        return NO_SYNC
    if sync.get(sync_repos.STATE) not in sync_repos.CURRENT:
        return SYNC_NOT_CURRENT.format(state=sync.get(sync_repos.STATE), reason=sync.get(sync_repos.REASON))
    if sync.get(sync_repos.HEAD) != sync_repos.head(audit, path):
        return HEAD_MOVED
    return None


def said(done: Reported, limit: int) -> str:
    text = run_output.reported_text(done)
    return text.strip()[:limit] if text else NOTHING_SAID


def github_alerts(audit: common.Audit, path: str, findings: Findings) -> None:
    origin = github_repo(audit, path)
    if origin is None:
        findings.add(SECRET_SCAN_UNAVAILABLE, common.ADVISORY, REPO_ROOT, NO_LINE_NUMBER, NOT_GITHUB)
        return
    owner, name = origin
    repo = GITHUB_REPO.format(owner=owner, name=name)
    listed = audit.runs.run([*GH_API, PAGINATE, ALERTS_PATH.format(repo=repo), JQ, ALERTS_JQ])
    if listed.returncode != exit_codes.SUCCEEDED:
        text = said(listed, SAID_LIMIT)
        if DISABLED_SIGN in text.lower():
            findings.add(
                SECRET_SCANNING_DISABLED,
                common.DEFINITIVE,
                REPO_ROOT,
                NO_LINE_NUMBER,
                SCANNING_DISABLED.format(said=text),
            )
        else:
            findings.add(
                SECRET_SCAN_UNAVAILABLE, common.ADVISORY, REPO_ROOT, NO_LINE_NUMBER, ALERTS_FAILED.format(said=text)
            )
        return
    for line in run_output.output_lines(listed):
        number, _, kind = line.partition(findings_ledger.COLUMN_SEPARATOR)
        alert = ALERT.format(number=number, kind=kind)
        places = audit.runs.run([*GH_API, LOCATIONS_PATH.format(repo=repo, number=number), JQ, LOCATIONS_JQ])
        if places.returncode != exit_codes.SUCCEEDED:
            failed = LOCATIONS_FAILED.format(number=number, kind=kind, said=said(places, LOCATION_SAID_LIMIT))
            findings.add(SECRET_SCAN_UNAVAILABLE, common.ADVISORY, REPO_ROOT, NO_LINE_NUMBER, failed)
            findings.add(GITHUB_ALERT, common.DEFINITIVE, UNREAD_LOCATION, NO_LINE_NUMBER, alert)
            continue
        located = [place.split(findings_ledger.COLUMN_SEPARATOR) for place in run_output.output_lines(places)]
        for rel, line_number in located or [[HISTORY_PLACE, NO_LINE]]:
            findings.add(
                GITHUB_ALERT, common.DEFINITIVE, rel or HISTORY_PLACE, int(line_number or NO_LINE_NUMBER), alert
            )


def history_scan(audit: common.Audit, path: str, findings: Findings, scanner: str | None) -> None:
    if not scanner:
        findings.add(HISTORY_NOT_SCANNED, common.ADVISORY, REPO_ROOT, NO_LINE_NUMBER, NO_GITLEAKS)
        return
    report = audit.files.write_temp_bytes(audit.scratch, session_home.JSON_SUFFIX, b"")
    try:
        done = audit.runs.run([scanner, GITLEAKS_GIT, path, *GITLEAKS_OPTIONS, report, *GITLEAKS_TAIL])
        if done.returncode != exit_codes.SUCCEEDED:
            failed = GITLEAKS_FAILED.format(said=said(done, SAID_LIMIT))
            findings.add(SECRET_SCAN_UNAVAILABLE, common.ADVISORY, REPO_ROOT, NO_LINE_NUMBER, failed)
            return
        leaks = common.load_json(report, audit.files)
        if not isinstance(leaks, list):
            findings.add(
                SECRET_SCAN_UNAVAILABLE, common.ADVISORY, REPO_ROOT, NO_LINE_NUMBER, NO_REPORT.format(error=NOT_A_LIST)
            )
            return
        for leak in leaks:
            detail = LEAK.format(
                rule=leak.get(LEAK_RULE, UNKNOWN),
                commit=str(leak.get(LEAK_COMMIT) or UNKNOWN)[:COMMIT_LIMIT],
                fingerprint=leak.get(LEAK_FINGERPRINT) or UNKNOWN,
            )
            rel = str(leak.get(LEAK_FILE) or UNKNOWN_FILE)
            findings.add(HISTORY_SECRET, common.DEFINITIVE, rel, int(leak.get(LEAK_LINE) or NO_LINE_NUMBER), detail)
    finally:
        audit.files.remove(report)


class Refused(Exception): ...


@dataclass(frozen=True)
class Request:
    run: str
    terms: list[str]
    unsynced: bool
    scanner: str | None
    private_docs: PrivateDocs | None = None


def inventory(request: Request, name: str, audit: common.Audit) -> list[str]:
    data = repos_manifest.load(request.run, audit)
    row = next((item for item in data[common.ROWS_KEY] if item[common.NAME_KEY] == name), None)
    if row is None or row[common.MODE_KEY] == common.EXCLUDED:
        raise Refused(NOT_AUDITED.format(name=name))
    path = row[common.PATH_KEY]
    stale = unsynced_reason(audit, request.run, name, path)
    if stale and not request.unsynced:
        raise Refused(NOT_LATEST.format(name=name, stale=stale))
    tree = Tree(path, common.tracked_files(audit, path), audit.files)
    siblings = [item[common.NAME_KEY] for item in data[common.ROWS_KEY] if item[common.NAME_KEY] != name]
    findings = Findings(scrubber(request.terms), tree)
    receipt: dict[str, Any] = {
        REPO_KEY: name,
        common.MODE_KEY: row[common.MODE_KEY],
        AT_KEY: common.stamp(audit),
        HEAD_KEY: sync_repos.head(audit, path),
        FILES_KEY: len(tree.tracked),
        common.DOCS_KEY: repos_manifest.doc_digests(audit, path),
    }
    if stale:
        receipt[common.UNSYNCED_KEY] = stale
    if request.private_docs:
        receipt[PRIVATE_DOCS_KEY] = private_docs_record(request.private_docs)
    public = row[common.MODE_KEY] == common.PUBLIC
    if public:
        ui, required = doc_criteria(tree, siblings, github_repo(audit, path), findings, request.private_docs)
        coverage(tree, findings)
        github_alerts(audit, path, findings)
        history_scan(audit, path, findings, request.scanner)
        receipt.update(
            {
                UI_KEY: ui,
                REQUIRED_KEY: required,
                PRESENT_KEY: root_markdown(tree.tracked),
                SOURCES_KEY: sources(tree.tracked),
                PARTS_KEY: parts(tree.tracked),
                SECTIONS_KEY: doc_sections(tree),
                GENERATORS_KEY: test_data_generators(tree),
            }
        )
    file_criteria(tree, request.terms, findings, markers=public)
    receipt[UNCHECKED_KEY] = isolation(
        tree, workspace_name(data[common.WORKSPACE_KEY]), siblings, findings, request.private_docs
    )
    table, ordered = findings.table()
    folder = common.repo_dir(request.run, name, audit.files)
    audit.files.make_dirs(folder)
    findings_path = os.path.join(folder, findings_ledger.FINDINGS_TSV)
    audit.files.write_bytes(findings_path, table.encode(text_lines.UTF8))
    counts = dict(collections.Counter(item[findings_ledger.KIND_COLUMN] for item in ordered))
    receipt[COUNTS_KEY] = counts
    receipt[findings_ledger.CONTENT_KEY] = {
        item[findings_ledger.ID_COLUMN]: item[findings_ledger.CONTENT_KEY] for item in ordered
    }
    common.save_json(os.path.join(folder, findings_ledger.INVENTORY_JSON), receipt, audit.files)
    definitive = len([item for item in ordered if item[findings_ledger.SEVERITY_COLUMN] == common.DEFINITIVE])
    lines = [SUMMARY.format(name=name, count=len(ordered), definitive=definitive, path=findings_path)]
    lines += [COUNT_LINE.format(kind=kind, count=count) for kind, count in sorted(counts.items())]
    return lines + ([PRIVATE_DOCS_UNJUDGED.format(name=name)] if public and not request.private_docs else [])


RUN_OPTION = "--run"
TERMS_OPTION = "--private-terms"
NO_TERMS_OPTION = "--no-private-terms"
UNSYNCED_OPTION = "--unsynced"
GITLEAKS_OPTION = "--gitleaks"
REPO_ARGUMENT = "repo"
PROGRAM = "inventory.py"
RUN_HELP = "the run folder repos_manifest init wrote"
REPO_HELP = "each repo to inventory, by its manifest name"
TERMS_HELP = "the workspace's private literals, one per line, redacted from every output"
NO_TERMS_HELP = "run with no private literals"
UNSYNCED_HELP = "inventory a stale checkout and stamp the receipt"
GITLEAKS_HELP = "the gitleaks to run, when it is not on this process's PATH"


def parser() -> argparse.ArgumentParser:
    built = argparse.ArgumentParser(prog=PROGRAM)
    built.add_argument(RUN_OPTION, required=True, help=RUN_HELP)
    built.add_argument(REPO_ARGUMENT, nargs=argparse_words.ONE_OR_MORE, help=REPO_HELP)
    terms = built.add_mutually_exclusive_group(required=True)
    terms.add_argument(TERMS_OPTION, help=TERMS_HELP)
    terms.add_argument(NO_TERMS_OPTION, action=argparse_words.STORE_TRUE, help=NO_TERMS_HELP)
    built.add_argument(UNSYNCED_OPTION, action=argparse_words.STORE_TRUE, help=UNSYNCED_HELP)
    built.add_argument(GITLEAKS_OPTION, help=GITLEAKS_HELP)
    built.set_defaults(private_docs=None)
    return built


def run(options: argparse.Namespace, audit: common.Audit) -> tuple[int, list[str]]:
    terms = load_terms(options.private_terms, audit.files)
    request = Request(options.run, terms, options.unsynced, options.gitleaks, options.private_docs)
    lines: list[str] = []
    for name in options.repo:
        try:
            lines += inventory(request, name, audit)
        except (Refused, ValueError) as refusal:
            return REFUSED_EXIT, [*lines, str(refusal)]
    return exit_codes.SUCCEEDED, lines
