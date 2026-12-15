import argparse
import html
import json
import os
import re
import uuid
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from harness import ports
from harness.hooks import (
    declaration,
    goal_pin,
    peer_message_check,
    session_name_check,
    stop_feedback,
    stop_tokens,
)
from harness.hooks.stop_tokens import STOP_HOOK_MARK
from harness.ports import ErrorRecorder
from harness.shared import (
    argparse_words,
    claude_code_protocol,
    claude_temp,
    env_names,
    json_fields,
    messages,
    os_names,
    plain_words,
    process_liveness,
    safe_names,
    session_home,
    text_lines,
    utc_marks,
    workspace_names,
)
from harness.shared.safe_names import safe_name

ONE_EVENT = 1
NO_SECONDS = 0
LOCAL_FIRST = 0
REMOTE_AFTER = 1
TABLE_HEADING = "<th>{}</th>"
SLOT_GROUP = 1

type Record = dict[str, Any]
type Signatures = list[tuple[str, str]]
type Verdict = tuple[str, str, str | None]
type Session = dict[str, Any]

SKILL = "hook-status"
HOOK_TABLE_FILE = "hooks.json"
PAGE_FILE = "page.html"
DIAGRAM_FOLDER = "diagrams"

GOAL_LINE = "GOAL: line"
UNREADABLE = "unreadable"
MID_TURN_MESSAGE = "operator message (mid-turn)"
OPERATOR_MESSAGE = "operator message"
PEER_MESSAGE = "peer message"
TASK_NOTIFICATION = "task notification"
STOP_BLOCKED = "stop blocked"
DENIED = "denied"
REJECTED = "operator rejected a tool call"
TOOL_RESULT_EVENT = "tool result"
TOOL_CALL_EVENT = "tool call"
ASSISTANT_TEXT_EVENT = "assistant text"
HOOK_TIMED_OUT = "hook timed out: {hook}"
STOP_GATE_HOOK = "stop hook"
A_PEER = "a peer"
USER_REJECTED = "user-rejected"

TAIL_BYTES = 3 * 1024 * 1024
HOOK_TIMEOUT_SECONDS = 600
DENIES_KEPT = 5
LINE_LIMIT = 220
ASSISTANT_LIMIT = 160
ITEM_LIMIT = 140
GOAL_LIMIT = 120
CARD_ITEMS = 6
ELLIPSIS = "..."
LINE_END = b"\n"
PID_DOMAIN_SEPARATOR = ":"
UNKNOWN_MACHINE = "unknown"
UNKNOWN_DOMAIN = "?"
HTTPS = "https://"

TURN_END_SUBTYPE = "turn_duration"
STOP_SUMMARY_SUBTYPE = "stop_hook_summary"
HOOK_CANCELLED = "hook_cancelled"
TOOL_DENIAL_KIND = "toolDenialKind"
TIMED_OUT = "timedOut"
HOOK_ERRORS = "hookErrors"
HOOK_COUNT = "hookCount"
GOAL_REASON = "reason"
RE_HOOK_DENY = re.compile(
    r"^\s*"
    + claude_code_protocol.PRE_TOOL_USE
    + claude_code_protocol.EVENT_SEPARATOR
    + r"(?P<tool>\w+)"
    + re.escape(claude_code_protocol.HOOK_ERROR)
    + r"\s*(?P<reason>.*)$",
    re.DOTALL,
)
RE_DECISION_LINE = re.compile(r"^(?P<at>\S+)\t(?P<session>\S+)\t(?P<signal>\S+)")
MERMAID_VERSION = "10.9.1"
MERMAID_SCRIPT = f"https://cdnjs.cloudflare.com/ajax/libs/mermaid/{MERMAID_VERSION}/mermaid.min.js"

CRITICAL = "critical"
SERIOUS = "serious"
WARNING = "warning"
INFO = "info"
GOOD = "good"
UNKNOWN = "unknown"
SEVERITY_ORDER = (CRITICAL, SERIOUS, WARNING, INFO, GOOD, UNKNOWN)

EJECTED_LABEL = "ejected by the quarantine"
PROCESS_GONE_LABEL = "process gone"
PROCESS_GONE_DETAIL = "the registry entry's process is not running; the entry is stale"
WAITING_LABEL = "waiting on the operator"
WAITS_FOR = "the registry says it waits for: {waiting}"
OPEN_CALL = "; the call is {tool}, open for {age}"
PEER_IDLE_LABEL = "idle; a message from {peer} waits for its turn"
MESSAGE_IDLE_LABEL = "idle; {event} waits for its turn"
EARNED_STOP = "earned stop"
GOAL_ENDED_LABEL = "turn ended over /goal ({signal})"
GOAL_ENDED_DETAIL = "the Stop hook ended an earned wait with continue:false; /goal is not met yet"
NO_DECISION = "no decision logged on this machine"
IDLE_LABEL = "idle after an earned stop ({signal})"
PEER_OWED_LABEL = "a reply to {peer} is owed (peer-message gate)"
PEER_QUIET_DETAIL = "the peer-message gate holds no tool for it"
DENIED_PREFIX = "denied by"
DENIED_LABEL = DENIED_PREFIX + " {gate}"
A_PRETOOLUSE_HOOK = "a PreToolUse hook"
DENIED_DETAIL = "{tool}: {reason}"
GOAL_HELD_LABEL = "held by /goal (condition not met)"
BLOCKED_PREFIX = "blocked by the Stop hook"
BLOCKED_LABEL = BLOCKED_PREFIX + " ({signal})"
BLOCK_SIGNAL = "block"
GATING_LABEL = "gating {repo}"
GATING_DETAIL = "step {step} for {age}"
BETWEEN_STEPS = "(between steps)"
SLOW_CALL_LABEL = "in a {tool} call for {age}"
SLOW_CALL_DETAIL = f"past the {HOOK_TIMEOUT_SECONDS} s hook budget: the tool is running, or a permission prompt is open"
CALL_LABEL = "in a {tool} call"
CALL_DETAIL = "open for {age}; the PreToolUse gates judge it first"
PEER_NEWEST_LABEL = "a message from {peer} is newest"
OPERATOR_NEWEST_LABEL = "operator message is newest"
OPERATOR_NEWEST_DETAIL = "the turn has not produced text or a tool call since"
WORKING_LABEL = "working ({event})"
NO_RECORDS_LABEL = "no transcript records read"
NO_RECORDS_DETAIL = "the transcript is missing or its tail holds no message records"
NO_RECORDS = (UNKNOWN, NO_RECORDS_LABEL, NO_RECORDS_DETAIL)

AGE_UNKNOWN = "unknown"
AGE_SECONDS = "{} s"
AGE_MINUTES = "{} min"
AGE_HOURS = "{} h {} min"
AGE_DAYS = "{} d"
MINUTE = 60
HOUR = 3600
DAY = 86400

LAST_RECORD_AT = "lastRecordAt"
LAST_ASSISTANT = "lastAssistant"
LAST_EVENT = "lastEvent"
LAST_EVENT_AT = "lastEventAt"
IN_FLIGHT = "inFlight"
DENIES = "denies"
STOP_FEEDBACK = "stopFeedback"
STOP_SUMMARY = "stopSummary"
GOAL = "goal"
HOOK_TIMEOUTS = "hookTimeouts"
HOOK_CANCELS = "hookCancels"
LAST_OPERATOR_AT = "lastOperatorAt"
LAST_PEER = "lastPeer"
LAST_ASSISTANT_TEXT = "lastAssistantText"
RECORDS = "records"
TURN_ENDED_AT = "turnEndedAt"
AT = "at"
REASON = "reason"
HOOK = "hook"
HOOKS = "hooks"
TEXT = "text"
SOURCE = "source"
KIND = "kind"
TOOL = "tool"
ID = "id"
SINCE = "since"
AGE = "age"
GATE = "gate"

REGISTRY_STATUS = "status"
REGISTRY_WAITING_FOR = "waitingFor"
REGISTRY_CWD = "cwd"
REGISTRY_KIND = "kind"
REGISTRY_STARTED_AT = "startedAt"
REGISTRY_STATUS_UPDATED_AT = "statusUpdatedAt"

NAME = "name"
SESSION_ID = "sessionId"
SHORT = "shortId"
PID = "pid"
LOCAL = "local"
ALIVE = "alive"
MACHINE = "machine"
STATUS = "status"
WAITING_FOR = "waitingFor"
CWD = "cwd"
STARTED_AT = "startedAt"
UPDATED_AT = "updatedAt"
TRANSCRIPT = "transcript"
TAIL = "tail"
LAST_STOP = "lastStop"
SIGNAL = "signal"
BLOCKS_THIS_TURN = "blocksThisTurn"
PENDING_ASKS = "pendingAsks"
WORK_PRODUCT = "workProduct"
PARKING_LOT = "parkingLot"
QUARANTINED = "quarantined"
GATE_RUNNING = "gateRunning"
STUCK = "stuck"
SEVERITY = "severity"
LABEL = "label"
DETAIL = "detail"
LAST_ACTIVITY = "lastActivity"

STATE_BLOCKS = "blocks"
STATE_ASKS = "asks"

WORK_PATH = "path"
ITEMS = "items"
OPEN = "open"
DONE = "done"
ACCEPTANCE = "acceptance"
REPO = "repo"
ITEM = "item"
PENDING = "pending"
REPOS = "repos"

QUARANTINE_SESSION = "session_id"
QUARANTINE_WHY = "why"

SLOT_DIRECTORY = "directory"
HELD = "held"
NOTE = "note"
HOLDER = "holder"
STALE = "stale"
SLOT_FREE = "free"
SLOT_NO_LOCK = "free (no lock file yet)"
SLOT_HELD = "held, or unreadable by this account (which the cadence hook counts as held)"
SLOT_UNREADABLE = "unreadable: {error}"

VERDICT = "verdict"
COMPLETED_AT = "completedAt"
RECORD_SESSION = "session"
CHECKOUT = "checkout"
NOT_PASSED = "notPassed"
STEPS = "steps"
STEP_NAME = "name"
CURRENT_STEP_STARTED_AT = "currentStepStartedAt"
PROGRESS = "progress"
PROCESS_ALIVE = "processAlive"
CURRENT = "current"
FINISHED = "finished"
RUNNING = "RUNNING"
NEVER_GATED = "NEVER-GATED"
UNREADABLE_RECORD = "UNREADABLE"
PASSED_STEPS = ("PASS", "CARRIED")
NOT_PASSED_ROW = "{name}: {verdict}"

GENERATED_AT = "generatedAt"
PATHS = "paths"
SESSIONS = "sessions"
GATES = "gates"
SLOT = "slot"
QUARANTINE = "quarantine"


HOOK_TABLE_FIELDS = ("event", "tools", "module", "judges", "decisions", "harness")
HOOK_TABLE_HEADINGS = ("Event", "Fires for", "Module", "Judges", "Answers", "Harness")
DIAGRAMS = (
    ("A message through every hook and gate", "message.mmd"),
    ("The Stop hook's decision", "stop.mmd"),
    ("A gate run", "gate.mmd"),
)
DIAGRAM_TITLES = tuple(title for title, _ in DIAGRAMS)

SIGNATURE_MIN_CHARS = 15
RE_PLACEHOLDER = re.compile(r"\{[^{}]*\}")
REASON_NAMES = ("REASON", "REASON_TEMPLATE")
GATE_MODULES = {
    "harness.hooks.invoke_hook_dispatcher": "the hook dispatcher (a gate could not judge)",
    "harness.hooks.session_quarantine": "the quarantine (session ejected)",
    "harness.hooks.peer_message_check": "the peer-message gate",
    "harness.hooks.goal_check": "the goal gate",
    "harness.hooks.main_checkout_check": "the main-checkout gate",
    "harness.hooks.shell_command_rules": "the shell gate",
    "harness.hooks.gate_cadence_check": "the gate-cadence gate",
    "harness.hooks.agents_doc_check": "the agent-guide check",
    "harness.hooks.doc_state_check": "the doc-state gate",
    "harness.hooks.read_scope_check": "the read-scope gate",
    "harness.hooks.artifact_check": "the artifact gate",
    "harness.hooks.short_path_check": "the short-path gate",
    "harness.hooks.session_name_check": "the session-name gate",
    "harness.hooks.deferral": "the deferral gate",
    "harness.hooks.answer_owed": "the answer-owed gate",
    "harness.hooks.rejection_hold": "the rejection-hold gate",
    "harness.hooks.protected_path_check": "the protected-path gate",
    "harness.hooks.push_check": "the push gate",
}

TEXT_HEADING = "hook status on {machine} at {at}"
TEXT_SESSION = "{name:<14} {short:<9} {where}"
TEXT_STUCK = "    {label}"
TEXT_DETAIL = ": {detail}"
TEXT_GOAL = "    goal ({source}): {text}"
TEXT_UNREADABLE_PRODUCT = "    work product: unreadable ({error})"
TEXT_PRODUCT = "    work product: {open} open, {done} done"
TEXT_LAST_STOP = "    last stop decision: {signal} ({age} ago)"
TEXT_TIMEOUTS = "    hook timeouts in the tail: {count}"
TEXT_GATE = "gate RUNNING: {repo} step {step} ({finished} rows done)"
TEXT_GATE_GONE = " [process gone: killed or reaped]"
TEXT_QUARANTINED = "quarantined: {session} ({why})"
TEXT_SLOT = "gate slot: {note}"
TEXT_HOLDER = "    record: {owner} (pid {pid}, since {since})"
TEXT_STALE = " [stale: that process is gone]"
THIS_MACHINE = "this machine"
REGISTERED_ON = "registered on {machine}"
PROCESS_GONE_MARK = " (process gone)"
UNKNOWN_STEP = "?"
UNREADABLE_PRODUCT_WIDTH = 160
NONE_SHOWN = "none"

SLOT_SENTENCE_HOLDER = "; record names {owner} (pid {pid}, since {since})"
SLOT_SENTENCE_GONE = ", whose process is gone"
GATE_WHEN = "{age}, step {step}, {finished} rows done"
GATE_WHEN_GONE = "; process gone"
BETWEEN_STEPS_WORDS = "between steps"
ROW_JOIN = "; "

CARD_WHERE = "Where"
CARD_LOCAL = "this machine, pid {pid}"
CARD_REMOTE = "registered on {machine}; liveness is not readable from here"
CARD_STATUS = "Registry status"
CARD_WAITS = " (waits for: {waiting})"
CARD_CWD = "Working directory"
CARD_GOAL = "Goal ({source})"
CARD_MET = " (met)"
CARD_NOT_MET = " (not met)"
CARD_LAST_STOP = "Last Stop decision"
CARD_LAST_STOP_VALUE = "{signal}, {age} ago"
CARD_BLOCKS = "Stop blocks this turn"
CARD_OPEN_CALL = "Tool call open"
CARD_OPEN_CALL_VALUE = "{tool} for {age}"
CARD_DENIAL = "Newest hook denial"
CARD_DENIAL_VALUE = "{tool} by {gate}: {reason}"
A_GATE = "a gate"
CARD_TIMEOUTS = "Hook timeouts in the tail"
CARD_WORK = "Work product"
CARD_WORK_UNREADABLE = "unreadable: {error}"
CARD_WORK_VALUE = "{open} open, {done} done. {items}"
CARD_ITEM = "{state}{repo}: {item}"
CARD_DONE = "done "
CARD_OPEN = "open "
CARD_PENDING_ASK = "Pending ask"
CARD_GATE = "Gate running"
CARD_GATE_VALUE = "{repo}: {step}"
CARD_PARKING_LOT = "Parking lot"
CARD_PAGE_LINK = '<a href="{0}">{0}</a>'
CARD_ACTIVITY = "Last transcript record"
CARD_ACTIVITY_AGO = "{age} ago"
CARD_NO_ACTIVITY = "none read"
UNKNOWN_FIELD = "?"
MONO = "font-mono text-[.86em]"
CARD_HEAD = (
    '<article class="bg-surface border border-line border-l-[5px] {border} px-4 py-3.5 min-w-0" id="s-{short}">\n'
    '  <header class="flex flex-wrap gap-x-3.5 gap-y-2 items-center justify-between">\n'
    '    <h3>{name} <span class="{mono} text-muted">{short}</span></h3>\n'
    "    {chip}\n"
    "  </header>"
)
CARD_DETAIL = '  <p class="mt-2.5 mb-2 wrap-anywhere">{detail}</p>'
CARD_BODY = """  <dl class="m-0 grid gap-1">{body}</dl>
</article>"""
CARD_ROW = (
    '<div class="grid grid-cols-[minmax(120px,160px)_1fr] gap-2 min-w-0">'
    '<dt class="text-muted text-[.84rem]">{key}</dt><dd class="m-0 wrap-anywhere min-w-0">{value}</dd></div>'
)
CHIP = (
    '<span class="inline-flex items-center gap-1.5 border border-current rounded-full px-2.5 py-0.5 '
    'text-[.84rem] font-semibold {color}"><span class="text-[.75em]" aria-hidden="true">{icon}</span>{label}</span>'
)
TILE = (
    '<div class="bg-surface border border-line px-3.5 py-3 min-w-0"><div class="text-[1.9rem] font-semibold">'
    '{value}</div><div class="text-muted text-[.85rem]">{label}</div></div>'
)
SCROLLING_TABLE = (
    '<div class="overflow-x-auto max-w-full"><table><thead><tr>{headings}</tr></thead>'
    "<tbody>{rows}</tbody></table></div>"
)
HOOK_ROW = (
    f'<tr><td>{{}}</td><td>{{}}</td><td class="{MONO}">{{}}</td>'
    f'<td>{{}}</td><td>{{}}</td><td class="{MONO}">{{}}</td></tr>'
)
GATE_ROW = f'<tr><td>{{}}</td><td>{{}}</td><td>{{}}</td><td class="{MONO}">{{}}</td><td>{{}}</td></tr>'
QUARANTINE_ROW = '<li><span class="{mono}">{session}</span>: {why}</li>'
NO_SESSION = '<p class="text-muted">No session is registered.</p>'
NO_QUARANTINE = "<li>none</li>"
TILE_LABELS = (
    "sessions on this machine",
    "blocked by the Stop hook",
    "denied by a PreToolUse gate",
    "waiting on the operator or a peer",
    "gates running",
)
SEVERITY_ICONS = {
    CRITICAL: "&#9632;",
    SERIOUS: "&#9679;",
    WARNING: "&#9650;",
    INFO: "&#9671;",
    GOOD: "&#10003;",
    UNKNOWN: "?",
}
UNKNOWN_ICON = "?"
SEVERITY_COLORS = {
    CRITICAL: "text-critical",
    SERIOUS: "text-serious",
    WARNING: "text-warning",
    INFO: "text-info",
    GOOD: "text-good",
    UNKNOWN: "text-muted",
}
SEVERITY_BORDERS = {
    CRITICAL: "border-l-critical",
    SERIOUS: "border-l-serious",
    WARNING: "border-l-warning",
    INFO: "border-l-info",
    GOOD: "border-l-good",
    UNKNOWN: "border-l-line",
}
CODE_MARK = "`"
CODE_OPEN = "<code>"
CODE_CLOSE = "</code>"
RE_CODE_SPAN = re.compile(CODE_MARK + "([^" + CODE_MARK + "]+)" + CODE_MARK)
CODE_ELEMENT = CODE_OPEN + r"\1" + CODE_CLOSE

DOCTYPE_SLOT = "doctype"
BODY_OPEN_SLOT = "body_open"
BODY_CLOSE_SLOT = "body_close"
MACHINE_SLOT = "machine"
GENERATED_SLOT = "generated"
TILES_SLOT = "tiles"
CARDS_SLOT = "cards"
SLOT_SENTENCE_SLOT = "slot"
GATE_ROWS_SLOT = "gate_rows"
QUARANTINE_SLOT = "quarantine"
DIAGRAMS_SLOT = "diagrams"
HOOKS_SLOT = "hooks"
MERMAID_SLOT = "mermaid"
REGISTRY_SLOT = "registry"
PROJECTS_SLOT = "projects"
STOP_STATE_SLOT = "stop_state"
SLOT_DIR_SLOT = "slot_dir"
QUARANTINE_DIR_SLOT = "quarantine_dir"
PAGE_SLOTS = (
    DOCTYPE_SLOT,
    BODY_OPEN_SLOT,
    BODY_CLOSE_SLOT,
    MACHINE_SLOT,
    GENERATED_SLOT,
    TILES_SLOT,
    CARDS_SLOT,
    SLOT_SENTENCE_SLOT,
    GATE_ROWS_SLOT,
    QUARANTINE_SLOT,
    DIAGRAMS_SLOT,
    HOOKS_SLOT,
    MERMAID_SLOT,
    REGISTRY_SLOT,
    PROJECTS_SLOT,
    STOP_STATE_SLOT,
    SLOT_DIR_SLOT,
    QUARANTINE_DIR_SLOT,
)
RE_PAGE_SLOT = re.compile(r"\{(" + plain_words.alternation(PAGE_SLOTS) + r")\}")
DOCTYPE = (
    '<!doctype html>\n<html lang="en"><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width, initial-scale=1">'
)
BODY_OPEN = "</head><body>"
BODY_CLOSE = "</body></html>"
MERMAID_BLOCK = '<pre class="mermaid bg-surface border border-line p-3 mt-2 min-w-0">'
DIAGRAM_SECTION = """<section><h3>{title}</h3><div class="overflow-x-auto max-w-full">{block}
{source}
</pre></div></section>"""
MERMAID_TAGS = (
    f'<script src="{MERMAID_SCRIPT}"></script>\n'
    '<script>mermaid.initialize({startOnLoad: true, securityLevel: "strict", '
    "theme: window.matchMedia && "
    'window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "neutral"});</script>'
)
WRAPPER_FIELDS = {
    DOCTYPE_SLOT: DOCTYPE,
    BODY_OPEN_SLOT: BODY_OPEN,
    BODY_CLOSE_SLOT: BODY_CLOSE,
    MERMAID_SLOT: MERMAID_TAGS,
}
RE_WRAPPER_SLOT = re.compile(r"\{(?:" + plain_words.alternation(WRAPPER_FIELDS) + r")\}")

WROTE = "wrote {path}"
DIAGRAM_HEADING = "### {title}"
MERMAID = "mermaid"
FENCE_OPEN = plain_words.FENCE + MERMAID
JSON_INDENT = 2
DESCRIPTION = "Which hook or gate every session on this machine is stuck on."
JSON_OPTION = "--json"
OUT_OPTION = "--out"
ARTIFACT_OPTION = "--for-artifact"
DIAGRAMS_OPTION = "--diagrams"
OUT_HELP = "write the HTML page here"
ARTIFACT_HELP = "omit the Mermaid script tag and skeleton"
DIAGRAMS_HELP = "print the Mermaid sources"


class StatusFiles(Protocol):
    def list_dir(self, path: str) -> list[str]: ...

    def is_file(self, path: str) -> bool: ...

    def read_text(self, path: str) -> str: ...

    def modified(self, path: str) -> float: ...

    def size(self, path: str) -> int: ...

    def read_byte_range(self, path: str, begin: int, end: int) -> bytes: ...

    def stream_lines(self, path: str, errors: str = ...) -> Iterator[str]: ...

    def read_first_byte(self, path: str) -> bytes: ...


class DiagramFiles(Protocol):
    def read_text(self, path: str) -> str: ...


@dataclass(frozen=True)
class Places:
    profile: str
    machine: str
    registry: str
    projects: str
    workspace: str
    stop_state: str
    slot: str
    quarantine: str


@dataclass(frozen=True)
class Status:
    places: Places
    files: StatusFiles
    platform: str
    process_status: Callable[[int], ports.ProcessState]
    signatures: Signatures
    latest_checkout: Callable[[str, str], tuple[str, Record | None]]
    progress: Callable[[Record], Record]
    declaration_path: Callable[[str], str]
    read_view: Callable[[str], Record | None]
    parking_url: Callable[[str], str | None]
    ejected: Callable[[str, str | None], str | None]
    peer_decision: Callable[[str | None], tuple[str, str | None]]
    record_error: ErrorRecorder
    now: datetime


@dataclass(frozen=True)
class PageData:
    template: str
    rows: tuple[Record, ...]
    charts: tuple[tuple[str, str], ...]


def places(environ: Mapping[str, str], workspace: str, stop_state: str, slot: str, quarantine: str) -> Places:
    profile = claude_temp.home_in(environ)
    config = os.path.join(profile, claude_temp.CLAUDE_FOLDER)
    machine = environ.get(env_names.COMPUTERNAME)
    return Places(
        profile=profile,
        machine=machine.strip() if machine and machine.strip() else UNKNOWN_MACHINE,
        registry=os.path.join(config, claude_code_protocol.SESSIONS_FOLDER),
        projects=os.path.join(config, claude_code_protocol.PROJECTS_FOLDER),
        workspace=workspace,
        stop_state=stop_state,
        slot=slot,
        quarantine=quarantine,
    )


def hook_table(text: str) -> tuple[Record, ...]:
    return tuple(json.loads(text))


def diagrams(folder: str, files: DiagramFiles) -> tuple[tuple[str, str], ...]:
    return tuple((title, files.read_text(os.path.join(folder, name)).rstrip("\n")) for title, name in DIAGRAMS)


def parse_time(value: object) -> datetime | None:
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value / utc_marks.MILLISECONDS_PER_SECOND, tz=UTC)
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


NO_AGE = 0
NO_PID = 0
NO_COUNT = 0


def age_text(moment: datetime | None, now: datetime) -> str:
    if moment is None:
        return AGE_UNKNOWN
    seconds = max(NO_AGE, int((now - moment).total_seconds()))
    if seconds < MINUTE:
        return AGE_SECONDS.format(seconds)
    if seconds < HOUR:
        return AGE_MINUTES.format(seconds // MINUTE)
    if seconds < DAY:
        return AGE_HOURS.format(seconds // HOUR, (seconds % HOUR) // MINUTE)
    return AGE_DAYS.format(seconds // DAY)


def process_running(pid: object, started: object, status: Status) -> bool:
    if not isinstance(pid, int) or pid <= NO_PID or status.platform != os_names.WINDOWS:
        return False
    blank = isinstance(started, str) and not started.strip()
    return process_liveness.runs(status.process_status(pid), None if blank else started)


def session_uuid(value: object) -> str | None:
    try:
        return str(uuid.UUID(str(value)))
    except ValueError:
        return None


def registry_entries(status: Status) -> list[Record]:
    entries: list[Record] = []
    for entry in session_name_check.registry_entries(status.places.registry, status.files):
        session_id = session_uuid(entry.get(claude_code_protocol.REGISTRY_SESSION_ID))
        if session_id:
            entries.append({**entry, claude_code_protocol.REGISTRY_SESSION_ID: session_id})
    return entries


def transcript_for(session_id: str, status: Status) -> str | None:
    try:
        folders = status.files.list_dir(status.places.projects)
    except OSError:
        return None
    name = session_id + claude_code_protocol.TRANSCRIPT_SUFFIX
    found = [
        path
        for path in (os.path.join(status.places.projects, folder, name) for folder in folders)
        if status.files.is_file(path)
    ]
    return max(found, key=status.files.modified) if found else None


def tail_lines(raw: bytes, start: int) -> list[bytes]:
    _, *after = lines = raw.split(LINE_END)
    return after if start > text_lines.FILE_START else lines


def tail_records(path: str, status: Status, max_bytes: int = TAIL_BYTES) -> list[Record]:
    try:
        end = status.files.size(path)
        start = max(text_lines.FILE_START, end - max_bytes)
        raw = status.files.read_byte_range(path, start, end)
    except OSError:
        return []
    records: list[Record] = []
    for line in tail_lines(raw, start):
        if not line.strip():
            continue
        try:
            record = json.loads(line.decode(text_lines.UTF8, text_lines.REPLACE))
        except ValueError:
            continue
        if isinstance(record, dict):
            records.append(record)
    return records


def content_blocks(record: Record) -> list[Record]:
    message = json_fields.mapping(record, claude_code_protocol.MESSAGE)
    content = message.get(claude_code_protocol.CONTENT)
    if isinstance(content, str):
        return [{claude_code_protocol.TYPE: claude_code_protocol.TEXT, claude_code_protocol.TEXT: content}]
    return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []


def result_text(block: Record) -> str | None:
    content = block.get(claude_code_protocol.CONTENT)
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(
            part[claude_code_protocol.TEXT]
            for part in content
            if isinstance(part, dict) and isinstance(part.get(claude_code_protocol.TEXT), str)
        )
    return None


def first_line(text: str | None, limit: int = LINE_LIMIT) -> str | None:
    line = next((part.strip() for part in text.splitlines() if part.strip()), None) if text else None
    if line is None:
        return None
    return line[:limit] + ELLIPSIS if len(line) > limit else line


def module_signatures(label: str, module: object, catalog: Mapping[str, object]) -> Signatures:
    signatures: Signatures = []
    for name in sorted(dir(module)):
        if not (name.endswith(stop_tokens.REASON_SUFFIX) or name in REASON_NAMES):
            continue
        value = getattr(module, name)
        if isinstance(value, messages.Message):
            value = messages.template_text(value, catalog)
        if not isinstance(value, str):
            continue
        literal = max(
            (chunk.strip() for part in RE_PLACEHOLDER.split(value) for chunk in part.splitlines()),
            key=len,
            default=None,
        )
        if literal and len(literal) >= SIGNATURE_MIN_CHARS:
            signatures.append((label, literal))
    return signatures


def load_signatures(modules: Mapping[str, object], catalog: Mapping[str, object]) -> Signatures:
    return [
        signature
        for name, label in GATE_MODULES.items()
        for signature in module_signatures(label, modules[name], catalog)
    ]


def gate_for_reason(reason: str, signatures: Signatures) -> str | None:
    for label, literal in signatures:
        if literal in reason:
            return label
    return None


def peer_name(text: str) -> str:
    match = peer_message_check.RE_PEER_MESSAGE.search(text)
    name = match.group(peer_message_check.NAME_GROUP) if match else None
    return name if name is not None and name.strip() else A_PEER


def scan_tail(records: Sequence[Record], signatures: Signatures, now: datetime) -> Record:
    scan = TailScan(signatures, len(records))
    for record in records:
        scan.fold(record)
    return scan.finish(now)


class TailScan:
    def __init__(self, signatures: Signatures, count: int) -> None:
        self.signatures = signatures
        self.results: set[str] = set()
        self.state: Record = {
            LAST_RECORD_AT: None,
            LAST_ASSISTANT: None,
            LAST_EVENT: None,
            LAST_EVENT_AT: None,
            IN_FLIGHT: None,
            DENIES: [],
            STOP_FEEDBACK: None,
            STOP_SUMMARY: None,
            GOAL: None,
            HOOK_TIMEOUTS: NO_COUNT,
            HOOK_CANCELS: NO_COUNT,
            LAST_OPERATOR_AT: None,
            LAST_PEER: None,
            LAST_ASSISTANT_TEXT: None,
            RECORDS: count,
            TURN_ENDED_AT: None,
        }

    def event(self, name: str, at: datetime | None) -> None:
        self.state[LAST_EVENT], self.state[LAST_EVENT_AT] = name, at

    def fold(self, record: Record) -> None:
        at = parse_time(record.get(claude_code_protocol.TIMESTAMP))
        if at:
            self.state[LAST_RECORD_AT] = at
        handlers: dict[str, Callable[[Record, datetime | None], None]] = {
            claude_code_protocol.ATTACHMENT: self.fold_attachment,
            claude_code_protocol.SYSTEM: self.fold_system,
            claude_code_protocol.USER: self.fold_user,
            claude_code_protocol.ASSISTANT: self.fold_assistant,
        }
        handler = handlers.get(str(record.get(claude_code_protocol.TYPE)))
        if handler:
            handler(record, at)

    def stop_feedback(self, feedback: str, at: datetime | None) -> None:
        self.state[STOP_FEEDBACK] = {
            AT: at,
            REASON: first_line(feedback),
            HOOK: STOP_GATE_HOOK if feedback.startswith(STOP_HOOK_MARK) else claude_code_protocol.GOAL_COMMAND,
        }
        self.event(STOP_BLOCKED, at)

    def fold_attachment(self, record: Record, at: datetime | None) -> None:
        attachment = json_fields.mapping(record, claude_code_protocol.ATTACHMENT)
        kind = attachment.get(claude_code_protocol.TYPE)
        feedback = stop_feedback.feedback_text(record)
        if kind == HOOK_CANCELLED:
            self.state[HOOK_CANCELS] += ONE_EVENT
            if attachment.get(TIMED_OUT):
                self.state[HOOK_TIMEOUTS] += ONE_EVENT
                self.event(HOOK_TIMED_OUT.format(hook=attachment.get(claude_code_protocol.HOOK_NAME)), at)
        elif feedback is not None:
            self.stop_feedback(feedback, at)
        elif kind == claude_code_protocol.GOAL_STATUS:
            self.state[GOAL] = {
                TEXT: attachment.get(claude_code_protocol.GOAL_CONDITION),
                claude_code_protocol.GOAL_MET: attachment.get(claude_code_protocol.GOAL_MET),
                REASON: first_line(attachment.get(GOAL_REASON)),
                SOURCE: claude_code_protocol.GOAL_COMMAND,
                AT: at,
            }
        elif kind == claude_code_protocol.QUEUED_COMMAND:
            self.fold_queued(attachment, at)

    def fold_queued(self, attachment: Record, at: datetime | None) -> None:
        origin = json_fields.mapping(attachment, claude_code_protocol.ORIGIN)
        if origin.get(claude_code_protocol.ORIGIN_KIND) == claude_code_protocol.HUMAN:
            self.state[LAST_OPERATOR_AT] = at
            self.event(MID_TURN_MESSAGE, at)
        elif origin.get(claude_code_protocol.ORIGIN_KIND) == claude_code_protocol.PEER:
            prompt = attachment.get(claude_code_protocol.PROMPT)
            self.state[LAST_PEER] = peer_name(prompt) if isinstance(prompt, str) else None

    def fold_system(self, record: Record, at: datetime | None) -> None:
        if record.get(claude_code_protocol.SUBTYPE) == STOP_SUMMARY_SUBTYPE:
            errors = record.get(HOOK_ERRORS) or []
            self.state[STOP_SUMMARY] = {
                AT: at,
                REASON: first_line(next(iter(errors))) if errors else None,
                HOOKS: record.get(HOOK_COUNT),
            }
        elif record.get(claude_code_protocol.SUBTYPE) == TURN_END_SUBTYPE:
            self.state[TURN_ENDED_AT] = at

    def fold_user(self, record: Record, at: datetime | None) -> None:
        text = goal_pin.operator_text(record)
        if text is not None:
            self.fold_operator(text, at)
            return
        for block in content_blocks(record):
            if block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_RESULT:
                self.fold_result(block, record, at)
            elif block.get(claude_code_protocol.TYPE) == claude_code_protocol.TEXT and isinstance(
                block.get(claude_code_protocol.TEXT), str
            ):
                self.fold_user_text(block[claude_code_protocol.TEXT], at)

    def fold_operator(self, text: str, at: datetime | None) -> None:
        self.state[LAST_OPERATOR_AT] = at
        self.event(OPERATOR_MESSAGE, at)
        pin = goal_pin.goal_pin(text)
        if pin and (self.state[GOAL] is None or self.state[GOAL].get(SOURCE) != claude_code_protocol.GOAL_COMMAND):
            self.state[GOAL] = {
                TEXT: pin,
                claude_code_protocol.GOAL_MET: None,
                REASON: None,
                SOURCE: GOAL_LINE,
                AT: at,
            }

    def fold_result(self, block: Record, record: Record, at: datetime | None) -> None:
        self.results.add(str(block.get(claude_code_protocol.TOOL_USE_ID)))
        text = result_text(block)
        denial = RE_HOOK_DENY.match(text) if text else None
        if denial and block.get(claude_code_protocol.IS_ERROR):
            self.state[DENIES].append(
                {
                    TOOL: denial.group(TOOL),
                    AT: at,
                    REASON: first_line(denial.group(REASON)),
                    GATE: gate_for_reason(denial.group(REASON), self.signatures),
                }
            )
            self.event(DENIED, at)
        elif record.get(TOOL_DENIAL_KIND) == USER_REJECTED:
            self.event(REJECTED, at)
        else:
            self.event(TOOL_RESULT_EVENT, at)

    def fold_user_text(self, text: str, at: datetime | None) -> None:
        if text.startswith(claude_code_protocol.STOP_FEEDBACK_PREFIX):
            self.stop_feedback(text[len(claude_code_protocol.STOP_FEEDBACK_PREFIX) :].strip(), at)
        elif claude_code_protocol.PEER_MESSAGE_OPEN in text:
            self.state[LAST_PEER] = peer_name(text)
            self.event(PEER_MESSAGE, at)
        elif claude_code_protocol.NOTIFICATION_OPEN in text:
            self.event(TASK_NOTIFICATION, at)

    def fold_assistant(self, record: Record, at: datetime | None) -> None:
        for block in content_blocks(record):
            if block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_USE:
                self.state[LAST_ASSISTANT] = {
                    KIND: claude_code_protocol.TOOL_USE,
                    TOOL: block.get(claude_code_protocol.TOOL_NAME_FIELD),
                    ID: block.get(claude_code_protocol.BLOCK_ID),
                    AT: at,
                }
                self.event(TOOL_CALL_EVENT, at)
            elif block.get(claude_code_protocol.TYPE) == claude_code_protocol.TEXT and (
                said := first_line(block.get(claude_code_protocol.TEXT), ASSISTANT_LIMIT)
            ):
                self.state[LAST_ASSISTANT] = {KIND: claude_code_protocol.TEXT, AT: at}
                self.state[LAST_ASSISTANT_TEXT] = said
                self.event(ASSISTANT_TEXT_EVENT, at)

    def finish(self, now: datetime) -> Record:
        last = self.state[LAST_ASSISTANT]
        if last and last[KIND] == claude_code_protocol.TOOL_USE and str(last[ID]) not in self.results:
            self.state[IN_FLIGHT] = {TOOL: last[TOOL], SINCE: last[AT], AGE: age_text(last[AT], now)}
        self.state[DENIES] = self.state[DENIES][-DENIES_KEPT:]
        return self.state


def stop_decisions(status: Status) -> dict[str, tuple[datetime | None, str]]:
    newest: dict[str, tuple[datetime | None, str]] = {}
    path = os.path.join(status.places.stop_state, claude_temp.DECISIONS_LOG)
    try:
        for line in status.files.stream_lines(path, errors=text_lines.REPLACE):
            match = RE_DECISION_LINE.match(line)
            if match:
                newest[match.group(RECORD_SESSION)] = (parse_time(match.group(AT)), match.group(SIGNAL))
    except OSError:
        pass
    return newest


def read_record(path: str, status: Status) -> Any:
    return json.loads(status.files.read_text(path).lstrip(plain_words.BYTE_ORDER_MARK))


def stop_blocks(path: str, status: Status) -> int:
    try:
        return int(read_record(path, status).get(STATE_BLOCKS, NO_COUNT))
    except OSError, ValueError, TypeError, AttributeError:
        return NO_COUNT


def stop_asks(path: str, status: Status) -> list[str]:
    try:
        questions = read_record(path, status)
        asks = [ask for ask in questions.get(STATE_ASKS, []) if isinstance(ask, str)]
        return [line for ask in asks if (line := first_line(ask, ASSISTANT_LIMIT))]
    except OSError, ValueError, TypeError, AttributeError:
        return []


def stop_state_files(session_id: str, status: Status) -> tuple[int, list[str]]:
    safe = safe_name(session_id)
    blocks = stop_blocks(os.path.join(status.places.stop_state, safe + session_home.JSON_SUFFIX), status)
    asks = stop_asks(os.path.join(status.places.stop_state, safe + session_home.QUESTION_SUFFIX), status)
    return blocks, asks


def work_product(session_id: str, status: Status) -> Record | None:
    path = status.declaration_path(session_id)
    try:
        declared = status.read_view(path)
    except declaration.DeclarationError as unreadable:
        return {
            WORK_PATH: path,
            ITEMS: [],
            OPEN: NO_COUNT,
            DONE: NO_COUNT,
            ACCEPTANCE: NO_COUNT,
            UNREADABLE: str(unreadable),
        }
    if declared is None:
        return None
    items = work_items(declared)
    return {
        WORK_PATH: path,
        ITEMS: items,
        OPEN: len([item for item in items if not item[DONE]]),
        DONE: len([item for item in items if item[DONE]]),
        ACCEPTANCE: len(declared.get(ACCEPTANCE) or []),
    }


def work_items(declared: Record) -> list[Record]:
    return [
        work_item(repo, entry)
        for repo, entries in json_fields.mapping(declared, REPOS).items()
        for entry in (entries if isinstance(entries, list) else [])
        if isinstance(entry, dict)
    ]


def work_item(repo: str, entry: Record) -> Record:
    return {
        REPO: repo,
        ITEM: first_line(entry[ITEM], ITEM_LIMIT) if isinstance(entry.get(ITEM), str) else None,
        DONE: bool(entry.get(DONE)),
        PENDING: entry.get(PENDING),
    }


def parking_lot_url(session_id: str, status: Status) -> str | None:
    url = status.parking_url(session_id)
    return url if isinstance(url, str) and url.startswith(HTTPS) else None


def lock_state(lock: str, status: Status) -> tuple[bool, str]:
    try:
        status.files.read_first_byte(lock)
    except FileNotFoundError:
        return False, SLOT_NO_LOCK
    except PermissionError:
        return True, SLOT_HELD
    except OSError as error:
        return False, SLOT_UNREADABLE.format(error=error)
    return False, SLOT_FREE


def gate_slot(status: Status) -> Record:
    folder = status.places.slot
    held, note = lock_state(os.path.join(folder, claude_temp.GATE_SLOT_LOCK), status)
    try:
        loaded = read_record(os.path.join(folder, claude_temp.GATE_SLOT_RECORD), status)
    except OSError, ValueError:
        loaded = None
    holder = loaded if isinstance(loaded, dict) and loaded else None
    if holder and not process_running(holder.get(PID), None, status):
        holder = {**holder, STALE: True}
    return {SLOT_DIRECTORY: folder, HELD: held, NOTE: note, HOLDER: holder}


def gated_repos(status: Status) -> list[str]:
    workspace = status.places.workspace
    try:
        names = status.files.list_dir(workspace)
    except OSError:
        return []
    return sorted(
        name for name in names if status.files.is_file(os.path.join(workspace, name, workspace_names.GATE_PS1))
    )


def gate_entry(repo: str, status: Status) -> Record:
    try:
        checkout, record = status.latest_checkout(repo, status.places.workspace)
    except (OSError, ValueError, RuntimeError, AttributeError, TypeError) as error:
        return {REPO: repo, VERDICT: UNREADABLE_RECORD, DETAIL: str(error)}
    if not record:
        return {REPO: repo, VERDICT: NEVER_GATED}
    entry: Record = {
        REPO: repo,
        VERDICT: record.get(VERDICT),
        STARTED_AT: record.get(STARTED_AT),
        COMPLETED_AT: record.get(COMPLETED_AT),
        RECORD_SESSION: record.get(RECORD_SESSION),
        PID: record.get(PID),
        MACHINE: record.get(MACHINE),
        CHECKOUT: checkout,
        NOT_PASSED: [
            NOT_PASSED_ROW.format(name=row.get(STEP_NAME), verdict=row.get(VERDICT))
            for row in record.get(STEPS) or []
            if isinstance(row, dict) and row.get(VERDICT) not in PASSED_STEPS
        ],
    }
    if entry[VERDICT] == RUNNING:
        entry[PROGRESS] = status.progress(record)
        entry[PROCESS_ALIVE] = process_running(record.get(PID), None, status)
        entry[AGE] = age_text(parse_time(record.get(CURRENT_STEP_STARTED_AT) or record.get(STARTED_AT)), status.now)
    return entry


def gate_records(status: Status) -> list[Record]:
    return [gate_entry(repo, status) for repo in gated_repos(status)]


def turn_ended(tail: Record) -> bool:
    ended = tail.get(TURN_ENDED_AT)
    last = tail.get(LAST_ASSISTANT) or {}
    if ended is None:
        return False
    return last.get(AT) is None or bool(ended >= last[AT])


def peer_reply_owed(transcript: str | None, status: Status) -> str | None:
    try:
        decision, reason = status.peer_decision(transcript)
    except (OSError, ValueError) as error:
        status.record_error(error)
        return None
    return str(reason) if decision == peer_message_check.DENY and reason is not None else None


def stuck_on(session: Session, status: Status) -> Verdict:
    tail = session.get(TAIL) or {}
    return (
        process_verdict(session)
        or registry_wait_verdict(session, tail)
        or (idle_verdict(session, tail, status) if turn_ended(tail) else None)
        or refusal_verdict(session, tail)
        or open_call_verdict(session, tail, status.now)
        or newest_message_verdict(session, tail, status)
        or NO_RECORDS
    )


def process_verdict(session: Session) -> Verdict | None:
    if session.get(QUARANTINED):
        return CRITICAL, EJECTED_LABEL, str(session[QUARANTINED])
    if session.get(LOCAL) and not session.get(ALIVE):
        return UNKNOWN, PROCESS_GONE_LABEL, PROCESS_GONE_DETAIL
    return None


def registry_wait_verdict(session: Session, tail: Record) -> Verdict | None:
    waiting_for = session.get(WAITING_FOR)
    if not waiting_for:
        return None
    detail = WAITS_FOR.format(waiting=waiting_for)
    in_flight = tail.get(IN_FLIGHT)
    if in_flight:
        detail += OPEN_CALL.format(tool=in_flight[TOOL], age=in_flight[AGE])
    return WARNING, WAITING_LABEL, detail


def idle_verdict(session: Session, tail: Record, status: Status) -> Verdict:
    last_event = tail.get(LAST_EVENT)
    if last_event == PEER_MESSAGE:
        return peer_verdict(session, tail, status, PEER_IDLE_LABEL.format(peer=tail.get(LAST_PEER)))
    if last_event in (OPERATOR_MESSAGE, MID_TURN_MESSAGE, TASK_NOTIFICATION):
        return INFO, MESSAGE_IDLE_LABEL.format(event=last_event), None
    signal = (session.get(LAST_STOP) or {}).get(SIGNAL)
    feedback = tail.get(STOP_FEEDBACK) or {}
    if (
        feedback.get(HOOK) == claude_code_protocol.GOAL_COMMAND
        and feedback.get(AT)
        and tail.get(TURN_ENDED_AT)
        and feedback[AT] <= tail[TURN_ENDED_AT]
    ):
        return GOOD, GOAL_ENDED_LABEL.format(signal=signal or EARNED_STOP), GOAL_ENDED_DETAIL
    return GOOD, IDLE_LABEL.format(signal=signal or NO_DECISION), tail.get(LAST_ASSISTANT_TEXT)


def peer_verdict(session: Session, tail: Record, status: Status, quiet_label: str) -> Verdict:
    owed = peer_reply_owed(session.get(TRANSCRIPT), status)
    if owed:
        return WARNING, PEER_OWED_LABEL.format(peer=tail.get(LAST_PEER)), first_line(owed)
    return INFO, quiet_label, PEER_QUIET_DETAIL


def refusal_verdict(session: Session, tail: Record) -> Verdict | None:
    last_event, feedback = tail.get(LAST_EVENT), tail.get(STOP_FEEDBACK) or {}
    if last_event == DENIED and tail.get(DENIES):
        deny = next(reversed(tail[DENIES]))
        return (
            SERIOUS,
            DENIED_LABEL.format(gate=deny.get(GATE) or A_PRETOOLUSE_HOOK),
            DENIED_DETAIL.format(tool=deny.get(TOOL), reason=deny.get(REASON) or NONE_SHOWN),
        )
    if last_event != STOP_BLOCKED or not feedback:
        return None
    if feedback.get(HOOK) == claude_code_protocol.GOAL_COMMAND:
        return WARNING, GOAL_HELD_LABEL, feedback.get(REASON)
    signal = (session.get(LAST_STOP) or {}).get(SIGNAL) or BLOCK_SIGNAL
    return SERIOUS, BLOCKED_LABEL.format(signal=signal), feedback.get(REASON)


def open_call_verdict(session: Session, tail: Record, now: datetime) -> Verdict | None:
    in_flight = tail.get(IN_FLIGHT)
    if not in_flight:
        return None
    gate = session.get(GATE_RUNNING)
    if gate and gate.get(VERDICT) == RUNNING:
        step = (gate.get(PROGRESS) or {}).get(CURRENT) or BETWEEN_STEPS
        return INFO, GATING_LABEL.format(repo=gate[REPO]), GATING_DETAIL.format(step=step, age=gate.get(AGE))
    seconds = (now - in_flight[SINCE]).total_seconds() if in_flight[SINCE] else NO_SECONDS
    if seconds > HOOK_TIMEOUT_SECONDS:
        return WARNING, SLOW_CALL_LABEL.format(tool=in_flight[TOOL], age=in_flight[AGE]), SLOW_CALL_DETAIL
    return INFO, CALL_LABEL.format(tool=in_flight[TOOL]), CALL_DETAIL.format(age=in_flight[AGE])


def newest_message_verdict(session: Session, tail: Record, status: Status) -> Verdict | None:
    last_event = tail.get(LAST_EVENT)
    if last_event == PEER_MESSAGE and tail.get(LAST_PEER):
        return peer_verdict(session, tail, status, PEER_NEWEST_LABEL.format(peer=tail[LAST_PEER]))
    if last_event in (OPERATOR_MESSAGE, MID_TURN_MESSAGE):
        return INFO, OPERATOR_NEWEST_LABEL, OPERATOR_NEWEST_DETAIL
    if last_event:
        return INFO, WORKING_LABEL.format(event=last_event), tail.get(LAST_ASSISTANT_TEXT)
    return None


def session_order(session: Session) -> tuple[int, int, str]:
    return (
        LOCAL_FIRST if session[LOCAL] else REMOTE_AFTER,
        SEVERITY_ORDER.index(session[STUCK][SEVERITY]),
        str(session[NAME]),
    )


def collect(status: Status) -> Record:
    gates = gate_records(status)
    context = SessionContext(status, gates)
    sessions = [context.session(entry) for entry in registry_entries(status)]
    sessions.sort(key=session_order)
    return {
        GENERATED_AT: status.now,
        MACHINE: status.places.machine,
        PATHS: status.places,
        SESSIONS: sessions,
        GATES: gates,
        SLOT: gate_slot(status),
        QUARANTINE: [
            {QUARANTINE_SESSION: session[SESSION_ID], QUARANTINE_WHY: session[QUARANTINED]}
            for session in sessions
            if session[QUARANTINED]
        ],
    }


class SessionContext:
    def __init__(self, status: Status, gates: list[Record]) -> None:
        self.status = status
        self.domain = claude_code_protocol.PID_DOMAIN_WIN32 + status.places.machine.lower()
        self.decisions = stop_decisions(status)
        self.running_gates = {entry.get(RECORD_SESSION): entry for entry in gates if entry.get(VERDICT) == RUNNING}

    def session(self, entry: Record) -> Session:
        status = self.status
        session_id = str(entry[claude_code_protocol.REGISTRY_SESSION_ID])
        local = entry.get(claude_code_protocol.PID_DOMAIN) == self.domain
        transcript = transcript_for(session_id, status)
        tail = scan_tail(tail_records(transcript, status), status.signatures, status.now) if transcript else {}
        decided = self.decisions.get(session_id)
        last_stop: dict[str, object] = {}
        if decided:
            decided_at, signal = decided
            last_stop = {AT: decided_at, SIGNAL: signal}
        blocks, asks = stop_state_files(session_id, status)
        session: Session = {
            NAME: entry.get(claude_code_protocol.REGISTRY_NAME) or session_id[: safe_names.SHORT_ID_LENGTH],
            SESSION_ID: session_id,
            SHORT: session_id[: safe_names.SHORT_ID_LENGTH],
            PID: entry.get(claude_code_protocol.REGISTRY_PID),
            LOCAL: local,
            ALIVE: process_running(
                entry.get(claude_code_protocol.REGISTRY_PID),
                entry.get(claude_code_protocol.REGISTRY_PROC_START),
                status,
            )
            if local
            else None,
            MACHINE: plain_words.after_last(
                entry.get(claude_code_protocol.PID_DOMAIN) or UNKNOWN_DOMAIN, PID_DOMAIN_SEPARATOR
            ),
            STATUS: entry.get(REGISTRY_STATUS),
            WAITING_FOR: entry.get(REGISTRY_WAITING_FOR),
            CWD: entry.get(REGISTRY_CWD),
            KIND: entry.get(REGISTRY_KIND),
            STARTED_AT: parse_time(entry.get(REGISTRY_STARTED_AT)),
            UPDATED_AT: parse_time(
                entry.get(REGISTRY_STATUS_UPDATED_AT) or entry.get(claude_code_protocol.REGISTRY_UPDATED_AT)
            ),
            TRANSCRIPT: transcript,
            TAIL: tail,
            LAST_STOP: last_stop,
            BLOCKS_THIS_TURN: blocks,
            PENDING_ASKS: asks,
            WORK_PRODUCT: work_product(session_id, status),
            PARKING_LOT: parking_lot_url(session_id, status),
            QUARANTINED: status.ejected(session_id, transcript),
            GATE_RUNNING: self.running_gates.get(session_id),
            GOAL: tail.get(GOAL) if tail else None,
        }
        severity, label, detail = stuck_on(session, status)
        session[STUCK] = {SEVERITY: severity, LABEL: label, DETAIL: detail}
        session[LAST_ACTIVITY] = tail.get(LAST_RECORD_AT) if tail else None
        return session


def jsonable(value: object) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Places):
        return jsonable(vars(value))
    if isinstance(value, dict):
        return {str(key): jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(item) for item in value]
    return value


def suffixed(text: str, suffix: str | None) -> str:
    return text + suffix if suffix else text


def render_text(report: Record) -> str:
    now = report[GENERATED_AT]
    heading = TEXT_HEADING.format(machine=report[MACHINE], at=now.isoformat(timespec=utc_marks.SECONDS))
    sessions = [line for session in report[SESSIONS] for line in session_text_lines(session, now)]
    gates = [
        suffixed(
            TEXT_GATE.format(
                repo=gate[REPO],
                step=(gate.get(PROGRESS) or {}).get(CURRENT) or UNKNOWN_STEP,
                finished=(gate.get(PROGRESS) or {}).get(FINISHED, NO_COUNT),
            ),
            None if gate.get(PROCESS_ALIVE) else TEXT_GATE_GONE,
        )
        for gate in report[GATES]
        if gate.get(VERDICT) == RUNNING
    ]
    quarantined = [
        TEXT_QUARANTINED.format(session=record.get(QUARANTINE_SESSION), why=record.get(QUARANTINE_WHY))
        for record in report[QUARANTINE]
    ]
    machine = slot_text_lines(report[SLOT]) + gates + quarantined
    return text_lines.PARAGRAPH_BREAK.join(text_lines.paragraphs([heading], sessions, machine))


def session_text_lines(session: Session, now: datetime) -> list[str]:
    where = THIS_MACHINE if session[LOCAL] else REGISTERED_ON.format(machine=session[MACHINE])
    gone = None if session[ALIVE] in (True, None) else PROCESS_GONE_MARK
    detail = session[STUCK][DETAIL]
    lines = [
        suffixed(TEXT_SESSION.format(name=session[NAME], short=session[SHORT], where=where), gone),
        suffixed(TEXT_STUCK.format(label=session[STUCK][LABEL]), TEXT_DETAIL.format(detail=detail) if detail else None),
    ]
    if session.get(GOAL):
        goal = session[GOAL]
        lines.append(TEXT_GOAL.format(source=goal[SOURCE], text=first_line(goal.get(TEXT), GOAL_LIMIT) or NONE_SHOWN))
    product = session.get(WORK_PRODUCT)
    if product and product.get(UNREADABLE):
        error = first_line(str(product[UNREADABLE]), UNREADABLE_PRODUCT_WIDTH) or NONE_SHOWN
        lines.append(TEXT_UNREADABLE_PRODUCT.format(error=error))
    elif product:
        lines.append(TEXT_PRODUCT.format(open=product[OPEN], done=product[DONE]))
    if session[LAST_STOP]:
        stop = session[LAST_STOP]
        lines.append(TEXT_LAST_STOP.format(signal=stop[SIGNAL], age=age_text(stop[AT], now)))
    tail = session.get(TAIL) or {}
    if tail.get(HOOK_TIMEOUTS):
        lines.append(TEXT_TIMEOUTS.format(count=tail[HOOK_TIMEOUTS]))
    return lines


def slot_text_lines(slot: Record) -> list[str]:
    lines = [TEXT_SLOT.format(note=slot[NOTE])]
    holder = slot.get(HOLDER)
    if holder:
        lines.append(
            suffixed(
                TEXT_HOLDER.format(
                    owner=holder.get(claude_temp.GATE_SLOT_OWNER),
                    pid=holder.get(PID),
                    since=holder.get(claude_temp.GATE_SLOT_ACQUIRED_AT),
                ),
                TEXT_STALE if holder.get(STALE) else None,
            )
        )
    return lines


def esc(value: object) -> str:
    return html.escape(NONE_SHOWN if value is None else str(value), quote=True)


def code_spans(value: object) -> str:
    return RE_CODE_SPAN.sub(CODE_ELEMENT, esc(value))


def severity_chip(severity: str, label: str) -> str:
    return CHIP.format(
        color=SEVERITY_COLORS.get(severity, SEVERITY_COLORS[UNKNOWN]),
        icon=SEVERITY_ICONS.get(severity, UNKNOWN_ICON),
        label=esc(label),
    )


def met_label(met: object) -> str | None:
    if met is None:
        return None
    return CARD_MET if met else CARD_NOT_MET


def session_card(session: Session, now: datetime) -> str:
    stuck = session[STUCK]
    activity = session.get(LAST_ACTIVITY)
    rows = (
        card_state_rows(session, now)
        + card_work_rows(session)
        + [(CARD_ACTIVITY, CARD_ACTIVITY_AGO.format(age=age_text(activity, now)) if activity else CARD_NO_ACTIVITY)]
    )
    body = "".join(
        CARD_ROW.format(key=esc(key), value=value if key == CARD_PARKING_LOT else esc(value)) for key, value in rows
    )
    head = CARD_HEAD.format(
        border=SEVERITY_BORDERS.get(stuck[SEVERITY], SEVERITY_BORDERS[UNKNOWN]),
        mono=MONO,
        short=esc(session[SHORT]),
        name=esc(session[NAME]),
        chip=severity_chip(stuck[SEVERITY], stuck[LABEL]),
    )
    detail = [CARD_DETAIL.format(detail=esc(stuck[DETAIL]))] if stuck[DETAIL] else []
    return text_lines.LINE_END.join([head, *detail, CARD_BODY.format(body=body)])


def card_state_rows(session: Session, now: datetime) -> list[tuple[str, str]]:
    tail = session.get(TAIL) or {}
    waits = CARD_WAITS.format(waiting=session[WAITING_FOR]) if session.get(WAITING_FOR) else None
    rows: list[tuple[str, str]] = [
        (
            CARD_WHERE,
            CARD_LOCAL.format(pid=session[PID]) if session[LOCAL] else CARD_REMOTE.format(machine=session[MACHINE]),
        ),
        (CARD_STATUS, suffixed(str(session.get(STATUS) or UNKNOWN_FIELD), waits)),
        (CARD_CWD, str(session.get(CWD) or UNKNOWN_FIELD)),
    ]
    if session.get(GOAL):
        goal = session[GOAL]
        rows.append(
            (
                suffixed(CARD_GOAL.format(source=goal[SOURCE]), met_label(goal.get(claude_code_protocol.GOAL_MET))),
                str(goal.get(TEXT) or NONE_SHOWN),
            )
        )
    if session.get(LAST_STOP):
        stop = session[LAST_STOP]
        rows.append((CARD_LAST_STOP, CARD_LAST_STOP_VALUE.format(signal=stop[SIGNAL], age=age_text(stop[AT], now))))
    if session.get(BLOCKS_THIS_TURN):
        rows.append((CARD_BLOCKS, str(session[BLOCKS_THIS_TURN])))
    if tail.get(IN_FLIGHT):
        rows.append((CARD_OPEN_CALL, CARD_OPEN_CALL_VALUE.format(tool=tail[IN_FLIGHT][TOOL], age=tail[IN_FLIGHT][AGE])))
    if tail.get(DENIES):
        deny = next(reversed(tail[DENIES]))
        rows.append(
            (
                CARD_DENIAL,
                CARD_DENIAL_VALUE.format(
                    tool=deny[TOOL], gate=deny.get(GATE) or A_GATE, reason=deny.get(REASON) or NONE_SHOWN
                ),
            )
        )
    if tail.get(HOOK_TIMEOUTS):
        rows.append((CARD_TIMEOUTS, str(tail[HOOK_TIMEOUTS])))
    return rows


def card_work_rows(session: Session) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    product = session.get(WORK_PRODUCT)
    if product and product.get(UNREADABLE):
        rows.append((CARD_WORK, CARD_WORK_UNREADABLE.format(error=product[UNREADABLE])))
    elif product:
        items = ROW_JOIN.join(
            CARD_ITEM.format(
                state=CARD_DONE if item[DONE] else CARD_OPEN, repo=item[REPO], item=item[ITEM] or NONE_SHOWN
            )
            for item in product[ITEMS][:CARD_ITEMS]
        )
        rows.append((CARD_WORK, CARD_WORK_VALUE.format(open=product[OPEN], done=product[DONE], items=items)))
    if session.get(PENDING_ASKS):
        rows.append((CARD_PENDING_ASK, str(next(reversed(session[PENDING_ASKS])))))
    if session.get(GATE_RUNNING):
        gate = session[GATE_RUNNING]
        step = (gate.get(PROGRESS) or {}).get(CURRENT) or BETWEEN_STEPS_WORDS
        rows.append((CARD_GATE, CARD_GATE_VALUE.format(repo=gate[REPO], step=step)))
    if session.get(PARKING_LOT):
        rows.append((CARD_PARKING_LOT, CARD_PAGE_LINK.format(esc(session[PARKING_LOT]))))
    return rows


def hooks_table(table: Iterable[Record]) -> str:
    rows = "".join(HOOK_ROW.format(*(code_spans(row[field]) for field in HOOK_TABLE_FIELDS)) for row in table)
    headings = "".join(TABLE_HEADING.format(esc(heading)) for heading in HOOK_TABLE_HEADINGS)
    return SCROLLING_TABLE.format(headings=headings, rows=rows)


def page_counts(local: list[Session], gates: list[Record]) -> tuple[int, ...]:
    return (
        len(local),
        len([session for session in local if session[STUCK][LABEL].startswith(BLOCKED_PREFIX)]),
        len([session for session in local if session[STUCK][LABEL].startswith(DENIED_PREFIX)]),
        len([session for session in local if session[STUCK][SEVERITY] == WARNING]),
        len([gate for gate in gates if gate.get(VERDICT) == RUNNING]),
    )


def slot_sentence(slot: Record) -> str:
    holder = slot.get(HOLDER)
    if not holder:
        return str(slot[NOTE])
    holding = SLOT_SENTENCE_HOLDER.format(
        owner=holder.get(claude_temp.GATE_SLOT_OWNER),
        pid=holder.get(PID),
        since=holder.get(claude_temp.GATE_SLOT_ACQUIRED_AT),
    )
    return suffixed(str(slot[NOTE]) + holding, SLOT_SENTENCE_GONE if holder.get(STALE) else None)


def gate_when(gate: Record) -> str | None:
    if gate.get(VERDICT) != RUNNING:
        moment = gate.get(COMPLETED_AT) or gate.get(STARTED_AT)
        return str(moment) if moment else None
    progress = gate.get(PROGRESS) or {}
    running = GATE_WHEN.format(
        age=gate.get(AGE),
        step=progress.get(CURRENT) or BETWEEN_STEPS_WORDS,
        finished=progress.get(FINISHED, NO_COUNT),
    )
    return suffixed(running, None if gate.get(PROCESS_ALIVE) else GATE_WHEN_GONE)


def gate_row(gate: Record) -> str:
    session = gate.get(RECORD_SESSION)
    return GATE_ROW.format(
        esc(gate[REPO]),
        esc(gate.get(VERDICT)),
        esc(gate_when(gate)),
        esc(session[: safe_names.SHORT_ID_LENGTH] if session else None),
        esc(ROW_JOIN.join(gate.get(NOT_PASSED) or []) or gate.get(DETAIL)),
    )


def render_html(report: Record, data: PageData, for_artifact: bool = False) -> str:
    now = report[GENERATED_AT]
    sessions = report[SESSIONS]
    where: Places = report[PATHS]
    counts = page_counts([session for session in sessions if session[LOCAL]], report[GATES])
    tiles = "".join(
        TILE.format(value=value, label=esc(label)) for value, label in zip(counts, TILE_LABELS, strict=True)
    )
    cards = "".join(session_card(session, now) for session in sessions) or NO_SESSION
    quarantine = (
        "".join(
            QUARANTINE_ROW.format(mono=MONO, session=esc(q.get(QUARANTINE_SESSION)), why=esc(q.get(QUARANTINE_WHY)))
            for q in report[QUARANTINE]
        )
        or NO_QUARANTINE
    )
    diagram_sections = "".join(
        DIAGRAM_SECTION.format(title=esc(title), block=MERMAID_BLOCK, source=esc(source))
        for title, source in data.charts
    )
    fields = {
        MACHINE_SLOT: esc(report[MACHINE]),
        GENERATED_SLOT: esc(now.isoformat(timespec=utc_marks.SECONDS)),
        TILES_SLOT: tiles,
        CARDS_SLOT: cards,
        SLOT_SENTENCE_SLOT: esc(slot_sentence(report[SLOT])),
        GATE_ROWS_SLOT: "".join(gate_row(gate) for gate in report[GATES]),
        QUARANTINE_SLOT: quarantine,
        DIAGRAMS_SLOT: diagram_sections,
        HOOKS_SLOT: hooks_table(data.rows),
        REGISTRY_SLOT: esc(where.registry),
        PROJECTS_SLOT: esc(where.projects),
        STOP_STATE_SLOT: esc(where.stop_state),
        SLOT_DIR_SLOT: esc(where.slot),
        QUARANTINE_DIR_SLOT: esc(where.quarantine),
    }
    values = {**fields, **WRAPPER_FIELDS}
    template = RE_WRAPPER_SLOT.sub("", data.template) if for_artifact else data.template
    return RE_PAGE_SLOT.sub(lambda found: values[found.group(SLOT_GROUP)], template)


def diagram_lines(charts: Iterable[tuple[str, str]]) -> list[str]:
    return [
        text_lines.LINE_END.join((DIAGRAM_HEADING.format(title=title), FENCE_OPEN, source, plain_words.FENCE))
        + text_lines.LINE_END
        for title, source in charts
    ]


def parser() -> argparse.ArgumentParser:
    command = argparse.ArgumentParser(description=DESCRIPTION)
    command.add_argument(JSON_OPTION, action=argparse_words.STORE_TRUE)
    command.add_argument(OUT_OPTION, help=OUT_HELP)
    command.add_argument(ARTIFACT_OPTION, action=argparse_words.STORE_TRUE, help=ARTIFACT_HELP)
    command.add_argument(DIAGRAMS_OPTION, action=argparse_words.STORE_TRUE, help=DIAGRAMS_HELP)
    return command


def report_lines(report: Record, as_json: bool) -> list[str]:
    return [json.dumps(jsonable(report), indent=JSON_INDENT) if as_json else render_text(report)]


def run(
    options: argparse.Namespace, status: Callable[[], Status], page: Callable[[], PageData]
) -> tuple[list[str], str | None]:
    if options.diagrams:
        return diagram_lines(page().charts), None
    report = collect(status())
    if options.out:
        return [WROTE.format(path=options.out)], render_html(report, page(), for_artifact=options.for_artifact)
    return report_lines(report, options.json), None
