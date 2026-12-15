import argparse
import bisect
import collections
import difflib
import hashlib
import html
import itertools
import json
import os
import re
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol, TypeGuard

from harness.hooks import declaration_fields, mid_turn, parking_lot_fields, stop_feedback
from harness.hooks.declared_verdicts import (
    ADDRESSED,
    DECLARED_OPEN,
    NEEDS_OPERATOR,
    NO_ACTION,
    OUTSTANDING,
    RECORDED_STATUSES,
    STALE_EVIDENCE,
    SUPERSEDED,
    names_declared_item,
    open_items,
    waits_on_question,
)
from harness.ports import AtomicWrites, ByteLines, FileChecks, FolderListing, GitCalls, PathChecks, RealPaths
from harness.shared import (
    argparse_words,
    atomic_write,
    claude_code_protocol,
    cli_paths,
    env_names,
    exit_codes,
    json_fields,
    path_parts,
    plain_words,
    safe_names,
    session_home,
    text_lines,
    utc_marks,
)

ONE_REPLACEMENT = 1
SHORT_HASH = 12
JSON_INDENT = 1
NO_LINES = 0
ONE_LINE = 1
ONE_ASK = 1
ONE_LINK = 1
ONE_MESSAGE = 1
ONE_MATCH = 1
ONE_VARIANT = 1
FIRST_POSITION = 0
INTERRUPT_BLOCKS = 2
NOT_FOUND = -1
SHAPE_PADDING = 5
RESIDUE_LABEL_WIDTH = 40
UNMATCHED_TEXT = 160
UNMATCHED_SHOWN = 10
STREAK_TEXT = 160
PENDING_TEXT_WIDTH = 400
LAST_EVIDENCE_WIDTH = 300
COMMAND_ARGS_GROUP = 1
SHELL_GROUP = 1
TIMESTAMP_GROUP = 1
COMMAND_NAME_GROUP = "name"
BLOB_ID_PREFIX = "blob-"
PROMPT_ID_PREFIX = "prompt-"
BLOB_KEY_PREFIX = "blob:"
QUEUED_KEY_PREFIX = "queued:"
IMAGE_LABEL = "(image)"
UUID_NEEDLE = '"uuid":"{uuid}"'
LINE_ID = "line-{number}"
JSON_SUFFIX = ".json"
ASCII = "ascii"
LINK_TEXT = r"\1"
LAST_PROMPT_NEEDLE = b'"last-prompt"'

FINDING_TEXT = 120
LOST_TEXT = 80
REPEATED_TEXT = 160
REPEATED_SHOWN = 3
NEW_TEXT = 160
RESIDUE_TEXT = 120
LISTED_TEXT = 200
CLUSTER_WIDTH = 300
REWORDED_TEXT = 200
SESSION = "--session"
TRANSCRIPT = "--transcript"
CACHE_ROOT = "--cache-root"
MESSAGES_JSONL = "messages.jsonl"
VERDICTS_JSONL = "verdicts.jsonl"
RESIDUE_JSONL = "residue.jsonl"
STATE_JSON = "state.json"
RECORD_COMMAND = "record"
STATUS_FLAG = "--status"
EVIDENCE_FLAG = "--evidence"
CONFIG_FOLDER = ".claude"

ASKS_FIELD = "asks"
AT_FIELD = "at"
BAD_JSON_FIELD = "bad_json"
CHAIN_FIELD = "chain"
CHANNEL_FIELD = "channel"
CITED_FIELD = "cited"
CITES_FIELD = "cites"
CLOSING_FIELD = "closing"
COMMITS_FIELD = "commits"
COUNT_FIELD = "count"
COUNTS_FIELD = "counts"
DETAIL_FIELD = "detail"
END_FIELD = "end"
EVIDENCE_FIELD = "evidence"
FAILED_FIELD = "failed"
FILE_FIELD = "file"
FILES_FIELD = "files"
FIRST_FIELD = "first"
FROM_FIELD = "from"
GENERATED_AT_FIELD = "generated_at"
GROUP_FIELD = "group"
HAS_IMAGE_FIELD = "has_image"
KEY_FIELD = "key"
KINDS_FIELD = "kinds"
LAST_FIELD = "last"
LIMIT_FIELD = "limit"
LINE_FIELD = "line"
MEMBERS_FIELD = "members"
MESSAGES_FIELD = "messages"
MISSING_FIELD = "missing"
NEW_FIELD = "new"
OFFSET_FIELD = "offset"
OLD_FIELD = "old"
PAGE_URL_FIELD = "page_url"
PATH_FIELD = "path"
QUESTION_FIELD = "question"
QUESTION_TOTAL_FIELD = "question_total"
QUESTIONS_FIELD = "questions"
RECONCILED_FIELD = "reconciled"
RECORD_FIELD = "record"
REFRESHED_FIELD = "refreshed"
REFUSED_FIELD = "refused"
RESIDUE_FIELD = "residue"
RESUME_FIELD = "resume"
REWIND_FIELD = "rewind"
REWORDED_FIELD = "reworded"
ROWS_FIELD = "rows"
SCANNED_FIELD = "scanned"
SEQ_FIELD = "seq"
SESSION_FIELD = "session"
SIZE_FIELD = "size"
SIZE_AT_SYNC_FIELD = "size_at_sync"
SKILL_FIELD = "skill"
START_FIELD = "start"
STATUS_FIELD = "status"
STREAKS_FIELD = "streaks"
SYNCED_AT_FIELD = "synced_at"
SYNCS_FIELD = "syncs"
TAIL_HASH_FIELD = "tail_hash"
TEXTS_FIELD = "texts"
TO_FIELD = "to"
TOTAL_FIELD = "total"
TRANSCRIPT_FIELD = "transcript"
TS_FIELD = "ts"
UNANSWERED_FIELD = "unanswered"
UNRESOLVED_PARENT_FIELD = "unresolved_parent"
VARIANTS_FIELD = "variants"
VERBATIM_FIELD = "verbatim"

UNEXAMINED = "unexamined"
CLOSED_GROUP = "closed"
WAITING_GROUP = "waiting"
MID_TURN_CHANNEL = "mid-turn"
SLASH_CHANNEL = "slash"
RIDER_CHANNEL = "with-tool-result"
REJECTION_CHANNEL = "rejection-feedback"
ANSWER_CHANNEL = "question-answer"
ID_SUFFIX_MARK = ":"
REJECTION_SUFFIX = "rejection"
AFTER_INTERRUPT_CHANNEL = "after-interrupt"
LAST_PROMPT_CHANNEL = "last-prompt"
HUMAN_ORIGIN = "human"
RIDER_RESIDUE = "tool-result rider"
CLOSED = {ADDRESSED, parking_lot_fields.ANSWERED, SUPERSEDED, NO_ACTION}
OPEN = {OUTSTANDING, NEEDS_OPERATOR, STALE_EVIDENCE}
UNDECLARED_PROBLEM = (
    "an open verdict names the declared work that holds it: quote at least four consecutive words of "
    "an open item (repos) or an open standing item in this session's work-product declaration "
    "({path}). Work no item declares is invisible to the Stop hook, so declare it first, with the "
    "operator's words as its approval"
)
READ_DECLARATION = object()
STATUSES = CLOSED | OPEN
NO_ACTION_REASONS = ("acknowledgement", "status-report", "invoked-this-audit", "question-withdrawn")

FILE_LINE = re.compile(r"(?P<path>(?:(?<![A-Za-z])[A-Za-z]:[\\/])?[\w.\\/-]*\.[A-Za-z0-9]+):(?P<line>\d+)")
SHA = re.compile(r"\b(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b")
COMMAND = re.compile(r"(?:^|\s)\$ [^\n]*?->\s*\S")
UUID = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b")
RECORD_UUID = re.compile(rb'"uuid":"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})"')
COMMAND_NAME = re.compile(
    claude_code_protocol.opening(claude_code_protocol.COMMAND_NAME_TAG)
    + r"(?P<name>.*?)"
    + claude_code_protocol.closing(claude_code_protocol.COMMAND_NAME_TAG),
    re.DOTALL,
)
COMMAND_ARGS = re.compile(
    claude_code_protocol.opening(claude_code_protocol.COMMAND_ARGS_TAG)
    + r"(.*?)"
    + claude_code_protocol.closing(claude_code_protocol.COMMAND_ARGS_TAG),
    re.DOTALL,
)
PASTED_TAG = re.compile(claude_code_protocol.TAG_OPEN + r"/?" + claude_code_protocol.PASTED_CONTENT + r"\b[^>]*>")
BASH_INPUT = re.compile(
    claude_code_protocol.opening(claude_code_protocol.BASH_INPUT_TAG)
    + r"(.*?)"
    + claude_code_protocol.closing(claude_code_protocol.BASH_INPUT_TAG),
    re.DOTALL,
)

REJECTION_PREFIX = "The user doesn't want to proceed with this tool use."
REJECTION_RESULT_PREFIX = "Error: " + REJECTION_PREFIX
REJECTION_FEEDBACK = "the user said:"
REJECTION_NOTE = "\n\nNote: The user's next message may contain"
ANSWER_PREFIXES = ("Your questions have been answered", "The user answered", "User has answered")
QUESTION_TOOL = "AskUserQuestion"
INTERRUPT_MARKERS = ("[Request interrupted by user]", "[Request interrupted by user for tool use]")
BLOB_HARNESS_PREFIXES = (
    "<",
    "Another Claude session sent a message",
    "[Cross-session",
    "Base directory for this skill",
    "Stop hook feedback:",
    "The user sent a new message while you were working",
)
ASSISTANT_TOKEN = b'"type":"assistant"'
BLOB_TOKEN = b'"api-request-blob"'
AUTO_CONTINUATION_ORIGIN = "auto-continuation"
AUTO_CONTINUATION_TOKEN = f'"{AUTO_CONTINUATION_ORIGIN}"'.encode()
PROMPT_RECORD_TOKENS = (b'"last-prompt"', BLOB_TOKEN, AUTO_CONTINUATION_TOKEN)
RE_RAW_TIMESTAMP = re.compile(rb'"timestamp": ?"([^"]+)"')

LOCAL_COMMANDS = {
    "add-dir",
    "agents",
    "artifacts",
    "bashes",
    "clear",
    "compact",
    "config",
    "context",
    "cost",
    "doctor",
    "exit",
    "export",
    "fast",
    "feedback",
    "help",
    "hooks",
    "ide",
    "login",
    "logout",
    "mcp",
    "model",
    "output-style",
    "permissions",
    "plugin",
    "privacy-settings",
    "quit",
    "release-notes",
    "resume",
    "rewind",
    "stats",
    "status",
    "statusline",
    "tasks",
    "terminal-setup",
    "theme",
    "upgrade",
    "usage",
    "vim",
    "workflows",
}

TAIL_HASH_BYTES = 4096
MAX_CHAIN = 20
LINE_PREFILTER = (b'"type":"user"', b'"queued_command"', *mid_turn.ABSORBED_NEEDLES)
QUEUED_ID_PREFIX = "queued-"
QUESTION_PREFILTER = (b'"type":"assistant"', b'"type":"user"', b'"hook_additional_context"')
QUESTION_SIMILARITY = 0.8
QUESTION_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
QUESTION_MARKUP = re.compile(r"[*`~>#]+")
QUESTION_LEAD = re.compile(r"^(?:[-+]\s+|\d+[.)]\s+|[A-Z]+:\s*)")
QUESTION_PUNCTUATION = re.compile(r"[^\w\s./:-]")
NEEDED_TOKEN = "NEEDED:"
NEEDED_LINE = re.compile(re.escape(NEEDED_TOKEN) + r"\s*\S")
CLOSING_KIND = "closing"
INLINE_KIND = "inline"
ASK_TOOL_KIND = "ask-tool"
QUESTION_KINDS = (CLOSING_KIND, INLINE_KIND, ASK_TOOL_KIND)
STOP_HOOK_FEEDBACK = "Stop hook feedback:"
STATUS_GROUPS = {
    ADDRESSED: CLOSED_GROUP,
    parking_lot_fields.ANSWERED: CLOSED_GROUP,
    SUPERSEDED: CLOSED_GROUP,
    NO_ACTION: CLOSED_GROUP,
    NEEDS_OPERATOR: WAITING_GROUP,
    OUTSTANDING: OUTSTANDING,
    STALE_EVIDENCE: OUTSTANDING,
    UNEXAMINED: UNEXAMINED,
}
CAT_FILE = "cat-file"
EXISTS_FLAG = "-e"
COMMIT_OBJECT = "{sha}^{{commit}}"
OPEN_FINDINGS_FOLDER = "open-findings"
OPEN_FINDINGS_FILE = "session-audit-{session}.json"
PAGE_FILE = "session-audit.html"
SKILL = "session-audit"

type Record = dict[str, Any]
type Row = tuple[str, str, str, bool, str | None]
type Message = dict[str, Any]
type Declared = Any
type View = dict[str, Any]


class AuditFiles(AtomicWrites, ByteLines, FileChecks, FolderListing, PathChecks, RealPaths, Protocol):
    def size(self, path: str) -> int: ...

    def read_byte_range(self, path: str, begin: int, end: int) -> bytes: ...

    def read_text(self, path: str) -> str: ...

    def read_lines(self, path: str) -> list[str]: ...

    def append_text(self, path: str, text: str, newline: str | None = None) -> None: ...

    def remove_tree(self, path: str) -> None: ...


@dataclass(frozen=True)
class Audit:
    files: AuditFiles
    git: GitCalls
    environ: Mapping[str, str]
    home: str
    cache_root: str
    workspace: str | None
    work_products: str
    read_view: Callable[[str], View | None]
    clock: Callable[[], datetime]
    scratch: Callable[[], str]
    commits: dict[tuple[str, tuple[str, ...]], bool] = field(default_factory=dict)

    def profile(self) -> str:
        return self.environ.get(env_names.USERPROFILE) or self.home

    def portable(self, path: object) -> str:
        text, profile = str(path), self.profile()
        if os.path.normcase(text).startswith(os.path.normcase(os.path.join(profile, ""))):
            return os.path.join(PROFILE_TOKEN, text[len(os.path.join(profile, "")) :])
        return portable(text)

    def resolve(self, path: object) -> str:
        return os.path.normpath(self.portable(path).replace(PROFILE_TOKEN, self.profile(), ONE_REPLACEMENT))

    def config_dir(self) -> str:
        return self.environ.get(claude_code_protocol.CONFIG_DIR_ENV) or os.path.join(self.home, CONFIG_FOLDER)

    def now(self) -> str:
        return self.clock().isoformat(timespec=utc_marks.SECONDS)


class Refused(Exception): ...


@dataclass(frozen=True)
class Outcome:
    code: int
    lines: list[str]
    refusal: str | None = None


def text_of(content: object) -> tuple[str | None, bool]:
    if isinstance(content, str):
        return content, False
    if not isinstance(content, list):
        return None, False
    texts: list[str] = []
    has_image = False
    for block in content:
        if not isinstance(block, dict):
            continue
        text = json_fields.text(block, claude_code_protocol.TEXT)
        if block.get(claude_code_protocol.TYPE) == claude_code_protocol.TEXT and text is not None:
            texts.append(text)
        elif block.get(claude_code_protocol.TYPE) == claude_code_protocol.IMAGE:
            has_image = True
    return "\n".join(texts), has_image


def tool_result_text(block: dict[str, Any]) -> str | None:
    inner = block.get(claude_code_protocol.CONTENT)
    if isinstance(inner, str):
        return inner
    if isinstance(inner, list):
        return "\n".join(text_blocks(inner))
    return None


def row_id(base: str | None, suffix: str | None) -> str | None:
    parts = [part for part in (base, suffix) if part]
    return "".join(parts) if parts else None


def flat(text: object) -> str:
    return " ".join(str(text).split())


def text_blocks(content: object) -> list[str]:
    if isinstance(content, str):
        return [content]
    if not isinstance(content, list):
        return []
    return [
        text
        for b in content
        if isinstance(b, dict)
        and b.get(claude_code_protocol.TYPE) == claude_code_protocol.TEXT
        and (text := json_fields.text(b, claude_code_protocol.TEXT)) is not None
    ]


def record_texts(record: Record) -> set[str]:
    kind = record.get(claude_code_protocol.TYPE)
    if kind == claude_code_protocol.USER:
        content = (record.get(claude_code_protocol.MESSAGE) or {}).get(claude_code_protocol.CONTENT)
    elif kind == claude_code_protocol.ATTACHMENT:
        content = (record.get(claude_code_protocol.ATTACHMENT) or {}).get(claude_code_protocol.PROMPT)
    else:
        return set()
    blocks = text_blocks(content)
    return {flat(t) for t in [*blocks, "\n".join(blocks)] if t.strip()}


def interrupted_blob_text(record: Record) -> str | None:
    if record.get(claude_code_protocol.TYPE) != claude_code_protocol.API_REQUEST_BLOB:
        return None
    message = json_fields.mapping(record, claude_code_protocol.MESSAGE)
    blocks = [flat(t) for t in text_blocks(message.get(claude_code_protocol.CONTENT)) if t.strip()]
    if message.get(claude_code_protocol.ROLE) != claude_code_protocol.USER or len(blocks) < INTERRUPT_BLOCKS:
        return None
    marker, typed, *_ = blocks
    if marker not in INTERRUPT_MARKERS:
        return None
    return None if typed.startswith(BLOB_HARNESS_PREFIXES) or typed in INTERRUPT_MARKERS else typed


def blob_message_id(typed: str) -> str:
    return BLOB_ID_PREFIX + hashlib.sha256(typed.encode(text_lines.UTF8)).hexdigest()[:SHORT_HASH]


def carries_tool_result(content: object) -> TypeGuard[list[Any]]:
    return isinstance(content, list) and any(
        isinstance(b, dict) and b.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_RESULT for b in content
    )


def origin_kind(origin: object) -> str | None:
    kind = origin.get(claude_code_protocol.ORIGIN_KIND) if isinstance(origin, dict) else None
    return kind if isinstance(kind, str) else None


def tool_result_messages(content: list[Any]) -> list[Row]:
    found: list[Row] = []
    for block in content:
        if not isinstance(block, dict) or block.get(claude_code_protocol.TYPE) != claude_code_protocol.TOOL_RESULT:
            continue
        inner = tool_result_text(block)
        suffix = f"{ID_SUFFIX_MARK}{block.get(claude_code_protocol.TOOL_USE_ID)}"
        if inner is None:
            continue
        if (
            block.get(claude_code_protocol.IS_ERROR)
            and inner.startswith(REJECTION_PREFIX)
            and REJECTION_FEEDBACK in inner
        ):
            feedback = plain_words.before_last(plain_words.after(inner, REJECTION_FEEDBACK), REJECTION_NOTE).strip()
            if feedback:
                found.append((claude_code_protocol.MESSAGE, REJECTION_CHANNEL, feedback, False, suffix))
        elif not block.get(claude_code_protocol.IS_ERROR) and inner.startswith(ANSWER_PREFIXES):
            found.append((claude_code_protocol.MESSAGE, ANSWER_CHANNEL, inner, False, suffix))
    return found


def classify(record: Record) -> list[Row]:
    kind = record.get(claude_code_protocol.TYPE)
    if kind == claude_code_protocol.ATTACHMENT:
        return queued_messages(record.get(claude_code_protocol.ATTACHMENT) or {})
    if (
        kind != claude_code_protocol.USER
        or record.get(claude_code_protocol.IS_COMPACT_SUMMARY)
        or record.get(claude_code_protocol.IS_META)
    ):
        return []
    content = (record.get(claude_code_protocol.MESSAGE) or {}).get(claude_code_protocol.CONTENT)
    text, has_image = text_of(content)
    if text is None:
        return []
    origin = origin_kind(record.get(claude_code_protocol.ORIGIN))
    if carries_tool_result(content):
        return tool_result_messages(content) + rider_rows(text, has_image, origin)
    if not text.strip() and not has_image:
        return []
    if origin == HUMAN_ORIGIN:
        return [
            (
                claude_code_protocol.MESSAGE,
                str(record.get(claude_code_protocol.PROMPT_SOURCE) or HUMAN_ORIGIN),
                text,
                has_image,
                None,
            )
        ]
    if origin is not None:
        return []
    if record.get(claude_code_protocol.PROMPT_SOURCE) == claude_code_protocol.SDK_SOURCE:
        return [(claude_code_protocol.MESSAGE, claude_code_protocol.SDK_SOURCE, text, has_image, None)]
    return prose_rows(text, has_image)


def queued_messages(attachment: dict[str, Any]) -> list[Row]:
    if (
        attachment.get(claude_code_protocol.TYPE) != claude_code_protocol.QUEUED_COMMAND
        or origin_kind(attachment.get(claude_code_protocol.ORIGIN)) != HUMAN_ORIGIN
    ):
        return []
    text, has_image = text_of(attachment.get(claude_code_protocol.PROMPT))
    if text is None:
        return []
    return (
        [(claude_code_protocol.MESSAGE, MID_TURN_CHANNEL, text, has_image, None)] if text.strip() or has_image else []
    )


def rider_rows(text: str, has_image: bool, origin: str | None) -> list[Row]:
    if not (text.strip() or has_image) or origin not in (None, HUMAN_ORIGIN):
        return []
    if text.lstrip().startswith("<"):
        return [(RESIDUE_FIELD, RIDER_RESIDUE, text, has_image, None)]
    return [(claude_code_protocol.MESSAGE, RIDER_CHANNEL, text, has_image, None)]


def prose_rows(text: str, has_image: bool) -> list[Row]:
    name = COMMAND_NAME.search(text)
    if name:
        command = name.group(COMMAND_NAME_GROUP).strip().lstrip("/")
        args = COMMAND_ARGS.search(text)
        has_args = bool(args and args.group(COMMAND_ARGS_GROUP).strip())
        return (
            [(claude_code_protocol.MESSAGE, SLASH_CHANNEL, text, has_image, None)]
            if has_args or command not in LOCAL_COMMANDS
            else []
        )
    label = next(iter(text.strip().splitlines()))[:RESIDUE_LABEL_WIDTH] if text.strip() else IMAGE_LABEL
    return [(RESIDUE_FIELD, label, text, has_image, None)]


def ancestors(directory: str) -> list[str]:
    chain = [directory]
    current = directory
    while os.path.dirname(current) != current:
        current = os.path.dirname(current)
        chain.append(current)
    return chain


def parent_of(path: str) -> str:
    return os.path.dirname(path)


def enclosing_worktree(directory: str, files: PathChecks) -> str | None:
    return next((d for d in ancestors(directory) if files.exists(os.path.join(d, session_home.DOT_GIT))), None)


def workspace_bases(base: str, files: AuditFiles) -> list[str]:
    bases = [base]
    if files.is_dir(base):
        bases += sorted(
            os.path.join(base, name)
            for name in files.list_dir(base)
            if files.is_dir(os.path.join(base, name)) and files.exists(os.path.join(base, name, session_home.DOT_GIT))
        )
    return bases


NO_WORKSPACE = (
    "no workspace to resolve evidence in: set "
    + session_home.WORKSPACE_VARIABLE
    + " to the folder of repositories this session works in"
)


def audit_bases(audit: Audit) -> list[str]:
    if audit.workspace is None:
        raise Refused(NO_WORKSPACE)
    return workspace_bases(audit.workspace, audit.files)


PROFILE_TOKEN = "%USERPROFILE%"
PROFILES_FOLDER = "Users"
PROFILE_PREFIX = re.compile(r"^[A-Za-z]:[\\/]" + PROFILES_FOLDER + r"[\\/][^\\/]+(?=[\\/]|$)")


def portable(path: object) -> str:
    text = str(path)
    return text if text.startswith(PROFILE_TOKEN) else PROFILE_PREFIX.sub(PROFILE_TOKEN, text, count=ONE_REPLACEMENT)


def same_file_key(path: str, files: RealPaths) -> str:
    return os.path.normcase(files.real_path(path))


def find_transcript(audit: Audit, session_id: str) -> str | None:
    projects = os.path.join(audit.config_dir(), claude_code_protocol.PROJECTS_FOLDER)
    if not audit.files.is_dir(projects):
        return None
    candidates = (
        os.path.join(projects, name, session_id + claude_code_protocol.TRANSCRIPT_SUFFIX)
        for name in audit.files.list_dir(projects)
    )
    return next((path for path in sorted(candidates) if audit.files.is_file(path)), None)


def head_parent(path: str, files: ByteLines) -> str | None:
    for raw in files.byte_lines_from(path, text_lines.FILE_START):
        record = json_object(raw)
        if record is None:
            continue
        kind = record.get(claude_code_protocol.TYPE)
        if kind == claude_code_protocol.SYSTEM:
            parent = (
                record.get(claude_code_protocol.LOGICAL_PARENT_UUID)
                if record.get(claude_code_protocol.SUBTYPE) == claude_code_protocol.COMPACT_BOUNDARY
                else None
            )
            return parent if isinstance(parent, str) else None
        if kind in (claude_code_protocol.USER, claude_code_protocol.ASSISTANT, claude_code_protocol.ATTACHMENT):
            return None
    return None


def transcripts_in(folder: str, files: AuditFiles) -> list[str]:
    if not files.is_dir(folder):
        return []
    return sorted(
        os.path.join(folder, name)
        for name in files.list_dir(folder)
        if name.endswith(claude_code_protocol.TRANSCRIPT_SUFFIX) and files.is_file(os.path.join(folder, name))
    )


def locate_uuid(project_dir: str, uuid: str, exclude: set[str], files: AuditFiles) -> tuple[str, int] | None:
    needle = UUID_NEEDLE.format(uuid=uuid).encode()
    for path in transcripts_in(project_dir, files):
        if same_file_key(path, files) in exclude:
            continue
        offset = text_lines.FILE_START
        for raw in files.byte_lines_from(path, text_lines.FILE_START):
            offset += len(raw)
            if needle in raw:
                return path, offset
    return None


def build_chain(transcript: str, audit: Audit) -> list[dict[str, Any]]:
    files = audit.files
    chain: list[dict[str, Any]] = [{PATH_FIELD: audit.portable(transcript), LIMIT_FIELD: None}]
    current = audit.resolve(transcript)
    seen = {same_file_key(current, files)}
    for _ in range(MAX_CHAIN):
        parent_uuid = head_parent(current, files)
        if not parent_uuid:
            break
        found = locate_uuid(parent_of(current), parent_uuid, seen, files)
        if not found:
            next(iter(chain))[UNRESOLVED_PARENT_FIELD] = parent_uuid
            break
        path, limit = found
        chain = [{PATH_FIELD: audit.portable(path), LIMIT_FIELD: limit}, *chain]
        seen.add(same_file_key(path, files))
        current = path
    return chain


def jsonl(rows: list[dict[str, Any]]) -> str:
    return "".join(json.dumps(row, ensure_ascii=False) + text_lines.LINE_END for row in rows)


class Cache:
    def __init__(self, directory: str, audit: Audit) -> None:
        self.dir = directory
        self.audit = audit
        self.files = audit.files
        self.session = os.path.basename(os.path.normpath(self.dir))
        self.state_path = os.path.join(self.dir, STATE_JSON)
        self.messages_path = os.path.join(self.dir, MESSAGES_JSONL)
        self.verdicts_path = os.path.join(self.dir, VERDICTS_JSONL)
        self.residue_path = os.path.join(self.dir, RESIDUE_JSONL)

    def exists(self) -> bool:
        return self.files.exists(self.state_path)

    def state(self) -> dict[str, Any]:
        if not self.files.exists(self.state_path):
            return {}
        state: dict[str, Any] = json.loads(self.files.read_text(self.state_path))
        return state

    def write_state(self, state: dict[str, Any]) -> None:
        atomic_write.write(self.state_path, json.dumps(state, indent=JSON_INDENT).encode(text_lines.UTF8), self.files)

    def read_jsonl(self, path: str) -> list[dict[str, Any]]:
        if not self.files.exists(path):
            return []
        return [json.loads(line) for line in self.files.read_lines(path) if line.strip()]

    def append_jsonl(self, path: str, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        self.files.make_dirs(self.dir)
        self.files.append_text(path, jsonl(rows), text_lines.LINE_END)

    def messages(self) -> list[dict[str, Any]]:
        state = self.state()
        default_file = state.get(TRANSCRIPT_FIELD)
        rows = self.read_jsonl(self.messages_path)
        for row in rows:
            row.setdefault(FILE_FIELD, default_file)
        return rows

    def verdicts(self) -> dict[str, dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        for row in self.read_jsonl(self.verdicts_path):
            latest[row[claude_code_protocol.BLOCK_ID]] = (
                row if row.get(STATUS_FIELD) in RECORDED_STATUSES else dict(row, status=OUTSTANDING)
            )
        return latest


def chain_paths(state: dict[str, Any]) -> list[str]:
    chain = state.get(CHAIN_FIELD) or (
        [{PATH_FIELD: state[TRANSCRIPT_FIELD], LIMIT_FIELD: None}] if state.get(TRANSCRIPT_FIELD) else []
    )
    return [portable(link[PATH_FIELD]) for link in chain]


def chain_index(path: str, paths: list[str]) -> int:
    if path in paths:
        return paths.index(path)
    name = os.path.basename(path.replace("\\", "/")).lower()
    named = [
        index for index, candidate in enumerate(paths) if os.path.basename(candidate.replace("\\", "/")).lower() == name
    ]
    return next(iter(named)) if len(named) == ONE_MATCH else len(paths)


def position_key(state: dict[str, Any]) -> Callable[[dict[str, Any]], tuple[int, int]]:
    paths = chain_paths(state)

    def key(row: dict[str, Any]) -> tuple[int, int]:
        path = row.get(FILE_FIELD) or state.get(TRANSCRIPT_FIELD)
        index = chain_index(portable(path), paths) if path else len(paths)
        return (index, int(row[START_FIELD]))

    return key


def tail_hash(path: str, offset: int, files: AuditFiles) -> str:
    return hashlib.sha256(
        files.read_byte_range(path, max(text_lines.FILE_START, offset - TAIL_HASH_BYTES), offset)
    ).hexdigest()


RESCAN_REQUESTED = "rescan requested"
SHRANK = "transcript shrank ({size} < cached offset {offset})"
BYTES_CHANGED = "bytes before the cached offset changed"


def rewind_reason(path: str, fstate: dict[str, Any], size: int, rescan: bool, files: AuditFiles) -> str | None:
    offset = fstate.get(OFFSET_FIELD, text_lines.FILE_START)
    if not offset:
        return None
    if rescan:
        return RESCAN_REQUESTED
    if size < offset:
        return SHRANK.format(size=size, offset=offset)
    return BYTES_CHANGED if tail_hash(path, offset, files) != fstate.get(TAIL_HASH_FIELD) else None


class CatalogSync:
    def __init__(
        self,
        files: AuditFiles,
        known: set[str],
        known_residue: set[str],
        seen_texts: set[str],
        seq: int,
        rescan: bool,
    ) -> None:
        self.files, self.known, self.known_residue, self.seen_texts, self.seq, self.rescan = (
            files,
            known,
            known_residue,
            seen_texts,
            seq,
            rescan,
        )
        self.refreshed: dict[str, dict[str, Any]] = {}
        self.refreshed_residue: dict[str, dict[str, Any]] = {}

    def sync_file(self, path: str, name: str, limit: int | None, fstate: dict[str, Any]) -> dict[str, Any]:
        size = self.files.size(path)
        rewind = rewind_reason(path, fstate, size, self.rescan, self.files)
        scan = FileScan(
            self,
            name,
            *(
                (text_lines.FILE_START, NO_LINES)
                if rewind
                else (fstate.get(OFFSET_FIELD, text_lines.FILE_START), fstate.get(LINE_FIELD, NO_LINES))
            ),
        )
        start_offset = scan.offset
        scan.read(path, limit)
        fstate.update(
            {
                OFFSET_FIELD: scan.offset,
                LINE_FIELD: scan.line_no,
                TAIL_HASH_FIELD: tail_hash(path, scan.offset, self.files),
                SIZE_AT_SYNC_FIELD: size,
            }
        )
        return {
            PATH_FIELD: str(path),
            FROM_FIELD: start_offset,
            TO_FIELD: scan.offset,
            SIZE_FIELD: size,
            LIMIT_FIELD: limit,
            REWIND_FIELD: rewind,
            NEW_FIELD: scan.new_messages,
            RESIDUE_FIELD: scan.new_residue,
            BAD_JSON_FIELD: scan.bad_json,
        }


class FileScan:
    def __init__(self, catalog: CatalogSync, name: str, offset: int, line_no: int) -> None:
        self.catalog, self.name, self.offset, self.line_no = catalog, name, offset, line_no
        self.new_messages: list[dict[str, Any]] = []
        self.new_residue: list[dict[str, Any]] = []
        self.bad_json = NO_LINES
        self.pending: list[tuple[dict[str, Any], str]] = []
        self.absorbed: dict[str, dict[str, Any]] = {}

    def read(self, path: str, limit: int | None) -> None:
        for raw in self.catalog.files.byte_lines_from(path, self.offset):
            if (limit is not None and self.offset >= limit) or not raw.endswith(b"\n"):
                break
            self.fold_line(raw)
        if self.pending and limit is not None and self.offset >= limit:
            self.settle_blobs()
        elif self.pending:
            first_pending, _ = next(iter(self.pending))
            self.offset, self.line_no = first_pending[RESUME_FIELD]
        for row in self.new_messages + list(self.catalog.refreshed.values()):
            row.pop(RESUME_FIELD, None)

    def fold_line(self, raw: bytes) -> None:
        line_start = self.offset
        self.offset += len(raw)
        self.line_no += ONE_LINE
        if self.pending and ASSISTANT_TOKEN in raw:
            self.settle_blobs()
        if not any(token in raw for token in (*LINE_PREFILTER, BLOB_TOKEN)):
            return
        try:
            record = json.loads(raw)
        except ValueError:
            self.bad_json += ONE_LINE
            return
        if isinstance(record, dict):
            self.fold_record(record, line_start)

    def fold_record(self, record: Record, line_start: int) -> None:
        self.hold_absorbed(record, line_start)
        self.catalog_surfaced(record)
        if self.attachment_cataloged_mid_turn(record):
            return
        typed = interrupted_blob_text(record)
        if typed:
            self.pending.append(
                (
                    {
                        claude_code_protocol.BLOCK_ID: blob_message_id(typed),
                        TS_FIELD: record.get(claude_code_protocol.TIMESTAMP),
                        CHANNEL_FIELD: AFTER_INTERRUPT_CHANNEL,
                        claude_code_protocol.TEXT: typed,
                        HAS_IMAGE_FIELD: False,
                        FILE_FIELD: self.name,
                        LINE_FIELD: self.line_no,
                        START_FIELD: line_start,
                        END_FIELD: self.offset,
                        RESUME_FIELD: (line_start, self.line_no - ONE_LINE),
                    },
                    typed,
                )
            )
            return
        self.catalog.seen_texts.update(record_texts(record))
        base_id = str(record.get(claude_code_protocol.UUID) or LINE_ID.format(number=self.line_no))
        for kind, channel, text, has_image, suffix in classify(record):
            row = {
                claude_code_protocol.BLOCK_ID: base_id if suffix is None else base_id + suffix,
                TS_FIELD: record.get(claude_code_protocol.TIMESTAMP),
                CHANNEL_FIELD: channel,
                claude_code_protocol.TEXT: text,
                HAS_IMAGE_FIELD: has_image,
                FILE_FIELD: self.name,
                LINE_FIELD: self.line_no,
                START_FIELD: line_start,
                END_FIELD: self.offset,
            }
            if kind == claude_code_protocol.MESSAGE:
                self.add_message(row)
            elif kind == RESIDUE_FIELD:
                self.add_residue(row)

    def hold_absorbed(self, record: Record, line_start: int) -> None:
        text = mid_turn.absorbed_text(record)
        if text is not None:
            self.absorbed[text] = {
                claude_code_protocol.BLOCK_ID: QUEUED_ID_PREFIX
                + str(record.get(claude_code_protocol.COMMAND_UUID) or LINE_ID.format(number=self.line_no)),
                TS_FIELD: record.get(claude_code_protocol.TIMESTAMP),
                CHANNEL_FIELD: MID_TURN_CHANNEL,
                claude_code_protocol.TEXT: text,
                HAS_IMAGE_FIELD: False,
                FILE_FIELD: self.name,
                LINE_FIELD: self.line_no,
                START_FIELD: line_start,
                END_FIELD: self.offset,
            }

    def catalog_surfaced(self, record: Record) -> None:
        for said in mid_turn.surfaced_texts(record):
            row = self.absorbed.pop(said, None)
            if row is None or flat(said) in self.catalog.seen_texts:
                continue
            self.catalog.seen_texts.add(flat(said))
            self.add_message(row)

    def attachment_cataloged_mid_turn(self, record: Record) -> bool:
        attachment = json_fields.mapping(record, claude_code_protocol.ATTACHMENT)
        return QUEUED_ID_PREFIX + str(attachment.get(claude_code_protocol.SOURCE_UUID)) in self.catalog.known

    def add_message(self, row: dict[str, Any]) -> None:
        catalog = self.catalog
        if row[claude_code_protocol.BLOCK_ID] not in catalog.known:
            catalog.seq += ONE_LINE
            row[SEQ_FIELD] = catalog.seq
            self.new_messages.append(row)
            catalog.known.add(row[claude_code_protocol.BLOCK_ID])
        elif catalog.rescan:
            catalog.refreshed[row[claude_code_protocol.BLOCK_ID]] = row

    def add_residue(self, row: dict[str, Any]) -> None:
        catalog = self.catalog
        if row[claude_code_protocol.BLOCK_ID] not in catalog.known_residue:
            self.new_residue.append(row)
            catalog.known_residue.add(row[claude_code_protocol.BLOCK_ID])
        elif catalog.rescan:
            catalog.refreshed_residue[row[claude_code_protocol.BLOCK_ID]] = row

    def settle_blobs(self) -> None:
        for row, typed in self.pending:
            if typed not in self.catalog.seen_texts:
                self.catalog.seen_texts.add(typed)
                self.add_message(row)
        self.pending.clear()


def sync(transcript: str, cache: Cache, rescan: bool = False) -> dict[str, Any]:
    state = cache.state()
    files = portable_state(state, transcript, rescan, cache.audit)
    catalog = CatalogSync(
        cache.files,
        {m[claude_code_protocol.BLOCK_ID] for m in cache.messages()},
        {r[claude_code_protocol.BLOCK_ID] for r in cache.read_jsonl(cache.residue_path)},
        {
            flat(m[claude_code_protocol.TEXT])
            for m in cache.messages()
            if not m[claude_code_protocol.BLOCK_ID].startswith(BLOB_ID_PREFIX)
        },
        state.get(SEQ_FIELD, NO_LINES),
        rescan,
    )
    scanned: list[dict[str, Any]] = []
    missing: list[str] = []
    spans: list[tuple[str, str, tuple[int, int, int]]] = []
    for link in state[CHAIN_FIELD]:
        path = cache.audit.resolve(link[PATH_FIELD])
        if cache.files.is_file(path):
            fstate = files.setdefault(link[PATH_FIELD], {})
            line_before = fstate.get(LINE_FIELD, NO_LINES)
            result = catalog.sync_file(path, link[PATH_FIELD], link[LIMIT_FIELD], fstate)
            scanned.append(result)
            spans.append(
                (
                    path,
                    link[PATH_FIELD],
                    (result[FROM_FIELD], result[TO_FIELD], line_before if result[FROM_FIELD] else NO_LINES),
                )
            )
        else:
            missing.append(path)
    new_messages = [row for result in scanned for row in result[NEW_FIELD]]
    new_residue = [row for result in scanned for row in result[RESIDUE_FIELD]]
    changed = refresh_rows(
        cache.messages_path,
        cache,
        catalog.refreshed,
        (claude_code_protocol.TEXT, CHANNEL_FIELD, FILE_FIELD, START_FIELD, END_FIELD),
        (claude_code_protocol.TEXT, CHANNEL_FIELD, HAS_IMAGE_FIELD, FILE_FIELD, LINE_FIELD, START_FIELD, END_FIELD),
    )
    refresh_rows(
        cache.residue_path,
        cache,
        catalog.refreshed_residue,
        (claude_code_protocol.TEXT, FILE_FIELD, LINE_FIELD, START_FIELD, END_FIELD),
        (claude_code_protocol.TEXT, FILE_FIELD, LINE_FIELD, START_FIELD, END_FIELD),
    )
    cache.append_jsonl(cache.messages_path, new_messages)
    cache.append_jsonl(cache.residue_path, new_residue)
    prompt_rows = prompt_only_messages(cache, catalog, spans)
    cache.append_jsonl(cache.messages_path, prompt_rows)
    new_messages += prompt_rows
    state.update(
        {
            SEQ_FIELD: catalog.seq,
            SYNCED_AT_FIELD: cache.audit.now(),
            SYNCS_FIELD: state.get(SYNCS_FIELD, NO_LINES) + ONE_LINE,
        }
    )
    for key in (OFFSET_FIELD, LINE_FIELD, TAIL_HASH_FIELD, SIZE_AT_SYNC_FIELD):
        state.pop(key, None)
    cache.write_state(state)
    return {
        NEW_FIELD: new_messages,
        RESIDUE_FIELD: new_residue,
        BAD_JSON_FIELD: sum(result[BAD_JSON_FIELD] for result in scanned),
        SCANNED_FIELD: scanned,
        REFRESHED_FIELD: changed,
        MISSING_FIELD: missing,
        CHAIN_FIELD: state[CHAIN_FIELD],
        UNRESOLVED_PARENT_FIELD: next(iter(state[CHAIN_FIELD])).get(UNRESOLVED_PARENT_FIELD),
        REWIND_FIELD: next((s[REWIND_FIELD] for s in scanned if s[REWIND_FIELD]), None),
    }


def prompt_only_messages(
    cache: Cache, catalog: CatalogSync, spans: list[tuple[str, str, tuple[int, int, int]]]
) -> list[dict[str, Any]]:
    keys = cataloged_keys(cache)
    rows: list[dict[str, Any]] = []
    for path, name, span in spans:
        for row in prompt_only_rows(path, name, span, keys, cache.files):
            if row[claude_code_protocol.BLOCK_ID] not in catalog.known:
                catalog.seq += ONE_LINE
                catalog.known.add(row[claude_code_protocol.BLOCK_ID])
                keys.append(match_key(row[claude_code_protocol.TEXT]))
                rows.append({**row, SEQ_FIELD: catalog.seq})
    return rows


def portable_state(state: dict[str, Any], transcript: str, rescan: bool, audit: Audit) -> dict[str, Any]:
    if (
        rescan
        or CHAIN_FIELD not in state
        or state.get(TRANSCRIPT_FIELD) != audit.portable(transcript)
        or next(iter(state[CHAIN_FIELD])).get(UNRESOLVED_PARENT_FIELD)
    ):
        state[CHAIN_FIELD] = build_chain(transcript, audit)
    state[TRANSCRIPT_FIELD] = audit.portable(transcript)
    state[CHAIN_FIELD] = [{**link, PATH_FIELD: audit.portable(link[PATH_FIELD])} for link in state[CHAIN_FIELD]]
    files: dict[str, Any] = {audit.portable(key): value for key, value in state.get(FILES_FIELD, {}).items()}
    state[FILES_FIELD] = files
    if state.get(RECONCILED_FIELD):
        state[RECONCILED_FIELD] = {audit.portable(key): value for key, value in state[RECONCILED_FIELD].items()}
    return files


def refresh_rows(
    path: str,
    cache: Cache,
    fresh_rows: dict[str, dict[str, Any]],
    compared: tuple[str, ...],
    copied: tuple[str, ...],
) -> list[dict[str, Any]]:
    if not fresh_rows:
        return []
    rows = cache.read_jsonl(path)
    changed: list[dict[str, Any]] = []
    for row in rows:
        fresh = fresh_rows.get(row[claude_code_protocol.BLOCK_ID])
        if fresh and any(row.get(k) != fresh[k] for k in compared):
            changed.append(
                {
                    claude_code_protocol.BLOCK_ID: row[claude_code_protocol.BLOCK_ID],
                    OLD_FIELD: row[claude_code_protocol.TEXT],
                    NEW_FIELD: fresh[claude_code_protocol.TEXT],
                }
            )
            row.update({k: fresh[k] for k in copied})
    if changed:
        atomic_write.write(path, jsonl(rows).encode(text_lines.UTF8), cache.files)
    return changed


def short_id(message_id: str) -> str:
    base, sep, suffix = message_id.partition(ID_SUFFIX_MARK)
    return base[: safe_names.SHORT_ID_LENGTH] + sep + suffix


def window_id(message_id: str | None) -> str:
    return NO_WINDOW_ID if message_id is None else short_id(message_id)


AMBIGUOUS_ID = "'{prefix}' matches {count} cataloged messages; give more of the id"


def resolve_message(cache: Cache, prefix: str) -> dict[str, Any]:
    head, sep, tail = prefix.partition(":")
    matches = [
        m
        for m in cache.messages()
        if plain_words.before(m[claude_code_protocol.BLOCK_ID], ID_SUFFIX_MARK).startswith(head)
        and (not sep or plain_words.after(m[claude_code_protocol.BLOCK_ID], ID_SUFFIX_MARK).startswith(tail))
    ]
    if len(matches) > ONE_MATCH and not sep:
        unsuffixed = [m for m in matches if ID_SUFFIX_MARK not in m[claude_code_protocol.BLOCK_ID]]
        matches = unsuffixed if len(unsuffixed) == ONE_MATCH else matches
    if len(matches) != ONE_MATCH:
        raise Refused(AMBIGUOUS_ID.format(prefix=prefix, count=len(matches)))
    (match,) = matches
    return match


def line_count(path: str, files: ByteLines) -> int:
    return sum(ONE_LINE for _ in files.byte_lines_from(path, text_lines.FILE_START))


def holds_line(candidate: str, line: int, files: AuditFiles) -> bool:
    try:
        return files.is_file(candidate) and line_count(candidate, files) >= line
    except OSError:
        return False


def resolve_file_line(path_text: str, line: int, bases: list[str], files: AuditFiles) -> str | None:
    candidate = os.path.normpath(path_text)
    candidates = [candidate] if os.path.isabs(candidate) else [os.path.join(b, candidate) for b in bases]
    return next((c for c in candidates if holds_line(c, line, files)), None)


def cited_line_text(path: str, line: int, files: ByteLines) -> str | None:
    for number, raw in enumerate(files.byte_lines_from(path, text_lines.FILE_START), text_lines.FIRST_LINE):
        if number == line:
            return " ".join(raw.decode(text_lines.UTF8, errors=text_lines.REPLACE).split())
    return None


def line_hash(text: str) -> str:
    return hashlib.sha256(text.encode(text_lines.UTF8)).hexdigest()


def commit_exists(sha: str, bases: list[str], audit: Audit) -> bool:
    key = (sha, tuple(bases))
    if key not in audit.commits:
        audit.commits[key] = any(
            audit.git.git(repo, CAT_FILE, EXISTS_FLAG, COMMIT_OBJECT.format(sha=sha)).returncode == exit_codes.SUCCEEDED
            for repo in bases
            if audit.files.exists(os.path.join(repo, session_home.DOT_GIT))
        )
    return audit.commits[key]


def proof_findings(evidence: str, bases: list[str], audit: Audit, check_commits: bool = True) -> dict[str, Any]:
    cited = [f"{m.group('path')}:{m.group('line')}" for m in FILE_LINE.finditer(evidence)]
    texts: dict[str, str] = {}
    for cite in cited:
        path_text, _, number = cite.rpartition(ID_SUFFIX_MARK)
        resolved = resolve_file_line(path_text, int(number), bases, audit.files) if int(number) > NO_LINES else None
        text = cited_line_text(resolved, int(number), audit.files) if resolved is not None else None
        if text is not None:
            texts[cite] = text
    files = [c for c in cited if c in texts]
    command = bool(COMMAND.search(evidence))
    commits: list[str] = []
    if check_commits and not files and not command:
        tokens = dict.fromkeys(SHA.findall(UUID.sub(" ", evidence)))
        commits = [sha for sha in tokens if commit_exists(sha, bases, audit)]
    return {
        CITED_FIELD: cited,
        FILES_FIELD: files,
        FAILED_FIELD: [c for c in cited if c not in files],
        COMMITS_FIELD: commits,
        claude_code_protocol.COMMAND: command,
        TEXTS_FIELD: texts,
    }


def has_proof(findings: dict[str, Any]) -> bool:
    return bool(findings[FILES_FIELD] or findings[COMMITS_FIELD] or findings[claude_code_protocol.COMMAND])


def find_record(state: dict[str, Any], uuid: str, audit: Audit) -> dict[str, Any] | None:
    needle = UUID_NEEDLE.format(uuid=uuid).encode()
    for path in chain_paths(state):
        resolved = audit.resolve(path)
        if not audit.files.is_file(resolved):
            continue
        offset = text_lines.FILE_START
        for raw in audit.files.byte_lines_from(resolved, text_lines.FILE_START):
            start = offset
            offset += len(raw)
            if needle in raw:
                return {FILE_FIELD: path, START_FIELD: start, RECORD_FIELD: json.loads(raw)}
    return None


def declaration_file(audit: Audit, session_id: str) -> str:
    return os.path.join(audit.work_products, session_id + JSON_SUFFIX)


def declared_open_items(audit: Audit, session_id: str) -> list[str] | None:
    target = declaration_file(audit, session_id)
    if not audit.files.exists(target):
        return None
    view = audit.read_view(target)
    if view is None:
        return []
    asks = [
        str(ask[declaration_fields.ITEM])
        for ask in view.get(declaration_fields.ASKS, [])
        if not ask.get(declaration_fields.DONE)
    ]
    return [str(item) for item in open_items(view)] + asks


STALE_BY_HAND = "stale-evidence is set by report when cited evidence stops resolving; it is not recorded by hand"
UNKNOWN_STATUS = "status must be one of {statuses}"
NO_EVIDENCE = "evidence is required for every status"
CITED_UNRESOLVED = "cited but not resolved now: {cites}. Cite only a file:line that exists with that many lines"
NO_PROOF = (
    "addressed needs proof from current state: a file.ext:line that exists with that many lines, a commit that exists "
    "in a workspace repo, or '$ command' with its output. Cited but not resolved: {cites}. The transcript's own "
    "narration is not proof"
)
NONE_CITED = "none"
NO_LATER_REPLY = "answered needs the uuid of an ASSISTANT record positioned after the message (shown by `context`)"
NO_LATER_MESSAGE = "superseded needs the id (first 8 chars suffice) of a LATER cataloged message"
NO_ACTION_REASON = "no-action evidence must start with one of {reasons}"
LIST_SEPARATOR = ", "


def validate(
    cache: Cache, message: Message, status: str, evidence: str, bases: list[str], declared: Declared = READ_DECLARATION
) -> str | None:
    if status == STALE_EVIDENCE:
        return STALE_BY_HAND
    if status not in STATUSES:
        return UNKNOWN_STATUS.format(statuses=sorted(STATUSES - {STALE_EVIDENCE}))
    if not evidence.strip():
        return NO_EVIDENCE
    problem = proof_problem(cache, message, status, evidence, bases)
    if problem or status not in DECLARED_OPEN:
        return problem
    items = declared_open_items(cache.audit, cache.session) if declared is READ_DECLARATION else declared
    if items is not None and not names_declared_item(evidence, items) and not waits_on_question(status, evidence):
        return UNDECLARED_PROBLEM.format(path=declaration_file(cache.audit, cache.session))
    return None


def proof_problem(cache: Cache, message: Message, status: str, evidence: str, bases: list[str]) -> str | None:
    if status == ADDRESSED:
        return addressed_problem(evidence, bases, cache.audit)
    if status == parking_lot_fields.ANSWERED:
        return answered_problem(cache, message, evidence)
    if status == SUPERSEDED:
        return superseded_problem(cache, message, evidence)
    return no_action_problem(evidence) if status == NO_ACTION else None


def addressed_problem(evidence: str, bases: list[str], audit: Audit) -> str | None:
    findings = proof_findings(evidence, bases, audit)
    if findings[FAILED_FIELD]:
        return CITED_UNRESOLVED.format(cites=LIST_SEPARATOR.join(findings[FAILED_FIELD]))
    if not has_proof(findings):
        return NO_PROOF.format(cites=LIST_SEPARATOR.join(findings[CITED_FIELD]) or NONE_CITED)
    return None


def answered_problem(cache: Cache, message: Message, evidence: str) -> str | None:
    state = cache.state()
    key = position_key(state)
    replies = [find_record(state, u, cache.audit) for u in UUID.findall(evidence)]
    if any(
        r and r[RECORD_FIELD].get(claude_code_protocol.TYPE) == claude_code_protocol.ASSISTANT and key(r) > key(message)
        for r in replies
    ):
        return None
    return NO_LATER_REPLY


def superseded_problem(cache: Cache, message: Message, evidence: str) -> str | None:
    key = position_key(cache.state())
    if any(
        key(m) > key(message)
        and m[claude_code_protocol.BLOCK_ID] != message[claude_code_protocol.BLOCK_ID]
        and short_id(m[claude_code_protocol.BLOCK_ID]) in evidence
        for m in cache.messages()
    ):
        return None
    return NO_LATER_MESSAGE


def no_action_problem(evidence: str) -> str | None:
    if evidence.startswith(NO_ACTION_REASONS):
        return None
    return NO_ACTION_REASON.format(reasons=LIST_SEPARATOR.join(NO_ACTION_REASONS))


def record_verdict(
    cache: Cache,
    prefix: str,
    status: str,
    evidence: str,
    bases: list[str] | None = None,
    declared: Declared = READ_DECLARATION,
) -> str | None:
    roots = bases if bases is not None else audit_bases(cache.audit)
    message = resolve_message(cache, prefix)
    problem = validate(cache, message, status, evidence, roots, declared)
    if problem:
        return problem
    row: dict[str, Any] = {
        claude_code_protocol.BLOCK_ID: message[claude_code_protocol.BLOCK_ID],
        STATUS_FIELD: status,
        EVIDENCE_FIELD: evidence,
        AT_FIELD: cache.audit.now(),
    }
    if status == ADDRESSED:
        row[CITES_FIELD] = {
            cite: line_hash(text)
            for cite, text in proof_findings(evidence, roots, cache.audit, check_commits=False)[TEXTS_FIELD].items()
        }
    cache.append_jsonl(cache.verdicts_path, [row])
    return None


def trailed(head: str, *fragments: str | None) -> str:
    return "".join([head, *(fragment for fragment in fragments if fragment is not None)])


def excerpt(text: str, limit: int) -> str:
    joined = " ".join(text.split())
    return joined if len(joined) <= limit else joined[:limit] + " ..."


def open_messages(cache: Cache) -> list[tuple[Message, str]]:
    verdicts = cache.verdicts()
    rows: list[tuple[Message, str]] = []
    for m in sorted(cache.messages(), key=position_key(cache.state())):
        status = str(verdicts.get(m[claude_code_protocol.BLOCK_ID], {}).get(STATUS_FIELD, UNEXAMINED))
        if status not in CLOSED:
            rows.append((m, status))
    return rows


def open_findings_path(cache: Cache) -> str:
    audits = parent_of(parent_of(os.path.normpath(cache.dir)))
    return os.path.join(audits, OPEN_FINDINGS_FOLDER, OPEN_FINDINGS_FILE.format(session=cache.session))


FINDING_KEY = "{skill}:{session}:{id}"
FINDING_DETAIL = "[{status}] {text}"


def publish_open_findings(cache: Cache) -> None:
    rows = [
        {
            KEY_FIELD: FINDING_KEY.format(
                skill=SKILL, session=cache.session, id=short_id(m[claude_code_protocol.BLOCK_ID])
            ),
            DETAIL_FIELD: FINDING_DETAIL.format(
                status=status, text=excerpt(m[claude_code_protocol.TEXT], FINDING_TEXT)
            ),
        }
        for m, status in open_messages(cache)
    ]
    record = {SKILL_FIELD: SKILL, AT_FIELD: cache.audit.clock().isoformat(), ROWS_FIELD: rows}
    atomic_write.write(open_findings_path(cache), json.dumps(record).encode(text_lines.UTF8), cache.files)


SUMMARY_KEYS = ("file_path", "command", "pattern", "to", "skill", "description", "url", "prompt")
TOOL_SUMMARY = "{name}: {value}"
SUMMARY_TEXT = 160


def tool_summary(block: dict[str, Any]) -> str:
    arguments = json_fields.mapping(block, claude_code_protocol.TOOL_INPUT_FIELD)
    for key in SUMMARY_KEYS:
        value = arguments.get(key)
        if isinstance(value, str) and value.strip():
            return TOOL_SUMMARY.format(
                name=block.get(claude_code_protocol.TOOL_NAME_FIELD), value=excerpt(value, SUMMARY_TEXT)
            )
    return str(block.get(claude_code_protocol.TOOL_NAME_FIELD))


def peer_said(origin: dict[str, Any], content: object) -> tuple[str, str]:
    text, _ = text_of(content)
    return str(origin.get(claude_code_protocol.TOOL_NAME_FIELD) or NO_FIELD), NO_FIELD if text is None else text


def peer_message(record: Record) -> tuple[str, str] | None:
    if record.get(claude_code_protocol.TYPE) == claude_code_protocol.ATTACHMENT:
        attachment = record.get(claude_code_protocol.ATTACHMENT) or {}
        origin = attachment.get(claude_code_protocol.ORIGIN)
        if (
            attachment.get(claude_code_protocol.TYPE) == claude_code_protocol.QUEUED_COMMAND
            and isinstance(origin, dict)
            and origin_kind(origin) == claude_code_protocol.PEER
        ):
            return peer_said(origin, attachment.get(claude_code_protocol.PROMPT))
        return None
    origin = record.get(claude_code_protocol.ORIGIN)
    if (
        record.get(claude_code_protocol.TYPE) == claude_code_protocol.USER
        and isinstance(origin, dict)
        and origin_kind(origin) == claude_code_protocol.PEER
    ):
        return peer_said(origin, (record.get(claude_code_protocol.MESSAGE) or {}).get(claude_code_protocol.CONTENT))
    return None


PEER_LINE = "PEER {name}: {text}"
OPERATOR_LINE = "OPERATOR {id} [{channel}]: {text}"
RESIDUE_LINE = "RESIDUE: {text}"
ERROR_LINE = "  ERROR {tool}: {text}"
UNNAMED_TOOL = "tool"
NO_WINDOW_ID = "?"
ASSISTANT_LINE = "ASSISTANT {uuid}: {text}"
TOOL_LINE = "  TOOL {summary}"
FOUND_LINE = "FOUND {uuid}: ... {passage}"
WINDOW_TEXT = 400
ERROR_TEXT = 200
ASSISTANT_WINDOW_TEXT = 700
FOUND_MARGIN = 150
FOUND_TEXT = 420


def window_lines(record: Record, tool_names: dict[str, str], own_id: str) -> list[str]:
    kind = record.get(claude_code_protocol.TYPE)
    content = (
        (record.get(claude_code_protocol.MESSAGE) or {}).get(claude_code_protocol.CONTENT)
        if isinstance(record.get(claude_code_protocol.MESSAGE), dict)
        else None
    )
    if kind == claude_code_protocol.ASSISTANT and isinstance(content, list):
        return assistant_window_lines(record, content, tool_names)
    peer = peer_message(record)
    if peer:
        peer_name, peer_text = peer
        return [PEER_LINE.format(name=peer_name, text=excerpt(peer_text, WINDOW_TEXT))]
    base_id = json_fields.text(record, claude_code_protocol.UUID)
    lines = [
        OPERATOR_LINE.format(id=window_id(row_id(base_id, suffix)), channel=channel, text=excerpt(text, WINDOW_TEXT))
        if entry_kind == claude_code_protocol.MESSAGE
        else RESIDUE_LINE.format(text=excerpt(text, WINDOW_TEXT))
        for entry_kind, channel, text, _, suffix in classify(record)
        if row_id(base_id, suffix) != own_id
    ]
    if kind == claude_code_protocol.USER and isinstance(content, list):
        lines += [
            ERROR_LINE.format(
                tool=tool_names.get(str(block.get(claude_code_protocol.TOOL_USE_ID)), UNNAMED_TOOL),
                text=excerpt(said, ERROR_TEXT),
            )
            for block in content
            if isinstance(block, dict)
            and block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_RESULT
            and block.get(claude_code_protocol.IS_ERROR)
            and (said := tool_result_text(block)) is not None
        ]
    return lines


def assistant_window_lines(record: Record, content: list[Any], tool_names: dict[str, str]) -> list[str]:
    lines: list[str] = []
    for block in content:
        if not isinstance(block, dict):
            continue
        text = json_fields.text(block, claude_code_protocol.TEXT)
        if block.get(claude_code_protocol.TYPE) == claude_code_protocol.TEXT and text is not None and text.strip():
            lines.append(
                ASSISTANT_LINE.format(
                    uuid=record.get(claude_code_protocol.UUID), text=excerpt(text, ASSISTANT_WINDOW_TEXT)
                )
            )
        elif block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_USE:
            tool_names[str(block.get(claude_code_protocol.BLOCK_ID))] = str(
                block.get(claude_code_protocol.TOOL_NAME_FIELD)
            )
            lines.append(TOOL_LINE.format(summary=tool_summary(block)))
    return lines


def find_lines(record: Record, needle: str) -> list[str]:
    content = (
        (record.get(claude_code_protocol.MESSAGE) or {}).get(claude_code_protocol.CONTENT)
        if isinstance(record.get(claude_code_protocol.MESSAGE), dict)
        else None
    )
    if record.get(claude_code_protocol.TYPE) != claude_code_protocol.ASSISTANT or not isinstance(content, list):
        return []
    lines: list[str] = []
    for block in content:
        if not isinstance(block, dict) or block.get(claude_code_protocol.TYPE) != claude_code_protocol.TEXT:
            continue
        full_text = json_fields.text(block, claude_code_protocol.TEXT)
        if full_text is None:
            continue
        at = full_text.lower().find(needle.lower())
        if at != NOT_FOUND:
            passage = full_text[max(text_lines.FILE_START, at - FOUND_MARGIN) : at + len(needle) + FOUND_MARGIN]
            lines.append(
                FOUND_LINE.format(uuid=record.get(claude_code_protocol.UUID), passage=excerpt(passage, FOUND_TEXT))
            )
    return lines


FOUND_COUNT = "{found} assistant text(s) in this window contain {needle!r}; cite the FOUND uuid"
NO_MATCH = "NO MATCH: no assistant text in this window contains {needle!r}"
MESSAGE_HEAD = "MESSAGE {id}  seq {seq}  {ts}  channel={channel}"
RULE = "-" * 72
CONTEXT_MISSING = (
    "TRANSCRIPT MISSING: {path}. Only the cached text above is available; judge from current state (files, git) alone."
)
END_OF_TRANSCRIPT = "[end of transcript]"
THROUGH_BEFORE = "--through must name a message after the one being examined"
WINDOW_MISSING = "[transcript missing: {path}]"
NEXT_MESSAGE = "[next operator message: {id}]"
FORK_POINT = "[fork point of {name}; continued in the next transcript of the chain]"
TRUNCATED = "[truncated at {limit} chars; rerun with a larger --max-chars]"


def found_lines(needle: str | None, found: int) -> list[str]:
    if needle is None:
        return []
    return [FOUND_COUNT.format(found=found, needle=needle) if found else NO_MATCH.format(needle=needle)]


def context(
    cache: Cache,
    prefix: str,
    max_chars: int,
    through: str | None = None,
    count: int = ONE_MESSAGE,
    find: str | None = None,
) -> list[str]:
    state = cache.state()
    key = position_key(state)
    message, stop = window_bounds(cache, key, prefix, through, count)
    lines = [
        MESSAGE_HEAD.format(
            id=message[claude_code_protocol.BLOCK_ID],
            seq=message[SEQ_FIELD],
            ts=message[TS_FIELD],
            channel=message[CHANNEL_FIELD],
        ),
        message[claude_code_protocol.TEXT],
        RULE,
    ]
    chain = state.get(CHAIN_FIELD) or [{PATH_FIELD: message[FILE_FIELD], LIMIT_FIELD: None}]
    paths = [portable(link[PATH_FIELD]) for link in chain]
    own = portable(message[FILE_FIELD])
    if not cache.files.is_file(cache.audit.resolve(own)):
        return [*lines, CONTEXT_MISSING.format(path=cache.audit.resolve(own))]
    window = ContextWindow(cache.files, key, stop, message[claude_code_protocol.BLOCK_ID], max_chars, find)
    first = paths.index(own) if own in paths else FIRST_POSITION
    for position in range(first, len(chain)):
        if window.read(
            cache.audit.resolve(paths[position]),
            paths[position],
            chain[position][LIMIT_FIELD],
            message[END_FIELD] if position == first else text_lines.FILE_START,
        ):
            return lines + window.lines
    return [*lines, *window.lines, END_OF_TRANSCRIPT, *found_lines(find, window.found)]


def window_bounds(
    cache: Cache, key: Callable[[dict[str, Any]], tuple[int, int]], prefix: str, through: str | None, count: int
) -> tuple[Message, Message | None]:
    ordered = sorted(cache.messages(), key=key)
    message = resolve_message(cache, prefix)
    index = next(
        i for i, m in enumerate(ordered) if m[claude_code_protocol.BLOCK_ID] == message[claude_code_protocol.BLOCK_ID]
    )
    last = index + max(count, ONE_MESSAGE) - ONE_MESSAGE
    if through:
        target = resolve_message(cache, through)
        last = next(
            i
            for i, m in enumerate(ordered)
            if m[claude_code_protocol.BLOCK_ID] == target[claude_code_protocol.BLOCK_ID]
        )
        if last < index:
            raise Refused(THROUGH_BEFORE)
    return message, next(iter(ordered[last + ONE_MESSAGE :]), None)


class ContextWindow:
    def __init__(
        self,
        files: AuditFiles,
        key: Callable[[dict[str, Any]], tuple[int, int]],
        stop: Message | None,
        own_id: str,
        max_chars: int,
        find: str | None,
    ) -> None:
        self.files, self.key, self.stop, self.own_id, self.max_chars, self.find = (
            files,
            key,
            stop,
            own_id,
            max_chars,
            find,
        )
        self.used = NO_LINES
        self.printed: set[str] = set()
        self.tool_names: dict[str, str] = {}
        self.found = NO_LINES
        self.lines: list[str] = []

    def boundary(self, path: str, name: str, limit: int | None, offset: int) -> bool | None:
        if self.stop is not None and self.key({FILE_FIELD: name, START_FIELD: offset}) >= self.key(self.stop):
            self.lines += [
                NEXT_MESSAGE.format(id=short_id(self.stop[claude_code_protocol.BLOCK_ID])),
                *found_lines(self.find, self.found),
            ]
            return True
        if limit is not None and offset >= limit:
            self.lines.append(FORK_POINT.format(name=os.path.basename(path)))
            return False
        return None

    def read(self, path: str, name: str, limit: int | None, start: int) -> bool:
        if not self.files.is_file(path):
            self.lines.append(WINDOW_MISSING.format(path=path))
            return False
        offset = start
        for raw in self.files.byte_lines_from(path, start):
            ended = self.boundary(path, name, limit, offset)
            if ended is not None:
                return ended
            if not raw.endswith(b"\n"):
                return False
            offset += len(raw)
            if self.show(json_object(raw)):
                return True
        ended = self.boundary(path, name, limit, offset)
        return bool(ended)

    def show(self, record: Record | None) -> bool:
        if record is None or (
            record.get(claude_code_protocol.UUID) and str(record.get(claude_code_protocol.UUID)) in self.printed
        ):
            return False
        if record.get(claude_code_protocol.UUID):
            self.printed.add(str(record[claude_code_protocol.UUID]))
        if self.find is not None:
            matches = find_lines(record, self.find)
            self.found += len(matches)
            self.lines += matches
            return False
        for line in window_lines(record, self.tool_names, self.own_id):
            self.lines.append(line)
            self.used += len(line)
            if self.used >= self.max_chars:
                self.lines.append(TRUNCATED.format(limit=self.max_chars))
                return True
        return False


def reconciled_now(state: dict[str, Any]) -> bool:
    files = {portable(path): fstate for path, fstate in state.get(FILES_FIELD, {}).items()}
    current = {path: files.get(path, {}).get(OFFSET_FIELD, text_lines.FILE_START) for path in chain_paths(state)}
    stamped = {portable(path): offset for path, offset in (state.get(RECONCILED_FIELD) or {}).items()}
    return bool(current) and all(stamped.get(path) == offset for path, offset in current.items())


NOW_READS = "{cite} now reads '{text}'"
NOW_READS_TEXT = 80
NO_LONGER_RESOLVES = "cited {cites} no longer resolves"
NEVER_PINNED = "recorded before line hashing, so its cited lines were never pinned; re-examine and re-record"
STALE_REASON = "{problems}; was: {evidence}"
PROBLEM_SEPARATOR = "; "


def recheck_evidence(cache: Cache, bases: list[str]) -> list[str]:
    verdicts = cache.verdicts()
    demoted: list[str] = []
    for m in cache.messages():
        verdict = verdicts.get(m[claude_code_protocol.BLOCK_ID])
        if not verdict or verdict[STATUS_FIELD] != ADDRESSED:
            continue
        findings = proof_findings(verdict[EVIDENCE_FIELD], bases, cache.audit, check_commits=False)
        changed = [
            NOW_READS.format(cite=cite, text=excerpt(findings[TEXTS_FIELD][cite], NOW_READS_TEXT))
            for cite, stored in verdict.get(CITES_FIELD, {}).items()
            if cite in findings[TEXTS_FIELD] and line_hash(findings[TEXTS_FIELD][cite]) != stored
        ]
        unhashed = bool(findings[CITED_FIELD]) and CITES_FIELD not in verdict
        if findings[FAILED_FIELD] or changed or unhashed:
            problems: list[str] = (
                [NO_LONGER_RESOLVES.format(cites=LIST_SEPARATOR.join(findings[FAILED_FIELD]))]
                if findings[FAILED_FIELD]
                else []
            )
            if unhashed:
                problems.append(NEVER_PINNED)
            reason = STALE_REASON.format(
                problems=PROBLEM_SEPARATOR.join(problems + changed), evidence=verdict[EVIDENCE_FIELD]
            )
            cache.append_jsonl(
                cache.verdicts_path,
                [
                    {
                        claude_code_protocol.BLOCK_ID: m[claude_code_protocol.BLOCK_ID],
                        STATUS_FIELD: STALE_EVIDENCE,
                        EVIDENCE_FIELD: reason,
                        AT_FIELD: cache.audit.now(),
                    }
                ],
            )
            demoted.append(m[claude_code_protocol.BLOCK_ID])
    return demoted


NOTHING_CATALOGED = "0 operator messages cataloged. That is only a result once reconcile has matched at this sync."
NOTHING_OUTSTANDING = "VERDICT: NOTHING OUTSTANDING - every cataloged operator message is closed with evidence."
OPEN_VERDICT = "VERDICT: {count} OPEN"
UNDECLARED_ROWS = "UNDECLARED OPEN ROWS: {count} ({path})"
UNDECLARED_ROWS_NO_FILE = "UNDECLARED OPEN ROWS: {count} ({path} - no such file)"


def report(
    cache: Cache, bases: list[str] | None = None, declared: Declared = READ_DECLARATION
) -> tuple[int, list[str]]:
    roots = bases if bases is not None else audit_bases(cache.audit)
    declared = declared_open_items(cache.audit, cache.session) if declared is READ_DECLARATION else declared
    demoted = recheck_evidence(cache, roots)
    messages = cache.messages()
    verdicts = cache.verdicts()
    state = cache.state()
    reconciled = reconciled_now(state)
    lines = report_head_lines(cache, state, messages, verdicts, demoted, reconciled)
    lines += question_summary_lines(cache, state)
    rows = open_messages(cache)
    if not messages:
        return (exit_codes.SUCCEEDED if reconciled else exit_codes.FAILED), [*lines, NOTHING_CATALOGED]
    if not rows:
        return (exit_codes.SUCCEEDED if reconciled else exit_codes.FAILED), [*lines, NOTHING_OUTSTANDING]
    lines.append(OPEN_VERDICT.format(count=len(rows)))
    for m, status in rows:
        lines += open_row_lines(
            m, status, verdicts.get(m[claude_code_protocol.BLOCK_ID], {}).get(EVIDENCE_FIELD), declared
        )
    undeclared = len(
        [
            m
            for m, status in rows
            if undeclared_reason(
                status, verdicts.get(m[claude_code_protocol.BLOCK_ID], {}).get(EVIDENCE_FIELD), declared
            )
        ]
    )
    if undeclared:
        row = UNDECLARED_ROWS_NO_FILE if declared is None else UNDECLARED_ROWS
        lines.append(row.format(count=undeclared, path=declaration_file(cache.audit, cache.session)))
    return exit_codes.FAILED, lines


SESSION_CACHE = "Session cache: {folder}"
CHAIN_LINE = "Chain: {chain}  synced {synced}  syncs {syncs}"
CHAIN_ARROW = " -> "
RECONCILE_MATCHED = "Reconcile: MATCH at the current sync"
RECONCILE_NOT_RUN = "Reconcile: NOT RUN since the last sync - run reconcile"
MESSAGE_COUNTS = "Operator messages: {count}   {counts}"
COUNT_SEPARATOR = "   "
STATUS_COUNT = "{status}: {count}"
DEMOTED = "  DEMOTED to stale-evidence: {id}"
PAGE_STALE_DEMOTED = (
    "PAGE STALE: {url} no longer shows these verdicts; re-record them, run page, then republish that file to that url "
    "before handing off"
)
NO_ACTION_ROW = "  [no-action] {id}: {text}  <- {evidence}"
NO_ACTION_TEXT = 120


def report_head_lines(
    cache: Cache,
    state: dict[str, Any],
    messages: list[Message],
    verdicts: dict[str, dict[str, Any]],
    demoted: list[str],
    reconciled: bool,
) -> list[str]:
    counts = collections.Counter(
        verdicts.get(m[claude_code_protocol.BLOCK_ID], {}).get(STATUS_FIELD, UNEXAMINED) for m in messages
    )
    chain = CHAIN_ARROW.join(os.path.basename(cache.audit.resolve(p)) for p in chain_paths(state))
    lines = [
        SESSION_CACHE.format(folder=cache.dir),
        CHAIN_LINE.format(chain=chain, synced=state.get(SYNCED_AT_FIELD), syncs=state.get(SYNCS_FIELD)),
        RECONCILE_MATCHED if reconciled else RECONCILE_NOT_RUN,
        MESSAGE_COUNTS.format(
            count=len(messages),
            counts=COUNT_SEPARATOR.join(STATUS_COUNT.format(status=k, count=v) for k, v in sorted(counts.items())),
        ),
    ]
    lines += [DEMOTED.format(id=short_id(message_id)) for message_id in demoted]
    if demoted and state.get(PAGE_URL_FIELD):
        lines.append(PAGE_STALE_DEMOTED.format(url=state[PAGE_URL_FIELD]))
    for m in sorted(messages, key=position_key(state)):
        verdict = verdicts.get(m[claude_code_protocol.BLOCK_ID])
        if verdict and verdict[STATUS_FIELD] == NO_ACTION:
            lines.append(
                NO_ACTION_ROW.format(
                    id=short_id(m[claude_code_protocol.BLOCK_ID]),
                    text=excerpt(m[claude_code_protocol.TEXT], NO_ACTION_TEXT),
                    evidence=excerpt(verdict[EVIDENCE_FIELD], NO_ACTION_TEXT),
                )
            )
    return lines


REPEATED_SUMMARY = "Repeated questions to the operator: {count} asked more than once"
QUESTIONS_HINT = "; run `questions` for the full list"
ASKED_SUMMARY = "  ASKED {count}x ({unanswered} with no operator message since the previous ask): {text}"
STREAK_SUMMARY = "Asking stops with no operator reply between: {repeats} repeat stop(s) in {streaks} streak(s)"


def question_summary_lines(cache: Cache, state: dict[str, Any]) -> list[str]:
    questions = agent_questions(state, cache.audit)
    repeated = [c for c in question_clusters(cache, questions) if c[COUNT_FIELD] > ONE_ASK]
    lines = [trailed(REPEATED_SUMMARY.format(count=len(repeated)), QUESTIONS_HINT if repeated else None)]
    lines += [
        ASKED_SUMMARY.format(
            count=c[COUNT_FIELD],
            unanswered=c[UNANSWERED_FIELD],
            text=excerpt(c[claude_code_protocol.TEXT], REPEATED_TEXT),
        )
        for c in repeated[:REPEATED_SHOWN]
    ]
    streaks = ask_streaks(cache, questions)
    lines.append(STREAK_SUMMARY.format(repeats=sum(len(s) - ONE_ASK for s in streaks), streaks=len(streaks)))
    return lines


OPEN_ROW = "  [{status}] {id} seq {seq} {ts}: {text}"
EVIDENCE_ROW = "      evidence: {evidence}"
UNDECLARED_ROW = "      UNDECLARED: {reason}"
OPEN_TEXT = 200
EVIDENCE_TEXT = 300
NO_DECLARATION_HERE = (
    "this machine holds no declaration for the session, so no declared item can be shown to hold this work"
)
NO_ITEM_HOLDS = (
    "no open item or standing item in the declaration holds this work, so the Stop hook cannot see it; declare "
    "it, then re-record the verdict naming the item"
)


def open_row_lines(m: Message, status: str, evidence: str | None, declared: Declared) -> list[str]:
    lines = [
        OPEN_ROW.format(
            status=status,
            id=short_id(m[claude_code_protocol.BLOCK_ID]),
            seq=m[SEQ_FIELD],
            ts=m[TS_FIELD],
            text=excerpt(m[claude_code_protocol.TEXT], OPEN_TEXT),
        )
    ]
    if evidence:
        lines.append(EVIDENCE_ROW.format(evidence=excerpt(evidence, EVIDENCE_TEXT)))
    reason = undeclared_reason(status, evidence, declared)
    if reason:
        lines.append(UNDECLARED_ROW.format(reason=reason))
    return lines


def undeclared_reason(status: str, evidence: str | None, declared: Declared) -> str | None:
    if status not in DECLARED_OPEN:
        return None
    if declared is None:
        return NO_DECLARATION_HERE
    if names_declared_item(evidence, declared) or waits_on_question(status, evidence):
        return None
    return NO_ITEM_HOLDS


def question_key(text: str) -> str:
    plain = QUESTION_LEAD.sub("", QUESTION_MARKUP.sub("", QUESTION_LINK.sub(LINK_TEXT, text)).strip())
    return " ".join(QUESTION_PUNCTUATION.sub(" ", plain.lower()).split()).rstrip(" .")


def operator_asks(text: str) -> list[str]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    asks = [ln for ln in lines if NEEDED_LINE.match(QUESTION_MARKUP.sub("", ln).lstrip())]
    last = next(reversed(lines), None)
    if last is not None and QUESTION_MARKUP.sub("", last).rstrip().endswith("?") and last not in asks:
        asks.append(last)
    return asks


def is_stop_hook_feedback(record: Record) -> bool:
    if record.get(claude_code_protocol.TYPE) == claude_code_protocol.USER and not record.get(
        claude_code_protocol.IS_META
    ):
        return False
    return stop_feedback.feedback_text(record) is not None


def agent_questions(state: dict[str, Any], audit: Audit) -> list[dict[str, Any]]:
    scan = QuestionScan(audit)
    for path in chain_paths(state):
        if audit.files.is_file(audit.resolve(path)):
            scan.read(path, state.get(FILES_FIELD, {}).get(path, {}).get(OFFSET_FIELD, text_lines.FILE_START))
    scan.settle(CLOSING_KIND)
    return scan.found


def json_object(raw: bytes) -> Record | None:
    try:
        record = json.loads(raw)
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def question_occurrence(record: Record, path: str, start: int, text: str, kind: str | None = None) -> dict[str, Any]:
    return {
        claude_code_protocol.UUID: record.get(claude_code_protocol.UUID),
        TS_FIELD: record.get(claude_code_protocol.TIMESTAMP),
        FILE_FIELD: path,
        START_FIELD: start,
        claude_code_protocol.ORIGIN_KIND: kind,
        claude_code_protocol.TEXT: text,
        KEY_FIELD: question_key(text),
    }


class QuestionScan:
    def __init__(self, audit: Audit) -> None:
        self.audit = audit
        self.found: list[dict[str, Any]] = []
        self.pending: list[dict[str, Any]] = []
        self.seen: set[str] = set()

    def settle(self, kind: str, refused: bool = False) -> None:
        for row in self.pending:
            row[claude_code_protocol.ORIGIN_KIND] = kind
            row[REFUSED_FIELD] = refused
            self.found.append(row)
        self.pending.clear()

    def read(self, path: str, limit: int) -> None:
        position = text_lines.FILE_START
        for raw in lines_before(self.audit.resolve(path), limit, self.audit.files):
            start = position
            position += len(raw)
            record = self.unseen_record(raw)
            if record is not None:
                self.fold(record, path, start)

    def unseen_record(self, raw: bytes) -> Record | None:
        record = json_object(raw) if any(token in raw for token in QUESTION_PREFILTER) else None
        if record is None or record.get(claude_code_protocol.IS_SIDECHAIN):
            return None
        uuid = json_fields.text(record, claude_code_protocol.UUID)
        if uuid and uuid in self.seen:
            return None
        if uuid:
            self.seen.add(uuid)
        return record

    def fold(self, record: Record, path: str, start: int) -> None:
        content = (
            (record.get(claude_code_protocol.MESSAGE) or {}).get(claude_code_protocol.CONTENT)
            if isinstance(record.get(claude_code_protocol.MESSAGE), dict)
            else None
        )
        if record.get(claude_code_protocol.TYPE) == claude_code_protocol.ASSISTANT and isinstance(content, list):
            for block in content:
                self.fold_block(block, record, path, start)
        elif record.get(claude_code_protocol.TYPE) == claude_code_protocol.USER and not carries_tool_result(content):
            self.settle(CLOSING_KIND, refused=is_stop_hook_feedback(record))
        elif record.get(claude_code_protocol.TYPE) == claude_code_protocol.ATTACHMENT and is_stop_hook_feedback(record):
            self.settle(CLOSING_KIND, refused=True)

    def fold_block(self, block: object, record: Record, path: str, start: int) -> None:
        if not isinstance(block, dict) or block.get(claude_code_protocol.TYPE) not in (
            claude_code_protocol.TEXT,
            claude_code_protocol.TOOL_USE,
        ):
            return
        self.settle(INLINE_KIND)
        said = json_fields.text(block, claude_code_protocol.TEXT)
        if block.get(claude_code_protocol.TYPE) == claude_code_protocol.TEXT and said is not None:
            self.pending += [question_occurrence(record, path, start, line) for line in operator_asks(said)]
        elif block.get(claude_code_protocol.TOOL_NAME_FIELD) == QUESTION_TOOL:
            self.found += [
                question_occurrence(record, path, start, text, ASK_TOOL_KIND)
                for text in ask_tool_questions(block.get(claude_code_protocol.TOOL_INPUT_FIELD) or {})
            ]


def ask_tool_questions(given: dict[str, Any]) -> list[str]:
    return [
        asked[QUESTION_FIELD].strip()
        for asked in given.get(QUESTIONS_FIELD) or []
        if isinstance(asked, dict) and isinstance(asked.get(QUESTION_FIELD), str) and asked[QUESTION_FIELD].strip()
    ]


def similar_questions(a: str, b: str) -> bool:
    matcher = difflib.SequenceMatcher(None, a, b, autojunk=False)
    return (
        matcher.real_quick_ratio() >= QUESTION_SIMILARITY
        and matcher.quick_ratio() >= QUESTION_SIMILARITY
        and matcher.ratio() >= QUESTION_SIMILARITY
    )


def ask_streaks(cache: Cache, questions: list[dict[str, Any]] | None = None) -> list[list[list[dict[str, Any]]]]:
    state = cache.state()
    key = position_key(state)
    stops: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for asked in agent_questions(state, cache.audit) if questions is None else questions:
        if asked[claude_code_protocol.ORIGIN_KIND] == CLOSING_FIELD:
            stops.setdefault((asked[FILE_FIELD], asked[START_FIELD]), []).append(asked)
    operator_positions = sorted(key(m) for m in cache.messages())
    streaks: list[list[list[dict[str, Any]]]] = []
    current: list[list[dict[str, Any]]] = []
    for asks in sorted(stops.values(), key=lambda stop: key(first_ask(stop))):
        replied = bool(current) and (
            bisect.bisect_left(operator_positions, key(first_ask(asks)))
            > bisect.bisect_right(operator_positions, key(first_ask(last_stop(current))))
        )
        if replied:
            streaks.append(current)
            current = []
        current.append(asks)
    streaks.append(current)
    return [streak for streak in streaks if len(streak) > ONE_ASK]


def first_ask[T](asks: list[T]) -> T:
    return next(iter(asks))


def last_stop[T](stops: list[T]) -> T:
    return next(reversed(stops))


def by_count_descending(item: tuple[Any, int]) -> int:
    _, count = item
    return -count


def question_clusters(cache: Cache, questions: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    state = cache.state()
    key = position_key(state)
    clusters: list[dict[str, Any]] = []
    by_key: dict[str, dict[str, Any]] = {}
    for asked in sorted(agent_questions(state, cache.audit) if questions is None else questions, key=key):
        cluster = by_key.get(asked[KEY_FIELD])
        if cluster is None:
            cluster = next((c for c in clusters if similar_questions(asked[KEY_FIELD], c[KEY_FIELD])), None)
            if cluster is None:
                cluster = {KEY_FIELD: asked[KEY_FIELD], MEMBERS_FIELD: []}
                clusters.append(cluster)
            by_key[asked[KEY_FIELD]] = cluster
        cluster[MEMBERS_FIELD].append(asked)
    operator_positions = sorted(key(m) for m in cache.messages())
    for cluster in clusters:
        members = cluster[MEMBERS_FIELD]
        variants = collections.Counter(asked[KEY_FIELD] for asked in members)
        ((top, _),) = variants.most_common(ONE_VARIANT)
        between = [
            bisect.bisect_left(operator_positions, key(later)) - bisect.bisect_right(operator_positions, key(earlier))
            for earlier, later in itertools.pairwise(members)
        ]
        cluster.update(
            {
                COUNT_FIELD: len(members),
                KINDS_FIELD: {
                    kind: len([m for m in members if m[claude_code_protocol.ORIGIN_KIND] == kind])
                    for kind in QUESTION_KINDS
                },
                REFUSED_FIELD: len([m for m in members if m.get(REFUSED_FIELD)]),
                VERBATIM_FIELD: variants[top],
                REWORDED_FIELD: len(members) - variants[top],
                UNANSWERED_FIELD: len([n for n in between if n <= NO_LINES]),
                claude_code_protocol.TEXT: next(
                    m[claude_code_protocol.TEXT] for m in reversed(members) if m[KEY_FIELD] == top
                ),
                VARIANTS_FIELD: [
                    (n, next(m[claude_code_protocol.TEXT] for m in members if m[KEY_FIELD] == k))
                    for k, n in sorted(variants.items(), key=by_count_descending)
                    if k != top
                ],
                FIRST_FIELD: first_ask(members)[TS_FIELD],
                LAST_FIELD: next(reversed(members))[TS_FIELD],
            }
        )
    return sorted(
        clusters, key=lambda c: (-c[COUNT_FIELD], -c[KINDS_FIELD][CLOSING_FIELD], key(first_ask(c[MEMBERS_FIELD])))
    )


def lines_before(transcript: str, limit: int, files: ByteLines) -> Iterator[bytes]:
    position = text_lines.FILE_START
    for raw in files.byte_lines_from(transcript, text_lines.FILE_START):
        position += len(raw)
        if position > limit:
            return
        yield raw


NO_FIELD = "-"
TEXT_SHAPE = "text"
META_SHAPE = "meta"
COMPACT_SHAPE = "compact"


def shape_of(record: Record) -> tuple[str, ...]:
    kind = record.get(claude_code_protocol.TYPE)
    if kind == claude_code_protocol.ATTACHMENT:
        attachment = record.get(claude_code_protocol.ATTACHMENT) or {}
        origin = origin_kind(attachment.get(claude_code_protocol.ORIGIN)) or NO_FIELD
        return (claude_code_protocol.QUEUED_COMMAND, origin, *(NO_FIELD,) * SHAPE_PADDING)
    content = (record.get(claude_code_protocol.MESSAGE) or {}).get(claude_code_protocol.CONTENT)
    text, _ = text_of(content)
    return (
        claude_code_protocol.USER,
        origin_kind(record.get(claude_code_protocol.ORIGIN)) or NO_FIELD,
        str(record.get(claude_code_protocol.PROMPT_SOURCE) or NO_FIELD),
        claude_code_protocol.TOOL_RESULT if carries_tool_result(content) else NO_FIELD,
        TEXT_SHAPE if text and text.strip() else NO_FIELD,
        META_SHAPE if record.get(claude_code_protocol.IS_META) else NO_FIELD,
        COMPACT_SHAPE if record.get(claude_code_protocol.IS_COMPACT_SUMMARY) else NO_FIELD,
    )


def independent_counts(
    limits: list[tuple[str, int]], files: ByteLines
) -> tuple[dict[str, int], dict[tuple[str, ...], int]]:
    counter = ChannelCounter()
    for path, limit in limits:
        for raw in lines_before(path, limit, files):
            record = json_object(raw)
            if record is not None:
                counter.fold(record)
    return counter.totals()


class ChannelCounter:
    def __init__(self) -> None:
        self.counts: dict[str, int] = {}
        self.shapes: dict[tuple[str, ...], int] = {}
        self.seen: set[str | None] = set()
        self.tool_names: dict[str, str] = {}
        self.carried: set[str] = set()
        self.blob_texts: set[str] = set()
        self.queued: dict[str, str] = {}
        self.surfaced: set[str] = set()
        self.attached: set[str] = set()

    def bump(self, channel: str, key: str | None) -> None:
        if key not in self.seen:
            self.seen.add(key)
            self.counts[channel] = self.counts.get(channel, NO_LINES) + ONE_LINE

    def tally(self, record: Record) -> None:
        shape = shape_of(record)
        self.shapes[shape] = self.shapes.get(shape, NO_LINES) + ONE_LINE

    def fold(self, record: Record) -> None:
        typed = interrupted_blob_text(record)
        if typed:
            self.blob_texts.add(typed)
            return
        self.carried |= record_texts(record)
        content = (
            (record.get(claude_code_protocol.MESSAGE) or {}).get(claude_code_protocol.CONTENT)
            if isinstance(record.get(claude_code_protocol.MESSAGE), dict)
            else None
        )
        self.fold_queue_operation(record)
        self.surfaced.update(mid_turn.surfaced_texts(record))
        if record.get(claude_code_protocol.TYPE) == claude_code_protocol.ASSISTANT:
            self.tool_names.update(
                (str(block.get(claude_code_protocol.BLOCK_ID)), str(block.get(claude_code_protocol.TOOL_NAME_FIELD)))
                for block in content or ()
                if isinstance(block, dict) and block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_USE
            )
        elif record.get(claude_code_protocol.TYPE) == claude_code_protocol.ATTACHMENT:
            self.fold_queued(record)
        elif record.get(claude_code_protocol.TYPE) == claude_code_protocol.USER:
            self.fold_user(record, content)

    def fold_queue_operation(self, record: Record) -> None:
        text = mid_turn.absorbed_text(record)
        if text is not None:
            self.queued[str(record.get(claude_code_protocol.COMMAND_UUID))] = text

    def fold_queued(self, record: Record) -> None:
        attachment = record.get(claude_code_protocol.ATTACHMENT) or {}
        if attachment.get(claude_code_protocol.TYPE) != claude_code_protocol.QUEUED_COMMAND:
            return
        self.attached.add(str(attachment.get(claude_code_protocol.SOURCE_UUID)))
        self.tally(record)
        if origin_kind(attachment.get(claude_code_protocol.ORIGIN)) == HUMAN_ORIGIN:
            self.bump(MID_TURN_CHANNEL, json_fields.text(record, claude_code_protocol.UUID))

    def fold_user(self, record: Record, content: object) -> None:
        self.tally(record)
        if record.get(claude_code_protocol.IS_COMPACT_SUMMARY) or record.get(claude_code_protocol.IS_META):
            return
        uuid, origin = json_fields.text(record, claude_code_protocol.UUID), record.get(claude_code_protocol.ORIGIN)
        if rejection_feedback(record.get(claude_code_protocol.TOOL_USE_RESULT)):
            self.bump(REJECTION_CHANNEL, row_id(uuid, ID_SUFFIX_MARK + REJECTION_SUFFIX))
        if isinstance(content, list) and any(
            isinstance(b, dict) and b.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_RESULT
            for b in content
        ):
            self.fold_tool_results(uuid, origin, content)
        elif origin is None and record.get(claude_code_protocol.PROMPT_SOURCE) == claude_code_protocol.SDK_SOURCE:
            self.bump(claude_code_protocol.SDK_SOURCE, uuid)
        elif isinstance(origin, dict) and origin.get(claude_code_protocol.ORIGIN_KIND) == HUMAN_ORIGIN:
            self.bump(str(record.get(claude_code_protocol.PROMPT_SOURCE) or HUMAN_ORIGIN), uuid)

    def fold_tool_results(self, uuid: str | None, origin: object, content: list[Any]) -> None:
        for block in content:
            if (
                isinstance(block, dict)
                and block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_RESULT
                and not block.get(claude_code_protocol.IS_ERROR)
                and self.tool_names.get(str(block.get(claude_code_protocol.TOOL_USE_ID))) == QUESTION_TOOL
            ):
                self.bump(
                    ANSWER_CHANNEL, row_id(uuid, f"{ID_SUFFIX_MARK}{block.get(claude_code_protocol.TOOL_USE_ID)}")
                )
        riders = text_blocks(content)
        plain = [t for t in riders if t.strip() and not t.lstrip().startswith("<")]
        if plain and not (
            isinstance(origin, dict) and origin.get(claude_code_protocol.ORIGIN_KIND) not in (None, HUMAN_ORIGIN)
        ):
            self.bump(RIDER_CHANNEL, uuid)

    def totals(self) -> tuple[dict[str, int], dict[tuple[str, ...], int]]:
        for typed in self.blob_texts - self.carried:
            self.bump(AFTER_INTERRUPT_CHANNEL, BLOB_KEY_PREFIX + typed)
        for command, text in self.queued.items():
            if text in self.surfaced and command not in self.attached and flat(text) not in self.carried:
                self.bump(MID_TURN_CHANNEL, QUEUED_KEY_PREFIX + command)
        return self.counts, self.shapes


def rejection_feedback(result: object) -> bool:
    return (
        isinstance(result, str)
        and result.startswith(REJECTION_RESULT_PREFIX)
        and REJECTION_FEEDBACK in result
        and bool(plain_words.after(result, REJECTION_FEEDBACK).strip())
    )


def chain_record_ids(limits: list[tuple[str, int]], files: ByteLines) -> set[str]:
    ids: set[str] = set()
    for path, limit in limits:
        for raw in lines_before(path, limit, files):
            ids.update(match.decode(ASCII) for match in RECORD_UUID.findall(raw))
    return ids


def lost_from_chain(message: Message, record_ids: set[str]) -> bool:
    base = plain_words.before(message[claude_code_protocol.BLOCK_ID], ID_SUFFIX_MARK)
    return bool(UUID.fullmatch(base)) and base not in record_ids


def last_prompts(limits: list[tuple[str, int]], files: ByteLines) -> set[str]:
    prompts: set[str] = set()
    for path, limit in limits:
        for raw in lines_before(path, limit, files):
            record = json_object(raw) if LAST_PROMPT_NEEDLE in raw else None
            prompt = last_prompt_text(record) if record is not None else None
            if prompt is not None:
                prompts.add(prompt)
    return prompts


def harness_prompts(limits: list[tuple[str, int]], files: ByteLines) -> set[str]:
    return {
        text
        for path, limit in limits
        for raw in lines_before(path, limit, files)
        for text in [auto_continuation_text(raw)]
        if text is not None
    }


def auto_continuation_text(raw: bytes) -> str | None:
    record = json_object(raw) if AUTO_CONTINUATION_TOKEN in raw else None
    if record is None:
        return None
    origin = record.get(claude_code_protocol.ORIGIN)
    content = (record.get(claude_code_protocol.MESSAGE) or {}).get(claude_code_protocol.CONTENT)
    if (
        isinstance(origin, dict)
        and origin.get(claude_code_protocol.ORIGIN_KIND) == AUTO_CONTINUATION_ORIGIN
        and isinstance(content, str)
    ):
        return " ".join(content.split())
    return None


def match_key(text: str) -> str:
    return "".join(PASTED_TAG.sub("", text).split())


def slash_form(text: str) -> str:
    name = COMMAND_NAME.search(text)
    args = COMMAND_ARGS.search(text)
    words = ("/" + name.group(COMMAND_NAME_GROUP).strip().lstrip("/")).split() if name else []
    if args:
        words += args.group(COMMAND_ARGS_GROUP).split()
    return " ".join(words)


def is_local_command(prompt: str) -> bool:
    first = next(iter(prompt.split()), None)
    return first is not None and first.startswith("/") and first.removeprefix("/") in LOCAL_COMMANDS


RECONCILE_MISSING = "TRANSCRIPT MISSING: {paths}. Nothing to reconcile against."
NO_TRANSCRIPT = "(no transcript)"
SHAPES_HEAD = "Record shapes (type, origin, promptSource, tool_result, text, meta, compact): count"
SHAPE_ROW = "  {count:6d}  {shape}"
SECOND_COUNT = "Second count up to the synced offsets: {counts}"
CATALOGED_COUNT = "Cataloged (slash commands excluded): {counts}"
PROMPT_COUNT = "Distinct lastPrompt texts: {count}, not in the catalog: {unmatched}"
UNMATCHED_PROMPT = "  ! {prompt}"
RECONCILE_MATCH = "RECONCILE: MATCH"
RECONCILE_MISMATCH = "RECONCILE: MISMATCH - the prefilter or classify() is dropping or inventing operator messages"


def reconcile(cache: Cache) -> tuple[int, list[str]]:
    state = cache.state()
    limits = [
        (cache.audit.resolve(p), state.get(FILES_FIELD, {}).get(p, {}).get(OFFSET_FIELD, text_lines.FILE_START))
        for p in chain_paths(state)
    ]
    missing = [p for p, _ in limits if not cache.files.is_file(p)]
    if not limits or missing:
        return cli_paths.USAGE_EXIT, [RECONCILE_MISSING.format(paths=LIST_SEPARATOR.join(missing) or NO_TRANSCRIPT)]
    expected, shapes = independent_counts(limits, cache.files)
    cataloged, elsewhere, lost = cataloged_counts(
        cache.messages(),
        {same_file_key(path, cache.files) for path, _ in limits},
        chain_record_ids(limits, cache.files),
        cache.audit,
    )
    lines = uncounted_lines(elsewhere, lost)
    lines.append(SHAPES_HEAD)
    lines += [
        SHAPE_ROW.format(count=count, shape=shape) for shape, count in sorted(shapes.items(), key=by_count_descending)
    ]
    lines.append(SECOND_COUNT.format(counts=dict(sorted(expected.items()))))
    lines.append(CATALOGED_COUNT.format(counts=dict(sorted(cataloged.items()))))
    prompts, unmatched = uncataloged_prompts(cache, limits)
    lines.append(PROMPT_COUNT.format(count=len(prompts), unmatched=len(unmatched)))
    lines += [UNMATCHED_PROMPT.format(prompt=excerpt(prompt, UNMATCHED_TEXT)) for prompt in unmatched[:UNMATCHED_SHOWN]]
    if expected == cataloged and not unmatched:
        state[RECONCILED_FIELD] = {p: offset for p, (_, offset) in zip(chain_paths(state), limits, strict=True)}
        cache.write_state(state)
        return exit_codes.SUCCEEDED, [*lines, RECONCILE_MATCH]
    return exit_codes.FAILED, [*lines, RECONCILE_MISMATCH]


def cataloged_counts(
    messages: list[Message], in_chain: set[str], record_ids: set[str], audit: Audit
) -> tuple[dict[str, int], list[Message], list[Message]]:
    cataloged: dict[str, int] = {}
    elsewhere: list[dict[str, Any]] = []
    lost: list[dict[str, Any]] = []
    for m in messages:
        if m.get(FILE_FIELD) and same_file_key(audit.resolve(m[FILE_FIELD]), audit.files) not in in_chain:
            elsewhere.append(m)
        elif lost_from_chain(m, record_ids):
            lost.append(m)
        elif m[CHANNEL_FIELD] not in (SLASH_CHANNEL, LAST_PROMPT_CHANNEL):
            cataloged[m[CHANNEL_FIELD]] = cataloged.get(m[CHANNEL_FIELD], NO_LINES) + ONE_LINE
    return cataloged, elsewhere, lost


ELSEWHERE_HEAD = "Cataloged from a transcript copy outside the chain (another machine's), not recounted: {count}"
ELSEWHERE_ROW = "  {id} [{channel}] {path}"
LOST_HEAD = "Cataloged from bytes the transcript no longer holds, not recounted: {count}"
LOST_ROW = "  {id} [{channel}] {text}"


def uncounted_lines(elsewhere: list[Message], lost: list[Message]) -> list[str]:
    lines: list[str] = []
    if elsewhere:
        lines.append(ELSEWHERE_HEAD.format(count=len(elsewhere)))
        lines += [
            ELSEWHERE_ROW.format(
                id=m[claude_code_protocol.BLOCK_ID][: safe_names.SHORT_ID_LENGTH],
                channel=m[CHANNEL_FIELD],
                path=portable(m[FILE_FIELD]),
            )
            for m in elsewhere
        ]
    if lost:
        lines.append(LOST_HEAD.format(count=len(lost)))
        lines += [
            LOST_ROW.format(
                id=m[claude_code_protocol.BLOCK_ID][: safe_names.SHORT_ID_LENGTH],
                channel=m[CHANNEL_FIELD],
                text=excerpt(m[claude_code_protocol.TEXT], LOST_TEXT),
            )
            for m in lost
        ]
    return lines


def uncataloged_prompts(cache: Cache, limits: list[tuple[str, int]]) -> tuple[set[str], list[str]]:
    keys = cataloged_keys(cache)
    harness = [match_key(h) for h in harness_prompts(limits, cache.files)]
    prompts = {
        p
        for p in last_prompts(limits, cache.files)
        if not is_local_command(p) and not any(h.startswith(match_key(p)) for h in harness)
    }
    return prompts, sorted(p for p in prompts if not any(k.startswith(match_key(p)) for k in keys))


def cataloged_keys(cache: Cache) -> list[str]:
    keys = [match_key(m[claude_code_protocol.TEXT]) for m in cache.messages()]
    keys += [
        match_key(slash_form(m[claude_code_protocol.TEXT]))
        for m in cache.messages()
        if m[CHANNEL_FIELD] == SLASH_CHANNEL
    ]
    return keys + [
        "!" + match_key(shell.group(SHELL_GROUP))
        for r in cache.read_jsonl(cache.residue_path)
        for shell in [BASH_INPUT.search(r[claude_code_protocol.TEXT])]
        if shell
    ]


def prompt_only_rows(
    path: str, name: str, span: tuple[int, int, int], keys: list[str], files: ByteLines
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    blocks: list[str] = []
    harness: list[str] = []
    stamp: str | None = None
    seen = set(keys)
    start, end, base_line = span
    for raw, line_start, line_end, line_no in lines_between(path, start, end, files):
        found = RE_RAW_TIMESTAMP.search(raw)
        stamp = found.group(TIMESTAMP_GROUP).decode(ASCII, errors=text_lines.REPLACE) if found else stamp
        record = json_object(raw) if any(token in raw for token in PROMPT_RECORD_TOKENS) else None
        if record is None:
            continue
        blocks += user_blob_blocks(record)
        harness += [match_key(text) for text in [auto_continuation_text(raw)] if text]
        prompt = last_prompt_text(record)
        if (
            not prompt
            or is_local_command(prompt)
            or any(h.startswith(match_key(prompt)) for h in harness)
            or any(k.startswith(match_key(prompt)) for k in seen)
        ):
            continue
        text = next((b for b in blocks if match_key(b).startswith(match_key(prompt))), prompt)
        seen.add(match_key(text))
        rows.append(
            {
                claude_code_protocol.BLOCK_ID: PROMPT_ID_PREFIX
                + hashlib.sha256(text.encode(text_lines.UTF8)).hexdigest()[:SHORT_HASH],
                TS_FIELD: stamp,
                CHANNEL_FIELD: LAST_PROMPT_CHANNEL,
                claude_code_protocol.TEXT: text,
                HAS_IMAGE_FIELD: False,
                FILE_FIELD: name,
                LINE_FIELD: base_line + line_no,
                START_FIELD: line_start,
                END_FIELD: line_end,
            }
        )
    return rows


def last_prompt_text(record: Record) -> str | None:
    if record.get(claude_code_protocol.TYPE) != claude_code_protocol.LAST_PROMPT_RECORD or not record.get(
        claude_code_protocol.LAST_PROMPT
    ):
        return None
    return (
        " ".join(str(record[claude_code_protocol.LAST_PROMPT]).split())
        .removesuffix(claude_code_protocol.LAST_PROMPT_ELLIPSIS)
        .rstrip()
    )


def user_blob_blocks(record: Record) -> list[str]:
    message = json_fields.mapping(record, claude_code_protocol.MESSAGE)
    if (
        record.get(claude_code_protocol.TYPE) != claude_code_protocol.API_REQUEST_BLOB
        or message.get(claude_code_protocol.ROLE) != claude_code_protocol.USER
    ):
        return []
    return [" ".join(t.split()) for t in text_blocks(message.get(claude_code_protocol.CONTENT)) if t.strip()]


def lines_between(path: str, start: int, end: int, files: ByteLines) -> Iterator[tuple[bytes, int, int, int]]:
    offset = start
    for number, raw in enumerate(files.byte_lines_from(path, start), text_lines.FIRST_LINE):
        if offset >= end or not raw.endswith(b"\n"):
            return
        yield raw, offset, offset + len(raw), number
        offset += len(raw)


TITLE_SLOT = "__TITLE__"
DATA_SLOT = "__DATA__"
DATA_OPEN = '<script type="application/json" id="audit-data">'
DATA_CLOSE = "</script>"
PAGE_TITLE = "Session audit {session}"
TITLE_OPEN = "<title>"
TITLE_CLOSE = "</title>"
TITLE_ID_WIDTH = 8
PAYLOAD_ESCAPES = (("<", "\\u003c"), (">", "\\u003e"), ("&", "\\u0026"))
MESSAGE_TEXT = 600
VERDICT_TEXT = 400
VARIANT_TEXT = 300
PAGE_TEMPLATE = (
    TITLE_OPEN
    + TITLE_SLOT
    + TITLE_CLOSE
    + """
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Mono:wght@400;500&family=IBM+Plex+Sans:wght@400;500;600&display=swap">
<style>
/* One reading column: the verdict and tiles, the repeated-question ledger, then the open list. */
:root {
  --bg: #f6f6f3; --surface: #fcfcfb; --ink: #16181d; --ink-2: #4c4f57; --muted: #7f8188; --rule: #e1e0d9;
  --track: #ecebe6; --accent: #2a78d6;
  --closed: #0ca30c; --waiting: #fab219; --outstanding: #d03b3b; --unexamined: #a3a19a;
  --sans: "IBM Plex Sans", system-ui, -apple-system, "Segoe UI", sans-serif;
  --mono: "IBM Plex Mono", ui-monospace, Consolas, monospace;
}
@media (prefers-color-scheme: dark) {
  :root:not([data-theme="light"]) {
    --bg: #111110; --surface: #1a1a19; --ink: #f2f1ed; --ink-2: #c3c2b7; --muted: #8f8d86; --rule: #2c2c2a;
    --track: #262624; --accent: #3987e5; --unexamined: #6e6c66; color-scheme: dark;
  }
}
:root[data-theme="dark"] {
  --bg: #111110; --surface: #1a1a19; --ink: #f2f1ed; --ink-2: #c3c2b7; --muted: #8f8d86; --rule: #2c2c2a;
  --track: #262624; --accent: #3987e5; --unexamined: #6e6c66; color-scheme: dark;
}
body { background: var(--bg); color: var(--ink); font: 15px/1.55 var(--sans); }
.wrap { max-width: 1040px; margin: 0 auto; padding-inline: 16px; padding-block: 28px 56px; display: grid; gap: 36px; }
h1, h2 { text-wrap: balance; margin: 0; font-weight: 600; }
h1 { font-size: 1.75rem; letter-spacing: -0.01em; }
h2 { font-size: 1.15rem; }
section { display: grid; gap: 14px; min-width: 0; }
.mono { font-family: var(--mono); font-size: 0.85em; }
.label { font-size: 0.72rem; text-transform: uppercase; letter-spacing: 0.08em; color: var(--muted); }
.lede { color: var(--ink-2); margin: 0; max-width: 68ch; }
header { display: grid; gap: 10px; }
.meta { display: flex; flex-wrap: wrap; gap: 8px 18px; color: var(--ink-2); font-size: 0.9rem; }
.verdict { font-size: 1.05rem; font-weight: 600; margin: 0; }
.tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: 12px; }
.tile { background: var(--surface); border: 1px solid var(--rule); border-radius: 6px; padding: 12px 16px;
  display: grid; gap: 2px; }
.tile .value { font-size: 1.9rem; font-weight: 600; line-height: 1.2; }
.statusbar { display: flex; gap: 2px; height: 14px; }
.statusbar span { border-radius: 2px; min-width: 3px; }
.legend { display: flex; flex-wrap: wrap; gap: 6px 18px; font-size: 0.88rem; color: var(--ink-2); }
.swatch { display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 6px;
  vertical-align: baseline; }
.questions { display: grid; gap: 10px; }
.q { background: var(--surface); border: 1px solid var(--rule); border-radius: 6px; padding: 12px 16px;
  display: grid; grid-template-columns: 4.5rem minmax(0, 1fr); gap: 4px 16px; }
.q .count { font-size: 1.6rem; font-weight: 600; font-variant-numeric: tabular-nums; line-height: 1.1; }
.q .body { display: grid; gap: 8px; min-width: 0; }
.q .text { margin: 0; overflow-wrap: anywhere; }
.track { height: 6px; background: var(--track); border-radius: 3px; overflow: hidden; }
.track span { display: block; height: 100%; background: var(--accent); border-radius: 3px; }
.chips { display: flex; flex-wrap: wrap; gap: 6px; }
.chip { font-size: 0.78rem; color: var(--ink-2); border: 1px solid var(--rule); border-radius: 999px;
  padding: 1px 9px; }
.chip.alarm { color: var(--ink); border-color: var(--outstanding); }
details summary { cursor: pointer; color: var(--ink-2); font-size: 0.88rem; }
details summary:focus-visible, a:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
details ul, ul.stops { margin: 8px 0 0; padding-left: 18px; color: var(--ink-2); font-size: 0.88rem;
  display: grid; gap: 4px; overflow-wrap: anywhere; }
.table-wrap { overflow-x: auto; border: 1px solid var(--rule); border-radius: 6px; background: var(--surface); }
table { border-collapse: collapse; width: 100%; font-size: 0.9rem; }
th, td { text-align: left; vertical-align: top; padding: 8px 12px; border-bottom: 1px solid var(--rule); }
th { font-weight: 500; color: var(--muted); font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.06em; }
tr:last-child td { border-bottom: 0; }
td.num { font-variant-numeric: tabular-nums; white-space: nowrap; }
td.text { min-width: 18rem; overflow-wrap: anywhere; }
.pill { white-space: nowrap; font-size: 0.8rem; }
.empty { color: var(--ink-2); margin: 0; }
@media (max-width: 520px) { .q { grid-template-columns: minmax(0, 1fr); } }
</style>
<div class="wrap" id="page">
  <header>
    <span class="label">Session audit</span>
    <h1 id="heading"></h1>
    <p class="verdict" id="verdict"></p>
    <div class="meta" id="meta"></div>
  </header>
  <div class="tiles" id="tiles"></div>
  <section aria-labelledby="status-heading">
    <h2 id="status-heading">Operator messages by status</h2>
    <div class="statusbar" id="statusbar" role="img"></div>
    <div class="legend" id="legend"></div>
  </section>
  <section aria-labelledby="questions-heading">
    <h2 id="questions-heading">Questions asked more than once</h2>
    <p class="lede" id="questions-lede"></p>
    <div class="questions" id="questions"></div>
  </section>
  <section aria-labelledby="streaks-heading">
    <h2 id="streaks-heading">Asked again before you replied</h2>
    <p class="lede" id="streaks-lede"></p>
    <div class="questions" id="streaks"></div>
  </section>
  <section aria-labelledby="open-heading">
    <h2 id="open-heading">Still open</h2>
    <div id="open"></div>
  </section>
</div>
"""
    + DATA_OPEN
    + DATA_SLOT
    + DATA_CLOSE
    + """
<script>
(function () {
  var data = JSON.parse(document.getElementById("audit-data").textContent);
  var GROUPS = [["closed", "Closed"], ["waiting", "Needs a decision or a gate"], ["outstanding", "Outstanding"],
                ["unexamined", "Unexamined"]];
  function el(tag, cls, text) {
    var node = document.createElement(tag);
    if (cls) { node.className = cls; }
    if (text !== undefined && text !== null) { node.textContent = String(text); }
    return node;
  }
  function add(parent) {
    for (var i = 1; i < arguments.length; i++) { parent.appendChild(arguments[i]); }
    return parent;
  }
  function swatch(group) { var s = el("span", "swatch"); s.style.background = "var(--" + group + ")"; return s; }
  function stamp(ts) {
    return ts ? String(ts).replace("T", " ").replace(/\\.\\d+/, "").replace("Z", " UTC") : "unknown";
  }

  document.getElementById("heading").textContent = data.session;
  var openCount = data.messages.length;
  document.getElementById("verdict").textContent = data.total === 0
    ? "No operator messages are cataloged."
    : (openCount === 0
      ? "Nothing outstanding: every operator message is closed with evidence."
      : openCount + " of " + data.total + " operator messages are not closed.");
  var meta = document.getElementById("meta");
  add(meta, el("span", null,"Transcripts: " + data.chain.join(" \\u2192 ")),
      el("span", null,"Synced " + stamp(data.synced_at)),
      el("span", null,data.reconciled ? "Reconcile matched at this sync" : "Reconcile not run since the last sync"),
      el("span", null,"Generated " + stamp(data.generated_at)));

  var repeated = data.questions.filter(function (c) { return c.count > 1; });
  var repeatAsks = repeated.reduce(function (n, c) { return n + c.count - 1; }, 0);
  var unanswered = repeated.reduce(function (n, c) { return n + c.unanswered; }, 0);
  var repeatStops = data.streaks.reduce(function (n, s) { return n + s.length - 1; }, 0);
  var tiles = [["Operator messages", data.total], ["Closed", data.total - openCount], ["Not closed", openCount],
               ["Questions asked", data.question_total], ["Asked more than once", repeated.length],
               ["Asked again before a reply", repeatStops]];
  tiles.forEach(function (t) {
    add(document.getElementById("tiles"), add(el("div", "tile"), el("span", "label", t[0]), el("span", "value", t[1])));
  });

  var counts = data.counts;
  var bar = document.getElementById("statusbar");
  bar.setAttribute("aria-label", GROUPS.map(function (g) { return g[1] + " " + (counts[g[0]] || 0); }).join(", "));
  GROUPS.forEach(function (g) {
    var n = counts[g[0]] || 0;
    if (n) {
      var seg = el("span");
      seg.style.flex = String(n);
      seg.style.background = "var(--" + g[0] + ")";
      seg.title = g[1] + ": " + n;
      bar.appendChild(seg);
    }
    var item = el("span", null,g[1] + " " + n); item.insertBefore(swatch(g[0]), item.firstChild);
    document.getElementById("legend").appendChild(item);
  });

  document.getElementById("questions-lede").textContent = repeated.length
    ? repeated.length + " questions were asked more than once, adding " + repeatAsks + " repeat asks; " + unanswered
      + " of those came with no operator message since the previous ask. A closing ask ended a turn; an inline ask"
      + " was followed by more work; an ask-tool ask is an AskUserQuestion prompt."
    : "No question was asked more than once.";
  var most = repeated.length ? repeated[0].count : 1;
  repeated.forEach(function (c) {
    var body = el("div", "body");
    var fill = el("span"); fill.style.width = (100 * c.count / most) + "%";
    add(body, el("p", "text", c.text), add(el("div", "track"), fill));
    var chips = el("div", "chips");
    add(chips, el("span", "chip", c.verbatim + " verbatim"));
    if (c.reworded) { chips.appendChild(el("span", "chip", c.reworded + " reworded")); }
    ["closing", "inline", "ask-tool"].forEach(function (k) {
      if (c.kinds[k]) { chips.appendChild(el("span", "chip", c.kinds[k] + " " + k)); }
    });
    if (c.unanswered) { chips.appendChild(el("span", "chip alarm", c.unanswered + " with no reply between")); }
    body.appendChild(chips);
    var details = el("details");
    details.appendChild(el("summary", null,"First " + stamp(c.first) + ", last " + stamp(c.last)));
    var list = el("ul");
    c.variants.forEach(function (v) { list.appendChild(el("li", null,"Reworded \\u00d7" + v[0] + ": " + v[1])); });
    c.asks.forEach(function (a) {
      var li = el("li", null,stamp(a.ts) + "  " + a.kind + "  ");
      li.appendChild(el("span", "mono", a.uuid));
      list.appendChild(li);
    });
    details.appendChild(list); body.appendChild(details);
    add(document.getElementById("questions"),
        add(el("article", "q"), el("span", "count", "\\u00d7" + c.count), body));
  });

  document.getElementById("streaks-lede").textContent = data.streaks.length
    ? repeatStops + " stops ended on another ask with no operator message since the previous ask, in "
      + data.streaks.length + " runs. This counts stops, whatever the wording of each ask."
    : "Every stop that ended on an ask was answered before the next one.";
  data.streaks.forEach(function (streak) {
    var body = el("div", "body"), list = el("ul", "stops");
    body.appendChild(el("p", "text", "First " + stamp(streak[0].ts) + ", last " + stamp(streak[streak.length - 1].ts)));
    streak.forEach(function (stop) { list.appendChild(el("li", null,stamp(stop.ts) + "  " + stop.asks.join(" / "))); });
    body.appendChild(list);
    add(document.getElementById("streaks"),
        add(el("article", "q"), el("span", "count", "\\u00d7" + streak.length), body));
  });

  function table(rows, withEvidence) {
    var wrap = el("div", "table-wrap"), t = el("table"), head = el("tr");
    ["#", "Status", "Id", "Channel", "Message"].concat(withEvidence ? ["Evidence"] : []).forEach(function (h) {
      head.appendChild(el("th", null,h));
    });
    add(t, add(el("thead"), head));
    var tbody = el("tbody");
    rows.forEach(function (m) {
      var tr = el("tr"), pill = el("span", "pill", m.status);
      pill.insertBefore(swatch(m.group), pill.firstChild);
      add(tr, el("td", "num", m.seq), add(el("td"), pill), add(el("td"), el("span", "mono", m.id)),
          el("td", null,m.channel), el("td", "text", m.text));
      if (withEvidence) { tr.appendChild(el("td", "text", m.evidence)); }
      tbody.appendChild(tr);
    });
    return add(wrap, add(t, tbody));
  }
  document.getElementById("open").appendChild(
    openCount ? table(data.messages, true) : el("p", "empty", "Nothing is open."));
})();
</script>
"""
)


def page_data(cache: Cache) -> dict[str, Any]:
    state = cache.state()
    verdicts = cache.verdicts()
    messages: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for m in sorted(cache.messages(), key=position_key(state)):
        verdict = verdicts.get(m[claude_code_protocol.BLOCK_ID], {})
        status = verdict.get(STATUS_FIELD, UNEXAMINED)
        group = STATUS_GROUPS[status]
        counts[group] = counts.get(group, NO_LINES) + ONE_LINE
        if group == CLOSED_GROUP:
            continue
        messages.append(
            {
                SEQ_FIELD: m[SEQ_FIELD],
                claude_code_protocol.BLOCK_ID: short_id(m[claude_code_protocol.BLOCK_ID]),
                TS_FIELD: m[TS_FIELD],
                CHANNEL_FIELD: m[CHANNEL_FIELD],
                STATUS_FIELD: status,
                GROUP_FIELD: group,
                claude_code_protocol.TEXT: excerpt(m[claude_code_protocol.TEXT], MESSAGE_TEXT),
                EVIDENCE_FIELD: excerpt(verdict[EVIDENCE_FIELD], VERDICT_TEXT) if EVIDENCE_FIELD in verdict else None,
            }
        )
    questions = agent_questions(state, cache.audit)
    clusters = question_clusters(cache, questions)
    return {
        SESSION_FIELD: cache.session,
        CHAIN_FIELD: [os.path.basename(cache.audit.resolve(p)) for p in chain_paths(state)],
        SYNCED_AT_FIELD: state.get(SYNCED_AT_FIELD),
        RECONCILED_FIELD: reconciled_now(state),
        GENERATED_AT_FIELD: cache.audit.now(),
        TOTAL_FIELD: sum(counts.values()),
        COUNTS_FIELD: counts,
        MESSAGES_FIELD: messages,
        QUESTION_TOTAL_FIELD: sum(c[COUNT_FIELD] for c in clusters),
        QUESTIONS_FIELD: [
            {
                COUNT_FIELD: c[COUNT_FIELD],
                VERBATIM_FIELD: c[VERBATIM_FIELD],
                REWORDED_FIELD: c[REWORDED_FIELD],
                UNANSWERED_FIELD: c[UNANSWERED_FIELD],
                KINDS_FIELD: c[KINDS_FIELD],
                claude_code_protocol.TEXT: excerpt(c[claude_code_protocol.TEXT], MESSAGE_TEXT),
                FIRST_FIELD: c[FIRST_FIELD],
                LAST_FIELD: c[LAST_FIELD],
                VARIANTS_FIELD: [(n, excerpt(text, VARIANT_TEXT)) for n, text in c[VARIANTS_FIELD]],
                ASKS_FIELD: [
                    {
                        TS_FIELD: m[TS_FIELD],
                        claude_code_protocol.ORIGIN_KIND: m[claude_code_protocol.ORIGIN_KIND],
                        claude_code_protocol.UUID: m[claude_code_protocol.UUID],
                    }
                    for m in c[MEMBERS_FIELD]
                ],
            }
            for c in clusters
            if c[COUNT_FIELD] > ONE_ASK
        ],
        STREAKS_FIELD: [
            [
                {
                    TS_FIELD: first_ask(asks)[TS_FIELD],
                    claude_code_protocol.UUID: first_ask(asks)[claude_code_protocol.UUID],
                    ASKS_FIELD: [excerpt(a[claude_code_protocol.TEXT], VARIANT_TEXT) for a in asks],
                }
                for asks in streak
            ]
            for streak in ask_streaks(cache, questions)
        ],
    }


def render_page(data: dict[str, Any]) -> str:
    payload = json.dumps(data, ensure_ascii=False, indent=JSON_INDENT)
    for character, escaped in PAYLOAD_ESCAPES:
        payload = payload.replace(character, escaped)
    title = html.escape(PAGE_TITLE.format(session=data[SESSION_FIELD][:TITLE_ID_WIDTH]))
    return PAGE_TEMPLATE.replace(TITLE_SLOT, title, ONE_REPLACEMENT).replace(DATA_SLOT, payload, ONE_REPLACEMENT)


NO_SESSION = "no session id: pass --session or run inside Claude Code ($CLAUDE_CODE_SESSION_ID)"
CACHE_IN_WORKTREE = (
    "cache root {root} is inside the git worktree {worktree}: an audit cache written there gets committed and "
    "invalidates every gate step whose inputs cover it; pass a --cache-root outside every worktree"
)


def resolve(options: argparse.Namespace, audit: Audit) -> tuple[str, str | None, Cache]:
    session = options.session or audit.environ.get(claude_code_protocol.SESSION_ENV)
    if not session:
        raise Refused(NO_SESSION)
    named = getattr(options, "transcript", None)
    transcript = os.path.normpath(named) if named else find_transcript(audit, session)
    root = audit.files.real_path(options.cache_root) if options.cache_root else audit.cache_root
    worktree = enclosing_worktree(root, audit.files)
    if worktree is not None:
        raise Refused(CACHE_IN_WORKTREE.format(root=root, worktree=worktree))
    cache = Cache(os.path.join(root, session), audit)
    recorded = cache.state().get(TRANSCRIPT_FIELD) if transcript is None and cache.exists() else None
    if recorded:
        transcript = audit.resolve(recorded)
    return session, transcript, cache


SESSION_LINE = "Session: {session}"
CACHE_LINE = "Cache:   {folder}  ({source})"
NAMED_ROOT = "--cache-root"
DEFAULT_ROOT = "the account's session-audit folder"
SYNC_MISSING = (
    "TRANSCRIPT MISSING: {path}. NOT zero messages: nothing could be read. The cache holds {count} previously "
    "cataloged messages."
)
FIRST_RUN = "FIRST RUN"
INCREMENTAL = "INCREMENTAL"
BAD_JSON = "WARNING: {count} complete line(s) failed to parse and were skipped"
CATALOG_LINE = "Catalog: {count} messages, {open} not closed (unexamined + open). Run reconcile before trusting it."


def cmd_sync(options: argparse.Namespace, audit: Audit) -> tuple[int, list[str]]:
    session, transcript, cache = resolve(options, audit)
    lines = [
        SESSION_LINE.format(session=session),
        CACHE_LINE.format(folder=cache.dir, source=NAMED_ROOT if options.cache_root else DEFAULT_ROOT),
    ]
    if transcript is None or not audit.files.is_file(transcript):
        return cli_paths.USAGE_EXIT, [*lines, SYNC_MISSING.format(path=transcript, count=len(cache.messages()))]
    first = not cache.exists()
    result = sync(transcript, cache, rescan=options.rescan)
    lines += chain_scan_lines(result)
    lines += refreshed_lines(cache.verdicts(), result[REFRESHED_FIELD])
    lines.append(FIRST_RUN if first else INCREMENTAL)
    if result[BAD_JSON_FIELD]:
        lines.append(BAD_JSON.format(count=result[BAD_JSON_FIELD]))
    lines += new_row_lines(result[NEW_FIELD], result[RESIDUE_FIELD])
    publish_open_findings(cache)
    lines.append(CATALOG_LINE.format(count=len(cache.messages()), open=len(open_messages(cache))))
    return exit_codes.SUCCEEDED, lines


CHAIN_HEAD = "Chain ({count} {noun}):"
ONE_TRANSCRIPT = "transcript"
TRANSCRIPTS = "transcripts"
SCAN_ROW = "  {path}: bytes {begin} -> {end} of {size}"
CUT_AT = ", cut at the fork point {limit}"
REWOUND = "   REWIND: {reason}, rescanned from 0 (existing ids kept)"
MISSING_ROW = "  MISSING: {path}"
CHAIN_BROKEN = (
    "CHAIN BROKEN: this transcript continues one containing uuid {uuid}, and no transcript in the project directory "
    "holds it. Asks from before that fork are NOT cataloged."
)


def chain_scan_lines(result: dict[str, Any]) -> list[str]:
    count = len(result[CHAIN_FIELD])
    lines = [CHAIN_HEAD.format(count=count, noun=TRANSCRIPTS if count > ONE_LINK else ONE_TRANSCRIPT)]
    lines += [
        trailed(
            SCAN_ROW.format(path=scan[PATH_FIELD], begin=scan[FROM_FIELD], end=scan[TO_FIELD], size=scan[SIZE_FIELD]),
            CUT_AT.format(limit=scan[LIMIT_FIELD]) if scan[LIMIT_FIELD] is not None else None,
            REWOUND.format(reason=scan[REWIND_FIELD]) if scan[REWIND_FIELD] else None,
        )
        for scan in result[SCANNED_FIELD]
    ]
    lines += [MISSING_ROW.format(path=path) for path in result[MISSING_FIELD]]
    if result[UNRESOLVED_PARENT_FIELD]:
        lines.append(CHAIN_BROKEN.format(uuid=result[UNRESOLVED_PARENT_FIELD]))
    return lines


REFRESHED_HEAD = "Refreshed {count} cataloged message(s) from the current classify (ids and verdicts kept):"
REFRESHED_ROW = "  ~ {id} [{status}]: '{old}' -> '{new}'"
JUDGED_ON_OLD = "  CLOSED VERDICT WAS JUDGED ON THE OLD TEXT - re-examine"
REFRESHED_TEXT = 80


def refreshed_lines(verdicts: dict[str, dict[str, Any]], refreshed: list[dict[str, Any]]) -> list[str]:
    if not refreshed:
        return []
    lines = [REFRESHED_HEAD.format(count=len(refreshed))]
    for change in refreshed:
        status = verdicts.get(change[claude_code_protocol.BLOCK_ID], {}).get(STATUS_FIELD, UNEXAMINED)
        warning = JUDGED_ON_OLD if (status in CLOSED and change[OLD_FIELD] != change[NEW_FIELD]) else None
        row = REFRESHED_ROW.format(
            id=short_id(change[claude_code_protocol.BLOCK_ID]),
            status=status,
            old=excerpt(change[OLD_FIELD], REFRESHED_TEXT),
            new=excerpt(change[NEW_FIELD], REFRESHED_TEXT),
        )
        lines.append(trailed(row, warning))
    return lines


NEW_MESSAGES = "New operator messages: {count}  {channels}"
CHANNEL_SEPARATOR = "  "
NEW_ROW = "  + {id} seq {seq} {ts} [{channel}]: {text}"
NEW_RESIDUE = "New unclassified prose user records (not cataloged; read each for a missed instruction): {count}"
RESIDUE_ROW = "  ? line {line} {ts}: {text}"


def new_row_lines(new: list[Message], residue: list[dict[str, Any]]) -> list[str]:
    by_channel = collections.Counter(m[CHANNEL_FIELD] for m in new)
    channels = CHANNEL_SEPARATOR.join(STATUS_COUNT.format(status=k, count=v) for k, v in sorted(by_channel.items()))
    lines = [NEW_MESSAGES.format(count=len(new), channels=channels)]
    lines += [
        NEW_ROW.format(
            id=short_id(m[claude_code_protocol.BLOCK_ID]),
            seq=m[SEQ_FIELD],
            ts=m[TS_FIELD],
            channel=m[CHANNEL_FIELD],
            text=excerpt(m[claude_code_protocol.TEXT], NEW_TEXT),
        )
        for m in new
    ]
    if residue:
        lines.append(NEW_RESIDUE.format(count=len(residue)))
        lines += [
            RESIDUE_ROW.format(
                line=r[LINE_FIELD], ts=r[TS_FIELD], text=excerpt(r[claude_code_protocol.TEXT], RESIDUE_TEXT)
            )
            for r in residue
        ]
    return lines


PENDING_HEAD = "{count} message(s) to examine (unexamined first, then open):"
PENDING_ROW = "[{status}] {id} seq {seq} {ts} [{channel}]"
WITH_IMAGE = " +image"
PENDING_TEXT = "    {text}"
LAST_EVIDENCE = "    last evidence: {evidence}"


def examined(row: tuple[Any, str]) -> bool:
    _, status = row
    return status != UNEXAMINED


def cmd_pending(options: argparse.Namespace, audit: Audit) -> tuple[int, list[str]]:
    _, _, cache = resolve(options, audit)
    rows = open_messages(cache)
    verdicts = cache.verdicts()
    lines = [PENDING_HEAD.format(count=len(rows))]
    rows.sort(key=examined)
    for m, status in rows:
        row = PENDING_ROW.format(
            status=status,
            id=short_id(m[claude_code_protocol.BLOCK_ID]),
            seq=m[SEQ_FIELD],
            ts=m[TS_FIELD],
            channel=m[CHANNEL_FIELD],
        )
        lines.append(trailed(row, WITH_IMAGE if m[HAS_IMAGE_FIELD] else None))
        lines.append(
            PENDING_TEXT.format(
                text=m[claude_code_protocol.TEXT]
                if options.full
                else excerpt(m[claude_code_protocol.TEXT], PENDING_TEXT_WIDTH)
            )
        )
        if m[claude_code_protocol.BLOCK_ID] in verdicts:
            lines.append(
                LAST_EVIDENCE.format(
                    evidence=excerpt(verdicts[m[claude_code_protocol.BLOCK_ID]][EVIDENCE_FIELD], LAST_EVIDENCE_WIDTH)
                )
            )
    return exit_codes.SUCCEEDED, lines


def first_replies(cache: Cache, messages: list[Message]) -> dict[str, tuple[Any, str, bool] | None]:
    starts: dict[str, list[int]] = {}
    for m in cache.messages():
        if m.get(FILE_FIELD):
            starts.setdefault(portable(m[FILE_FIELD]), []).append(m[START_FIELD])
    found: dict[str, tuple[Any, str, bool] | None] = {}
    for m in messages:
        recorded = m.get(FILE_FIELD)
        path = cache.audit.resolve(recorded) if recorded else None
        later = sorted(s for s in starts.get(portable(recorded), []) if s > m[START_FIELD]) if recorded else []
        next_start = next(iter(later), None)
        found[m[claude_code_protocol.BLOCK_ID]] = (
            first_reply(path, m[END_FIELD], next_start, cache.files)
            if path is not None and cache.files.is_file(path)
            else None
        )
    return found


def first_reply(path: str, end: int, next_start: int | None, files: ByteLines) -> tuple[Any, str, bool] | None:
    offset = end
    for raw in files.byte_lines_from(path, end):
        position = offset
        offset += len(raw)
        record = json_object(raw)
        if record is None or record.get(claude_code_protocol.TYPE) != claude_code_protocol.ASSISTANT:
            continue
        text = assistant_text(record)
        if text:
            return record.get(claude_code_protocol.UUID), text, next_start is not None and position >= next_start
    return None


def assistant_text(record: Record) -> str | None:
    content = (record.get(claude_code_protocol.MESSAGE) or {}).get(claude_code_protocol.CONTENT)
    said = " ".join(text_blocks(content)).strip()
    return said if said else None


REPLIES_HEAD = "{count} message(s), each with the first assistant text after it (the uuid `answered` cites):"
NO_REPLY = "  {id} seq {seq} -> NO TEXT REPLY IN THE TRANSCRIPT"
REPLY_ROW = "  {id} seq {seq} -> {uuid} | {text}"
AFTER_NEXT_ROW = "  {id} seq {seq} -> {uuid} [AFTER THE NEXT OPERATOR MESSAGE] | {text}"
REPLY_TEXT = 200


def cmd_replies(options: argparse.Namespace, audit: Audit) -> tuple[int, list[str]]:
    _, _, cache = resolve(options, audit)
    rows = sorted(cache.messages(), key=lambda m: m[SEQ_FIELD]) if options.all else [m for m, _ in open_messages(cache)]
    replies = first_replies(cache, rows)
    lines = [REPLIES_HEAD.format(count=len(rows))]
    for m in rows:
        reply = replies[m[claude_code_protocol.BLOCK_ID]]
        if reply is None:
            lines.append(NO_REPLY.format(id=short_id(m[claude_code_protocol.BLOCK_ID]), seq=m[SEQ_FIELD]))
            continue
        uuid, text, after_next = reply
        row = AFTER_NEXT_ROW if after_next else REPLY_ROW
        lines.append(
            row.format(
                id=short_id(m[claude_code_protocol.BLOCK_ID]),
                seq=m[SEQ_FIELD],
                uuid=uuid,
                text=excerpt(text, REPLY_TEXT),
            )
        )
    return exit_codes.SUCCEEDED, lines


def cmd_context(options: argparse.Namespace, audit: Audit) -> tuple[int, list[str]]:
    _, _, cache = resolve(options, audit)
    return exit_codes.SUCCEEDED, context(
        cache, options.id, options.max_chars, through=options.through, count=options.messages, find=options.find
    )


REJECTED = "REJECTED: {problem}"
RECORDED = "recorded {status} for {id}"
PAGE_STALE_RECORDED = (
    "PAGE STALE: {url} no longer shows this verdict; run page, then republish that file to that url before handing off"
)


def cmd_record(options: argparse.Namespace, audit: Audit) -> tuple[int, list[str]]:
    _, _, cache = resolve(options, audit)
    evidence = audit.files.read_text(options.evidence_file).strip() if options.evidence_file else options.evidence
    problem = record_verdict(cache, options.id, options.status, evidence)
    if problem:
        return exit_codes.FAILED, [REJECTED.format(problem=problem)]
    lines = [RECORDED.format(status=options.status, id=options.id)]
    publish_open_findings(cache)
    url = cache.state().get(PAGE_URL_FIELD)
    if url:
        lines.append(PAGE_STALE_RECORDED.format(url=url))
    return exit_codes.SUCCEEDED, lines


RESIDUE_HEAD = "{count} unclassified prose user record(s); read each for a missed instruction:"
RESIDUE_LISTED = "  ? {name} line {line} {ts}: {text}"
UNNAMED_FILE = "(no file)"


def cmd_residue(options: argparse.Namespace, audit: Audit) -> tuple[int, list[str]]:
    _, _, cache = resolve(options, audit)
    rows = sorted(cache.read_jsonl(cache.residue_path), key=position_key(cache.state()))
    lines = [RESIDUE_HEAD.format(count=len(rows))]
    lines += [
        RESIDUE_LISTED.format(
            name=os.path.basename(audit.resolve(r[FILE_FIELD])) if r.get(FILE_FIELD) else UNNAMED_FILE,
            line=r[LINE_FIELD],
            ts=r[TS_FIELD],
            text=excerpt(r[claude_code_protocol.TEXT], LISTED_TEXT),
        )
        for r in rows
    ]
    return exit_codes.SUCCEEDED, lines


def cmd_report(options: argparse.Namespace, audit: Audit) -> tuple[int, list[str]]:
    _, _, cache = resolve(options, audit)
    publish_open_findings(cache)
    return report(cache)


def cmd_reconcile(options: argparse.Namespace, audit: Audit) -> tuple[int, list[str]]:
    _, _, cache = resolve(options, audit)
    return reconcile(cache)


QUESTIONS_HEAD = (
    "Questions to the operator up to the synced offsets: {total} asked ({kinds}), {distinct} distinct, {repeated} "
    "asked more than once, adding {repeats} repeat asks"
)
REFUSED_ASKS = "; {count} closing ask(s) the Stop hook refused, so the turn went on"
KIND_COUNT = "{kind} {count}"
CLUSTER_HEAD = (
    "ASKED {count}x ({verbatim} verbatim, {reworded} reworded; {kinds}) first {first} last {last}, {unanswered} with "
    "no operator message since the previous ask"
)
CLUSTER_REFUSED = ", {count} refused by the Stop hook"
CLUSTER_TEXT = "    {text}"
REWORDED = "    reworded x{count}: {text}"
UUIDS = "    uuids: {uuids}"
UNKNOWN_UUID = "?"
STREAKS_HEAD = (
    "Stops that asked again with no operator message between: {repeats} repeat stop(s) in {streaks} streak(s)"
)
STREAK_HEAD = "STREAK of {count} stops from {first} to {last}"
STREAK_ROW = "    {ts} {uuid}: {texts}"
ASK_SEPARATOR = " / "
WORD_SEPARATOR = " "


def cmd_questions(options: argparse.Namespace, audit: Audit) -> tuple[int, list[str]]:
    _, _, cache = resolve(options, audit)
    questions = agent_questions(cache.state(), audit)
    clusters = question_clusters(cache, questions)
    repeated = [c for c in clusters if c[COUNT_FIELD] > ONE_ASK]
    refused = sum(c[REFUSED_FIELD] for c in clusters)
    kinds = {kind: sum(c[KINDS_FIELD][kind] for c in clusters) for kind in QUESTION_KINDS}
    head = QUESTIONS_HEAD.format(
        total=sum(c[COUNT_FIELD] for c in clusters),
        kinds=LIST_SEPARATOR.join(KIND_COUNT.format(kind=kind, count=n) for kind, n in kinds.items()),
        distinct=len(clusters),
        repeated=len(repeated),
        repeats=sum(c[COUNT_FIELD] - ONE_ASK for c in repeated),
    )
    lines = [trailed(head, REFUSED_ASKS.format(count=refused) if refused else None)]
    for c in clusters if options.all else repeated:
        cluster = CLUSTER_HEAD.format(
            count=c[COUNT_FIELD],
            verbatim=c[VERBATIM_FIELD],
            reworded=c[REWORDED_FIELD],
            kinds=LIST_SEPARATOR.join(KIND_COUNT.format(kind=kind, count=n) for kind, n in c[KINDS_FIELD].items()),
            first=c[FIRST_FIELD],
            last=c[LAST_FIELD],
            unanswered=c[UNANSWERED_FIELD],
        )
        lines.append(trailed(cluster, CLUSTER_REFUSED.format(count=c[REFUSED_FIELD]) if c[REFUSED_FIELD] else None))
        lines.append(CLUSTER_TEXT.format(text=excerpt(c[claude_code_protocol.TEXT], CLUSTER_WIDTH)))
        lines += [REWORDED.format(count=count, text=excerpt(text, REWORDED_TEXT)) for count, text in c[VARIANTS_FIELD]]
        lines.append(
            UUIDS.format(
                uuids=WORD_SEPARATOR.join(
                    (m[claude_code_protocol.UUID] or UNKNOWN_UUID)[: safe_names.SHORT_ID_LENGTH]
                    for m in c[MEMBERS_FIELD]
                )
            )
        )
    streaks = ask_streaks(cache, questions)
    lines.append(STREAKS_HEAD.format(repeats=sum(len(s) - ONE_ASK for s in streaks), streaks=len(streaks)))
    for streak in streaks:
        lines.append(
            STREAK_HEAD.format(
                count=len(streak),
                first=first_ask(first_ask(streak))[TS_FIELD],
                last=first_ask(last_stop(streak))[TS_FIELD],
            )
        )
        lines += [
            STREAK_ROW.format(
                ts=first_ask(asks)[TS_FIELD],
                uuid=(first_ask(asks)[claude_code_protocol.UUID] or UNKNOWN_UUID)[: safe_names.SHORT_ID_LENGTH],
                texts=ASK_SEPARATOR.join(excerpt(a[claude_code_protocol.TEXT], STREAK_TEXT) for a in asks),
            )
            for asks in streak
        ]
    return exit_codes.SUCCEEDED, lines


RECORDED_URL = "recorded page url {url}"
UNEXAMINED_LEFT = "{count} message(s) have no verdict (`pending` lists them)"
NOT_RECONCILED = "reconcile has not matched at the current sync"
PAGE_NOT_WRITTEN = "PAGE NOT WRITTEN: the page reports a finished audit, and {missing}"
PAGE_LINE = "PAGE: {path}"
PUBLISHED_BEFORE = "Published before at {url}: republish this file to that url"
NOT_PUBLISHED = "Not published yet: publish this file, then record its url with page --record-url URL"


def cmd_page(options: argparse.Namespace, audit: Audit) -> tuple[int, list[str]]:
    _, _, cache = resolve(options, audit)
    state = cache.state()
    if options.record_url:
        state[PAGE_URL_FIELD] = options.record_url
        cache.write_state(state)
        return exit_codes.SUCCEEDED, [RECORDED_URL.format(url=options.record_url)]
    unexamined = [m for m, status in open_messages(cache) if status == UNEXAMINED]
    missing = [UNEXAMINED_LEFT.format(count=len(unexamined))] if unexamined else []
    if not reconciled_now(state):
        missing.append(NOT_RECONCILED)
    if missing:
        return exit_codes.FAILED, [PAGE_NOT_WRITTEN.format(missing=PROBLEM_SEPARATOR.join(missing))]
    out = options.out or os.path.join(cache.dir, PAGE_FILE)
    atomic_write.write(out, render_page(page_data(cache)).encode(text_lines.UTF8), audit.files)
    lines = [PAGE_LINE.format(path=out)]
    lines.append(PUBLISHED_BEFORE.format(url=state[PAGE_URL_FIELD]) if state.get(PAGE_URL_FIELD) else NOT_PUBLISHED)
    return exit_codes.SUCCEEDED, lines


MISMATCH_HEAD = "=== {name}"
SWEEP_LINE = "SWEEP: {matched} of {count} transcripts reconcile, {messages} messages cataloged"


def sweep(project_dir: str, audit: Audit) -> tuple[int, list[str]]:
    transcripts = transcripts_in(project_dir, audit.files)
    scratch = audit.scratch()
    try:
        mismatched, messages = sweep_into(scratch, transcripts, audit)
    finally:
        audit.files.remove_tree(scratch)
    lines: list[str] = []
    for name, output in mismatched:
        lines += [MISMATCH_HEAD.format(name=name), *output]
    lines.append(
        SWEEP_LINE.format(matched=len(transcripts) - len(mismatched), count=len(transcripts), messages=messages)
    )
    return (exit_codes.FAILED if mismatched or not transcripts else exit_codes.SUCCEEDED), lines


def sweep_into(scratch: str, transcripts: list[str], audit: Audit) -> tuple[list[tuple[str, list[str]]], int]:
    mismatched: list[tuple[str, list[str]]] = []
    messages = NO_LINES
    for path in transcripts:
        cache = Cache(os.path.join(scratch, path_parts.stem(path)), audit)
        sync(path, cache)
        code, lines = reconcile(cache)
        messages += len(cache.messages())
        if code != exit_codes.SUCCEEDED:
            mismatched.append((os.path.basename(path), lines))
    return mismatched, messages


NO_PROJECT_DIR = "no transcript to locate the project directory from; pass --project-dir"


def cmd_sweep(options: argparse.Namespace, audit: Audit) -> tuple[int, list[str]]:
    if options.project_dir:
        return sweep(options.project_dir, audit)
    _, transcript, _ = resolve(options, audit)
    if transcript is None or not audit.files.is_file(transcript):
        return cli_paths.USAGE_EXIT, [NO_PROJECT_DIR]
    return sweep(parent_of(transcript), audit)


SYNC_COMMAND = "sync"
PENDING_COMMAND = "pending"
REPLIES_COMMAND = "replies"
CONTEXT_COMMAND = "context"
RESIDUE_COMMAND = "residue"
REPORT_COMMAND = "report"
RECONCILE_COMMAND = "reconcile"
QUESTIONS_COMMAND = "questions"
PAGE_COMMAND = "page"
SWEEP_COMMAND = "sweep"
RESCAN_FLAG = "--rescan"
FULL_FLAG = "--full"
ALL_FLAG = "--all"
ID_ARGUMENT = "id"
MAX_CHARS_FLAG = "--max-chars"
FIND_FLAG = "--find"
THROUGH_FLAG = "--through"
MESSAGES_FLAG = "--messages"
EVIDENCE_FILE_FLAG = "--evidence-file"
OUT_FLAG = "--out"
RECORD_URL_FLAG = "--record-url"
PROJECT_DIR_FLAG = "--project-dir"
DEFAULT_MAX_CHARS = 8000

type Command = Callable[[argparse.Namespace, Audit], tuple[int, list[str]]]

COMMANDS: dict[str, Command] = {
    SYNC_COMMAND: cmd_sync,
    PENDING_COMMAND: cmd_pending,
    REPLIES_COMMAND: cmd_replies,
    CONTEXT_COMMAND: cmd_context,
    RECORD_COMMAND: cmd_record,
    RESIDUE_COMMAND: cmd_residue,
    REPORT_COMMAND: cmd_report,
    RECONCILE_COMMAND: cmd_reconcile,
    SWEEP_COMMAND: cmd_sweep,
    QUESTIONS_COMMAND: cmd_questions,
    PAGE_COMMAND: cmd_page,
}


def parser() -> argparse.ArgumentParser:
    top = argparse.ArgumentParser()
    sub = top.add_subparsers(dest=argparse_words.COMMAND_DEST, required=True)

    def common(p: argparse.ArgumentParser, transcript: bool = False) -> None:
        p.add_argument(SESSION)
        p.add_argument(CACHE_ROOT)
        if transcript:
            p.add_argument(TRANSCRIPT)

    sync_parser = sub.add_parser(SYNC_COMMAND)
    common(sync_parser, transcript=True)
    sync_parser.add_argument(RESCAN_FLAG, action=argparse_words.STORE_TRUE)
    pending = sub.add_parser(PENDING_COMMAND)
    common(pending)
    pending.add_argument(FULL_FLAG, action=argparse_words.STORE_TRUE)
    replies_parser = sub.add_parser(REPLIES_COMMAND)
    common(replies_parser)
    replies_parser.add_argument(ALL_FLAG, action=argparse_words.STORE_TRUE)
    ctx = sub.add_parser(CONTEXT_COMMAND)
    common(ctx)
    ctx.add_argument(ID_ARGUMENT)
    ctx.add_argument(MAX_CHARS_FLAG, type=int, default=DEFAULT_MAX_CHARS)
    ctx.add_argument(FIND_FLAG)
    window = ctx.add_mutually_exclusive_group()
    window.add_argument(THROUGH_FLAG)
    window.add_argument(MESSAGES_FLAG, type=int, default=ONE_MESSAGE)
    rec = sub.add_parser(RECORD_COMMAND)
    common(rec)
    rec.add_argument(ID_ARGUMENT)
    rec.add_argument(STATUS_FLAG, required=True)
    evidence_source = rec.add_mutually_exclusive_group(required=True)
    evidence_source.add_argument(EVIDENCE_FLAG)
    evidence_source.add_argument(EVIDENCE_FILE_FLAG)
    common(sub.add_parser(RESIDUE_COMMAND))
    common(sub.add_parser(REPORT_COMMAND))
    common(sub.add_parser(RECONCILE_COMMAND))
    questions_parser = sub.add_parser(QUESTIONS_COMMAND)
    common(questions_parser)
    questions_parser.add_argument(ALL_FLAG, action=argparse_words.STORE_TRUE)
    page_parser = sub.add_parser(PAGE_COMMAND)
    common(page_parser)
    page_parser.add_argument(OUT_FLAG)
    page_parser.add_argument(RECORD_URL_FLAG)
    sweep_parser = sub.add_parser(SWEEP_COMMAND)
    common(sweep_parser)
    sweep_parser.add_argument(PROJECT_DIR_FLAG)
    return top


def run(options: argparse.Namespace, audit: Audit) -> Outcome:
    try:
        code, lines = COMMANDS[options.command](options, audit)
    except Refused as refusal:
        return Outcome(exit_codes.FAILED, [], str(refusal))
    return Outcome(code, lines)
