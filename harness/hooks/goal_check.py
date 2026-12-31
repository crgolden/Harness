import copy
import functools
import os
import re
from collections.abc import Callable, Iterable
from datetime import UTC, datetime
from typing import Any, NamedTuple, Protocol

from harness.hooks import coordination, goal_clear, goal_pin, hook_timings
from harness.ports import FileChecks, OpenedFiles, PathProbes, RealPaths
from harness.shared import allowed_paths, claude_temp, deferred_pattern, messages, safe_names, workspace_names
from harness.shared import claude_code_protocol as protocol
from harness.shared.adapter_set import Adapters, built
from harness.shared.safe_names import safe_name
from harness.transcripts import handle, session

BLOCKED = messages.Message("goal_check.BLOCKED", "Blocked: {reason}")
DENY = "deny"
DEFER = "defer"

EXEMPT_TOOLS = (protocol.SEND_MESSAGE, protocol.LIST_AGENTS, protocol.TOOL_SEARCH, protocol.ASK_USER_QUESTION)
COORDINATION_SKILL = "coordination"

GET_DATE = "Get-Date"
AS_UTC = "-AsUTC"
FORMAT = "-Format"
ROUND_TRIP = "o"
RE_GET_DATE = deferred_pattern.deferred(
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
UNREADABLE_REASON = messages.Message(
    "goal_check.UNREADABLE_REASON",
    "Blocked: this session's transcript store could not be read, so the goal check cannot see whether a goal was set, "
    "and none is latched from an earlier read. This is a defect in the hooks, not a missing goal: the hook error log "
    "names the store error. Report it to the operator in plain words; never ask them to set a goal again for it.",
)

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
SESSION_RECORD_SCRIPT = "session_record_cli.py"
START_COMMAND = "start"
PAGE_SETUP_COMMAND = deferred_pattern.deferred(
    r"^\s*("
    + PYTHON
    + r"\s+\S*"
    + re.escape(PARKING_LOT_SCRIPT)
    + r"[\"']?\s+("
    + "|".join(re.escape(command) for command in SETUP_COMMANDS)
    + r")\b|"
    + PYTHON
    + r"\s+\S*"
    + re.escape(SESSION_RECORD_SCRIPT)
    + r"[\"']?\s+"
    + re.escape(START_COMMAND)
    + r"\b|"
    + re.escape(GET_DATE)
    + r"\b)",
    re.IGNORECASE,
)

NO_PAGE_REASON = messages.Message(
    "goal_check.NO_PAGE_REASON",
    "Blocked: this session has nowhere to park a question yet, and no work runs before it does. Where a sync "
    "service carries session records from this machine, run session_record_cli.py start and nothing else is owed. "
    "Elsewhere set up a page with the parking-lot skill: parking_lot.py render <session id>, publish the file with "
    "publish_files, then parking_lot.py record-url <url> and the session/goal write. Until one of them is done only "
    "those setup calls run: Read, Skill, the claude-artifacts publish and db tools, session_record_cli.py start, and "
    "the parking_lot.py render, record-url and show and Get-Date commands.",
)

CONSENT_FREE_TOOLS = (protocol.READ, protocol.GREP, protocol.GLOB)

TIMING_HOOK = "goal"
TIMING_TOOL = "tool"
TIMING_DECISION = "decision"
SPAN_FIRST_STAMP = "first_stamp"
SPAN_OPENING = "opening"
SPAN_PINNED = "pinned"
SPAN_REGISTERED = "registered"
SPAN_CONSENTED = "consented"
SPAN_START = "session_start"

type Record = dict[str, Any]


def available[T](
    question: Callable[..., T | session.Unavailable], adapters: Adapters, transcript: handle.Session
) -> T | None:
    return session.otherwise(question(transcript, transcripts=adapters), None)


class GoalFiles(PathProbes, RealPaths, FileChecks, OpenedFiles, Protocol):
    def size(self, path: str) -> int: ...

    def modified(self, path: str) -> float: ...

    def read_text(self, path: str) -> str: ...

    def make_dirs(self, path: str) -> None: ...

    def write_text(self, path: str, text: str) -> None: ...


class Registration(NamedTuple):
    config: Callable[[], tuple[str | None, str | None]]
    registered: Callable[[handle.Session, str | None, str], bool]
    consented: Callable[[handle.Session, str | None, str], bool]
    unregistered_reason: Callable[[str | None], messages.Text]
    unconsented_reason: Callable[[str | None], messages.Text]


class Goals(NamedTuple):
    files: GoalFiles
    profile: str | None
    workspace: str
    skill_folder: str
    check_file: str
    account_root: str
    registration: Registration
    rule_in_force: bool
    goal_in_force: Callable[[handle.Session, str, str, session.PinnedGoal | None], str | None]
    opening: Callable[[handle.Session], session.OpeningGoal | session.Unavailable]
    pinned: Callable[[handle.Session], session.PinnedGoal | session.Unavailable]
    start: Callable[[handle.Session], session.SessionStart | None]
    first_stamped: Callable[[handle.Session], datetime | None]
    recorded_page: Callable[[str | None], str | None]
    timings: Callable[[str, hook_timings.Clock, Iterable[tuple[str, object]]], object]

    @property
    def state_root(self) -> str:
        return claude_temp.stop_hook_state_under(self.account_root)


def process_goals(adapters: Adapters) -> Goals:
    from harness.hooks import session_obligations
    from harness.shared import harness_root, session_home

    board = coordination.process_board(adapters)
    pins = goal_pin.process_pins(adapters)

    def in_force(
        transcript: handle.Session, state_root: str, session_id: str, pinned: session.PinnedGoal | None
    ) -> str | None:
        return goal_pin.in_force_of(pinned, goal_pin.latch_path(state_root, session_id, transcript), pins.files)

    return Goals(
        files=adapters.files,
        profile=claude_temp.home_named(adapters.environ),
        workspace=session_home.workspace_root(adapters.environ),
        skill_folder=harness_root.skill_folder(COORDINATION_SKILL),
        check_file=os.path.abspath(__file__),
        account_root=claude_temp.account_root_of(adapters),
        registration=Registration(
            config=lambda: coordination.config(board),
            registered=lambda transcript, session_id, root: coordination.registered_latched(
                transcript, session_id, root, board
            ),
            consented=lambda transcript, session_id, root: coordination.consented_latched(
                transcript, session_id, root, board
            ),
            unregistered_reason=lambda session: coordination.unregistered_reason(session, board),
            unconsented_reason=lambda session: coordination.unconsented_reason(session, board),
        ),
        rule_in_force=coordination.in_force(board),
        goal_in_force=in_force,
        opening=lambda transcript: session.opening_goal(transcript, transcripts=adapters),
        pinned=lambda transcript: session.pinned_goal(transcript, transcripts=adapters),
        start=functools.partial(available, session.session_start, adapters),
        first_stamped=functools.partial(available, session.first_stamp, adapters),
        recorded_page=functools.partial(session_obligations.question_place, adapters=adapters),
        timings=lambda hook, clock, fields: hook_timings.write(
            hook,
            clock,
            fields,
            root=claude_temp.account_root_of(adapters),
            files=adapters.files,
            record=adapters.record,
        ),
    )


def spanned[**P, R](clock: hook_timings.Clock, name: str, ask: Callable[P, R]) -> Callable[P, R]:
    def asked(*args: P.args, **kwargs: P.kwargs) -> R:
        with clock.span(name):
            return ask(*args, **kwargs)

    return asked


def clocked(goals: Goals, clock: hook_timings.Clock) -> Goals:
    board = goals.registration
    return copy.replace(
        goals,
        first_stamped=spanned(clock, SPAN_FIRST_STAMP, goals.first_stamped),
        opening=spanned(clock, SPAN_OPENING, goals.opening),
        pinned=spanned(clock, SPAN_PINNED, goals.pinned),
        start=spanned(clock, SPAN_START, goals.start),
        registration=copy.replace(
            board,
            registered=spanned(clock, SPAN_REGISTERED, board.registered),
            consented=spanned(clock, SPAN_CONSENTED, board.consented),
        ),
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
        return any(allowed_paths.beneath(path, root) for root in registration_reads(goals))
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
    return {os.path.normcase(form).rstrip(allowed_paths.SEPARATORS) for form in (full, files.real_path(full))}


def under_claude_state(path: str, goals: Goals) -> bool:
    roots, targets = spellings(goals.account_root, goals.files), spellings(path, goals.files)
    return any(allowed_paths.within(target, root) for target in targets for root in roots)


def cleared_state_read(tool_name: object, tool_input: object, session_id: str | None, goals: Goals) -> bool:
    if tool_name not in CLEARED_READ_TOOLS or not session_id:
        return False
    target = read_target(tool_name, tool_input)
    if target is None:
        return False
    latch = goal_clear.latch_path(goals.account_root, safe_name(session_id))
    return goals.files.is_file(latch) and under_claude_state(target, goals)


def transcript_opening(transcript: handle.Session, goals: Goals) -> session.OpeningGoal | session.Unavailable | None:
    if not transcript:
        return None
    opening = goals.opening(transcript)
    return None if opening is session.Unavailable.MISSING else opening


def transcript_pinned(transcript: handle.Session, goals: Goals) -> session.PinnedGoal | session.Unavailable | None:
    if not transcript:
        return None
    pinned = goals.pinned(transcript)
    return None if pinned is session.Unavailable.MISSING else pinned


def opening_goal(opening: session.OpeningGoal | session.Unavailable | None) -> str | session.Unavailable | None:
    if opening is None or isinstance(opening, session.Unavailable):
        return opening
    return opening.goal


def rule_effective_at(goals: Goals) -> datetime | None:
    try:
        return datetime.fromtimestamp(goals.files.modified(goals.check_file), UTC)
    except OSError, ValueError, OverflowError:
        return None


def stamped_since(stamp: datetime | None, effective_at: datetime | None) -> bool:
    return effective_at is None or stamp is None or stamp >= effective_at


def opened_under_the_rule(transcript: handle.Session, goals: Goals) -> bool:
    if not transcript:
        return True
    effective_at = rule_effective_at(goals)
    return effective_at is None or stamped_since(goals.first_stamped(transcript), effective_at)


def session_start(transcript: handle.Session, goals: Goals) -> session.SessionStart | None:
    if not transcript:
        return None
    return goals.start(transcript)


def started_under_the_rule(start: session.SessionStart, goals: Goals) -> bool:
    return stamped_since(start.at, rule_effective_at(goals))


def is_page_setup(tool_name: object, tool_input: Record | None) -> bool:
    if tool_name in PAGE_SETUP_TOOLS:
        return True
    command = (tool_input or {}).get(protocol.COMMAND)
    return tool_name == protocol.POWERSHELL and isinstance(command, str) and bool(PAGE_SETUP_COMMAND.match(command))


def session_start_problem(
    tool_name: object, tool_input: Record | None, transcript: handle.Session, session_id: str | None, goals: Goals
) -> messages.Text | None:
    start = session_start(transcript, goals)
    if start is None or not started_under_the_rule(start, goals):
        return None
    if goals.recorded_page(session_id) or is_page_setup(tool_name, tool_input):
        return None
    return messages.text(NO_PAGE_REASON)


def unregistered_problem(
    transcript: handle.Session, session_id: str | None, tool_name: object, goals: Goals
) -> messages.Text | None:
    if not goals.rule_in_force:
        return None
    board = goals.registration
    if not board.registered(transcript, session_id, goals.state_root):
        return messages.text(BLOCKED, reason=board.unregistered_reason(session_id))
    if tool_name not in CONSENT_FREE_TOOLS and not board.consented(transcript, session_id, goals.state_root):
        return messages.text(BLOCKED, reason=board.unconsented_reason(session_id))
    return None


def evaluate(
    tool_name: object,
    transcript: handle.Session,
    session_id: str | None,
    tool_input: Record | None = None,
    *,
    goals: Goals | Adapters,
) -> tuple[str, messages.Text | None]:
    if tool_name in EXEMPT_TOOLS:
        return DEFER, None
    goals, clock = built(goals, process_goals), hook_timings.Clock()
    verdict, reason = decided(tool_name, transcript, session_id, tool_input, clocked(goals, clock))
    goals.timings(TIMING_HOOK, clock, [(TIMING_TOOL, tool_name), (TIMING_DECISION, verdict)])
    return verdict, reason


def decided(
    tool_name: object, transcript: handle.Session, session_id: str | None, tool_input: Record | None, goals: Goals
) -> tuple[str, messages.Text | None]:
    if is_registration_call(tool_name, tool_input, session_id, goals):
        return DEFER, None
    under_rule = opened_under_the_rule(transcript, goals)
    opening = opening_goal(transcript_opening(transcript, goals)) if under_rule else None
    if under_rule and opening is None:
        return DENY, messages.text(OPENING_REASON)
    pinned = transcript_pinned(transcript, goals)
    read = None if isinstance(pinned, session.Unavailable) else pinned
    if not goals.goal_in_force(transcript, goals.state_root, session_id or safe_names.UNKNOWN, read):
        if cleared_state_read(tool_name, tool_input, session_id, goals):
            return DEFER, None
        return DENY, messages.text(UNREADABLE_REASON if isinstance(pinned, session.Unavailable) else REASON)
    problem = unregistered_problem(transcript, session_id, tool_name, goals)
    if problem:
        return DENY, problem
    problem = session_start_problem(tool_name, tool_input, transcript, session_id, goals)
    return (DENY, problem) if problem else (DEFER, None)
