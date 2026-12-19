import functools
import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from harness.hooks import coordination, goal_clear, goal_pin, transcript_index
from harness.hooks import session_start as session_start_fields
from harness.ports import FileChecks, OpenedFiles, PathProbes, RealPaths
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, env_names, json_fields, messages, safe_names, text_lines, workspace_names
from harness.shared.adapter_set import Adapters, built
from harness.shared.safe_names import safe_name

NONE_SEEN = 0
ONE_RECORD = 1

BLOCKED = messages.Message("goal_check.BLOCKED", "Blocked: {reason}")
DENY = "deny"
DEFER = "defer"
START_KIND = "session start"

EXEMPT_TOOLS = (protocol.SEND_MESSAGE, protocol.LIST_AGENTS, protocol.TOOL_SEARCH, protocol.ASK_USER_QUESTION)
COORDINATION_SKILL = "coordination"

GET_DATE = "Get-Date"
AS_UTC = "-AsUTC"
FORMAT = "-Format"
ROUND_TRIP = "o"
RE_GET_DATE = re.compile(
    r"\A\s*"
    + re.escape(GET_DATE)
    + r"(\s+"
    + re.escape(AS_UTC)
    + r")?(\s+"
    + re.escape(FORMAT)
    + r"\s+"
    + re.escape(ROUND_TRIP)
    + r")?\s*\Z",
    re.IGNORECASE,
)

CLEARED_READ_TOOLS = (protocol.READ, protocol.GLOB, protocol.GREP)
SEPARATORS = "\\/"

REASON = messages.Message(
    "goal_check.REASON",
    "Blocked: this session has no goal. No /goal is active and the operator's last GOAL: line is retired or "
    "absent, and no tool runs until they set one. Ask them for it: end the turn with a plain question asking them "
    "to run /goal with what this session is to finish.",
)
OPENING_REASON = messages.Message(
    "goal_check.OPENING_REASON",
    "Blocked: this session did not open with a goal. The operator must set one with /goal (or a GOAL: line) before "
    "their third message, and no tool runs without one. If they have sent fewer than two messages, ask them for "
    "it: end the turn with a plain question asking them to run /goal with what this session is to finish "
    "(AskUserQuestion also runs). Once two have gone by without one, no later /goal opens this session: say so in "
    "plain words, and that the work needs a new session whose first message is /goal or carries a GOAL: line.",
)

OPENING_MESSAGES = 2
OPENING_KIND = "opening goal"
SEEN = "seen"
DECIDED = "decided"
LINE = "line"

START_NEEDLE = protocol.HOOK_ADDITIONAL_CONTEXT.encode()
READ_NEEDLES = (json.dumps(protocol.READ).encode(), json.dumps(protocol.TOOL_RESULT).encode())

PAGE_SETUP_TOOLS = (
    protocol.READ,
    protocol.SKILL,
    protocol.TOOL_SEARCH,
    protocol.ARTIFACT,
    protocol.ARTIFACT_DATA,
    protocol.DECLARE_CAPABILITIES,
)
PYTHON = "python"
PARKING_LOT_SCRIPT = "parking_lot.py"
SETUP_COMMANDS = ("render", "record-url", "show")
PAGE_SETUP_COMMAND = re.compile(
    r"^\s*("
    + PYTHON
    + r"\s+\S*"
    + re.escape(PARKING_LOT_SCRIPT)
    + r"[\"']?\s+("
    + "|".join(re.escape(command) for command in SETUP_COMMANDS)
    + r")\b|"
    + re.escape(GET_DATE)
    + r"\b)",
    re.IGNORECASE,
)

UNREAD_START_REASON = messages.Message(
    "goal_check.UNREAD_START_REASON",
    "Blocked: this session has not read its session-start instructions. The SessionStart hook's output was too "
    "large to show and was saved to {path}. Read that file in full with the Read tool before any other call: it "
    "holds the Stop-hook rules, the artifact-usage rules and any decision the hook hands the operator.",
)
NO_PAGE_REASON = messages.Message(
    "goal_check.NO_PAGE_REASON",
    "Blocked: this session has no parking-lot page yet, and no work runs before it does. Set it up with the "
    "parking-lot skill: parking_lot.py render <session id>, publish the file with publish_files, then "
    "parking_lot.py record-url <url> and the session/goal write. Until the URL is recorded only those setup calls "
    "run: Read, Skill, the claude-artifacts publish and db tools, and the parking_lot.py render, record-url and "
    "show and Get-Date commands.",
)

START_CACHE_SUFFIX = ".start.json"
CACHE_TRANSCRIPT = "transcript"
CACHE_OFFSET = "offset"
CACHE_START = "start"
CACHE_READS = "reads"
CONSENT_FREE_TOOLS = (protocol.READ, protocol.GREP, protocol.GLOB)

type Record = dict[str, Any]
type State = dict[str, Any]
type LineStep = Callable[[State, bytes, int], State]
type HeadFold = Callable[[str, str, Callable[[], State], LineStep, Callable[[State], bool]], State]


class GoalFiles(PathProbes, RealPaths, FileChecks, OpenedFiles, Protocol):
    def size(self, path: str) -> int: ...

    def modified(self, path: str) -> float: ...

    def read_text(self, path: str) -> str: ...

    def make_dirs(self, path: str) -> None: ...

    def write_text(self, path: str, text: str) -> None: ...


@dataclass(frozen=True)
class Registration:
    config: Callable[[], tuple[str | None, str | None]]
    registered: Callable[[str | None, str | None, str], bool]
    consented: Callable[[str | None, str | None, str], bool]
    unregistered_reason: Callable[[str | None], messages.Text]
    unconsented_reason: Callable[[str | None], messages.Text]


@dataclass(frozen=True)
class Goals:
    files: GoalFiles
    profile: str | None
    workspace: str
    skill_folder: str
    gate_file: str
    account_root: str
    registration: Registration
    rule_in_force: bool
    goal_in_force: Callable[[str | None, str, str], str | None]
    fold_head: HeadFold
    first_stamped: Callable[[str], Record | None]
    recorded_page: Callable[[str | None], str | None]

    @property
    def state_root(self) -> str:
        return claude_temp.stop_gate_state_under(self.account_root)


def process_goals(adapters: Adapters) -> Goals:
    from harness.hooks import session_obligations, transcript_fold
    from harness.shared import harness_root, session_home

    board = coordination.process_board(adapters)
    pins = goal_pin.process_pins(adapters)

    def head(
        path: str, kind: str, initial: Callable[[], State], step: LineStep, finished: Callable[[State], bool]
    ) -> State:
        folded: State = transcript_fold.fold_head(path, kind, initial, step, finished, folds=adapters)
        return folded

    def in_force(transcript_path: str | None, state_root: str, session_id: str) -> str | None:
        return goal_pin.goal_in_force(transcript_path, state_root, session_id, pins=pins)

    return Goals(
        files=adapters.files,
        profile=adapters.environ.get(env_names.USERPROFILE),
        workspace=session_home.workspace_root(adapters.environ),
        skill_folder=harness_root.skill_folder(COORDINATION_SKILL),
        gate_file=os.path.abspath(__file__),
        account_root=claude_temp.account_root_of(adapters),
        registration=Registration(
            config=lambda: coordination.config(board),
            registered=lambda path, session, root: coordination.registered_latched(path, session, root, board),
            consented=lambda path, session, root: coordination.consented_latched(path, session, root, board),
            unregistered_reason=lambda session: coordination.unregistered_reason(session, board),
            unconsented_reason=lambda session: coordination.unconsented_reason(session, board),
        ),
        rule_in_force=coordination.in_force(board),
        goal_in_force=in_force,
        fold_head=head,
        first_stamped=functools.partial(transcript_fold.first_stamped_record, folds=adapters),
        recorded_page=functools.partial(session_obligations.recorded_parking_url, obligations=adapters),
    )


def spelled(path: str) -> str:
    return os.path.normcase(os.path.normpath(path))


def registration_reads(goals: Goals) -> list[str]:
    skill_roots = [
        goals.skill_folder,
        os.path.join(goals.workspace, claude_temp.CLAUDE_FOLDER, workspace_names.SKILLS_FOLDER, COORDINATION_SKILL),
    ]
    if goals.profile:
        skill_roots.append(
            os.path.join(goals.profile, claude_temp.CLAUDE_FOLDER, workspace_names.SKILLS_FOLDER, COORDINATION_SKILL)
        )
    return [spelled(root) for root in skill_roots]


def is_registration_call(tool_name: object, tool_input: object, session_id: str | None, goals: Goals) -> bool:
    call = tool_input if isinstance(tool_input, dict) else {}
    if tool_name == protocol.SKILL:
        return call.get(protocol.SKILL_FIELD) == COORDINATION_SKILL
    if tool_name == protocol.ARTIFACT_DATA:
        board_url, collection = goals.registration.config()
        if not board_url or call.get(protocol.ARTIFACT_URL) != board_url:
            return False
        return call.get(protocol.ACTION) in coordination.READ_ACTIONS or coordination.own_row_writes(
            call, board_url, collection, session_id
        )
    if tool_name == protocol.READ:
        target = call.get(protocol.FILE_PATH)
        if not isinstance(target, str) or not target:
            return False
        path = spelled(target)
        return any(path.startswith(root + os.sep) for root in registration_reads(goals))
    if tool_name == protocol.POWERSHELL:
        command = call.get(protocol.COMMAND)
        return isinstance(command, str) and bool(RE_GET_DATE.match(command))
    return False


def read_target(tool_name: object, tool_input: object) -> str | None:
    call = tool_input if isinstance(tool_input, dict) else {}
    value = call.get(protocol.FILE_PATH) if tool_name == protocol.READ else call.get(protocol.SEARCH_PATH)
    return value if isinstance(value, str) and value.strip() else None


def spellings(folder: str, files: GoalFiles) -> set[str]:
    full = claude_temp.long_path_with(os.path.abspath(folder), files)
    return {os.path.normcase(form).rstrip(SEPARATORS) for form in (full, files.real_path(full))}


def under_claude_state(path: str, goals: Goals) -> bool:
    roots, targets = spellings(goals.account_root, goals.files), spellings(path, goals.files)
    return any(target == root or target.startswith(root + os.sep) for target in targets for root in roots)


def cleared_state_read(tool_name: object, tool_input: object, session_id: str | None, goals: Goals) -> bool:
    if tool_name not in CLEARED_READ_TOOLS or not session_id:
        return False
    target = read_target(tool_name, tool_input)
    if target is None:
        return False
    latch = goal_clear.latch_path(goals.account_root, safe_name(session_id))
    return goals.files.is_file(latch) and under_claude_state(target, goals)


def opening_initial() -> State:
    return {SEEN: NONE_SEEN, DECIDED: False, LINE: None}


def opening_decided(state: State) -> bool:
    return bool(state[DECIDED])


def opening_goal_step(state: State, line: bytes, offset: int) -> State:
    if state[DECIDED]:
        return state
    try:
        record = json.loads(line)
    except ValueError:
        return state
    if not isinstance(record, dict):
        return state
    text = line.decode(errors=text_lines.REPLACE)
    if goal_pin.goal_command(record):
        return {SEEN: state[SEEN], DECIDED: True, LINE: text}
    said = goal_pin.operator_text(record)
    if said is None:
        return state
    seen = state[SEEN] + ONE_RECORD
    if goal_pin.goal_pin(said):
        return {SEEN: seen, DECIDED: True, LINE: text}
    return {SEEN: seen, DECIDED: seen >= OPENING_MESSAGES, LINE: None}


def opening_goal(transcript_path: str | None, goals: Goals) -> str | None:
    if not transcript_path or not goals.files.is_file(transcript_path):
        return None
    state = goals.fold_head(transcript_path, OPENING_KIND, opening_initial, opening_goal_step, opening_decided)
    if not state[LINE]:
        return None
    record = json.loads(state[LINE])
    return goal_pin.goal_command(record) or goal_pin.goal_pin(goal_pin.operator_text(record))


def rule_effective_at(goals: Goals) -> datetime | None:
    try:
        return datetime.fromtimestamp(goals.files.modified(goals.gate_file), UTC)
    except OSError, ValueError, OverflowError:
        return None


def stamped_since(stamp: object, effective_at: datetime) -> bool:
    if not isinstance(stamp, str):
        return True
    try:
        return datetime.fromisoformat(stamp) >= effective_at
    except ValueError:
        return True


def opened_under_the_rule(transcript_path: str | None, goals: Goals) -> bool:
    effective_at = rule_effective_at(goals)
    if effective_at is None or not transcript_path or not goals.files.is_file(transcript_path):
        return True
    record = goals.first_stamped(transcript_path)
    if record is None:
        return True
    return stamped_since(record.get(protocol.TIMESTAMP), effective_at)


def same_path(left: str, right: str) -> bool:
    return spelled(left.strip()) == spelled(right.strip())


def start_cache_path(state_root: str, session_id: str) -> str:
    return os.path.join(state_root, safe_name(session_id) + START_CACHE_SUFFIX)


def load_start_cache(
    cache_path: str, transcript_path: str, size: int, files: GoalFiles
) -> tuple[int, Record | None, dict[str, bool]]:
    try:
        cached = json.loads(files.read_text(cache_path))
        offset = int(cached[CACHE_OFFSET])
        start = cached[CACHE_START]
        reads = {str(use_id): True for use_id in cached[CACHE_READS]}
        if (
            same_path(cached[CACHE_TRANSCRIPT], transcript_path)
            and text_lines.FILE_START <= offset <= size
            and (start is None or isinstance(start, dict))
        ):
            return offset, start, reads
    except OSError, ValueError, KeyError, TypeError, AttributeError:
        pass
    return text_lines.FILE_START, None, {}


def save_start_cache(
    cache_path: str,
    transcript_path: str,
    offset: int,
    start: Record | None,
    reads: dict[str, bool],
    files: GoalFiles,
) -> None:
    cache = {CACHE_TRANSCRIPT: transcript_path, CACHE_OFFSET: offset, CACHE_START: start, CACHE_READS: sorted(reads)}
    try:
        files.make_dirs(os.path.dirname(cache_path))
        files.write_text(cache_path, json.dumps(cache))
    except OSError:
        pass


def scanned_record(raw: bytes, pending_read: object) -> Record | None:
    if raw.startswith(protocol.BOOKKEEPING_LINE_STARTS):
        return None
    if START_NEEDLE not in raw and not (pending_read and any(needle in raw for needle in READ_NEEDLES)):
        return None
    try:
        record = json.loads(raw.decode(errors=text_lines.REPLACE))
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def start_context(record: Record) -> Record | None:
    attachment = json_fields.mapping(record, protocol.ATTACHMENT)
    if (
        attachment.get(protocol.TYPE) != protocol.HOOK_ADDITIONAL_CONTEXT
        or attachment.get(protocol.HOOK_EVENT) != protocol.SESSION_START
    ):
        return None
    content = attachment.get(protocol.CONTENT)
    if isinstance(content, list):
        text = text_lines.LINE_END.join(part for part in content if isinstance(part, str))
    else:
        text = str(content)
    found = protocol.SAVED_OUTPUT.search(text)
    return {
        session_start_fields.START_AT: record.get(protocol.TIMESTAMP),
        session_start_fields.START_SAVED: found.group(protocol.SAVED_PATH_GROUP).strip() if found else None,
        session_start_fields.START_READ: False,
        session_start_fields.START_TEXT: text,
    }


def record_parts(record: Record) -> list[Record]:
    parts = json_fields.mapping(record, protocol.MESSAGE).get(protocol.CONTENT)
    return [part for part in parts if isinstance(part, dict)] if isinstance(parts, list) else []


def reads_saved_file(part: Record, saved: str) -> bool:
    path = json_fields.mapping(part, protocol.TOOL_INPUT_FIELD).get(protocol.FILE_PATH)
    return (
        part.get(protocol.TYPE) == protocol.TOOL_USE
        and part.get(protocol.TOOL_NAME_FIELD) == protocol.READ
        and isinstance(path, str)
        and same_path(path, saved)
    )


def saved_file_reads(record: Record, saved: str) -> dict[Any, bool]:
    return {part.get(protocol.BLOCK_ID): True for part in record_parts(record) if reads_saved_file(part, saved)}


def saved_read_landed(record: Record, reads: dict[Any, bool]) -> bool:
    return any(
        part.get(protocol.TYPE) == protocol.TOOL_RESULT
        and reads.get(part.get(protocol.TOOL_USE_ID))
        and not part.get(protocol.IS_ERROR)
        for part in record_parts(record)
    )


def stepped_start(raw: bytes, start: Any, reads: dict[str, Any]) -> tuple[Any, dict[str, Any]]:
    pending = (
        start is not None and start[session_start_fields.START_SAVED] and not start[session_start_fields.START_READ]
    )
    record = scanned_record(raw, pending)
    if record is None:
        return start, reads
    new_start = start_context(record)
    if new_start is not None:
        return new_start, {}
    if start is not None and pending:
        reads.update(saved_file_reads(record, start[session_start_fields.START_SAVED]))
        start[session_start_fields.START_READ] = saved_read_landed(record, reads)
    return start, reads


def session_start(transcript_path: str | None, cache_path: str | None, goals: Goals) -> Any:
    files = goals.files
    if not transcript_path or not files.is_file(transcript_path):
        return None
    size = files.size(transcript_path)
    offset, start, reads = (
        load_start_cache(cache_path, transcript_path, size, files) if cache_path else (text_lines.FILE_START, None, {})
    )
    begin = offset
    stop = transcript_index.claim(begin, size)
    for raw in transcript_index.lines_from(transcript_path, offset, files):
        if not raw.endswith(text_lines.LINE_END.encode()):
            break
        if stop is not None and offset >= stop:
            transcript_index.mark_behind(START_KIND)
            break
        offset += len(raw)
        start, reads = stepped_start(raw, start, reads)
    transcript_index.settle_claim(stop, offset)
    if cache_path:
        save_start_cache(cache_path, transcript_path, offset, start, reads, files)
    return start


def started_under_the_rule(start: Record, goals: Goals) -> bool:
    effective_at = rule_effective_at(goals)
    return effective_at is None or stamped_since(start.get(session_start_fields.START_AT), effective_at)


def is_page_setup(tool_name: object, tool_input: Record | None) -> bool:
    if tool_name in PAGE_SETUP_TOOLS:
        return True
    command = (tool_input or {}).get(protocol.COMMAND)
    return tool_name == protocol.POWERSHELL and isinstance(command, str) and bool(PAGE_SETUP_COMMAND.match(command))


def session_start_problem(
    tool_name: object, tool_input: Record | None, transcript_path: str | None, session_id: str | None, goals: Goals
) -> messages.Text | None:
    cache = start_cache_path(goals.state_root, session_id) if session_id else None
    start = session_start(transcript_path, cache, goals)
    if start is None or not started_under_the_rule(start, goals):
        return None
    if start[session_start_fields.START_SAVED] and not start[session_start_fields.START_READ]:
        path = (tool_input or {}).get(protocol.FILE_PATH)
        read_of_it = (
            tool_name == protocol.READ
            and isinstance(path, str)
            and same_path(path, start[session_start_fields.START_SAVED])
        )
        return None if read_of_it else messages.text(UNREAD_START_REASON, path=start[session_start_fields.START_SAVED])
    if goals.recorded_page(session_id) or is_page_setup(tool_name, tool_input):
        return None
    return messages.text(NO_PAGE_REASON)


def unregistered_problem(
    transcript_path: str | None, session_id: str | None, tool_name: object, goals: Goals
) -> messages.Text | None:
    if not goals.rule_in_force:
        return None
    board = goals.registration
    if not board.registered(transcript_path, session_id, goals.state_root):
        return messages.text(BLOCKED, reason=board.unregistered_reason(session_id))
    if tool_name not in CONSENT_FREE_TOOLS and not board.consented(transcript_path, session_id, goals.state_root):
        return messages.text(BLOCKED, reason=board.unconsented_reason(session_id))
    return None


def evaluate(
    tool_name: object,
    transcript_path: str | None,
    session_id: str | None,
    tool_input: Record | None = None,
    *,
    goals: Goals | Adapters,
) -> tuple[str, messages.Text | None]:
    if tool_name in EXEMPT_TOOLS:
        return DEFER, None
    goals = built(goals, process_goals)
    if is_registration_call(tool_name, tool_input, session_id, goals):
        return DEFER, None
    if opened_under_the_rule(transcript_path, goals) and opening_goal(transcript_path, goals) is None:
        return DENY, messages.text(OPENING_REASON)
    if not goals.goal_in_force(transcript_path, goals.state_root, session_id or safe_names.UNKNOWN):
        if cleared_state_read(tool_name, tool_input, session_id, goals):
            return DEFER, None
        return DENY, messages.text(REASON)
    problem = unregistered_problem(transcript_path, session_id, tool_name, goals)
    if problem:
        return DENY, problem
    problem = session_start_problem(tool_name, tool_input, transcript_path, session_id, goals)
    return (DENY, problem) if problem else (DEFER, None)
