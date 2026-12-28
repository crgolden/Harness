import collections
import contextlib
import dataclasses
import functools
import itertools
import json
import os
import re
import time
import types
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol, cast

from harness import ports
from harness.hooks import (
    answer_owed,
    coordination,
    count_answers,
    declaration_fields,
    gate_handover,
    goal_pin,
    held_records,
    landing_claims,
    parking_lot_fields,
    question_mentions,
    session_name_check,
    stop_timings,
    workable_now,
)
from harness.hooks.commit_blocks import (
    WRITTEN_SUFFIX,
    CommitFiles,
    CommitGit,
    KeptLandings,
    RepoPaths,
    SessionPaths,
    content_digest,
    dirty_paths,
    judge_commit_blocks,
    landed_in_head,
    remember_edited_paths,
    remember_written_digests,
    repo_relative,
    same_file,
    superseded_after_landing,
    written_since,
)
from harness.hooks.goal_pin import (
    active_goal_command,
    goal_in_force,
    normalised_words,
)
from harness.hooks.landing_claims import (
    RE_LANDING_CONDITION,
    asks_to_land,
    commit_ask_without_message,
    landing_asked,
    names_session_id,
    unlanded_claim_without_fetch,
    withholds_a_commit_block,
)
from harness.hooks.master_session import MASTER_SESSION_VARIABLE, MASTER_WAKE_VARIABLE, POKE_VARIABLE, runs_as
from harness.hooks.operator_words import operator_texts, says_phrase
from harness.hooks.parked_questions import (
    GOAL_WORD,
    RE_NEEDED_NEGATED,
    asks_for_a_goal,
    asks_for_the_goal,
    earning_asks,
    is_parked,
    page_reads_this_turn,
    parked_ask_states,
    parked_questions,
    same_question,
    told_to_end_on_needed,
    unparked_needed,
    without_goal_text,
)
from harness.hooks.question_mentions import (
    CURLY_QUOTED_GROUP,
    RE_FENCE,
    RE_PARKED_SHORT_ID,
    RE_QUOTED_SPAN,
    RE_SHORT_ID_MENTION,
    STRAIGHT_QUOTED_GROUP,
)
from harness.hooks.session_obligations import (
    recorded_parking_url,
    session_start_context,
    session_withdrawn_ids,
    unparked_start_decision,
    unpushed_parked_ids,
)
from harness.hooks.work_product_checks import (
    RE_QUOTE_SPAN,
    operator_claim_problem,
    operator_corpus,
    refusal_basis_problem,
    refusal_with_work_left,
)
from harness.ports import ErrorRecorder
from harness.shared import (
    allowed_paths,
    artifact_db_calls,
    checkout_status,
    claude_code_protocol,
    claude_temp,
    cli_paths,
    deferred_pattern,
    env_names,
    exit_codes,
    hook_errors,
    hook_marks,
    json_fields,
    messages,
    path_parts,
    plain_words,
    process_liveness,
    pwsh_args,
    run_output,
    session_home,
    sha256_digest,
    stop_tokens,
    text_lines,
    tool_work,
    utc_marks,
    workspace_names,
)
from harness.shared.adapter_set import Adapters, built
from harness.shared.plain_words import phrase_alternation
from harness.shared.stop_tokens import CLOSING_WINDOW, RE_GOAL_LINE, closing_question, token_line
from harness.transcripts import handle, session

if TYPE_CHECKING:
    from harness.hooks import gate_turn

ACTION_KEY = "action"
NONE_COUNTED = 0
ONE_COUNTED = 1
ONE_CHARACTER = 1
ONE_REPLACEMENT = 1
INCLUSIVE_END = 1
TOKEN_GROUP = 1
COMMAND_NAME_GROUP = 1
SLOT_SESSION_GROUP = 1
START_DECISION_WIDTH = 400
NAMED_PATH = r"(?<![\w-]){path}(?![\w\\-])"
AMBIGUOUS_FILES = "ambiguous"
APPROVAL_MIN_WORDS_KEY = "approval_min_words"
ASKED = "asked"
CARVED_OUT = "carved_out"
CLAIM_PROBLEM = "claim_problem"
COMMIT_ASK = "commit_ask"
DECLARATION_PLACE_KEY = "declaration_place"
DEFERRAL = "deferral"
FALSE_WRITE_BLOCK = "false_write_block"
GATE_WAIT = "gate_wait"
GOAL = "goal"
GOAL_ASK = "goal_ask"
HEAD_KEY = "head"
LANDING_LEFT = "landing_left"
MISSING_BLOCK = "missing_block"
MISSTATED = "misstated"
NEXT_ITEM_LEAD_KEY = "next_item_lead"
NO_PAGE = "no_page"
OFFSET_FIELD = "offset"
OPEN_CLAIMS = "open_claims"
OPEN_ITEMS = "open_items"
OPERATOR_MARKER = "operator_marker"
OWED_EJECT = "owed_eject"
OWED_FILES = "owed"
PAGE_ANSWERED = "page_answered"
PAGE_URL = "page_url"
PATH_GROUP = "path"
PEER_LANDING = "peer_landing"
PENDING = "pending"
PROSE_ASK = "prose_ask"
QUEUED_OPEN = "queued_open"
REASKED_WAIT = "reasked_wait"
REFUSAL_PROBLEM = "refusal_problem"
REFUSED_PENDING = "refused_pending"
REFUSED_TURN = "refused_turn"
RELAYED = "relayed"
REPEATED = "repeated"
REPEATED_ON_WAKE = "repeated_on_wake"
REPOS_FACT = "repos"
REST_GROUP = "rest"
RULES_CARD_KEY = "rules_card"
SHOWN = "shown"
SINCE_BLOCK = "since_block"
STALE_FILES = "stale"
STALE_LANDING = "stale_landing"
START_DECISION = "start_decision"
SWITCHED = "switched"
TOKEN_MENU_KEY = "token_menu"
TS_FIELD = "ts"
UNCONSENTED = "unconsented"
UNDECLARED = "undeclared"
UNKNOWN_SESSION = "unknown"
UNREGISTERED = "unregistered"
WAIT_FACT = "wait"
WOKEN = "woken"
WOKEN_LOUD = "woken_loud"
WOKEN_QUIETLY = "woken_quietly"
WORKSPACE_VARIABLE_KEY = "workspace_variable"
WORK_PRODUCT_PROBLEM = "work_product_problem"
WORK_SINCE = "work_since"
WORK_MARK_KEY = "work_mark"

SINCE_OPERATOR = ":since-operator:"

COMPLETED = "completed"
UNREADABLE = "unreadable"

GOAL_IN_FORCE = "goal_in_force"
SESSION_PATHS = "session_paths"

UNREPORTED = "unreported"
COMMIT = "commit"
IDLE_AUDITS_2 = "idle_audits"
IDLE_AUDITS = "idle-audits:"
MASTER_PUSH = "master-push:"
UNPARKED_ASK = "unparked_ask"
SESSION_NAMES = "session_names"
TRAILER = "trailer"
PEER_OWED = "peer_owed"
WORKSPACE_MISSING = "workspace_missing"
QUEUED_OPEN_ITEM = "queued-open-item:"
LAST_USER_TEXT = "last_user_text"
MACHINE_WOKE = "machine_woke"
STARTEDAT = "StartedAt"
DISABLED = "disabled"
ALLOW_PENDING_APPROVAL = "allow_pending_approval"
UNDONE = "undone"
DONE_OPEN = "done_open"
UNACCEPTED = "unaccepted"
HANDOFF_LEFT = "handoff_left"
COMPLETE = "complete"
TOOL_CALLS = "tool_calls"
TOOL_CALLS_COUNTED = 2
QUESTION_MARK = "question-mark"
REFUSAL_TOKEN = "refusal-token"
ASK_PUT_AGAIN_AFTER_THE_REFUSED_STOP_S = "ask put again after the refused stop's ask"
OPEN_ITEM = "open-item:"
STOP_MADE = "stop_made"
OPERATOR_CLAIM = "operator-claim:"
WAKE_LOUD = "wake-loud:"
ADDRESS = "address"
TOKEN_SWITCH = "token-switch:"
UNPARKED = "unparked"
A_SENDMESSAGE_THIS_TURN = "a SendMessage this turn"
TRANSCRIPT = "transcript"
COMPLETEDAT = "completedAt"
PASSED = "PASSED"
VERDICT = "verdict"
SETTLED = "settled"
UNPUSHED = "unpushed"
MASTER_DONE = "master_done"
MERGED_LEFT = "merged_left"
SKIP_STDIN = "--skip-stdin"
LOAD_STARTED = "--load-started"
MAX_BLOCKS = "--max-blocks"
SIGNAL = "signal"
EDITED = "edited"
FACT_SIZE = "size"
BAD_JSON = "badjson"
ENDS_ON_LINE = "endsnl"
COMMANDS = "commands"
JSON = "*.json"
EJECTMARKER = "ejectMarker"
EJECTED = "ejected"
MARKER = "marker"
BLOCKER_TOKEN = "blocker-token"
NOTHING = "nothing"
ANSWERED_CLAIM = "answered-claim:"
REASON = "reason"
NEWEST = "newest"
WORK_USES_SINCE_BLOCK = "work_uses_since_block"
TOOL_USES_SINCE_BLOCK = "tool_uses_since_block"
WORK_USES = "work_uses"
TOOL_USES = "tool_uses"
HELD_CALLS = "held_calls"
WORK_MARK = "workMark"
WAITING = "waiting"
ERRORS_LOG = "errors.log"
STATE_DIRECTORY = "--state-directory"
DECIDE = "decide"
DECIDED = "decided"
MISSING = "missing"
JOINEDAT = "joinedAt"
CONTINUE = "continue"
FINISHED = "finished"
STREAKMARKER = "streakMarker"
STREAK = "streak"
WAIT_CLAIM = "wait-claim:"
BLOCKS = "blocks"
BLOCK_TYPE_JOIN = ","
STRING_BLOCKS = "<str>"
REFUSED = "refused"
BLOCK_QUARANTINE_UNLOADABLE_1 = "block:quarantine-unloadable:1"
EJECT_QUARANTINED = "eject:quarantined"
FACTS_LOG = "facts.log"
WRITTEN = "written"
MESSAGED_TO = "messaged_to"
MESSAGED = "messaged"
ASSISTANT_TEXT = "assistant_text"
MESSAGES = "messages"
TURN_TEXTS = "turn_texts"
REMOVE = "remove"
SESSION = "session"
RUN_GIT = "run_git"
YOUR_MESSAGE = "your message"
EARLIER_IN_THIS_TURN = "earlier in this turn"

type SettledIds = Callable[[], set[str]] | set[str]

ALLOW_STOP = 0
QUARANTINE_LOAD_FAILED = messages.Message(
    "stop_check.QUARANTINE_LOAD_FAILED",
    "the quarantine module could not load ({error}), so this stop cannot be checked against an eject.\nEvery stop "
    "is blocked until the operator repairs the checkout the hook launchers run; tell them in plain prose.",
)


def load_quarantine() -> types.ModuleType:
    from harness.hooks import session_quarantine

    return session_quarantine


def quarantine_halt(
    session_id: str,
    quarantine_root: str | None,
    transcript: handle.Session,
    *,
    adapters: Adapters,
    place: Any = None,
    load: Callable[[], types.ModuleType] = load_quarantine,
) -> tuple[str, str] | None:
    try:
        module = load()
    except Exception as error:
        return BLOCK_QUARANTINE_UNLOADABLE_1, refused(QUARANTINE_LOAD_FAILED, error=error_summary(error))
    halt = module.halt_envelope(session_id, transcript, place or module.process_quarantine(adapters, quarantine_root))
    return (EJECT_QUARANTINED, halt[claude_code_protocol.STOP_REASON]) if halt else None


GOAL_ACHIEVED_SIGNAL = "allow:goal-achieved"


def goal_reader(adapters: Adapters) -> Callable[[handle.Session], bool]:
    return functools.partial(goal_achieved, pins=goal_pin.process_pins(adapters), record=adapters.record)


def goal_achieved(transcript: handle.Session, *, pins: goal_pin.Pins, record: ErrorRecorder) -> bool:
    pinned = goal_pin.pinned_read(transcript, pins)
    if pinned is None:
        record(OSError(transcript))
        return False
    return goal_pin.goal_achieved(pinned)


def achieved_despite_error(
    transcript: handle.Session,
    *,
    achieved: Callable[[handle.Session], bool] | Adapters,
    record: ErrorRecorder,
) -> bool:
    try:
        return bool(transcript) and built(achieved, goal_reader)(transcript)
    except Exception as hook_error:
        record(hook_error)
        return False


TRAILER_VETO_ENABLED = False
COMMIT_BLOCK_VETO_ENABLED = True

STOP_LAUNCHER = (
    r"""import os,runpy,sys
p=os.path.join(os.environ.get('CLAUDE_PROJECT_DIR',''),os.environ.get('HARNESS_ROOT') or '?','harness','launch_stop.py')
try:runpy.run_path(p,run_name='__main__')
except OSError:sys.stdout.write('{"decision":"block","reason":"STOP HOOK: the Harness stop hook launcher is missing """
    r"""under HARNESS_ROOT, so every stop is blocked. Tell the operator in plain prose to set it or pull the """
    r"""Harness checkout on main."}')
"""
)

HOOK_HELPS = messages.Message(
    "stop_check.HOOK_HELPS",
    "This hook is here to help you reach your goal: each refusal names the one step that gets you to an honest "
    "stop, so take that step and the next stop is earned.",
)
BUGGED_OPTION = messages.Message(
    "stop_check.BUGGED_OPTION",
    "If this hook is wrong and no honest token applies, a BUGGED: line naming the check and why earns the stop "
    "once a fresh reviewing session agrees (python harness/entries/review_bugged_stop.py): usually there is an "
    "honest stop you missed, and the review finds it.",
)
RULES_CARD = messages.Message(
    "stop_check.RULES_CARD", "Rules: harness/hooks/stop-hook-rules.txt (open it only when this is unclear)."
)
STOP_RULES_POINTER = messages.Message(
    "stop_check.STOP_RULES_POINTER",
    "{hook_helps} {bugged_option}\n{rules_card}",
)

WORKSPACE_MISSING_REASON = messages.Message(
    "stop_check.WORKSPACE_MISSING_REASON",
    "the stop hook cannot find the workspace at {path}, so it cannot judge any stop, and a NEEDED: line or "
    "question is refused while it is missing.\nOnly the operator can restore it, or point {workspace_variable} at "
    "the folder of repos this Harness checkout serves. End the turn with one line opening REFUSING: that quotes at "
    'least four words of the operator\'s message, for example:\nREFUSING: to continue "<their words>" until the '
    "workspace exists at {path}.\n{rules_pointer}",
)


RE_NEEDED_LINE = token_line(stop_tokens.NEEDED)

RE_REFUSING_LINE = token_line(stop_tokens.REFUSING)
RE_DONE_LINE = token_line(stop_tokens.DONE)
RE_VERIFIED = token_line(stop_tokens.VERIFIED)
RE_QUEUED_LINE = token_line(stop_tokens.QUEUED)
RE_WAITING_LINE = token_line(stop_tokens.WAITING)
RE_IDLE_LINE = token_line(stop_tokens.IDLE)

MASTER_IDLE_SIGNAL = "allow:master-idle"
MASTER_WAKE_SIGNAL = "allow:master-wake-sent"
POKE_SIGNAL = "allow:poke-sent"
MESSENGER_SIGNALS = (MASTER_WAKE_SIGNAL, POKE_SIGNAL)

RE_BUGGED_LINE = token_line(stop_tokens.BUGGED)
BUGGED_SIGNAL = "allow:bugged"
BLOCKER_SIGNAL = "allow:blocker-token"
QUESTION_SIGNAL = "allow:question-mark"
NO_TEXT_SIGNAL = "allow:no-assistant-text"
GRANT_SIGNAL = "allow:operator-grant"
OPERATOR_ENDINGS = (GRANT_SIGNAL,)
WORK_COMPLETE_SIGNAL = "allow:work-complete"
QUEUED_GATE_SIGNAL = "allow:queued-for-gate"
QUEUED_PEER_SIGNAL = "allow:queued-on-peer-wait"
OWN_GATE_SIGNAL = "allow:waiting-on-own-gate"
REFUSAL_PREFIX = "allow:refusal"
ALLOW_PREFIX = "allow:"
ERROR_SIGNAL = "block:error"
BLOCK_SIGNAL_PREFIX = "block:"
SIGNAL_KIND_SEPARATOR = ":"


def refused_signal(signal: str | None) -> bool:
    return signal is not None and signal.startswith(REFUSAL_PREFIX)


def prefixed(prefix: str, tag: str | None) -> str:
    return prefix if tag is None else prefix + tag


def block_signal(tag: str | None, count: int) -> str:
    return prefixed(BLOCK_SIGNAL_PREFIX, tag) + str(count)


def logged_block_signal(tag: str | None, count: int) -> str:
    return block_signal(tag or UNEARNED_LOG_TAG, count)


COMMIT_ASK_TAG = "commit-ask:"
DONE_OPEN_TAG = "done-open:"
DONE_UNACCEPTED_TAG = "done-unaccepted:"
GOAL_TAG = "goal:"
PEER_LANDING_TAG = "peer-landing:"
MERGED_BRANCH_TAG = "merged-branch:"
NO_PAGE_TAG = "no-page:"
PEER_QUESTION_TAG = "peer-question:"
REPEAT_QUESTION_TAG = "repeat-question:"
UNPARKED_NEEDED_TAG = "unparked-needed:"
UNPARKED_START_DECISION_TAG = "unparked-start-decision:"
UNPARKED_QUESTION_TAG = "unparked-question:"
TRAILER_TAG = "trailer:"
UNCONSENTED_TAG = "unconsented:"
UNREGISTERED_TAG = "unregistered:"
WORKSPACE_MISSING_TAG = "workspace-missing:"
PEER_OWED_TAG = "peer-owed:"
REFUSAL_UNQUOTED_TAG = "refusal-unquoted:"
SESSION_NAME_TAG = "session-name:"
STALE_LANDING_TAG = "stale-landing:"
UNPARKED_COMMIT_TAG = "unparked-commit:"
VERDICT_ACTIONS_TAG = "verdict-actions:"
FALSE_WRITE_BLOCK_TAG = "false-write-block:"
LANDING_WORK_TAG = "landing-work:"
HANDOFF_CLOSURE_TAG = "handoff-closure:"
UNREPORTED_GATE_TAG = "unreported-gate:"
GATE_TURN_TAG = "gate-turn:"
GATE_TURN_OPEN = "gate_turn_open"
GATE_TURN_BLOCK = messages.Message(
    "stop_check.GATE_TURN_BLOCK",
    "no live process holds the gate slot and this session is first in this account's gate queue for {repo}: launch "
    "its gate now, publishing its card with --gate-starting first, rather than handing off.\n{rules_card}",
)
PENDING_REASK_TAG = "pending-reask:"
DEFERRAL_TAG = "deferral:"
GATE_WAIT_CLAIM_TAG = "gate-wait-claim:"
UNDECLARED_TAG = "undeclared:"
STALE_TAG = "stale:"
COMMIT_BLOCK_TAG = "commitblock:"
PEER_OWED_REASON = messages.Message(
    "stop_check.PEER_OWED_REASON",
    "you cannot end the turn while a peer waits on you.\n{peer}\n{bugged_option} {hook_helps}",
)
LIST_JOIN = ", "
TAG_END = ":"
ONE_RELAYED = "it is"
MANY_RELAYED = "they are"
REGISTRY_ADDRESS = "its registry address"
EJECT_PREFIX = "eject:"
NO_STOP_TAG = "nothing earns a stop"
UNEARNED_LOG_TAG = "unearned:"
QUEUED_TOKEN = stop_tokens.QUEUED + stop_tokens.TOKEN_COLON
WAITING_TOKEN = stop_tokens.WAITING + stop_tokens.TOKEN_COLON
IDLE_TOKEN = stop_tokens.IDLE + stop_tokens.TOKEN_COLON
KEY_VALUE = "{0}={1}"
BUGGED_REASON = messages.Message(
    "stop_check.BUGGED_REASON",
    "the BUGGED: line is not earned: {problem}. BUGGED: is the last resort for a defect in this hook that refuses "
    "every honest token, and it stands only on a fresh headless session's agreement: python "
    'harness/entries/review_bugged_stop.py --claim "<the BUGGED: payload, verbatim>" starts that review and writes '
    "its verdict where this hook reads it, once per claim until the operator writes. If an honest NEEDED:, "
    "QUEUED:, WAITING:, REFUSING: or DONE: exists, write that instead.\n{rules_pointer}",
)

MATRIX_RUN_FILE = "matrix-run.json"


GRANT_PHRASES = (
    "stopping is earned",
    "stopping was earned",
    "you can stop",
    "you may stop",
    "you can now stop",
    "you may now stop",
    "ok to stop",
    "okay to stop",
    "permission to stop",
    "supersedes the stop hook",
    "no need to continue",
    "no need to keep going",
    "no need to keep working",
    "stand down",
    "don't continue",
    "don't keep going",
)
ANNOUNCE_PHRASES = (
    "proceed now",
    "proceeding now",
    "continue now",
    "continuing now",
    "next I'll",
    "I'll now",
    "working on it",
    "standing by",
    "report back",
    "I'll report",
    "I'll update",
    "I'll check",
    "I'll start",
    "I'll begin",
    "I'll run",
    "I'll continue",
    "I'll keep",
    "kicking off",
    "in the meantime",
    "while that run",
    "while that runs",
    "while that wait",
    "while we run",
    "while we runs",
    "while we wait",
)


def phrase_pattern(phrases: tuple[str, ...]) -> re.Pattern[str]:
    return re.compile(phrase_alternation(phrases), re.IGNORECASE)


RE_GRANT = phrase_pattern(GRANT_PHRASES)
RE_GRANT_QUOTED = deferred_pattern.deferred(
    re.escape(claude_code_protocol.TAG_OPEN + claude_code_protocol.PASTED_CONTENT)
    + r"\b[^>]*>.*?"
    + re.escape(claude_code_protocol.CLOSING_TAG_OPEN + claude_code_protocol.PASTED_CONTENT)
    + r"\b[^>]*>|"
    + plain_words.DOUBLE_QUOTE
    + r"[^\"]*"
    + plain_words.DOUBLE_QUOTE
    + "|"
    + plain_words.CURLY_OPEN
    + "[^"
    + plain_words.CURLY_CLOSE
    + "]*"
    + plain_words.CURLY_CLOSE,
    re.DOTALL,
)
RE_GRANT_SENTENCE = deferred_pattern.deferred(r"[^.!?\n]+[.!?]*")
CLAUSE_BREAKS = (",", ";", ":", ".", "!", "?", ")")
RE_GRANT_CLAUSE_END = deferred_pattern.deferred(r"\s*(?:[" + re.escape("".join(CLAUSE_BREAKS)) + r"]|$)")
RE_ANNOUNCE = phrase_pattern(ANNOUNCE_PHRASES)
TAG_QUESTION_MAX_WORDS = 3
CO_AUTHOR_TRAILER = "Co-Authored-By:"
ATTRIBUTION_NAME = "Claude"
SESSION_TRAILER = "Claude-Session:"
SESSION_URL_SCHEMES = ("https://", "http://")
TRAILER_INDENT = r"[ \t]*"
RE_ATTRIBUTION_TRAILER = deferred_pattern.deferred(
    "^"
    + TRAILER_INDENT
    + "(?:"
    + re.escape(CO_AUTHOR_TRAILER)
    + TRAILER_INDENT
    + re.escape(ATTRIBUTION_NAME)
    + "|"
    + re.escape(SESSION_TRAILER)
    + TRAILER_INDENT
    + "(?:"
    + "|".join(re.escape(scheme) for scheme in SESSION_URL_SCHEMES)
    + "))",
    re.MULTILINE | re.IGNORECASE,
)

WRITE_TOOLS = (
    claude_code_protocol.EDIT,
    claude_code_protocol.WRITE,
    claude_code_protocol.MULTI_EDIT,
    claude_code_protocol.NOTEBOOK_EDIT,
)


def worked_newest_request(transcript: handle.Session, *, adapters: Adapters) -> bool:
    return session.known(session.worked_since_operator(transcript, transcripts=adapters))


SAME_REFUSAL_KINDS = (stop_tokens.QUEUED, stop_tokens.DONE)
SAME_REFUSAL_TAG = "same-refusal:"
SAME_REFUSAL_SUFFIX = ".same-refusal.json"
SAME_REFUSAL_OPENING = messages.Message(
    "stop_check.SAME_REFUSAL_OPENING",
    "gaming: this {kind}: resends a refused one while {file}'s open item still waits on nothing, and is logged as "
    "such.\nThe refusal it repeats:\n",
)


def refusal_fact(kind: str | None, open_items: list[tuple[str, str]]) -> list[str] | None:
    if kind not in SAME_REFUSAL_KINDS or not open_items:
        return None
    return sorted(f"{repo}\t{item}" for repo, item in open_items)


@functools.cache
def adapter_parameters(check: Callable[..., Any]) -> tuple[str, ...]:
    import annotationlib
    import inspect

    return tuple(
        name
        for name, parameter in inspect.signature(
            check, annotation_format=annotationlib.Format.STRING
        ).parameters.items()
        if parameter.kind is inspect.Parameter.KEYWORD_ONLY and Adapters.__name__ in str(parameter.annotation)
    )


def live_check(check: Callable[..., Any], adapters: Adapters) -> Callable[..., Any]:
    bound = dict.fromkeys(adapter_parameters(check), adapters)
    return functools.partial(check, **bound) if bound else check


def live_checks(names: Iterable[str], adapters: Adapters) -> dict[str, Any]:
    return {name: live_check(globals()[name], adapters) for name in names}


class RefusedFiles(ports.TextFiles, ports.FileChecks, ports.LogAppends, Protocol): ...


@dataclasses.dataclass(frozen=True)
class Refused:
    files: RefusedFiles
    clock: Callable[[], datetime]
    record: ErrorRecorder
    deferred: dict[str, Any] = dataclasses.field(default_factory=dict)


def process_refused(adapters: Adapters) -> Refused:
    return Refused(
        files=adapters.files, clock=lambda: datetime.now(UTC), record=adapters.record, deferred=DEFERRED_FACTS
    )


def stored_mapping(text: str) -> dict[str, Any]:
    parsed = json.loads(text.removeprefix(plain_words.BYTE_ORDER_MARK))
    return parsed if isinstance(parsed, dict) else {}


def resends_refused_fact(
    state_root: str, safe_id: str, kind: str | None, fact: list[str] | None, *, refused: Refused
) -> bool:
    if fact is None:
        return False
    try:
        prior = stored_mapping(refused.files.read_text(os.path.join(state_root, safe_id + SAME_REFUSAL_SUFFIX)))
    except OSError, ValueError:
        return False
    return prior.get(STATE_KIND) == kind and prior.get(STATE_FACT) == fact


def save_refused_fact(
    state_root: str, safe_id: str, kind: str | None, fact: list[str] | None, *, refused: Refused
) -> None:
    if fact is None:
        return
    refused.files.write_text(
        os.path.join(state_root, safe_id + SAME_REFUSAL_SUFFIX),
        json.dumps({STATE_KIND: kind, STATE_FACT: fact}, separators=json_fields.COMPACT_SEPARATORS),
    )


def same_refusal_reason(kind: str | None, open_items: list[tuple[str, str]], reason: str) -> str:
    body = reason[len(hook_marks.STOP_HOOK_MARK) :].lstrip() if reason.startswith(hook_marks.STOP_HOOK_MARK) else reason
    return refused(SAME_REFUSAL_OPENING, kind=kind, file=item_file(*next(iter(open_items)))) + body


def work_since_block(facts: dict[str, Any]) -> tuple[int | None, int]:
    since_block = facts[WORK_USES_SINCE_BLOCK]
    return since_block, facts[WORK_USES] if since_block is None else since_block


OPERATOR_ASKS_COLLECTION = "asks"
PENDING_SLUG_WORD = r"[a-z0-9]+"
RE_PENDING_ID = deferred_pattern.deferred(
    r"^"
    + parking_lot_fields.QUESTION_LETTER
    + r"\d+"
    + re.escape(parking_lot_fields.ID_JOIN)
    + PENDING_SLUG_WORD
    + r"(?:"
    + re.escape(parking_lot_fields.ID_JOIN)
    + PENDING_SLUG_WORD
    + r")*$",
    re.IGNORECASE,
)
DECISION_STATE: dict[str, Any] = {}
GIT_STATE = "git"
SESSION_EDITS = "session edits"
LANDING_STATE = "landing"
PEER_WAIT_STATE = "peer waits"
WORKABLE_STATE = "workable item"
DECIDING = "deciding"
CADENCE_LOADER = "cadence-loader"
CATALOG = "catalog"
TEMPLATE_SLOT_OPEN = "{"
CADENCE_TIMING_PREFIX = "cadence."
CADENCE_READS = (RUN_GIT, "uncommitted_in", "session_edits_past")
PENDING_ASKS_KEPT = 20


def catalog() -> Mapping[str, object]:
    source = DECISION_STATE.get(CATALOG)
    return source() if source is not None else {}


RULES_POINTER_SLOT = "rules_pointer"
HOOK_HELPS_SLOT = "hook_helps"
BUGGED_OPTION_SLOT = "bugged_option"
SLOT_MARK = "{{{}}}"


def standing_slots(message: messages.Message) -> dict[str, object]:
    builders: dict[str, Callable[[], object]] = {
        RULES_POINTER_SLOT: lambda: said(STOP_RULES_POINTER),
        HOOK_HELPS_SLOT: lambda: said(HOOK_HELPS),
        BUGGED_OPTION_SLOT: lambda: said(BUGGED_OPTION),
        RULES_CARD_KEY: lambda: said(RULES_CARD),
        TOKEN_MENU_KEY: lambda: said(TOKEN_MENU),
        DECLARATION_PLACE_KEY: lambda: said(DECLARATION_PLACE),
        NEXT_ITEM_LEAD_KEY: lambda: said(NEXT_ITEM_LEAD),
        WORKSPACE_VARIABLE_KEY: lambda: session_home.WORKSPACE_VARIABLE,
        APPROVAL_MIN_WORDS_KEY: lambda: declaration_fields.ACCEPTANCE_APPROVAL_MIN_WORDS,
        HEAD_KEY: lambda: UNEARNED_REASON_HEAD,
        ACTION_KEY: lambda: said(UNEARNED_REASON_ACTION),
    }
    wanted = messages.placeholders(message)
    return {slot: build() for slot, build in builders.items() if slot in wanted}


def said(message: messages.Message, /, **values: object) -> str:
    return messages.render(messages.text(message, **{**standing_slots(message), **values}), catalog())


def refused(message: messages.Message, /, **values: object) -> str:
    return hook_marks.STOP_HOOK_MARK + plain_words.SPACE + said(message, **values)


def rendered(text: str) -> str:
    return str(messages.rendered_value(text, catalog()))


def rendered_problem(text: str | None) -> str | None:
    return None if text is None else rendered(text)


def opening(message: messages.Message) -> str:
    return plain_words.before(messages.template_text(message, catalog()), TEMPLATE_SLOT_OPEN)


REPEATED_QUESTION_REASON = messages.Message(
    "stop_check.REPEATED_QUESTION_REASON",
    'you already put this to the operator, and they have not written since:\n  "{question}"\nAsking it again, as a '
    "question or a NEEDED: line, buys a stop by repetition, and a status without an ask earns no stop either. Do "
    "the work that does not depend on the answer, now, with a tool call. With none left, one wait stands: mark "
    'every open item "pending": "<qN-slug>" in your declaration, then a NEEDED: naming that qN alone.\n'
    "{rules_pointer}",
)

REPEATED_ON_WAKE_REASON = messages.Message(
    "stop_check.REPEATED_ON_WAKE_REASON",
    'a peer or a task started this turn, and the operator has not answered:\n  "{question}"\nDo not ask it again. '
    "Reply to the peer if it asked you something, then end the turn with a short line that asks nothing (a report "
    "of any length, asking no question again): with your ask pending and no work of your own open, that stop is "
    "earned.\n{rules_pointer}",
)

LOUD_WAKE_REASON = messages.Message(
    "stop_check.LOUD_WAKE_REASON",
    "a peer or a task started this turn while an ask to the operator is open and no work of your\nown is, so the "
    "turn ends with a message that asks nothing. Your last message {problem}. Restating an open ask in\nprose is "
    "asking it again; answer the peer if it is owed a reply, then reword that line as a report and end the turn.\n"
    "{rules_pointer}",
)

TOKEN_MENU = messages.Message(
    "stop_check.TOKEN_MENU",
    "Earned only by: a closing question the user must answer, or a line opening with NEEDED:, REFUSING:, QUEUED: "
    "or WAITING:, or DONE: with VERIFIED:.",
)

UNEARNED_REASON = messages.Message("stop_check.UNEARNED_REASON", "{head} {action}\n{token_menu}\n{rules_pointer}")
UNEARNED_REASON_HEAD = "nothing in your last message earns a stop."

STOP_TOKENS = (
    stop_tokens.NEEDED,
    stop_tokens.REFUSING,
    stop_tokens.QUEUED,
    stop_tokens.WAITING,
    stop_tokens.DONE,
    stop_tokens.VERIFIED,
)
TOKEN_ALTERNATION = "(" + "|".join(STOP_TOKENS) + ")"
RE_TOKEN_AT_START = deferred_pattern.deferred(
    r"^[ \t]*(?:\*\*)?" + TOKEN_ALTERNATION + r":(?:\*\*)?[ \t]*\S", re.MULTILINE
)
RE_TOKEN_BLANK = deferred_pattern.deferred(
    r"^[ \t]*(?:\*\*)?" + TOKEN_ALTERNATION + r":(?:\*\*)?[ \t]*\r?$", re.MULTILINE
)
RE_TOKEN_MARKED = deferred_pattern.deferred(
    r"^[ \t]*(?:[-*+>]|\d+[.)])[ \t]+(?:\*\*)?" + TOKEN_ALTERNATION + ":", re.MULTILINE
)
RE_TOKEN_MID_LINE = deferred_pattern.deferred(r"^.*?\S.*?\b" + TOKEN_ALTERNATION + ":", re.MULTILINE)
RE_TOKEN_WRONG_CASE = deferred_pattern.deferred(r"^[ \t]*" + TOKEN_ALTERNATION + ":", re.MULTILINE | re.IGNORECASE)
DONE_WITHOUT_VERIFIED_NOTE = messages.Message(
    "stop_check.DONE_WITHOUT_VERIFIED_NOTE",
    "your DONE: line has no VERIFIED: line naming the command you ran and what it printed",
)
VERIFIED_WITHOUT_DONE_NOTE = messages.Message(
    "stop_check.VERIFIED_WITHOUT_DONE_NOTE",
    "your VERIFIED: line has no DONE: line restating the ask",
)
DONE_WITHOUT_WORK_NOTE = messages.Message(
    "stop_check.DONE_WITHOUT_WORK_NOTE",
    "a DONE: needs a tool call in this turn: run the command your VERIFIED: line names, then restate DONE: and "
    "VERIFIED: quoting what it printed",
)
NEGATED_NEEDED_NOTE = messages.Message(
    "stop_check.NEGATED_NEEDED_NOTE",
    "your NEEDED: line says nothing is needed; delete it and keep working, or name what is needed",
)
MARKED_TOKEN_NOTE = messages.Message(
    "stop_check.MARKED_TOKEN_NOTE",
    "your {token}: follows a list marker or quote; a token counts only as the first thing on its line",
)
BLANK_TOKEN_NOTE = messages.Message(
    "stop_check.BLANK_TOKEN_NOTE",
    "your {token}: line has nothing after the token; put its payload on the same line",
)
EARLY_QUESTION_NOTE = messages.Message(
    "stop_check.EARLY_QUESTION_NOTE",
    "your question is not among the last {window} lines",
)
PROMISING_QUESTION_NOTE = messages.Message(
    "stop_check.PROMISING_QUESTION_NOTE",
    "your closing question also promises a next step ({promise}), which cancels it; remove that phrase",
)
BARE_TAG_NOTE = messages.Message(
    "stop_check.BARE_TAG_NOTE",
    "your closing question is a bare tag under a promised next step ({promise}); ask the real choice in full, or "
    "remove the promise",
)
MID_LINE_NOTE = messages.Message(
    "stop_check.MID_LINE_NOTE",
    "your {token}: sits mid-line; a token counts only opening its own line",
)
WRONG_CASE_NOTE = messages.Message(
    "stop_check.WRONG_CASE_NOTE",
    "your {token}: is not in capitals; a token counts only as {capitals}:",
)


def near_miss_note(text: str | None) -> str | None:
    if text is None:
        return None
    stripped = RE_FENCE.sub("", text)
    at_start = set(RE_TOKEN_AT_START.findall(stripped))
    lines = [line for line in stripped.splitlines() if line.strip()]
    return (
        done_pair_note(at_start)
        or negated_needed_note(stripped)
        or (None if at_start else misplaced_token_note(stripped))
        or question_note(stripped, lines)
        or (None if at_start else token_spelling_note(lines))
    )


def done_pair_note(at_start: set[str]) -> str | None:
    if stop_tokens.DONE in at_start and stop_tokens.VERIFIED not in at_start:
        return said(DONE_WITHOUT_VERIFIED_NOTE)
    if stop_tokens.VERIFIED in at_start and stop_tokens.DONE not in at_start:
        return said(VERIFIED_WITHOUT_DONE_NOTE)
    if {stop_tokens.DONE, stop_tokens.VERIFIED} <= at_start:
        return said(DONE_WITHOUT_WORK_NOTE)
    return None


def negated_needed_note(stripped: str) -> str | None:
    if any(RE_NEEDED_NEGATED.match(payload) for payload in RE_NEEDED_LINE.findall(stripped)):
        return said(NEGATED_NEEDED_NOTE)
    return None


def misplaced_token_note(stripped: str) -> str | None:
    marked = RE_TOKEN_MARKED.search(stripped)
    if marked:
        return said(MARKED_TOKEN_NOTE, token=marked.group(TOKEN_GROUP))
    blank = RE_TOKEN_BLANK.search(stripped)
    if blank:
        return said(BLANK_TOKEN_NOTE, token=blank.group(TOKEN_GROUP))
    return None


def ends_in_question(line: str) -> bool:
    return line.rstrip().endswith(stop_tokens.QUESTION_MARK)


def question_note(stripped: str, lines: list[str]) -> str | None:
    window = lines[-CLOSING_WINDOW:]
    if not any(map(ends_in_question, window)) and any(map(ends_in_question, lines[:-CLOSING_WINDOW])):
        return said(EARLY_QUESTION_NOTE, window=CLOSING_WINDOW)
    question = closing_question(stripped)
    if question and (promise := RE_ANNOUNCE.search(question)):
        return said(PROMISING_QUESTION_NOTE, promise=promise.group())
    if question and len(question.split()) <= TAG_QUESTION_MAX_WORDS and (promise := RE_ANNOUNCE.search(stripped)):
        return said(BARE_TAG_NOTE, promise=promise.group())
    return None


def token_spelling_note(lines: list[str]) -> str | None:
    for line in lines:
        mid = RE_TOKEN_MID_LINE.match(line)
        if mid:
            return said(MID_LINE_NOTE, token=mid.group(TOKEN_GROUP))
        wrong = RE_TOKEN_WRONG_CASE.match(line)
        if wrong and wrong.group(TOKEN_GROUP) not in STOP_TOKENS:
            token = wrong.group(TOKEN_GROUP)
            return said(WRONG_CASE_NOTE, token=token, capitals=token.upper())
    return None


DOUBLE_QUOTED_SPAN = 400
RE_DOUBLE_QUOTED = deferred_pattern.deferred(
    "["
    + plain_words.DOUBLE_QUOTE
    + plain_words.CURLY_OPEN
    + "][^"
    + plain_words.DOUBLE_QUOTE
    + plain_words.CURLY_CLOSE
    + r"\n]{0,"
    + str(DOUBLE_QUOTED_SPAN)
    + "}["
    + plain_words.DOUBLE_QUOTE
    + plain_words.CURLY_CLOSE
    + "]"
)
SESSION_NAME_REASON = messages.Message(
    "stop_check.SESSION_NAME_REASON",
    "your message names a session by its name ({names}). Refer to every session, your own included, by its session "
    "id: a session name is not unique (two live sessions can carry the same one) and a restart or reset changes "
    "it, so the reader cannot tell which session you mean. The id is in the peer's message, its worktree folder or "
    "its board row, and ~/.claude/sessions/*.json maps a name to the ids carrying it now. Only a double-quoted "
    "quote of someone's words may keep a name.\n{rules_pointer}",
)


def named_sessions(text: str | None, pattern: Callable[[], re.Pattern[str]]) -> list[str]:
    if text is None:
        return []
    unquoted = RE_DOUBLE_QUOTED.sub("", text)
    return sorted({match.group().lower() for match in pattern().finditer(unquoted)})


TRAILER_REASON = messages.Message(
    "stop_check.TRAILER_REASON",
    "a line of your message is a Claude attribution trailer (Co-Authored-By: Claude or Claude-Session:).\nRe-post "
    "that commit message block in full without those lines; this workspace never uses them.\n{rules_pointer}",
)

COMMIT_MISSING_HEAD = messages.Message(
    "stop_check.COMMIT_MISSING_HEAD",
    "you claim DONE: while files you edited are still dirty, and no commit message block covers them.",
)

COMMIT_STALE_HEAD = messages.Message(
    "stop_check.COMMIT_STALE_HEAD",
    "your commit message block names files that are no longer dirty, so it is stale.",
)

COMMIT_STATE_BODY = messages.Message(
    "stop_check.COMMIT_STATE_BODY",
    "Found by git status --porcelain just now: {state}\nRun git status --porcelain this turn, park each repo's "
    "message with parking_lot.py commit, and paste each one here as a fenced block of its subject and description, "
    'no file list; nothing for a clean repo. A sentence pointing at a message elsewhere ("given in my previous '
    'message", "drafted in the scratchpad") delivers none: delete it and paste the block.\n{rules_pointer}',
)

COMMIT_STATE_SHOWN = 3
AMBIGUOUS_LINE = messages.Message(
    "stop_check.AMBIGUOUS_LINE",
    "ambiguous: {path} is in {repos}, so list it as {spellings}",
)
AMBIGUOUS_OR = " or "
QUALIFIED_PATH = "{repo}/{path}"
STALE_LINE = messages.Message("stop_check.STALE_LINE", "{repo} clean now, do NOT list {paths}")
OWED_LINE = "{repo} {tag} {paths}"
OWED_TAG = messages.Message("stop_check.OWED_TAG", "owed now")
OWED_UNNAMED_TAG = messages.Message("stop_check.OWED_UNNAMED_TAG", "owed now, no block names them")
COMMIT_PATHS_JOIN = ", "
COMMIT_STATE_JOIN = "; "
MORE_LINES = messages.Message("stop_check.MORE_LINES", "; and {count} more")


def parked_subjects(
    transcript: handle.Session,
    held: list[tuple[str, dict[str, Any]]] | None = None,
    *,
    commits: Adapters,
) -> dict[str, list[str]]:
    from harness.hooks import parking_lot_commits

    session_id = session.known_session_id(transcript)
    subjects: dict[str, list[str]] = {}
    if held is not None:
        messages = held
    elif session_id is None:
        return subjects
    else:
        try:
            messages = parking_lot_commits.held_messages(session_id, commits=commits)
        except OSError:
            return subjects
    for key, entry in messages:
        text = json_fields.text(entry, claude_code_protocol.MESSAGE)
        lines = [line.strip() for line in text.splitlines() if line.strip()] if text is not None else []
        if lines:
            subjects.setdefault(parking_lot_commits.key_repo(key, entry), []).append(next(iter(lines)))
    return subjects


def commit_state_reason(
    owed: dict[str, list[str]],
    stale: dict[str, list[str]],
    missing: list[str],
    ambiguous: dict[str, list[str]] | None = None,
) -> str:
    lines = []
    for path, repos in sorted((ambiguous or {}).items()):
        spellings = AMBIGUOUS_OR.join(QUALIFIED_PATH.format(repo=repo, path=path) for repo in repos)
        lines.append(said(AMBIGUOUS_LINE, path=path, repos=COMMIT_PATHS_JOIN.join(repos), spellings=spellings))
    for repo in sorted(stale):
        lines.append(said(STALE_LINE, repo=repo, paths=COMMIT_PATHS_JOIN.join(stale[repo])))
    for repo in sorted(owed):
        tag = said(OWED_UNNAMED_TAG if repo in missing else OWED_TAG)
        lines.append(OWED_LINE.format(repo=repo, tag=tag, paths=COMMIT_PATHS_JOIN.join(owed[repo])))
    shown = COMMIT_STATE_JOIN.join(lines[:COMMIT_STATE_SHOWN]) or NOTHING
    if len(lines) > COMMIT_STATE_SHOWN:
        shown += said(MORE_LINES, count=len(lines) - COMMIT_STATE_SHOWN)
    head = refused(COMMIT_STALE_HEAD) if stale else refused(COMMIT_MISSING_HEAD)
    return head + text_lines.LINE_END + said(COMMIT_STATE_BODY, state=shown)


GOAL_REASON_TEMPLATE = messages.Message(
    "stop_check.GOAL_REASON_TEMPLATE",
    'your stop does not restate the operator\'s pinned goal: "{goal}"\nEvery earned stop carries its words '
    "verbatim. A DONE:, QUEUED: or WAITING: line carries them in that line itself; a GOAL: line beside it does not "
    "count. A NEEDED: line or a closing question carries them in that line, in the question, or on a line opening "
    "GOAL:. DONE: only when that WHOLE goal is finished.\n{rules_pointer}",
)


def goal_reason(goal: str) -> str:
    return refused(GOAL_REASON_TEMPLATE, goal=plain_words.spaced(goal))


def note_tool_use(facts: dict[str, Any], call: session.Used) -> None:
    if call.name == claude_code_protocol.SEND_MESSAGE:
        note_message(facts, call)
    elif call.name in tool_work.SHELL_TOOLS:
        if call.command:
            facts[COMMANDS].append(call.command)
    elif call.name in WRITE_TOOLS and call.target:
        facts[EDITED].add(call.target)


def note_message(facts: dict[str, Any], call: session.Used) -> None:
    if call.sent_to is not None and call.sent_to.strip():
        facts[MESSAGED] = True
        facts[MESSAGED_TO].add(call.sent_to.strip())
    if call.message is not None and call.message.strip():
        facts[MESSAGES].append(call.message)


class FactFiles(Protocol):
    def exists(self, path: str) -> bool: ...

    def size(self, path: str) -> int: ...


def live_turn_facts(transcript: handle.Session, *, adapters: Adapters) -> session.TurnFacts:
    return session.known(session.turn_facts(transcript, transcripts=adapters))


def live_held_calls(transcript: handle.Session, *, adapters: Adapters) -> list[session.HeldCall]:
    return session.known(session.held_calls(transcript, transcripts=adapters))


def turn_facts_of(adapters: Adapters) -> Callable[[handle.Session], session.TurnFacts]:
    return functools.partial(live_turn_facts, adapters=adapters)


def held_calls_of(adapters: Adapters) -> Callable[[handle.Session], list[session.HeldCall]]:
    return functools.partial(live_held_calls, adapters=adapters)


def read_facts(
    transcript: handle.Session,
    *,
    files: FactFiles,
    lines: Callable[[handle.Session], session.TurnFacts] | Adapters,
    held: Callable[[handle.Session], list[session.HeldCall]] | Adapters,
    record: ErrorRecorder,
) -> dict[str, Any]:
    facts = fresh_facts()
    if not transcript:
        return facts
    try:
        size = session.end_mark(transcript, files=files)
    except OSError as hook_error:
        record(hook_error)
    else:
        if isinstance(size, session.Unavailable):
            return facts
        facts[FACT_SIZE] = size
    found = built(lines, turn_facts_of)(transcript)
    facts_from_turn(facts, found)
    if not facts[FACT_SIZE]:
        facts[ENDS_ON_LINE] = None
    note_held_calls(facts, built(held, held_calls_of)(transcript))
    return facts


def blocks_label(newest: session.Newest) -> str:
    if newest.shape is session.ContentShape.BLOCKS:
        return BLOCK_TYPE_JOIN.join(newest.block_types)
    return STRING_BLOCKS if newest.shape is session.ContentShape.TEXT else session.UNKNOWN_LABEL


def facts_from_turn(facts: dict[str, Any], found: session.TurnFacts) -> dict[str, Any]:
    facts[ASSISTANT_TEXT] = found.assistant_text
    facts[LAST_USER_TEXT] = found.operator_text
    facts[MACHINE_WOKE] = found.machine_woke
    facts[TOOL_CALLS] = min(found.tool_lines, TOOL_CALLS_COUNTED)
    facts[BAD_JSON] = found.unparsed
    facts[ENDS_ON_LINE] = True if found.ends_on_line is None else found.ends_on_line
    if found.newest is not None:
        facts[NEWEST] = {
            claude_code_protocol.TYPE: found.newest.type,
            TS_FIELD: found.newest.at,
            BLOCKS: blocks_label(found.newest),
        }
    if found.turn_texts:
        facts[TURN_TEXTS] = list(found.turn_texts)
    facts[TOOL_USES] = len(found.uses)
    facts[WORK_USES] = sum(1 for call in found.uses if call.is_work)
    facts[TOOL_USES_SINCE_BLOCK] = found.uses_before_block
    facts[WORK_USES_SINCE_BLOCK] = found.work_before_block
    for call in found.uses:
        note_tool_use(facts, call)
    return facts


def fresh_facts() -> dict[str, Any]:
    return {
        ASSISTANT_TEXT: None,
        LAST_USER_TEXT: None,
        MACHINE_WOKE: False,
        TOOL_CALLS: NO_COUNT,
        NEWEST: None,
        FACT_SIZE: None,
        BAD_JSON: NO_COUNT,
        ENDS_ON_LINE: None,
        EDITED: set(),
        COMMANDS: [],
        MESSAGED: False,
        MESSAGED_TO: set(),
        MESSAGES: [],
        TOOL_USES: NO_COUNT,
        TOOL_USES_SINCE_BLOCK: None,
        WORK_USES: NO_COUNT,
        WORK_USES_SINCE_BLOCK: None,
    }


def note_held_calls(facts: dict[str, Any], held: list[session.HeldCall]) -> None:
    facts[HELD_CALLS] = len(held)
    for call in held:
        if facts[TOOL_CALLS] < TOOL_CALLS_COUNTED:
            facts[TOOL_CALLS] += ONE_COUNTED
        facts[TOOL_USES] += ONE_COUNTED
        facts[WORK_USES] += ONE_COUNTED if call.used.is_work else NONE_COUNTED
        note_tool_use(facts, call.used)


def operator_granted_stop(text: str | None) -> bool:
    if not text:
        return False
    own_words = RE_GRANT_QUOTED.sub(" ", text)
    return any(
        grants_in_clause(sentence) and not ends_in_question(sentence)
        for sentence in RE_GRANT_SENTENCE.findall(own_words)
    )


def grants_in_clause(sentence: str) -> bool:
    return any(RE_GRANT_CLAUSE_END.match(sentence, found.end()) for found in RE_GRANT.finditer(sentence))


def declares_a_blocker(text: str) -> bool:
    return any(not RE_NEEDED_NEGATED.match(payload) for payload in RE_NEEDED_LINE.findall(text))


def continuing_is_impossible(text: str | None) -> str | None:
    if not text:
        return None
    unquoted = RE_FENCE.sub("", text)
    if declares_a_blocker(unquoted):
        return BLOCKER_TOKEN
    if RE_REFUSING_LINE.search(unquoted):
        return REFUSAL_TOKEN
    question = closing_question(text)
    if question is None or RE_ANNOUNCE.search(question):
        return None
    if len(question.split()) <= TAG_QUESTION_MAX_WORDS and RE_ANNOUNCE.search(text):
        return None
    return QUESTION_MARK


def short_ids(text: str | None) -> set[str]:
    return set(RE_SHORT_ID_MENTION.findall(text.lower())) if text else set()


def unfenced_lines(text: str | None) -> list[str]:
    return RE_FENCE.sub("", text).splitlines() if text is not None else []


def same_parked_ask(first: str | None, second: str | None, parked_ids: set[str]) -> bool:
    return bool(short_ids(first) & short_ids(second) & parked_ids)


def own_work_left(
    transcript: handle.Session,
    slot_directory: str | None = None,
    *,
    waits: Waits | Adapters,
) -> bool:
    reads = built(waits, process_waits)
    state = reads.pending_items(transcript)
    if state:
        unpended, _ = state
        if unpended:
            return True
    cadence = reads.cadence_module()
    if cadence is None or not transcript:
        return False
    if state is None and reads.files.is_file(cadence.work_product_path(transcript)):
        return True
    try:
        return reads.own_work_running(cadence, transcript, slot_directory)
    except Exception as hook_error:
        reads.record(hook_error)
        return False


QUIET_WAKE_SIGNAL = "allow:woken-with-ask-pending"
ASKS_AGAIN_PROBLEM = messages.Message(
    "stop_check.ASKS_AGAIN_PROBLEM",
    "asks again about {ids}, which you already asked the operator",
)
PROMISES_WORK_PROBLEM = messages.Message(
    "stop_check.PROMISES_WORK_PROBLEM",
    "promises more work ({promise}), which a turn ending here never does: do that work now",
)
ASKED_IDS_JOIN = ", "


def loud_wake_problem(text: str | None, pending: list[str]) -> str | None:
    if text is None:
        return None
    asked_ids = {found for ask in pending for found in short_ids(ask)}
    named = sorted(
        {
            found
            for line in text.splitlines()
            if question_mentions.mention_kind(line) != question_mentions.REPORT
            for found in RE_SHORT_ID_MENTION.findall(line.lower())
            if found in asked_ids
        }
    )
    if named:
        return said(ASKS_AGAIN_PROBLEM, ids=ASKED_IDS_JOIN.join(named))
    promise = RE_ANNOUNCE.search(text)
    if promise:
        return said(PROMISES_WORK_PROBLEM, promise=promise.group())
    return None


NO_PAGE_STOP_REASON = messages.Message(
    "stop_check.NO_PAGE_STOP_REASON",
    "this session has no parking-lot page, and no stop is earned before it has one: the operator answers the "
    "session's questions and audits its work there. Set it up with the parking-lot skill (parking_lot.py render, "
    "its publish_files publish, parking_lot.py record-url and the session/goal write), then end the turn.\n"
    "{rules_pointer}",
)
UNPARKED_START_DECISION_REASON = messages.Message(
    "stop_check.UNPARKED_START_DECISION_REASON",
    "your DONE: walks past a decision the SessionStart hook handed the operator, and no question on your "
    'parking-lot page quotes it:\n  "{line}"\nPark it with the parking-lot skill, quoting the whole line in its '
    "context, and ask it; withdraw it with the operator's words if they answer in chat.\n{rules_pointer}",
)


GATE_WAIT_QUEUED = "queued"
GATE_WAIT_BEHIND = "behind"
GATE_WAIT_GATE = "gate"
GATE_WAIT_SLOT = "slot"
GATE_WAIT_SLOT_STATES = ("held", "busy", "taken")
GATE_WAIT_SLOT_OWNERS = ("the", "this machine's")
GATE_WAIT_REACH = 40
RE_GATE_WAIT_CLAIM = deferred_pattern.deferred(
    rf"\b{GATE_WAIT_QUEUED}\b[^.\n]{{0,{GATE_WAIT_REACH}}}\b{GATE_WAIT_GATE}\b"
    rf"|\b{GATE_WAIT_BEHIND}\b[^.\n]{{0,{GATE_WAIT_REACH}}}\b(?:{GATE_WAIT_GATE}|{GATE_WAIT_SLOT})\b(?!-)"
    rf"|\b(?:{GATE_WAIT_GATE}\s+)?{GATE_WAIT_SLOT}\s+(?:is\s+)?(?:{plain_words.alternation(GATE_WAIT_SLOT_STATES)})\b"
    rf"|\bholds?\s+(?:{plain_words.alternation(GATE_WAIT_SLOT_OWNERS)})\s+(?:{GATE_WAIT_GATE}\s+)?{GATE_WAIT_SLOT}\b",
    re.IGNORECASE,
)
GATE_WAIT_CLAIM_REASON = messages.Message(
    "stop_check.GATE_WAIT_CLAIM_REASON",
    "this message {problem}. A claim that a gate holds you comes from a measurement made for it, never from an "
    "earlier reading: read the slot and the queue (pwsh -File <the gate library's folder>/Join-GateQueue.ps1 "
    "-Show) and write what they show.\n{rules_pointer}",
)
GATE_WAIT_CLAIM_WIDTH = 120
UNMEASURED_GATE_WAIT = messages.Message(
    "stop_check.UNMEASURED_GATE_WAIT",
    'says a gate holds this session ("{claim}"), and the slot could not be measured ({error})',
)
UNHELD_GATE_WAIT = messages.Message(
    "stop_check.UNHELD_GATE_WAIT",
    "says a gate holds this session (\"{claim}\"), but no process holds this account's gate slot, no peer's gate "
    "is live on this machine and no gate of this session runs",
)


def unmeasured_gate_wait(
    text: str | None,
    transcript: handle.Session,
    temp_root: str | None = None,
    slot_directory: str | None = None,
    *,
    waits: Waits | Adapters,
) -> str | None:
    claim = next(
        (
            line.strip()
            for line in unfenced_lines(text)
            if not line.lstrip().startswith((QUEUED_TOKEN, WAITING_TOKEN)) and RE_GATE_WAIT_CLAIM.search(line)
        ),
        None,
    )
    if claim is None:
        return None
    reads = built(waits, process_waits)
    try:
        cadence = reads.cadence_module()
        if cadence is None:
            return None
        root = cadence.hook_state_root() if temp_root is None else temp_root
        if (
            cadence.gate_slot_holder(slot_directory) is not None
            or cadence.live_peer_gate(transcript, temp_root=root) is not None
            or reads.own_gate_running(cadence, transcript)
        ):
            return None
    except Exception as error:
        return said(UNMEASURED_GATE_WAIT, claim=claim[:GATE_WAIT_CLAIM_WIDTH], error=type(error).__name__)
    return said(UNHELD_GATE_WAIT, claim=claim[:GATE_WAIT_CLAIM_WIDTH])


def peer_page_questions(
    transcript: handle.Session, page_url: str | None, shorts: Collection[str], *, adapters: Adapters
) -> dict[str, str]:
    if not transcript or not shorts:
        return {}
    prefixes = {f"{spelled}{parking_lot_fields.ID_JOIN}" for short in shorts for spelled in (short, short.upper())}
    docs = session.known(session.found_docs(transcript, parking_lot_fields.QUESTIONS, prefixes, transcripts=adapters))
    own = artifact_db_calls.page_key(page_url)
    found: dict[str, list[str]] = {}
    for read in docs:
        url = artifact_db_calls.page_url(read.page)
        if read.page != own and url is not None:
            urls = found.setdefault(read.doc.lower(), [])
            if url not in urls:
                urls.append(url)
    return read_from_peers(found, page_url)


def asked_shorts(text: str | None) -> set[str]:
    question = closing_question(text)
    closing = question.strip() if question is not None else None
    return {
        short
        for line in unfenced_lines(text)
        if asking_line(line, closing)
        for short in RE_SHORT_ID_MENTION.findall(line.lower())
    }


def read_from_peers(found: dict[str, list[str]], page_url: str | None) -> dict[str, str]:
    peers = {doc_id: next((url for url in urls if url != page_url), None) for doc_id, urls in found.items()}
    return {doc_id: url for doc_id, url in peers.items() if url is not None}


def relayed_peer_questions(
    text: str | None, transcript: handle.Session, page_url: str | None, *, adapters: Adapters
) -> list[str]:
    if not page_url:
        return []
    peers = peer_page_questions(transcript, page_url, asked_shorts(text), adapters=adapters)
    if not peers:
        return []
    own = {short_question_id(doc_id).lower() for _, doc_id in parked_questions(transcript, page_url, parked=adapters)}
    return relayed_of(text, peers, own)


def relayed_of(text: str | None, peers: Iterable[str], own: set[str]) -> list[str]:
    question = closing_question(text)
    closing = question.strip() if question is not None else None
    return sorted(
        {
            doc_id
            for line in unfenced_lines(text)
            if asking_line(line, closing)
            for doc_id in peers
            if names_peer_question(line.lower(), doc_id, own)
        }
    )


def asking_line(line: str, closing: str | None) -> bool:
    return bool(
        (closing and line.strip() == closing)
        or RE_NEEDED_LINE.search(line)
        or line.lstrip().startswith((QUEUED_TOKEN, WAITING_TOKEN))
        or question_mentions.mention_kind(line) == question_mentions.ASK
    )


def short_question_id(doc_id: str) -> str:
    return plain_words.before(doc_id, parking_lot_fields.ID_JOIN)


def names_peer_question(lowered: str, doc_id: str, own: set[str]) -> bool:
    lead = short_question_id(doc_id)
    return doc_id in lowered or bool(
        RE_PARKED_SHORT_ID.match(lead) and lead not in own and lead in RE_SHORT_ID_MENTION.findall(lowered)
    )


NO_DECLARATION = messages.Message("stop_check.NO_DECLARATION", "no declaration at {path}")


def declaration_data(path: str, *, adapters: Adapters) -> dict[str, Any]:
    from harness.hooks import work_product_closure

    data = work_product_closure.read_declaration(path, closure=adapters)
    if data is None:
        raise ValueError(said(NO_DECLARATION, path=path))
    return data


class Declared(NamedTuple):
    cadence_module: Callable[[], Any]
    declaration_data: Callable[[str], Any]
    made_work_item: Callable[[str | None, Mapping[str, Any], Any], bool]
    parks: Callable[[handle.Session, Collection[str]], list[session.DocCall]]
    marks: Callable[[handle.Session, str], list[session.ToolCall]]
    unrecorded_messages: Callable[[str], list[str]]
    stale_page: Callable[[str], Any]


DECLARED_CHECKS = ("cadence_module", "declaration_data")


def process_declared(adapters: Adapters) -> Declared:
    from harness.hooks import declared_items, work_product_closure

    return Declared(
        **live_checks(DECLARED_CHECKS, adapters),
        made_work_item=work_product_closure.made_work_item,
        parks=functools.partial(question_writes, adapters=adapters),
        marks=functools.partial(declaration_edits, adapters=adapters),
        unrecorded_messages=functools.partial(declared_items.unrecorded_messages, audits=adapters),
        stale_page=functools.partial(declared_items.stale_page, audits=adapters),
    )


def declared_repos(data: Any) -> dict[str, Any] | None:
    repos = data.get(declaration_fields.REPOS) if isinstance(data, dict) else None
    return repos if isinstance(repos, dict) else None


def declared_entries(repos: Mapping[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [
        (repo, entry)
        for repo, items in repos.items()
        if isinstance(items, list)
        for entry in items
        if isinstance(entry, dict)
    ]


def pending_of(data: Any) -> tuple[int, list[str]] | None:
    repos = declared_repos(data)
    if repos is None:
        return None
    entries = [entry for _, entry in declared_entries(repos)]
    pending = [question for entry in entries if (question := parked_id(entry))]
    unpended = [entry for entry in entries if entry.get(declaration_fields.DONE) is not True and not parked_id(entry)]
    return len(unpended), pending


def pending_items(transcript: handle.Session, *, declared: Declared | Adapters) -> tuple[int, list[str]] | None:
    reads = built(declared, process_declared)
    cadence = reads.cadence_module()
    if cadence is None or not transcript:
        return None
    try:
        data = reads.declaration_data(cadence.work_product_path(transcript))
    except OSError, ValueError:
        return None
    return pending_of(data)


def open_pending(repos: Mapping[str, Any]) -> list[tuple[str, dict[str, Any], str]]:
    return [
        (repo, entry, question)
        for repo, entry in declared_entries(repos)
        if entry.get(declaration_fields.DONE) is not True and (question := parked_id(entry))
    ]


def blocking_pending_ids(transcript: handle.Session, *, declared: Declared | Adapters) -> list[str] | None:
    reads = built(declared, process_declared)
    cadence = reads.cadence_module()
    if cadence is None or not transcript:
        return None
    try:
        path = cadence.work_product_path(transcript)
        repos = declared_repos(reads.declaration_data(path))
        if repos is None:
            return None
        waiting = open_pending(repos)
        named = [json_fields.text(entry, declaration_fields.NAMED) for _, entry, _ in waiting]
        edit_times = cadence.item_edit_times(transcript, named) if waiting else {}
        changes = cadence.declaration_changes(path) if waiting else []
    except OSError, ValueError, AttributeError:
        return None
    return [
        question
        for repo, entry, question in waiting
        if not reads.made_work_item(
            json_fields.text(entry, declaration_fields.NAMED),
            edit_times,
            item_first_seen(cadence, repo, item_text(entry), changes),
        )
    ]


def item_first_seen(cadence: Any, repo: str, item: str | None, changes: Any) -> float | None:
    return cadence.item_first_seen(repo, item.strip(), changes) if item is not None else None


def parked_id(entry: dict[str, Any]) -> str | None:
    pending = entry.get(declaration_fields.PENDING)
    return pending if isinstance(pending, str) and RE_PENDING_ID.match(pending) else None


def parked_before_marked(
    transcript: handle.Session,
    pending_ids: Iterable[str],
    page_url: str | None = None,
    *,
    declared: Declared | Adapters,
) -> bool:
    reads = built(declared, process_declared)
    wanted = {pending.lower() for pending in pending_ids}
    try:
        cadence = reads.cadence_module()
        declaration = None if cadence is None else cadence.work_product_path(transcript)
        parks = reads.parks(transcript, wanted)
        marks = reads.marks(transcript, declaration) if declaration else []
    except OSError, TypeError:
        return False
    parked_at = park_positions(parks, wanted, page_url)
    return parked_in_order(wanted, parked_at, mark_positions(marks, wanted), landed_park_ids(parks))


def parked_in_order(
    wanted: set[str],
    parked_at: Mapping[str, list[tuple[session.TranscriptOrder, Any]]],
    marked_at: Mapping[str, session.TranscriptOrder],
    landed: set[Any],
) -> bool:
    return all(
        pending in marked_at
        and any(at < marked_at[pending] and use_id in landed for at, use_id in parked_at.get(pending, []))
        for pending in wanted
    )


RE_ID_RUN = deferred_pattern.deferred(r"[a-z0-9" + re.escape(parking_lot_fields.ID_JOIN) + r"]+")
RE_QUESTION_START = deferred_pattern.deferred(re.escape(parking_lot_fields.QUESTION_LETTER) + r"\d", re.IGNORECASE)
MARK_TOOLS = (claude_code_protocol.EDIT, claude_code_protocol.WRITE)


def question_prefixes(pending_ids: Iterable[str]) -> set[str]:
    return {
        spelled + parking_lot_fields.ID_JOIN
        for pending in pending_ids
        for short in [short_question_id(pending)]
        for spelled in (short.lower(), short.upper())
    }


def question_writes(
    transcript: handle.Session, pending_ids: Collection[str], *, adapters: Adapters
) -> list[session.DocCall]:
    prefixes = question_prefixes(pending_ids)
    found = session.prefixed_writes(transcript, parking_lot_fields.QUESTIONS, prefixes, transcripts=adapters)
    return session.known(found)


def declaration_edits(transcript: handle.Session, declaration: str, *, adapters: Adapters) -> list[session.ToolCall]:
    return session.known(session.file_edit_calls(transcript, declaration, MARK_TOOLS, transcripts=adapters))


def park_positions(
    parks: list[session.DocCall], wanted: set[str], page_url: str | None
) -> dict[str, list[tuple[session.TranscriptOrder, Any]]]:
    page = artifact_db_calls.page_key(page_url)
    parked_at: dict[str, list[tuple[session.TranscriptOrder, Any]]] = {}
    for park in parks:
        doc_id = park.row.doc.lower() if park.row.doc is not None else None
        if doc_id in wanted and not (page and park.row.page != page):
            parked_at.setdefault(doc_id, []).append((park.position, park.row.tool_use_id))
    return parked_at


def mark_positions(marks: list[session.ToolCall], wanted: set[str]) -> dict[str, session.TranscriptOrder]:
    marked_at: dict[str, session.TranscriptOrder] = {}
    for mark in marks:
        runs = marked_in_call(mark)
        for pending in wanted:
            if any(pending in run for run in runs):
                marked_at.setdefault(pending, mark.position)
    return marked_at


def marked_in_call(call: session.ToolCall) -> list[str]:
    written = [
        held.lower()
        for held in (
            json_fields.text(call.input, claude_code_protocol.NEW_STRING),
            json_fields.text(call.input, claude_code_protocol.CONTENT),
        )
        if held is not None
    ]
    return sorted({run for text in written for run in RE_ID_RUN.findall(text) if RE_QUESTION_START.search(run)})


def landed_park_ids(parks: list[session.DocCall]) -> set[Any]:
    return {park.row.tool_use_id for park in parks if park.result is not None and not park.result.is_error}


def audit_work_left(transcript: handle.Session, *, declared: Declared | Adapters) -> bool:
    if not transcript:
        return False
    reads = built(declared, process_declared)
    session_id = own_session(transcript)
    return bool(session_id) and (bool(reads.unrecorded_messages(session_id)) or bool(reads.stale_page(session_id)))


class PendingWait(NamedTuple):
    audit_work_left: Callable[[handle.Session], bool]
    pending_items: Callable[[handle.Session], tuple[int, list[str]] | None]
    blocking_pending_ids: Callable[[handle.Session], list[str] | None]
    parked_before_marked: Callable[[handle.Session, Iterable[str], str | None], bool]


PENDING_WAIT_CHECKS = ("audit_work_left", "pending_items", "blocking_pending_ids", "parked_before_marked")


def process_pending_wait(adapters: Adapters) -> PendingWait:
    return PendingWait(**live_checks(PENDING_WAIT_CHECKS, adapters))


def needed_payloads(text: str | None) -> list[str]:
    return [payload for payload in needed_lines(text) if not RE_NEEDED_NEGATED.match(payload)]


def declared_wait(
    text: str | None,
    signal: str | None,
    transcript: handle.Session,
    page_url: str | None,
    *,
    pending: PendingWait | Adapters,
) -> tuple[list[str], set[str]]:
    checks = built(pending, process_pending_wait)
    if signal != BLOCKER_SIGNAL or checks.audit_work_left(transcript):
        return [], set()
    state = checks.pending_items(transcript)
    if not state:
        return [], set()
    unpended, pending_ids = state
    if unpended or not pending_ids:
        return [], set()
    holding = checks.blocking_pending_ids(transcript)
    holding = pending_ids if holding is None else holding
    if not holding or not checks.parked_before_marked(transcript, pending_ids, page_url):
        return [], set()
    shorts = {short_question_id(question).lower() for question in holding}
    lines = needed_payloads(text)
    if not lines or not all(shorts & set(RE_SHORT_ID_MENTION.findall(line.lower())) for line in lines):
        return [], set()
    return lines, shorts


def declared_wait_lines(
    text: str | None,
    signal: str | None,
    transcript: handle.Session,
    page_url: str | None,
    *,
    pending: PendingWait | Adapters,
) -> list[str]:
    lines, _ = declared_wait(text, signal, transcript, page_url, pending=pending)
    return lines


def waits_on_parked_answers(
    text: str | None,
    signal: str | None,
    transcript: handle.Session,
    page_url: str | None,
    goal: str | None = None,
    *,
    pending: PendingWait | Adapters,
) -> bool:
    lines = declared_wait_lines(text, signal, transcript, page_url, pending=pending)
    return bool(lines) and all(stop_tokens.QUESTION_MARK not in without_quoted_goal(line, goal) for line in lines)


EXCLAMATION_MARK = "!"
SENTENCE_ENDS = (plain_words.FULL_STOP, stop_tokens.QUESTION_MARK, EXCLAMATION_MARK)
RE_SENTENCE_BREAK = deferred_pattern.deferred(r"(?<=[" + re.escape("".join(SENTENCE_ENDS)) + r"])\s+")


def asks_the_held_question(sentence: str, held_shorts: set[str]) -> bool:
    named = set(RE_SHORT_ID_MENTION.findall(sentence.lower()))
    return stop_tokens.QUESTION_MARK in sentence and (not named or bool(named & held_shorts))


def reasks_a_declared_wait(
    text: str | None,
    signal: str | None,
    transcript: handle.Session,
    page_url: str | None,
    goal: str | None = None,
    *,
    pending: PendingWait | Adapters,
) -> bool:
    lines, held = declared_wait(text, signal, transcript, page_url, pending=pending)
    return any(
        asks_the_held_question(sentence, held)
        for line in lines
        for sentence in RE_SENTENCE_BREAK.split(without_quoted_goal(line, goal))
    )


PENDING_REASK_REASON = messages.Message(
    "stop_check.PENDING_REASK_REASON",
    "your NEEDED: line is the wait your declaration records, but it asks its question again (a ? in a sentence "
    "that names the held question or no question). A declared wait names the parked question by its id and asks "
    "nothing: write it as NEEDED: <qN> on <page>, waiting on the operator's answer, with no question mark. A newly "
    "parked question asked on the same line goes in its own sentence naming its id.\n{rules_pointer}",
)


def without_spans(text: str, pattern: re.Pattern[str], dropped: Callable[[re.Match[str]], bool]) -> str:
    kept: list[str] = []
    at = text_lines.FILE_START
    for span in pattern.finditer(text):
        if dropped(span):
            kept.append(text[at : span.start()])
            at = span.end()
    kept.append(text[at:])
    return "".join(kept)


def without_quoted_goal(line: str, goal: str | None) -> str:
    wanted = normalised_words(goal) if goal is not None else None
    if wanted is None or not wanted.strip():
        return line
    return without_spans(line, RE_QUOTED_SPAN, lambda span: normalised_words(span.group()) == wanted)


def last_operator_marker(transcript: handle.Session, *, adapters: Adapters) -> str | None:
    found = last_operator_record(transcript, adapters=adapters)
    return None if found is None else found.marker


def last_operator_text(transcript: handle.Session, *, adapters: Adapters) -> str | None:
    found = last_operator_record(transcript, adapters=adapters)
    return None if found is None else found.text


READ_ONLY_SKILLS = frozenset({claude_temp.SESSION_AUDIT})


def read_only_skills() -> set[str]:
    return set(READ_ONLY_SKILLS)


DIRECTIVE_VERBS = frozenset(
    {
        "add",
        ADDRESS,
        "apply",
        "audit",
        "build",
        "change",
        "check",
        COMMIT,
        CONTINUE,
        "create",
        "delete",
        "design",
        "do",
        "drop",
        "examine",
        "finish",
        "fix",
        "gate",
        "go",
        "implement",
        "keep",
        "land",
        "make",
        "merge",
        claude_code_protocol.MESSAGE,
        "move",
        "probe",
        "proceed",
        "pull",
        "push",
        "put",
        "re-run",
        REMOVE,
        "rename",
        "rerun",
        "resolve",
        "restore",
        "revert",
        "rewrite",
        "run",
        "send",
        "start",
        "stop",
        claude_code_protocol.ARTIFACT_UPDATE,
        "use",
        "write",
    }
)
DIRECTIVE_FILLER_WORDS = ("please", "also", "now", "then", "and", "so", "just", "ok", "okay", "yes")
DIRECTIVE_FILLERS = frozenset(DIRECTIVE_FILLER_WORDS)
DIRECTIVE_FRAMES = ("i want you to", "i need you to", "you need to", "you must", "you should", "can you", "could you")
RE_DIRECTIVE_FRAME = deferred_pattern.deferred("^(?:" + plain_words.alternation(DIRECTIVE_FRAMES) + r")\s+")
RE_NOT_DIRECTIVE_CHARACTER = deferred_pattern.deferred(r"[^\w\s'-]")
RE_COMMAND_NAME = deferred_pattern.deferred(
    re.escape(claude_code_protocol.TAG_OPEN + claude_code_protocol.COMMAND_NAME_TAG + claude_code_protocol.TAG_CLOSE)
    + re.escape(claude_code_protocol.COMMAND_SLASH)
    + r"?([\w"
    + re.escape(claude_code_protocol.SKILL_NAMESPACE_MARK)
    + "-]+)"
    + re.escape(
        claude_code_protocol.CLOSING_TAG_OPEN + claude_code_protocol.COMMAND_NAME_TAG + claude_code_protocol.TAG_CLOSE
    )
)


def directs_work(sentence: str) -> bool:
    if sentence.rstrip().endswith(stop_tokens.QUESTION_MARK):
        return False
    words = RE_NOT_DIRECTIVE_CHARACTER.sub(plain_words.SPACE, sentence.lower()).split()
    words = list(itertools.dropwhile(filler_or_number, words))
    framed = RE_DIRECTIVE_FRAME.match(plain_words.SPACE.join(words) + plain_words.SPACE)
    if framed:
        words = (plain_words.SPACE.join(words) + plain_words.SPACE)[framed.end() :].split()
        words = list(itertools.dropwhile(is_filler, words))
    return next(iter(words), None) in DIRECTIVE_VERBS


def is_filler(word: str) -> bool:
    return word in DIRECTIVE_FILLERS


def filler_or_number(word: str) -> bool:
    return is_filler(word) or word.isdigit()


class Asks(NamedTuple):
    cadence_module: Callable[[], Any]
    read_only_skills: Callable[[], set[str]]


ASK_CHECKS = ("cadence_module", "read_only_skills")


def process_asks(adapters: Adapters) -> Asks:
    return Asks(**live_checks(ASK_CHECKS, adapters))


def operator_asked_no_work(text: str | None, *, asks: Asks | Adapters) -> bool:
    if text is None:
        return False
    reads = built(asks, process_asks)
    command = RE_COMMAND_NAME.search(text)
    if command:
        skill = plain_words.after_last(command.group(COMMAND_NAME_GROUP), claude_code_protocol.SKILL_NAMESPACE_MARK)
        return skill.lower() in reads.read_only_skills()
    cadence = reads.cadence_module()
    sentences = cadence.operator_sentences(text) if cadence is not None else [text]
    asked = any(sentence.rstrip().endswith(stop_tokens.QUESTION_MARK) for sentence in sentences)
    return asked and not any(directs_work(sentence) for sentence in sentences)


def last_operator_record(transcript: handle.Session, *, adapters: Adapters) -> session.OperatorInput | None:
    return session.otherwise(session.newest_operator_input(transcript, transcripts=adapters), None)


def pending_record(state_root: str, safe_id: str, *, refused: Refused) -> dict[str, Any]:
    try:
        return stored_mapping(refused.files.read_text(os.path.join(state_root, safe_id + session_home.QUESTION_SUFFIX)))
    except OSError, ValueError:
        return {}


def load_pending_asks(state_root: str, safe_id: str, marker: str | None, *, refused: Refused) -> list[str]:
    pending = pending_record(state_root, safe_id, refused=refused)
    if MARKER not in pending or pending.get(MARKER) != marker:
        return []
    asks = pending.get(OPERATOR_ASKS_COLLECTION)
    if isinstance(asks, list):
        return [ask for ask in asks if isinstance(ask, str) and ask.strip()]
    question = pending.get(parking_lot_fields.QUESTION)
    return [question] if isinstance(question, str) and question.strip() else []


def save_pending_asks(
    state_root: str, safe_id: str, marker: str | None, asks: list[str], *, was_refused: bool = False, refused: Refused
) -> str | None:
    path = os.path.join(state_root, safe_id + session_home.QUESTION_SUFFIX)
    kept = {MARKER: marker, OPERATOR_ASKS_COLLECTION: asks[-PENDING_ASKS_KEPT:], REFUSED: was_refused}
    try:
        refused.files.write_text(path, json.dumps(kept))
    except OSError:
        return path
    return None


def pending_asks_from_refused_stop(state_root: str, safe_id: str, marker: str | None, *, refused: Refused) -> bool:
    pending = pending_record(state_root, safe_id, refused=refused)
    return pending.get(MARKER) == marker and pending.get(REFUSED) is True


WAKE_OPENING = messages.Message("stop_check.WAKE_OPENING", "a peer or a task started this turn")
REFUSED_OPENING = messages.Message(
    "stop_check.REFUSED_OPENING",
    "an earlier stop of yours this turn was refused after its ask reached the operator",
)


def turn_reason(reason: str, refused_turn: bool) -> str:
    return reason.replace(said(WAKE_OPENING), said(REFUSED_OPENING), ONE_REPLACEMENT) if refused_turn else reason


PENDING_UNSAVED_TAG = "pending-unsaved:"


def names_unsaved_path(text: str | None, path: str) -> bool:
    return text is not None and os.path.normcase(path) in os.path.normcase(text)


PENDING_UNSAVED_REASON = messages.Message(
    "stop_check.PENDING_UNSAVED_REASON",
    "your stop puts an ask to the operator, but the hook could not record it at {path}, so it could not tell a "
    "repeat of it from a new ask. Nothing you wrote is wrong; end the turn again with the same ask, naming this "
    "path exactly and why it could not be written (its length, a missing folder, access): a stop that names it is "
    "let through.\n{rules_pointer}",
)


def carries_attribution_trailer(text: str | None) -> bool:
    if not text:
        return False
    return bool(RE_ATTRIBUTION_TRAILER.search(text))


def misstates_the_goal(text: str | None, goal: str | None) -> bool:
    if not text or not goal:
        return False
    claims = completion_claims(text) + queued_claims(text) + waiting_claims(text)
    if not claims:
        return False
    wanted = normalised_words(goal)
    return not any(wanted in normalised_words(claim) for claim in claims)


def ask_misstates_the_goal(text: str | None, goal: str | None) -> bool:
    if not text or not goal:
        return False
    stripped = RE_FENCE.sub("", text)
    question = closing_question(stripped)
    lines = RE_NEEDED_LINE.findall(stripped) + RE_GOAL_LINE.findall(stripped) + ([question] if question else [])
    wanted = normalised_words(goal)
    return not any(wanted in normalised_words(line) for line in lines)


def completion_claims(text: str | None) -> list[str]:
    if not text:
        return []
    return RE_DONE_LINE.findall(RE_FENCE.sub("", text))


def queued_claims(text: str | None) -> list[str]:
    if not text:
        return []
    return RE_QUEUED_LINE.findall(RE_FENCE.sub("", text))


class Items(NamedTuple):
    cadence_module: Callable[[], Any]
    declaration_data: Callable[[str], Any]
    answered_rows: Callable[[handle.Session], Iterable[tuple[Any, Any]]]
    own_withdrawn_ids: Callable[[handle.Session], set[str]]
    page_reads_this_turn: Callable[[handle.Session], tuple[Any, Mapping[str, Any]]]
    parked_questions: Callable[[handle.Session], Iterable[tuple[Any, Any]]]
    held_by_a_peer_green: Callable[[Any, str, str, str, str | None], bool]
    reachable_peers: Callable[[handle.Session], list[dict[str, Any]]]
    last_operator_text: Callable[[handle.Session], str | None]
    declared_peer_waits: Callable[[handle.Session], tuple[list[tuple[str, str, str, str, str]], list[str]] | None]
    own_gating_repos: Callable[[handle.Session, Any, Callable[[], str], Callable[[BaseException], object]], set[str]]
    read_only_skills: Callable[[], set[str]]
    said_since: Callable[..., list[str]]
    decision_landing_state: Callable[..., tuple[str, str | None, list[str]]]
    failed_on_this_tree: Callable[[str, str, str, str], bool]
    gate_coverage: Callable[[], Callable[[str], bool]]
    closure: Any
    declaration_path: Callable[[str], str]
    workspace_root: Callable[[], str]
    record: ErrorRecorder


ITEM_CHECKS = (
    "read_only_skills",
    "cadence_module",
    "declaration_data",
    "answered_rows",
    "own_withdrawn_ids",
    "held_by_a_peer_green",
    "reachable_peers",
    "last_operator_text",
    "declared_peer_waits",
    "own_gating_repos",
    "said_since",
    "decision_landing_state",
    "failed_on_this_tree",
)


def process_items(adapters: Adapters) -> Items:
    return Items(
        **live_checks(ITEM_CHECKS, adapters),
        page_reads_this_turn=functools.partial(page_reads_this_turn, parked=adapters),
        parked_questions=functools.partial(parked_questions, parked=adapters),
        gate_coverage=functools.partial(gate_coverage, adapters=adapters),
        closure=adapters,
        declaration_path=functools.partial(session_home.declaration_path, adapters=adapters),
        workspace_root=functools.partial(session_home.workspace_root, adapters.environ),
        record=adapters.record,
    )


def answered_rows(transcript: handle.Session, *, adapters: Adapters) -> Iterable[tuple[Any, Any]]:
    from harness.hooks import artifact_check

    return artifact_check.answered_rows(transcript, adapters)


def said_since(transcript: handle.Session, since: float | None, key: str, *, adapters: Adapters) -> list[str]:
    return session.otherwise(operator_texts(transcript, says_phrase, key, since, words=adapters), [])


def read_declaration_for(cadence: Any, transcript: handle.Session, items: Items) -> Any:
    if cadence is None or not transcript:
        return None
    try:
        return items.declaration_data(cadence.work_product_path(transcript))
    except OSError, ValueError, AttributeError:
        return None


def session_repos(transcript: handle.Session, items: Items) -> dict[str, Any] | None:
    return declared_repos(read_declaration_for(items.cadence_module(), transcript, items))


def is_open(entry: Mapping[str, Any]) -> bool:
    return entry.get(declaration_fields.DONE) is not True


def item_text(entry: Mapping[str, Any]) -> str | None:
    text = entry.get(declaration_fields.ITEM)
    return text if isinstance(text, str) else None


def unwaited_of(repos: Mapping[str, Any]) -> list[tuple[str, str]]:
    return [
        (repo, text)
        for repo, entry in declared_entries(repos)
        if (text := item_text(entry)) is not None
        and is_open(entry)
        and not entry.get(declaration_fields.PENDING)
        and declaration_fields.WAITS_ON not in entry
    ]


def open_unwaited_items(transcript: handle.Session, *, items: Items | Adapters) -> list[tuple[str, str]]:
    repos = session_repos(transcript, built(items, process_items))
    return [] if repos is None else unwaited_of(repos)


def item_file(repo: str, item: str) -> str:
    from harness.hooks import work_product_items

    paths = work_product_items.item_paths(item)
    return f"{repo}/{paths[0]}" if paths else repo


QUEUED_OPEN_ITEM_REASON = messages.Message(
    "stop_check.QUEUED_OPEN_ITEM_REASON",
    'your QUEUED: line comes while an open item waits on nothing, so edit {file} now.\nThe item: "{item}" ({count} '
    "open item(s) wait on no parked question and no measured peer). QUEUED: is for a finished work product: work "
    "the item with a tool call, then end on the stop that work earns.\n{rules_pointer}",
)


def queued_open_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    repo, item = next(iter(v.queued_open))
    return refused(
        QUEUED_OPEN_ITEM_REASON, file=item_file(repo, item), item=item, count=len(v.queued_open)
    ), QUEUED_OPEN_ITEM


class Queues(NamedTuple):
    cadence_module: Callable[[], Any]
    declaration_problem: Callable[..., tuple[str, str] | None]
    closure_problem: Callable[..., str | None]
    queued_behind_a_turn: Callable[..., str | None]
    peer_ahead_in_queue: Callable[..., bool]
    reachable_peers: Callable[[handle.Session], list[dict[str, Any]]]
    declared_repo_names: Callable[[handle.Session], set[str]]
    checkout_unlanded: Callable[[str], bool]
    main_checkout_held: Callable[[str, str, str], bool]
    read_peer_statuses: Callable[[list[tuple[str, str, str]], list[str]], None]
    files: ports.WorktreeFolders
    worktrees: str
    workspace_root: Callable[[], str]
    record: ErrorRecorder


QUEUE_CHECKS = (
    "cadence_module",
    "declaration_problem",
    "closure_problem",
    "queued_behind_a_turn",
    "peer_ahead_in_queue",
    "reachable_peers",
    "declared_repo_names",
    "checkout_unlanded",
    "main_checkout_held",
    "read_peer_statuses",
)


def process_queues(adapters: Adapters) -> Queues:
    return Queues(
        **live_checks(QUEUE_CHECKS, adapters),
        files=adapters.files,
        worktrees=session_home.worktrees_in(adapters.environ),
        workspace_root=functools.partial(session_home.workspace_root, adapters.environ),
        record=adapters.record,
    )


def queued_for_a_gate(
    text: str | None,
    messaged: bool,
    transcript: handle.Session,
    temp_root: str | None = None,
    workspace: str | None = None,
    messaged_to: Iterable[str] = (),
    slot_directory: str | None = None,
    worktrees: str | None = None,
    *,
    queues: Queues | Adapters,
) -> bool:
    if not queued_claims(text) or not transcript:
        return False
    reads = built(queues, process_queues)
    try:
        cadence = reads.cadence_module()
        if cadence is None:
            return False
        root = cadence.hook_state_root() if temp_root is None else temp_root
        workspace = reads.workspace_root() if workspace is None else workspace
        if reads.declaration_problem(cadence, transcript, workspace, allow_pending_approval=True) is not None:
            return False
        if (
            cadence.gate_slot_holder(slot_directory) is not None
            or reads.queued_behind_a_turn(transcript, slot_directory) is not None
            or (messaged and cadence.live_peer_gate(transcript, temp_root=root) is not None)
        ):
            return reads.closure_problem(cadence, transcript, workspace, text, waits_on_gate=True) is None
        if queued_on_operator_landing(text):
            return queued_on_the_landing(cadence, transcript, workspace, text, slot_directory, reads)
        return queued_on_a_named_peer(cadence, transcript, workspace, text, messaged_to, worktrees, reads)
    except Exception as hook_error:
        reads.record(hook_error)
        return False


def queued_on_the_landing(
    cadence: Any,
    transcript: handle.Session,
    workspace: str,
    text: str | None,
    slot_directory: str | None,
    reads: Queues,
) -> bool:
    ahead = reads.peer_ahead_in_queue(transcript, reads.reachable_peers(transcript), slot_directory)
    blocked = landing_discloses_the_gate if ahead else gate_can_start_now
    return reads.closure_problem(cadence, transcript, workspace, text, waits_on_gate=False, blocked=blocked) is None


def queued_on_a_named_peer(
    cadence: Any,
    transcript: handle.Session,
    workspace: str,
    text: str | None,
    messaged_to: Iterable[str],
    worktrees: str | None,
    reads: Queues,
) -> bool:
    peer = queued_on_a_messaged_peer(text, messaged_to, transcript, queues=reads)
    if peer is None or not peer_unlanded_checkouts(peer, transcript, worktrees, workspace, queues=reads):
        return False
    blocked = peer_change_blocks(peer, transcript, worktrees, workspace, queues=reads)
    return reads.closure_problem(cadence, transcript, workspace, text, waits_on_gate=False, blocked=blocked) is None


HANDOFFS_COLLECTION = "handoffs"
BOARD_READ_ACTIONS = (
    claude_code_protocol.ARTIFACT_GET,
    claude_code_protocol.ARTIFACT_LIST,
    claude_code_protocol.ARTIFACT_QUERY,
)
URL_END = "/"
HANDOFF_TOOLS = (claude_code_protocol.ARTIFACT_DATA,)

type TurnResults = Callable[[handle.Session, Collection[str], session.InputTest], list[session.CallResult]]


def store_documents(content: object, doc_id: object = None) -> dict[str, Any]:
    return {found.lower(): data for found, data in artifact_db_calls.documents(content, doc_id).items()}


def board_of(url: object) -> str | None:
    return url.rstrip(URL_END) if isinstance(url, str) else None


def process_turn_results(adapters: Adapters) -> TurnResults:
    def results(
        transcript: handle.Session, names: Collection[str], wanted: session.InputTest
    ) -> list[session.CallResult]:
        return session.known(session.turn_call_results(transcript, names, wanted, transcripts=adapters))

    return results


def handoff_rows_read(
    transcript: handle.Session, board_url: str | None, *, results: TurnResults | Adapters
) -> dict[str, Any]:
    board = board_of(board_url)
    if not board or not transcript:
        return {}
    try:
        found = built(results, process_turn_results)(
            transcript, HANDOFF_TOOLS, functools.partial(handoffs_read, board=board)
        )
    except OSError:
        return {}
    rows: dict[str, Any] = {}
    for result in found:
        if not result.is_error:
            rows.update(store_documents(result.text, result.input.get(claude_code_protocol.DOC_ID)))
    return rows


def handoffs_read(_name: str, call: Mapping[str, Any], *, board: str) -> bool:
    return (
        board_of(call.get(claude_code_protocol.ARTIFACT_URL)) == board
        and call.get(claude_code_protocol.COLLECTION) == HANDOFFS_COLLECTION
        and call.get(claude_code_protocol.ACTION) in BOARD_READ_ACTIONS
    )


class PeerWaits(NamedTuple):
    cadence_module: Callable[[], Any]
    reachable_peers: Callable[[handle.Session], list[dict[str, Any]]]
    handoff_rows_read: Callable[[handle.Session, str | None], dict[str, Any]]
    closure_problem: Callable[..., str | None]
    read_declaration: Callable[[str], Any]
    read_waited: Callable[[list[tuple[str, dict[str, Any]]], Callable[[str], str], str], None]
    verify_peer_wait: Callable[..., tuple[str, str]]
    verify_handoff_wait: Callable[..., tuple[str, str]]
    peer_declaration: Callable[[str], str]
    peer_wait_max: Callable[[], float | None]
    board_url: Callable[[], str | None]
    files: SlotFiles
    slot_root: Callable[[], str]
    workspace_root: Callable[[], str]
    clock: Callable[[], float]
    record: ErrorRecorder


PEER_WAIT_CHECKS = ("cadence_module", "reachable_peers", "handoff_rows_read", "closure_problem")


def process_peer_waits(adapters: Adapters) -> PeerWaits:
    from harness.hooks import work_product_closure

    return PeerWaits(
        **live_checks(PEER_WAIT_CHECKS, adapters),
        read_declaration=functools.partial(work_product_closure.read_declaration, closure=adapters),
        read_waited=functools.partial(
            work_product_closure.read_waited, cache=decision_cache(GIT_STATE), closure=adapters
        ),
        verify_peer_wait=functools.partial(work_product_closure.verify_peer_wait, closure=adapters),
        verify_handoff_wait=work_product_closure.verify_handoff_wait,
        peer_declaration=functools.partial(session_home.declaration_path, adapters=adapters),
        peer_wait_max=functools.partial(work_product_closure.peer_wait_max_in, adapters.environ),
        board_url=functools.partial(coordination.board_url_in, adapters.environ),
        files=adapters.files,
        slot_root=functools.partial(claude_temp.gate_slot_root_of, adapters),
        workspace_root=functools.partial(session_home.workspace_root, adapters.environ),
        clock=time.time,
        record=adapters.record,
    )


PeerWait = tuple[str, str, str, str, str | None]


def declared_peer_waits(
    transcript: handle.Session, *, peer_waits: PeerWaits | Adapters
) -> tuple[list[PeerWait], list[str]] | None:
    waits = built(peer_waits, process_peer_waits)
    cadence = waits.cadence_module()
    if cadence is None or not transcript:
        return None
    repos = declared_repos(waits.read_declaration(cadence.work_product_path(transcript)))
    if repos is None:
        return None
    judge = PeerWaitJudge(transcript, waits)
    measured: list[PeerWait] = []
    unwaited: list[str] = []
    waited = [
        (repo, entry)
        for repo, entry in declared_entries(repos)
        if is_open(entry) and declaration_fields.WAITS_ON in entry and judge.may_wait(entry)
    ]
    waits.read_waited(waited, waits.peer_declaration, waits.workspace_root())
    for repo, entry in declared_entries(repos):
        text = item_text(entry)
        if text is None or not is_open(entry):
            continue
        if declaration_fields.WAITS_ON in entry:
            measured.append(judge.judge(repo, entry, text))
        else:
            unwaited.append(text)
    return measured, unwaited


def waited_peer(wait: Mapping[str, Any]) -> str | None:
    return trimmed_lower(json_fields.text(wait, declaration_fields.PEER))


class PeerWaitJudge:
    def __init__(self, transcript: handle.Session, waits: PeerWaits) -> None:
        self.transcript, self.waits = transcript, waits
        self.max_age, self.moment = waits.peer_wait_max(), waits.clock()

    @functools.cached_property
    def live(self) -> list[str]:
        return registered_ids(self.waits.reachable_peers(self.transcript))

    @functools.cached_property
    def rows(self) -> dict[str, Any]:
        return self.waits.handoff_rows_read(self.transcript, self.waits.board_url())

    @functools.cached_property
    def gating_session(self) -> str | None:
        try:
            holder = slot_record(self.waits.slot_root(), GATE_SLOT_FILE, self.waits.files)
        except OSError, ValueError:
            return None
        return slot_owner_session(holder)

    def may_wait(self, entry: dict[str, Any]) -> bool:
        peer = waited_peer(json_fields.mapping(entry, declaration_fields.WAITS_ON))
        return self.max_age is not None and peer in {live.lower() for live in self.live}

    def judge(self, repo: str, entry: dict[str, Any], text: str) -> PeerWait:
        named = json_fields.mapping(entry, declaration_fields.WAITS_ON)
        peer = waited_peer(named)
        if declaration_fields.HANDOFF in named:
            handoff = trimmed_lower(json_fields.text(named, declaration_fields.HANDOFF))
            state, detail = self.waits.verify_handoff_wait(
                named,
                self.live,
                self.rows.get(handoff) if handoff is not None else None,
                own_session(self.transcript),
                self.max_age,
                self.moment,
            )
        else:
            state, detail = self.waits.verify_peer_wait(
                repo,
                entry,
                self.live,
                self.waits.peer_declaration(peer) if peer else None,
                self.waits.workspace_root(),
                self.max_age,
                self.moment,
                peer_gating=bool(peer) and self.gating_session == peer,
            )
        return repo, text, state, rendered(detail), peer


def registered_ids(entries: Iterable[object]) -> list[str]:
    return [
        found
        for entry in entries
        for found in [json_fields.text(entry, claude_code_protocol.REGISTRY_SESSION_ID)]
        if found
    ]


def trimmed_lower(text: str | None) -> str | None:
    return text.strip().lower() if text is not None else None


def slot_owner_session(holder: object) -> str | None:
    owner = json_fields.text(holder, claude_temp.GATE_SLOT_OWNER)
    found = RE_SLOT_OWNER_SESSION.search(owner) if owner is not None else None
    return found.group(SLOT_SESSION_GROUP).lower() if found else None


def queued_on_peer_waits(
    text: str | None,
    transcript: handle.Session,
    workspace: str | None = None,
    *,
    peer_waits: PeerWaits | Adapters,
) -> bool:
    measured, problem = measured_wait_problem(text, transcript, workspace, peer_waits=peer_waits)
    return measured and problem is None


def measured_wait_problem(
    text: str | None,
    transcript: handle.Session,
    workspace: str | None = None,
    *,
    peer_waits: PeerWaits | Adapters,
) -> tuple[bool, str | None]:
    if not queued_claims(text) or not transcript:
        return False, None
    try:
        waits = built(peer_waits, process_peer_waits)
        root = waits.workspace_root() if workspace is None else workspace
        held = decision_cache(PEER_WAIT_STATE)
        key = (text, root)
        if key not in held:
            held[key] = read_wait_problem(text, transcript, root, waits)
        answer: tuple[bool, str | None] = held[key]
        return answer
    except Exception as hook_error:
        hook_errors.record_through(peer_waits, hook_error)
        return False, None


def read_wait_problem(
    text: str | None, transcript: handle.Session, workspace: str, waits: PeerWaits
) -> tuple[bool, str | None]:
    from harness.hooks import work_product_closure

    found = declared_peer_waits(transcript, peer_waits=waits)
    if not found:
        return False, None
    peer_waits_found, unwaited = found
    if (
        unwaited
        or not peer_waits_found
        or any(state != work_product_closure.WAITING for _, _, state, _, _ in peer_waits_found)
    ):
        return False, None
    payloads = plain_words.SPACE.join(queued_claims(text))
    if not all(names_session_id(payloads, peer) for _, _, _, _, peer in peer_waits_found):
        return False, None
    cadence = waits.cadence_module()
    if cadence is None:
        return False, None
    waited = {repo.lower() for repo, _, _, _, _ in peer_waits_found}
    return True, waits.closure_problem(
        cadence,
        transcript,
        workspace,
        text,
        waits_on_gate=False,
        blocked=lambda repo, checkout: str(repo).lower() in waited,
    )


def standing_approved(
    cadence: Any,
    transcript: handle.Session,
    words: str,
    said: Callable[[handle.Session, float | None, str], list[str]],
    read: Callable[[str], Any],
) -> bool:
    from harness.hooks import work_product_closure

    if not words.strip():
        return False
    data = read(cadence.work_product_path(transcript)) or {}
    if any(
        json_fields.text(entry, declaration_fields.APPROVAL) == words
        for entry in work_product_closure.standing_entries(data)
    ):
        return True
    return bool(cadence.operator_approved(words, functools.partial(said, transcript, None)))


def closure_problem(
    cadence: Any,
    transcript: handle.Session,
    workspace: str,
    text: str | None,
    waits_on_gate: bool,
    blocked: Callable[[str, str], bool] | None = None,
    own_gate_runs: bool = False,
    *,
    items: Items | Adapters,
) -> str | None:
    from harness.hooks import work_product_closure

    reads = built(items, process_items)

    def approved(words: str) -> bool:
        return standing_approved(
            cadence,
            transcript,
            words,
            reads.said_since,
            functools.partial(work_product_closure.read_declaration, closure=reads.closure),
        )

    session_id = session.session_id(transcript)
    judges = work_product_closure.ClosureJudges(
        approved=approved,
        failed_here=reads.failed_on_this_tree,
        blocked=blocked,
        waits_on_open=question_wait(transcript, None, reads),
        gate_bound=standing_peer_gate_bound(transcript, items=reads),
        own_gate_runs=own_gate_runs,
    )
    problem = work_product_closure.closure_problem(
        cast(work_product_closure.CadenceReads, cadence),
        transcript,
        workspace,
        session_id,
        text,
        waits_on_gate,
        reads.decision_landing_state,
        covered_by_gate(reads),
        judges=judges,
        cache=decision_cache(GIT_STATE),
        held_edits=decision_cache(SESSION_EDITS),
        closure=reads.closure,
    )
    return None if problem is None else rendered(problem)


def covered_by_gate(items: Items) -> Callable[[str], bool]:
    from harness.hooks import work_product_closure

    try:
        return items.gate_coverage()
    except (OSError, ValueError) as hook_error:
        items.record(hook_error)
        return work_product_closure.every_path


def gate_coverage(*, adapters: Adapters) -> Callable[[str], bool]:
    from harness.hooks import parking_lot_commits

    statuses = parking_lot_commits.gate_status_module()
    return functools.partial(statuses.fingerprinted_by, specs=statuses.tree_excluded_pathspecs(statuses=adapters))


def decision_cache(kind: str) -> dict[Any, Any]:
    if not DECISION_STATE.get(DECIDING):
        return {}
    held = DECISION_STATE.setdefault(kind, {})
    return held if isinstance(held, dict) else {}


def decision_landing_state(
    repo: str,
    workspace: str,
    session_id: str,
    checkout: str | None = None,
    *,
    adapters: Adapters,
    landing: Callable[..., tuple[str, str | None, list[str]]] | None = None,
) -> tuple[str, str | None, list[str]]:
    held = decision_cache(LANDING_STATE)
    key = (repo, workspace, session_id, checkout)
    if key not in held:
        if landing is None:
            from harness.hooks import parking_lot_commits

            landing = parking_lot_commits.landing_state
        held[key] = landing(repo, workspace, session_id, checkout, commits=adapters)
    state: tuple[str, str | None, list[str]] = held[key]
    return state


def every_item_done(data: Any) -> bool:
    repos = declared_repos(data)
    entries = [entry for _, entry in declared_entries(repos)] if repos is not None else []
    return bool(entries) and not any(is_open(entry) for entry in entries)


def standing_peer_gate_bound(transcript: handle.Session, *, items: Items | Adapters) -> Callable[[str], bool]:
    def gate_bound(peer: str) -> bool:
        reads = built(items, process_items)
        wanted = peer.lower()
        running = registered_ids(reads.reachable_peers(transcript))
        session = next((sid for sid in running if sid.lower() == wanted), None)
        if session is None:
            return False
        try:
            return every_item_done(reads.declaration_data(reads.declaration_path(session)))
        except OSError, ValueError:
            return False

    return gate_bound


class Handoffs(NamedTuple):
    cadence_module: Callable[[], Any]
    closure_problem: Callable[..., str | None]
    repos_waiting_on_answers: Callable[[handle.Session, SettledIds | None], set[str]]
    merge_pending: Callable[[str], bool]
    held_by_a_peer_green: Callable[[Any, str, str, str, str | None], bool]
    workspace_root: Callable[[], str]
    record: ErrorRecorder


HANDOFF_PROBLEM_CHECKS = (
    "cadence_module",
    "closure_problem",
    "repos_waiting_on_answers",
    "merge_pending",
    "held_by_a_peer_green",
)


def process_handoffs(adapters: Adapters) -> Handoffs:
    return Handoffs(
        **live_checks(HANDOFF_PROBLEM_CHECKS, adapters),
        workspace_root=functools.partial(session_home.workspace_root, adapters.environ),
        record=adapters.record,
    )


def handoff_problem(
    text: str | None,
    transcript: handle.Session,
    workspace: str | None = None,
    settled: SettledIds | None = None,
    *,
    handoffs: Handoffs | Adapters,
) -> str | None:
    if not transcript:
        return None
    reads = built(handoffs, process_handoffs)
    try:
        cadence = reads.cadence_module()
        if cadence is None:
            return None
        root = reads.workspace_root() if workspace is None else workspace
        return reads.closure_problem(
            cadence,
            transcript,
            root,
            text,
            False,
            blocked=gate_blocked(cadence, transcript, root, text, settled, handoffs=reads),
        )
    except Exception as hook_error:
        reads.record(hook_error)
        return None


def gate_blocked(
    cadence: Any,
    transcript: handle.Session,
    workspace: str,
    text: str | None,
    settled: SettledIds | None = None,
    *,
    handoffs: Handoffs | Adapters,
) -> Callable[[str, str], bool]:
    reads = built(handoffs, process_handoffs)
    held = reads.repos_waiting_on_answers(transcript, settled)
    landing = landing_asked(text)
    session_id = session.session_id(transcript)

    def blocked(repo: str, checkout: str) -> bool:
        if repo in held:
            return True
        if not landing:
            return False
        if names_path(text, checkout) and reads.merge_pending(checkout):
            return True
        if os.path.normcase(checkout) == os.path.normcase(os.path.join(workspace, repo)) and reads.held_by_a_peer_green(
            cadence, repo, workspace, session_id, text
        ):
            return True
        try:
            found = cadence.peer_green_unlanded(
                pwsh_args.FILE_COMMAND.format(os.path.join(checkout, workspace_names.GATE_PS1)), workspace
            )
        except Exception as hook_error:
            reads.record(hook_error)
            return False
        if not found:
            return False
        peer, *_ = found
        return names_path(text, str(peer))

    return blocked


def landing_discloses_the_gate(repo: str, checkout: str) -> bool:
    return True


def gate_can_start_now(repo: str, checkout: str) -> bool:
    return False


class SlotFiles(Protocol):
    def read_text(self, path: str) -> str: ...


class Handovers(NamedTuple):
    files: SlotFiles
    slot_root: Callable[[], str]
    reachable_peers: Callable[[handle.Session], list[dict[str, Any]]]
    sent_messages: Callable[[handle.Session, float | None], list[str]]
    slot_held: Callable[[str], bool]
    expiry: Callable[[], float | None]
    clock: Callable[[], float]
    record: ErrorRecorder


HANDOVER_CHECKS = ("reachable_peers", "sent_messages", "slot_held")
HEAD_SINCE = "headSince"


def queue_head_expiry_in(environ: Mapping[str, str]) -> float | None:
    raw = environ.get(env_names.HARNESS_QUEUE_HEAD_EXPIRY_SECONDS)
    if raw is None:
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if value > NO_EXPIRY else None


def process_handovers(adapters: Adapters) -> Handovers:
    from harness.shared import claude_temp

    return Handovers(
        files=adapters.files,
        slot_root=functools.partial(claude_temp.gate_slot_root_of, adapters),
        **live_checks(HANDOVER_CHECKS, adapters),
        expiry=functools.partial(queue_head_expiry_in, adapters.environ),
        clock=time.time,
        record=adapters.record,
    )


def slot_record(directory: str, name: str, files: SlotFiles) -> Any:
    return json.loads(files.read_text(os.path.join(directory, name)).removeprefix(plain_words.BYTE_ORDER_MARK))


def queue_entries(directory: str, files: SlotFiles) -> list[Any]:
    queue = slot_record(directory, GATE_QUEUE_FILE, files)
    return queue if isinstance(queue, list) else [queue]


def entry_session(entry: Any) -> str | None:
    session = json_fields.text(entry, claude_code_protocol.REGISTRY_SESSION_ID)
    return session.lower() if session else None


def entry_sessions(entries: Iterable[Any]) -> set[str]:
    return {session for entry in entries for session in [entry_session(entry)] if session is not None}


def own_session(transcript: handle.Session) -> str:
    return session.session_id(transcript).lower()


def peer_ahead_in_queue(
    transcript: handle.Session,
    peers: Iterable[dict[str, Any]],
    slot_directory: str | None = None,
    *,
    handovers: Handovers | Adapters,
) -> bool:
    return queue_turn_holder(transcript, peers, slot_directory, handovers=handovers) is not None


def head_expired(entry: dict[str, Any], expiry: Callable[[], float | None], now: float) -> bool:
    if not entry.get(HEAD_SINCE):
        return False
    limit = expiry()
    if limit is None:
        return False
    try:
        return now - iso_seconds(entry[HEAD_SINCE]) > limit
    except ValueError:
        return False


def queue_turn_holder(
    transcript: handle.Session,
    peers: Iterable[dict[str, Any]],
    slot_directory: str | None = None,
    *,
    handovers: Handovers | Adapters,
) -> str | None:
    reads = built(handovers, process_handovers)
    directory = reads.slot_root() if slot_directory is None else slot_directory
    try:
        queue = queue_entries(directory, reads.files)
    except OSError, ValueError:
        return None
    own_id, live, moment = own_session(transcript), entry_sessions(peers), reads.clock()
    for entry in queue:
        session = entry_session(entry)
        if session == own_id:
            return None
        if session in live and not head_expired(entry, reads.expiry, moment):
            return session
    return None


def queued_behind_a_turn(
    transcript: handle.Session, slot_directory: str | None = None, *, handovers: Handovers | Adapters
) -> str | None:
    reads = built(handovers, process_handovers)
    directory = reads.slot_root() if slot_directory is None else slot_directory
    if not still_queued(directory, own_session(transcript), handovers=reads):
        return None
    return queue_turn_holder(transcript, reads.reachable_peers(transcript), directory, handovers=reads)


def merge_pending(checkout: str, *, adapters: Adapters) -> bool:
    try:
        from harness.hooks import work_product_closure

        return work_product_closure.merge_in_progress(checkout, closure=adapters)
    except Exception as hook_error:
        adapters.record(hook_error)
        return False


def names_path(text: str | None, path: str) -> bool:
    def spelled(value: str) -> str:
        return os.path.normcase(value).replace("/", "\\")

    if text is None:
        return False
    return re.search(NAMED_PATH.format(path=re.escape(spelled(path))), spelled(text)) is not None


def peer_green_record(repo: str, checkout: str, *, adapters: Adapters) -> object:
    from harness.hooks import parking_lot_commits

    statuses = parking_lot_commits.gate_status_module()
    return statuses.read_record(repo, statuses.checkout_state_dir(checkout, statuses=adapters), statuses=adapters)


class PeerGreens(NamedTuple):
    peer_green_record: Callable[[str, str], object]
    record: ErrorRecorder


PEER_GREEN_CHECKS = ("peer_green_record",)


def process_peer_greens(adapters: Adapters) -> PeerGreens:
    return PeerGreens(**live_checks(PEER_GREEN_CHECKS, adapters), record=adapters.record)


def held_by_a_peer_green(
    cadence: Any, repo: str, workspace: str, session_id: str, text: str | None, *, greens: PeerGreens | Adapters
) -> bool:
    checkout = os.path.join(workspace, repo)
    if not names_path(text, checkout):
        return False
    try:
        record = (built(greens, process_peer_greens)).peer_green_record(repo, checkout)
    except Exception as hook_error:
        hook_errors.record_through(greens, hook_error)
        return False
    return unlanded_peer_green(cadence, checkout, session_id, record)


def unlanded_peer_green(cadence: Any, checkout: str, session_id: str, record: object) -> bool:
    if not isinstance(record, dict) or record.get(VERDICT) != PASSED or record.get(SESSION) == session_id:
        return False
    head = cadence.origin_head(checkout)
    completed = cadence.parse_timestamp(record.get(COMPLETEDAT))
    if head is None or completed is None:
        return False
    head_sha, head_time, *_ = head
    if head_time is None or completed <= head_time:
        return False
    return not cadence.landed(checkout, head_sha)


def unpended_counts(repos: Mapping[str, Any], waits: Callable[[dict[str, Any]], bool]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for repo, entry in declared_entries(repos):
        if is_open(entry) and not waits(entry):
            counts[repo] = counts.get(repo, NONE_COUNTED) + ONE_COUNTED
    return counts


def question_wait(
    transcript: handle.Session, settled: SettledIds | None, items: Items
) -> Callable[[dict[str, Any]], bool]:
    settled_ids = settled_lookup(transcript, settled, items=items)
    known_ids = known_lookup(transcript, items=items)
    return lambda entry: waits_on_open_question(entry, settled_ids, known_ids)


def unblocked_open_items(
    transcript: handle.Session,
    workspace: str | None,
    text: str | None,
    settled: SettledIds | None = None,
    *,
    items: Items | Adapters,
) -> int:
    reads = built(items, process_items)
    cadence = reads.cadence_module()
    repos = declared_repos(read_declaration_for(cadence, transcript, reads))
    if repos is None:
        return NO_COUNT
    workspace = reads.workspace_root() if workspace is None else workspace
    session_id = session.session_id(transcript)
    counts = unpended_counts(repos, question_wait(transcript, settled, reads))
    return sum(
        count
        for repo, count in counts.items()
        if not reads.held_by_a_peer_green(cadence, repo, workspace, session_id, text)
    )


def waiting_repos(repos: Mapping[str, Any], waits: Callable[[dict[str, Any]], bool]) -> set[str]:
    return {repo for repo, entry in declared_entries(repos) if is_open(entry) and waits(entry)}


def repos_waiting_on_answers(
    transcript: handle.Session, settled: SettledIds | None = None, *, items: Items | Adapters
) -> set[str]:
    reads = built(items, process_items)
    repos = session_repos(transcript, reads)
    return set() if repos is None else waiting_repos(repos, question_wait(transcript, settled, reads))


def settled_question_ids(transcript: handle.Session, *, items: Items | Adapters) -> set[str]:
    reads = built(items, process_items)
    settled: set[str] = set()
    try:
        settled.update(str(doc_id).lower() for doc_id, _ in reads.answered_rows(transcript))
    except Exception as hook_error:
        reads.record(hook_error)
    settled.update(reads.own_withdrawn_ids(transcript))
    _, statuses = reads.page_reads_this_turn(transcript)
    settled.update(
        str(doc_id).lower()
        for doc_id, status in statuses.items()
        if status in (parking_lot_fields.ANSWERED, parking_lot_fields.WITHDRAWN)
    )
    return settled


def own_withdrawn_ids(transcript: handle.Session, *, adapters: Adapters) -> set[str]:
    return {doc_id.lower() for doc_id in session_withdrawn_ids(transcript, obligations=adapters)}


def settled_lookup(
    transcript: handle.Session, settled: SettledIds | None = None, *, items: Items | Adapters
) -> Callable[[], set[str]]:
    if callable(settled):
        return settled
    if settled is not None:
        return lambda: settled
    return functools.cache(lambda: settled_question_ids(transcript, items=items))


def known_lookup(transcript: handle.Session, *, items: Items | Adapters) -> Callable[[], set[str]]:
    @functools.cache
    def lookup() -> set[str]:
        reads = built(items, process_items)
        _, statuses = reads.page_reads_this_turn(transcript)
        return {str(doc_id).lower() for _, doc_id in reads.parked_questions(transcript)} | {
            doc_id for doc_id, status in statuses.items() if status == parking_lot_fields.OPEN
        }

    return lookup


def waits_on_open_question(
    entry: dict[str, Any], settled: Callable[[], set[str]], known: Callable[[], set[str]]
) -> bool:
    pending = parked_id(entry)
    if not pending:
        return False
    return pending.lower() not in settled() and pending.lower() in known()


class RedTrees(NamedTuple):
    merge_in_progress: Callable[[str], bool]
    gate_state: Callable[[str, str, str, str], tuple[str, Any]]
    checkouts: Callable[[str, str], list[str]]
    recorded_path: Callable[[dict[str, Any], list[str], str], str | None]
    holds_gated_tree: Callable[[str | None, dict[str, Any]], bool]


def process_red_trees(adapters: Adapters) -> RedTrees:
    from harness.hooks import parking_lot_commits, work_product_closure

    gate_status = parking_lot_commits.gate_status_module()

    def recorded_path(record: dict[str, Any], known: list[str], checkout: str) -> str | None:
        found: str | None = gate_status.recorded_path(record, gate_status.REPOPATH, known, checkout, statuses=adapters)
        return found

    return RedTrees(
        merge_in_progress=functools.partial(work_product_closure.merge_in_progress, closure=adapters),
        gate_state=functools.partial(parking_lot_commits.gate_state, commits=adapters),
        checkouts=functools.partial(gate_status.checkouts, statuses=adapters),
        recorded_path=recorded_path,
        holds_gated_tree=functools.partial(gate_status.holds_gated_tree, statuses=adapters),
    )


def failed_on_this_tree(
    repo: str, workspace: str, session_id: str, checkout: str, *, adapters: RedTrees | Adapters
) -> bool:
    from harness.shared import gate_status

    trees = built(adapters, process_red_trees)
    if trees.merge_in_progress(checkout):
        return False
    state, record = trees.gate_state(repo, workspace, session_id, checkout)
    if state != gate_status.RED or not isinstance(record, dict):
        return False
    recorded = trees.recorded_path(record, trees.checkouts(repo, workspace), checkout)
    return trees.holds_gated_tree(recorded, record)


def queued_on_a_messaged_peer(
    text: str | None, messaged_to: Iterable[str], transcript: handle.Session, *, queues: Queues | Adapters
) -> str | None:
    recipients = {recipient.lower() for recipient in messaged_to}
    if not recipients:
        return None
    payloads = " ".join(queued_claims(text))
    for peer in (built(queues, process_queues)).reachable_peers(transcript):
        session_id = json_fields.text(peer, claude_code_protocol.REGISTRY_SESSION_ID)
        socket = json_fields.text(peer, claude_code_protocol.REGISTRY_SOCKET)
        address = socket.lower() if socket else None
        addressed = address is not None and any(address in r for r in recipients)
        if session_id and addressed and names_session_id(payloads, session_id):
            return session_id
    return None


def queued_on_operator_landing(text: str | None) -> bool:
    return any(
        asks_to_land(found.group(REST_GROUP))
        for line in queued_claims(text)
        for found in RE_LANDING_CONDITION.finditer(line)
    )


def declared_repo_names(transcript: handle.Session, *, items: Items | Adapters) -> set[str]:
    repos = session_repos(transcript, built(items, process_items))
    return set() if repos is None else {str(repo).lower() for repo in repos}


def sessions_named(peer: str | None, entries: Iterable[object]) -> list[str]:
    if not peer:
        return []
    return [session_id for session_id in registered_ids(entries) if session_id.lower() == peer.lower()]


def peer_unlanded_checkouts(
    peer: str | None,
    transcript: handle.Session,
    root: str | None = None,
    workspace: str | None = None,
    *,
    queues: Queues | Adapters,
) -> list[str]:
    reads = built(queues, process_queues)
    base = reads.worktrees if root is None else root
    repos = reads.declared_repo_names(transcript)
    session_ids = sessions_named(peer, reads.reachable_peers(transcript))
    folders = [os.path.join(base, session_id) for session_id in session_ids]
    main = reads.workspace_root() if workspace is None else workspace
    names = [
        name
        for name in (sorted(reads.files.list_dir(main)) if reads.files.is_dir(main) else ())
        if name.lower() in repos
    ]
    own = [
        checkout
        for folder in folders
        if reads.files.is_dir(folder)
        for name in sorted(reads.files.list_dir(folder))
        for checkout in [os.path.join(folder, name)]
        if name.lower() in repos and reads.files.exists(os.path.join(checkout, session_home.DOT_GIT))
    ]
    in_main = [
        (name, session_id, os.path.join(main, name))
        for name in names
        for session_id in session_ids
        if works_in_main_checkout(name, session_id, base, reads)
    ]
    reads.read_peer_statuses(in_main, own)
    held = [checkout for name, session_id, checkout in in_main if reads.main_checkout_held(name, session_id, checkout)]
    return list(dict.fromkeys(held)) + [checkout for checkout in own if reads.checkout_unlanded(checkout)]


def works_in_main_checkout(repo: str, session_id: str, base: str, reads: Queues) -> bool:
    return not reads.files.is_dir(os.path.join(base, session_id, repo))


def holds_in_main_checkout(repo: str, session_id: str, base: str, main: str, reads: Queues) -> bool:
    return works_in_main_checkout(repo, session_id, base, reads) and reads.main_checkout_held(
        repo, session_id, os.path.join(main, repo)
    )


def peer_change_blocks(
    peer: str | None,
    transcript: handle.Session,
    root: str | None = None,
    workspace: str | None = None,
    *,
    queues: Queues | Adapters,
) -> Callable[[str, str], bool]:
    reads = built(queues, process_queues)
    session_ids = sessions_named(peer, reads.reachable_peers(transcript))
    base = reads.worktrees if root is None else root
    main = reads.workspace_root() if workspace is None else workspace

    def blocked(repo: str, checkout: str) -> bool:
        shared = os.path.normcase(os.path.join(main, repo)) == os.path.normcase(checkout)
        for session_id in session_ids:
            if shared and holds_in_main_checkout(repo, session_id, base, main, reads):
                return True
            peer_checkout = os.path.join(base, session_id, repo)
            if (
                os.path.normcase(peer_checkout) != os.path.normcase(checkout)
                and reads.files.exists(os.path.join(peer_checkout, session_home.DOT_GIT))
                and reads.checkout_unlanded(peer_checkout)
            ):
                return True
        return False

    return blocked


def checkout_unlanded(checkout: str, *, adapters: Adapters) -> bool:
    from harness.hooks import work_product_closure

    return work_product_closure.checkout_unlanded(checkout, decision_cache(GIT_STATE), closure=adapters)


def main_checkout_held(repo: str, peer: str, checkout: str, *, adapters: Adapters) -> bool:
    from harness.hooks import work_product_closure

    return work_product_closure.main_checkout_held(repo, peer, checkout, closure=adapters)


def read_peer_statuses(shared: list[tuple[str, str, str]], own: list[str], *, adapters: Adapters) -> None:
    from harness.hooks import work_product_closure

    work_product_closure.read_peer_statuses(shared, own, decision_cache(GIT_STATE), closure=adapters)


def bugged_claims(text: str | None) -> list[str]:
    if not text:
        return []
    return RE_BUGGED_LINE.findall(RE_FENCE.sub("", text))


class BuggedFiles(ports.ReadFiles, ports.RealPaths, Protocol):
    def read_bytes(self, path: str) -> bytes: ...


class Bugged(NamedTuple):
    cadence_module: Callable[[], Any]
    own_work_left: Callable[[handle.Session], bool]
    operator_time: Callable[[handle.Session], datetime | None]
    reviewer: Callable[[handle.Session], session.ReviewerSession | None]
    read_declaration: Callable[[str], Any]
    dirty_session_edits: Callable[[Any, handle.Session, str, Any, Any], list[Any]]
    files: BuggedFiles
    workspace_root: Callable[[], str]
    record: ErrorRecorder


BUGGED_CHECKS = ("cadence_module", "own_work_left")


def live_operator_time(transcript: handle.Session, *, adapters: Adapters) -> datetime | None:
    return session.known(session.newest_operator_time(transcript, transcripts=adapters))


def process_bugged(adapters: Adapters) -> Bugged:
    from harness.hooks import stop_bugged, work_product_closure

    return Bugged(
        **live_checks(BUGGED_CHECKS, adapters),
        operator_time=functools.partial(live_operator_time, adapters=adapters),
        reviewer=stop_bugged.process_reviewer(adapters),
        read_declaration=functools.partial(work_product_closure.read_declaration, closure=adapters),
        dirty_session_edits=functools.partial(work_product_closure.dirty_session_edits, closure=adapters),
        files=adapters.files,
        workspace_root=functools.partial(session_home.workspace_root, adapters.environ),
        record=adapters.record,
    )


def last_operator_time(transcript: handle.Session, *, bugged: Bugged | Adapters) -> float | None:
    if not transcript:
        return None
    reads = built(bugged, process_bugged)
    try:
        latest = reads.operator_time(transcript)
    except OSError:
        return None
    return None if latest is None else latest.timestamp()


def uncovered_edit_problem(
    transcript: handle.Session, workspace: str | None, *, bugged: Bugged | Adapters
) -> str | None:
    try:
        from harness.hooks import work_product_closure

        reads = built(bugged, process_bugged)
        cadence = reads.cadence_module()
        if cadence is None:
            return None
        root = reads.workspace_root() if workspace is None else workspace
        path = cadence.work_product_path(transcript)
        data = reads.read_declaration(path)
        if data is None:
            return None
        held = decision_cache(SESSION_EDITS)
        edits = reads.dirty_session_edits(cadence, transcript, root, decision_cache(GIT_STATE), held)
        problem = work_product_closure.uncovered_problem(data, edits, path)
        return None if problem is None else rendered(problem)
    except Exception as hook_error:
        hook_errors.record_through(bugged, hook_error)
        return None


def bugged_problem(
    text: str | None,
    transcript: handle.Session,
    state_root: str,
    session_id: str,
    workspace: str | None = None,
    *,
    bugged: Bugged | Adapters,
) -> str | None:
    from harness.hooks import stop_bugged

    reads = built(bugged, process_bugged)
    problem = stop_bugged.bugged_problem(
        bugged_claims(text),
        transcript,
        state_root,
        session_id,
        session.safe_id(transcript, session_id),
        work_left=lambda: reads.own_work_left(transcript),
        uncovered_edit=lambda: uncovered_edit_problem(transcript, workspace, bugged=reads),
        operator_time=lambda: last_operator_time(transcript, bugged=reads),
        declaration_sha=lambda: declaration_digest(transcript, bugged=reads),
        files=reads.files,
        read_reviewer=reads.reviewer,
    )
    return None if problem is None else rendered(problem)


def waiting_claims(text: str | None) -> list[str]:
    if not text:
        return []
    return RE_WAITING_LINE.findall(RE_FENCE.sub("", text))


class Waits(NamedTuple):
    cadence_module: Callable[[], Any]
    own_work_running: Callable[..., bool]
    own_gate_holds_slot: Callable[..., bool]
    own_gate_running: Callable[..., bool]
    own_gate_covers_open_items: Callable[..., bool]
    declaration_problem: Callable[..., tuple[str, str] | None]
    closure_problem: Callable[..., str | None]
    pending_items: Callable[[handle.Session], Any]
    files: ports.FileChecks
    workspace_root: Callable[[], str]
    record: ErrorRecorder


WAIT_CHECKS = (
    "cadence_module",
    "own_work_running",
    "own_gate_holds_slot",
    "own_gate_running",
    "own_gate_covers_open_items",
    "declaration_problem",
    "closure_problem",
    "pending_items",
)


def process_waits(adapters: Adapters) -> Waits:
    return Waits(
        **live_checks(WAIT_CHECKS, adapters),
        files=adapters.files,
        workspace_root=functools.partial(session_home.workspace_root, adapters.environ),
        record=adapters.record,
    )


def waiting_on_own_gate(
    text: str | None,
    transcript: handle.Session,
    workspace: str | None = None,
    slot_directory: str | None = None,
    *,
    waits: Waits | Adapters,
) -> bool:
    if not waiting_claims(text) or not transcript:
        return False
    reads = built(waits, process_waits)
    try:
        cadence = reads.cadence_module()
        if cadence is None:
            return False
        workspace = reads.workspace_root() if workspace is None else workspace
        if not reads.own_work_running(cadence, transcript, slot_directory):
            return False
        waits_on_gate = reads.own_gate_holds_slot(cadence, transcript, slot_directory) or reads.own_gate_running(
            cadence, transcript
        )
        covers = waits_on_gate and reads.own_gate_covers_open_items(cadence, transcript, workspace)
        if reads.declaration_problem(cadence, transcript, workspace, allow_open=covers) is not None:
            return False
        reason = reads.closure_problem(cadence, transcript, workspace, text, waits_on_gate, own_gate_runs=waits_on_gate)
        return reason is None
    except Exception as hook_error:
        reads.record(hook_error)
        return False


class WorkFiles(ports.WorkingFolder, Protocol):
    def stamp(self, path: str) -> tuple[int, int] | None: ...

    def is_file(self, path: str) -> bool: ...

    def read_text(self, path: str) -> str: ...


class WorkReads(NamedTuple):
    files: WorkFiles
    clock: Callable[[], float]
    running_agents: Callable[[handle.Session], list[str]]
    matrix_requests: Callable[[handle.Session], list[session.MatrixRequest]]
    readings: dict[tuple[Any, ...], bool]


OWN_WORK_READINGS: dict[tuple[Any, ...], bool] = {}


def process_work_reads(adapters: Adapters) -> WorkReads:
    return WorkReads(
        files=adapters.files,
        clock=time.time,
        running_agents=live_check(running_agents, adapters),
        matrix_requests=process_matrix_requests(adapters),
        readings=OWN_WORK_READINGS,
    )


def live_scripts(
    cadence: Any, transcript: handle.Session, reads: WorkReads, launches: Callable[..., Any]
) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = session.otherwise(cadence.open_gates(transcript, launches), [])
    now = reads.clock()
    return [task for task in found if task[cadence.STATE] == cadence.BACKGROUND and cadence.is_live(task, now)]


def any_command(_command: str | None) -> bool:
    return True


def own_gate_covers_open_items(
    cadence: Any, transcript: handle.Session, workspace: str, *, reads: WorkReads | Adapters
) -> bool:
    reads = built(reads, process_work_reads)
    here = reads.files.cwd()

    def folder(path: str) -> str:
        return os.path.normcase(os.path.normpath(os.path.join(here, path)))

    running = set()
    for gate in live_scripts(cadence, transcript, reads, cadence.classify):
        command = json_fields.text(gate, claude_code_protocol.COMMAND)
        match = cadence.script_call(command) if command else None
        if match:
            running.add(os.path.dirname(folder(match.group(cadence.PATH_GROUP).strip(cadence.PATH_QUOTE))))
    if not running:
        return False
    try:
        parsed = cadence.read_work_product(cadence.work_product_path(transcript))
    except cadence.declaration_module().DeclarationError:
        return False
    if not parsed:
        return False
    declared, _ = parsed
    open_repos = [repo for repo, entries in declared.items() if any(not done for _, done, _ in entries)]
    for repo in open_repos:
        checkouts = cadence.gate_checkouts(repo, workspace) or [os.path.join(workspace, repo)]
        if not running & {folder(checkout) for checkout in checkouts}:
            return False
    return True


def own_gate_running(cadence: Any, transcript: handle.Session, *, reads: WorkReads | Adapters) -> bool:
    return bool(live_scripts(cadence, transcript, built(reads, process_work_reads), cadence.classify))


DECLARATION_AUDITS: dict[tuple[Any, ...], tuple[str, str] | None] = {}


class DeclarationStamps(NamedTuple):
    transcript: Callable[[handle.Session], object]
    file: Callable[[str], object]


def process_declaration_stamps(adapters: Adapters) -> DeclarationStamps:
    return DeclarationStamps(
        transcript=functools.partial(session.transcript_stamp, files=adapters.files), file=adapters.files.stamp
    )


def declaration_problem(
    cadence: Any,
    transcript: handle.Session,
    workspace: str,
    allow_open: bool = False,
    allow_pending_approval: bool = False,
    *,
    stamp: DeclarationStamps | Adapters,
) -> tuple[str, str] | None:
    stamps_of = built(stamp, process_declaration_stamps)
    key: tuple[Any, ...] | None = None
    if transcript:
        try:
            stamps = [stamps_of.transcript(transcript), stamps_of.file(cadence.work_product_path(transcript))]
        except OSError, TypeError, ValueError:
            stamps = [None]
        key = (transcript, workspace, allow_open, allow_pending_approval, *stamps) if all(stamps) else None
    if key is not None and key in DECLARATION_AUDITS:
        return DECLARATION_AUDITS[key]
    extra = {ALLOW_PENDING_APPROVAL: True} if allow_pending_approval else {}
    problem: tuple[str, str] | None = cadence.work_product_problem(
        transcript, workspace, allow_open=allow_open, **extra
    )
    if key is not None:
        DECLARATION_AUDITS[key] = problem
    return problem


def own_work_running(
    cadence: Any, transcript: handle.Session, slot_directory: str | None = None, *, reads: WorkReads | Adapters
) -> bool:
    reads = built(reads, process_work_reads)
    stamp = session.transcript_stamp(transcript, files=reads.files)
    key: tuple[Any, ...] | None = (transcript, slot_directory, stamp) if stamp else None
    if key is not None and key in reads.readings:
        return reads.readings[key]
    running = own_work_reading(cadence, transcript, slot_directory, reads=reads)
    if key is not None:
        reads.readings[key] = running
    return running


def own_work_reading(
    cadence: Any, transcript: handle.Session, slot_directory: str | None = None, *, reads: WorkReads | Adapters
) -> bool:
    reads = built(reads, process_work_reads)
    if live_scripts(cadence, transcript, reads, any_command):
        return True
    if own_gate_holds_slot(cadence, transcript, slot_directory):
        return True
    if reads.running_agents(transcript):
        return True
    return own_matrix_open(transcript, reads=reads)


type AgentWork = Callable[[handle.Session], list[str]]


def process_agent_work(adapters: Adapters) -> AgentWork:
    def work(transcript: handle.Session) -> list[str]:
        return session.known(session.running_agents(transcript, transcripts=adapters))

    return work


def running_agents(transcript: handle.Session, *, agents: AgentWork | Adapters) -> list[str]:
    if not transcript:
        return []
    return built(agents, process_agent_work)(transcript)


def own_matrix_open(transcript: handle.Session, *, reads: WorkReads | Adapters) -> bool:
    reads = built(reads, process_work_reads)
    newest = newest_matrix_request(transcript, reads.matrix_requests)
    if newest is None:
        return False
    if reads.files.is_file(newest.path):
        return True
    run_file = os.path.join(os.path.dirname(os.path.dirname(newest.path)), MATRIX_RUN_FILE)
    return matrix_run_started_since(run_file, newest.stamp, reads.files)


def process_matrix_requests(adapters: Adapters) -> Callable[[handle.Session], list[session.MatrixRequest]]:
    def requests(transcript: handle.Session) -> list[session.MatrixRequest]:
        return session.known(session.matrix_requests(transcript, transcripts=adapters))

    return requests


def newest_matrix_request(
    transcript: handle.Session, requests: Callable[[handle.Session], list[session.MatrixRequest]]
) -> session.MatrixRequest | None:
    try:
        found = requests(transcript)
    except OSError:
        return None
    return max(found, key=lambda request: request.stamp, default=None)


SLOT_OWNER_SESSION = "session "
RE_SLOT_OWNER_SESSION = deferred_pattern.deferred(
    re.escape(SLOT_OWNER_SESSION) + "(" + session_home.RE_SESSION_ID.pattern + ")", re.IGNORECASE
)
MATRIX_STAMP_FORMAT = "%Y%m%d%H%M%S"
SECOND_FORMAT = "%Y-%m-%dT%H:%M:%S"
UTC_SUFFIXES = (utc_marks.UTC_OFFSET, utc_marks.ZULU)


def matrix_run_started_since(run_file: str, stamp: str, files: WorkFiles) -> bool:
    try:
        record = json.loads(files.read_text(run_file).removeprefix(plain_words.BYTE_ORDER_MARK))
    except OSError, ValueError:
        return False
    started = json_fields.text(record, STARTEDAT)
    if started is None or not started.endswith(UTC_SUFFIXES):
        return False
    requested = datetime.strptime(stamp, MATRIX_STAMP_FORMAT).strftime(SECOND_FORMAT)
    return started[: len(requested)] >= requested


def own_gate_holds_slot(cadence: Any, transcript: handle.Session, slot_directory: str | None = None) -> bool:
    if not transcript:
        return False
    owner = json_fields.text(cadence.gate_slot_holder(slot_directory), claude_temp.GATE_SLOT_OWNER)
    return owner is not None and SLOT_OWNER_SESSION + session.session_id(transcript) in owner


SCHTASKS = "schtasks"
QUERY_OPTION = "/Query"
TASK_NAME_OPTION = "/TN"
QUERY_FORMAT = ("/FO", "CSV", "/NH", "/V")
NEXT_RUN_COLUMN = 2
STATUS_COLUMN = 3
NO_NEXT_RUN = "N/A"


def wake_task_query(task: str) -> list[str]:
    return [SCHTASKS, QUERY_OPTION, TASK_NAME_OPTION, task, *QUERY_FORMAT]


def wake_task_scheduled(
    runner: Callable[..., ports.Reported],
    record: ErrorRecorder,
    task: str | None,
) -> bool:
    if not task:
        return False
    done = runner(wake_task_query(task))
    if done.returncode is None:
        record(OSError(done.stderr))
        return False
    if done.returncode != exit_codes.SUCCEEDED:
        return False
    import csv

    rows = [row for row in csv.reader(run_output.output_lines(done)) if len(row) > STATUS_COLUMN]
    if not rows:
        return False
    first_row = next(iter(rows))
    next_run, status = first_row[NEXT_RUN_COLUMN].strip(), first_row[STATUS_COLUMN].strip()
    return status.lower() != DISABLED and bool(next_run) and next_run != NO_NEXT_RUN


class Idles(NamedTuple):
    cadence_module: Callable[[], Any]
    declaration_problem: Callable[..., tuple[str, str] | None]
    wake_task_scheduled: Callable[[], bool]
    workspace_root: Callable[[], str]
    record: ErrorRecorder


IDLE_CHECKS = ("cadence_module", "declaration_problem")


def process_idles(adapters: Adapters) -> Idles:
    return Idles(
        **live_checks(IDLE_CHECKS, adapters),
        wake_task_scheduled=functools.partial(
            wake_task_scheduled,
            adapters.run,
            adapters.record,
            adapters.environ.get(env_names.HARNESS_MASTER_WAKE_TASK),
        ),
        workspace_root=functools.partial(session_home.workspace_root, adapters.environ),
        record=adapters.record,
    )


def master_idle(
    text: str | None,
    transcript: handle.Session,
    workspace: str | None = None,
    *,
    environ: Mapping[str, str],
    idles: Idles | Adapters,
) -> bool:
    if not text or not RE_IDLE_LINE.search(RE_FENCE.sub("", text)) or not transcript:
        return False
    if not runs_as(MASTER_SESSION_VARIABLE, environ):
        return False
    reads = built(idles, process_idles)
    try:
        cadence = reads.cadence_module()
        if cadence is None:
            return False
        place = reads.workspace_root() if workspace is None else workspace
        if reads.declaration_problem(cadence, transcript, place) is not None:
            return False
        return bool(reads.wake_task_scheduled())
    except Exception as hook_error:
        reads.record(hook_error)
        return False


def deferral_holder_check(
    handoff_rows: Mapping[str, Any], question_statuses: Mapping[str, Any], unsettled_parked: Iterable[str] = ()
) -> Callable[[str], bool]:
    open_questions = {
        plain_words.before(str(doc_id), parking_lot_fields.ID_JOIN).lower()
        for doc_id, status in question_statuses.items()
        if status == parking_lot_fields.OPEN
    } | {str(short).lower() for short in unsettled_parked}

    from harness.hooks import audit_findings

    def live(holder: str) -> bool:
        if holder.startswith(audit_findings.HANDOFF_PREFIX):
            row = handoff_rows.get(holder.removeprefix(audit_findings.HANDOFF_PREFIX))
            return isinstance(row, dict) and row.get(parking_lot_fields.STATUS) == parking_lot_fields.OPEN
        return holder in open_questions

    return live


class IdleAudits(NamedTuple):
    cadence_module: Callable[[], Any]
    handoff_rows_read: Callable[[handle.Session, str | None], dict[str, Any]]
    board_url: Callable[[], str | None]
    page_reads_this_turn: Callable[[handle.Session, str | None], tuple[bool, Mapping[str, Any]]]
    parked_questions: Callable[[handle.Session, str | None], list[tuple[str, str]]]
    session_withdrawn_ids: Callable[[handle.Session, str | None], set[str]]
    read_view: Callable[[str], Any]
    uncovered_rows: Callable[..., list[str]]
    audits_root: str
    record: ErrorRecorder


IDLE_AUDIT_CHECKS = ("cadence_module", "handoff_rows_read")
AUDITS_UNLOADED = messages.Message(
    "stop_check.AUDITS_UNLOADED",
    "the daily audits' open findings could not be read: the gate-cadence hook did not load",
)
AUDITS_UNREAD = messages.Message(
    "stop_check.AUDITS_UNREAD",
    "the daily audits' open findings could not be read against the declaration ({error})",
)
SETTLED_STATUSES = (parking_lot_fields.ANSWERED, parking_lot_fields.WITHDRAWN)


def process_idle_audits(adapters: Adapters) -> IdleAudits:
    from harness.hooks import audit_findings, declaration

    return IdleAudits(
        **live_checks(IDLE_AUDIT_CHECKS, adapters),
        board_url=functools.partial(coordination.board_url_in, adapters.environ),
        page_reads_this_turn=functools.partial(page_reads_this_turn, parked=adapters),
        parked_questions=functools.partial(parked_questions, parked=adapters),
        session_withdrawn_ids=functools.partial(session_withdrawn_ids, obligations=adapters),
        read_view=functools.partial(declaration.read_view, store=adapters),
        uncovered_rows=functools.partial(audit_findings.uncovered_rows, files=adapters.files),
        audits_root=claude_temp.audits_root_of(adapters),
        record=adapters.record,
    )


def idle_audit_problems(
    transcript: handle.Session,
    audits_root: str | None = None,
    now: datetime | None = None,
    page_url: str | None = None,
    *,
    audits: IdleAudits | Adapters,
) -> list[str]:
    try:
        reads = built(audits, process_idle_audits)
        cadence = reads.cadence_module()
        if cadence is None:
            return [said(AUDITS_UNLOADED)]
        data = reads.read_view(cadence.work_product_path(transcript)) or {}
        session_id = session.known_session_id(transcript)
        _, statuses = reads.page_reads_this_turn(transcript, page_url)
        parked = reads.parked_questions(transcript, page_url)
        withdrawn = reads.session_withdrawn_ids(transcript, page_url)
        live = deferral_holder_check(
            reads.handoff_rows_read(transcript, reads.board_url()),
            statuses,
            unsettled_of(parked, withdrawn, statuses),
        )
        found = reads.uncovered_rows(data, audits_root or reads.audits_root, now, session_id, live)
        return [rendered(problem) for problem in found]
    except Exception as hook_error:
        hook_errors.record_through(audits, hook_error)
        return [said(AUDITS_UNREAD, error=hook_error)]


def unsettled_of(parked: Iterable[tuple[str, str]], withdrawn: Iterable[str], statuses: Mapping[str, Any]) -> set[str]:
    gone = {doc_id.lower() for doc_id in withdrawn}
    return {
        plain_words.before(doc_id, parking_lot_fields.ID_JOIN).lower()
        for _, doc_id in parked
        if doc_id.lower() not in gone and (statuses.get(doc_id) or statuses.get(doc_id.lower())) not in SETTLED_STATUSES
    }


MASTER_WAIT_SIGNALS = (OWN_GATE_SIGNAL, QUEUED_GATE_SIGNAL, QUEUED_PEER_SIGNAL)


WRITE_TARGETS = ("page", "artifact", "board", "parking lot", "parking-lot")
WRITE_NOUN = "write"
WRITE_STATES = ("are", "is", "were", "stay", "remain")
BLOCKED_STATES = ("blocked", "refused", "denied", "impossible")
BLOCKING_VERBS = ("block", "blocks", "blocking", "prevent", "prevents")
BLOCKING_OWNERS = ("my", "your", "the", "all", "every")
UNABLE_LEADS = ("can't", "cannot", "can not", "unable to")
WRITING_VERBS = ("write", "park", "publish")
ANYTHING_WORD = "anything"
WRITE_PLACES = ("to", "on")
PLACE_OWNERS = ("the", "my", "your")
WRITE_NOUNS = WRITE_NOUN + r"s?"
RE_WRITES_BLOCKED = deferred_pattern.deferred(
    r"(?:\b"
    + plain_words.either(WRITE_TARGETS)
    + r"\s+"
    + WRITE_NOUNS
    + r"\s+"
    + plain_words.either(WRITE_STATES)
    + r"\s+"
    + plain_words.either(BLOCKED_STATES)
    + r"|\b"
    + plain_words.either(BLOCKING_VERBS)
    + r"\s+"
    + plain_words.either(BLOCKING_OWNERS)
    + r"?\s*"
    + plain_words.either(WRITE_TARGETS)
    + r"\s+"
    + WRITE_NOUNS
    + r"|\b"
    + plain_words.either(UNABLE_LEADS)
    + r"\s+"
    + plain_words.either(WRITING_VERBS)
    + r"\s+(?:"
    + ANYTHING_WORD
    + r"\s+)?"
    + plain_words.either(WRITE_PLACES)
    + r"\s+"
    + plain_words.either(PLACE_OWNERS)
    + r"\s+"
    + plain_words.either(WRITE_TARGETS)
    + ")",
    re.IGNORECASE,
)
FALSE_WRITE_BLOCK_REASON = messages.Message(
    "stop_check.FALSE_WRITE_BLOCK_REASON",
    "your reply says the page or artifact writes are blocked ({line}), but this session made a write that went "
    "through in this turn, so the claim is false. A refused write is one call Claude Code withheld, never a "
    "standing block: say which call was refused and what you did next, or make the write.\n{rules_pointer}",
)


WRITES_BLOCKED_WIDTH = 200


def writes_blocked_line(text: str | None) -> str | None:
    for line in unfenced_lines(text):
        if RE_WRITES_BLOCKED.search(line):
            return line.strip()[:WRITES_BLOCKED_WIDTH]
    return None


ARTIFACT_WRITE_ACTIONS = (
    claude_code_protocol.ARTIFACT_SET,
    claude_code_protocol.ARTIFACT_UPDATE,
    claude_code_protocol.STR_REPLACE,
    claude_code_protocol.ARTIFACT_DELETE,
    claude_code_protocol.ARTIFACT_BATCH,
)


def committed_write(call: session.CallResult) -> bool:
    return (
        call.name == claude_code_protocol.ARTIFACT_DATA
        and call.input.get(claude_code_protocol.ACTION) in ARTIFACT_WRITE_ACTIONS
        and not call.is_error
        and artifact_db_calls.committed(call.text)
    )


class TurnWrites(NamedTuple):
    calls: Callable[[handle.Session], list[session.CallResult]]
    record: ErrorRecorder


def process_turn_writes(adapters: Adapters) -> TurnWrites:
    def calls(transcript: handle.Session) -> list[session.CallResult]:
        found = session.turn_tool_calls(transcript, (claude_code_protocol.ARTIFACT_DATA,), transcripts=adapters)
        return session.known_unless_missing(found, [])

    return TurnWrites(calls=calls, record=adapters.record)


def landed_artifact_write_this_turn(transcript: handle.Session, *, turn: TurnWrites) -> bool:
    if not transcript:
        return False
    return any(committed_write(call) for call in turn.calls(transcript))


def false_write_block(text: str | None, transcript: handle.Session, *, turn: TurnWrites | Adapters) -> str | None:
    line = writes_blocked_line(text)
    if not line:
        return None
    try:
        landed = landed_artifact_write_this_turn(transcript, turn=built(turn, process_turn_writes))
        return line if landed else None
    except Exception as hook_error:
        hook_errors.record_through(turn, hook_error)
        return None


def master_write_held(
    transcript: handle.Session,
    environ: Mapping[str, str],
    *,
    turns: Any,
    record: ErrorRecorder,
) -> bool:
    try:
        from harness.hooks import turn_origin

        return runs_as(MASTER_SESSION_VARIABLE, environ) and turn_origin.holds_writes(transcript, turns=turns)
    except Exception as hook_error:
        record(hook_error)
        return False


def master_claims_done(text: str | None, environ: Mapping[str, str]) -> bool:
    return bool(text and RE_DONE_LINE.search(RE_FENCE.sub("", text))) and runs_as(MASTER_SESSION_VARIABLE, environ)


def master_waits(signal: str | None) -> bool:
    return signal in MASTER_WAIT_SIGNALS or signal == BLOCKER_SIGNAL


def master_wake_sent(messaged: bool, *, environ: Mapping[str, str]) -> bool:
    return bool(messaged) and runs_as(MASTER_WAKE_VARIABLE, environ)


def poke_sent(messaged: bool, *, environ: Mapping[str, str]) -> bool:
    return bool(messaged) and runs_as(POKE_VARIABLE, environ)


MASTER_PUSH_REASON = messages.Message(
    "stop_check.MASTER_PUSH_REASON",
    "you are the master, and nobody watches this conversation, so the operator learns of a question only from a "
    "push: {ids} is open on your page and no PushNotification has named it. Send one PushNotification (status "
    "proactive), under 200 characters, naming {ids} and your parking-lot page link, then end the turn. Each "
    "question needs naming once.\n{rules_pointer}",
)
MASTER_DONE_TAG = "master-done:"
MASTER_DONE_REASON = messages.Message(
    "stop_check.MASTER_DONE_REASON",
    "the master session never ends on DONE:. Its goal is a standing one, read again every cycle, so nothing it "
    "does finishes it. Work what is left of the cycle, then end on an IDLE: line.\n{rules_pointer}",
)
IDLE_AUDITS_REASON = messages.Message(
    "stop_check.IDLE_AUDITS_REASON",
    "the master's IDLE:, WAITING: or QUEUED: ends a turn only once every daily audit ran today and each of its "
    "open rows is worked: an audit needs no gate slot, so a wait is no reason to leave one undone. Still owed:\n"
    '{rows}\nFix and verify each row and name its key in a declared item, or add a deferred entry {{"key": ..., '
    '"reason": ...}} naming the board hand-off (handoff:<row id>) or the parked question (qN) that holds it, and '
    "read that row or question in this turn so the read shows it open (one read holds for every stop in the turn); "
    "a withdrawn hand-off or an answered question holds nothing. Run any audit that has not run today.\n"
    "{rules_pointer}",
)
UNDECLARED_REASON = messages.Message(
    "stop_check.UNDECLARED_REASON",
    "a goal is pinned and this session has no work-product declaration, so nothing says what its work is or when "
    "it is done. Run harness/entries/declaration_cli.py declare now, then add an item for each repo you will edit "
    "(a goal that edits no file declares with no item).\n{rules_pointer}",
)
UNREGISTERED_REASON = messages.Message(
    "stop_check.UNREGISTERED_REASON",
    "{problem} The operator's /goal is held back until it lands. Then ask them for the goal, or carry on with it.\n"
    "{rules_pointer}",
)
UNCONSENTED_REASON = messages.Message(
    "stop_check.UNCONSENTED_REASON",
    "{problem} Then ask the operator for the goal, or carry on with it.\n{rules_pointer}",
)


def registration_hold(
    signal: str | None,
    transcript: handle.Session,
    session_id: str,
    state_root: str,
    board: coordination.Board | Adapters,
) -> tuple[str | None, str | None]:
    clear = (None, None)
    if signal in (*OPERATOR_ENDINGS, NO_TEXT_SIGNAL) or signal in MESSENGER_SIGNALS or refused_signal(signal):
        return clear
    board = built(board, coordination.process_board)
    if not coordination.in_force(board):
        return clear
    if not coordination.registered_latched(transcript, session_id, state_root, board):
        return coordination.unregistered_reason(session_id, board), None
    if not coordination.consented_latched(transcript, session_id, state_root, board):
        return None, coordination.unconsented_reason(session_id, board)
    return clear


WAIT_CLAIM_NOTE = messages.Message("stop_check.WAIT_CLAIM_NOTE", "Your {token} line was not accepted: {why}.")
NOTE_LEAD = ": "

DECLARATION_PLACE = messages.Message(
    "stop_check.DECLARATION_PLACE",
    "work-products/<session>.json in the claude folder of the account's temp folder (CLAUDE_CODE_TMPDIR when set)",
)

OPEN_ITEM_REASON = messages.Message(
    "stop_check.OPEN_ITEM_REASON",
    "your NEEDED: or question names none of the {count} open items you can work yourself (first: {first}).\nWork "
    "them now with a tool call, or put four consecutive words of the item in that line; all are in "
    "{declaration_place}.\n{rules_pointer}",
)

OPEN_ITEM_NAMING_WORDS = 4


def pending_item_texts(data: Any) -> set[str]:
    repos = declared_repos(data)
    if repos is None:
        return set()
    return {
        text.strip()
        for _, entry in declared_entries(repos)
        if (text := item_text(entry)) is not None and parked_id(entry)
    }


def declaration_at(path: str, items: Items) -> Any:
    try:
        return items.declaration_data(path)
    except OSError, ValueError:
        return None


def stop_words(text: str | None) -> str:
    question = closing_question(text)
    stop_lines = [*needed_lines(text), *([question] if question else [])]
    return plain_words.SPACE + plain_words.normalised_words(plain_words.SPACE.join(stop_lines)) + plain_words.SPACE


def needed_lines(text: str | None) -> list[str]:
    return RE_NEEDED_LINE.findall(RE_FENCE.sub("", text)) if text is not None else []


def names_item(spoken: str, item: str) -> bool:
    tokens = plain_words.normalised_words(item).split()
    size = min(OPEN_ITEM_NAMING_WORDS, len(tokens))
    return any(
        plain_words.SPACE + plain_words.SPACE.join(tokens[at : at + size]) + plain_words.SPACE in spoken
        for at in range(len(tokens) - size + INCLUSIVE_END)
    )


def unworked_of(text: str | None, declared: Mapping[str, list[tuple[str, bool, Any]]], pending: set[str]) -> list[str]:
    open_items = [
        item for entries in declared.values() for item, done, _ in entries if not done and item not in pending
    ]
    if not open_items:
        return []
    spoken = stop_words(text)
    return [] if any(names_item(spoken, item) for item in open_items) else open_items


def unworked_open_items(text: str | None, transcript: handle.Session, *, items: Items | Adapters) -> list[str]:
    if not transcript:
        return []
    reads = built(items, process_items)
    try:
        cadence = reads.cadence_module()
        if cadence is None:
            return []
        path = cadence.work_product_path(transcript)
        parsed = cadence.read_work_product(path)
        if not parsed:
            return []
        declared, _ = parsed
        return unworked_of(text, declared, pending_item_texts(declaration_at(path, reads)))
    except Exception as hook_error:
        reads.record(hook_error)
        return []


NEXT_ITEM_CLIP = 120
UNEARNED_REASON_ACTION = messages.Message("stop_check.UNEARNED_REASON_ACTION", "Keep working now, with a tool call.")
NEXT_ITEM_LEAD = messages.Message("stop_check.NEXT_ITEM_LEAD", "Your next open item, quoted from your declaration:")
NEXT_ITEM_QUOTE = messages.Message("stop_check.NEXT_ITEM_QUOTE", '{next_item_lead} "{item}".')
NEXT_ITEM_WORK = messages.Message("stop_check.NEXT_ITEM_WORK", " Work it now with a tool call.")
APPROVED_BY_WORDS = messages.Message("stop_check.APPROVED_BY_WORDS", ' The operator directed it: "{words}".')
APPROVED_BY_ANSWER = messages.Message(
    "stop_check.APPROVED_BY_ANSWER",
    " The operator directed it in their answer to {question}.",
)
ASKED_ITEM_ACTION = messages.Message(
    "stop_check.ASKED_ITEM_ACTION",
    "The operator's newest message asks (a question or a read-only skill): answer it in this reply, then work your "
    'next open item, "{item}", with a tool call. Every declared item carries the operator\'s approval, so it is '
    "work they asked for.",
)


EXPIRED_WAIT_ACTION = messages.Message(
    "stop_check.EXPIRED_WAIT_ACTION",
    'Your next open item, quoted from your declaration: "{item}". Its wait is over ({detail}): fetch origin, '
    "rebase onto it, and work the item now with a tool call.",
)


PENDING_WAIT_ACTION = messages.Message(
    "stop_check.PENDING_WAIT_ACTION",
    "Every open item waits on a question you parked that no read of your page shows answered ({ids}), so no item "
    "carries the operator's approval yet. Do any other work you can with a tool call; only when none is left, end "
    "with a NEEDED: line naming the operator and {ids} by id that quotes the goal and asks nothing new.",
)


def next_item_action(
    item: str, transcript: handle.Session, expired: str | None = None, *, items: Items | Adapters, ask_open: bool = True
) -> str:
    reads = built(items, process_items)
    if ask_open and operator_asked_no_work(
        reads.last_operator_text(transcript), asks=Asks(reads.cadence_module, reads.read_only_skills)
    ):
        return said(ASKED_ITEM_ACTION, item=item)
    if expired:
        return said(EXPIRED_WAIT_ACTION, item=item, detail=quotable_line(expired))
    return next_item_text(item, item_approval(transcript, item, items=reads))


def next_item_text(item: str, approved: str | None) -> str:
    return "".join(
        part for part in (said(NEXT_ITEM_QUOTE, item=item), approved, said(NEXT_ITEM_WORK)) if part is not None
    )


def item_approval(transcript: handle.Session, item: str, *, items: Items | Adapters) -> str | None:
    reads = built(items, process_items)
    try:
        entry = declared_entry(read_declaration_for(reads.cadence_module(), transcript, reads), item)
        return approval_sentence(entry.get(declaration_fields.APPROVAL) if entry else None)
    except Exception as hook_error:
        reads.record(hook_error)
    return None


def declared_entry(data: Any, item: str) -> dict[str, Any] | None:
    repos = declared_repos(data)
    entries = declared_entries(repos) if repos is not None else []
    return next((entry for _, entry in entries if quotable_line(entry.get(declaration_fields.ITEM)) == item), None)


def approval_sentence(approval: object) -> str | None:
    if not isinstance(approval, dict):
        return None
    if approval.get(declaration_fields.WORDS):
        return said(APPROVED_BY_WORDS, words=quotable_line(approval[declaration_fields.WORDS]))
    if approval.get(parking_lot_fields.QUESTION):
        return said(APPROVED_BY_ANSWER, question=quotable_line(approval[parking_lot_fields.QUESTION]))
    return None


def first_open_item(transcript: handle.Session, *, items: Items | Adapters) -> str | None:
    item, _ = first_workable_item(transcript, items=items)
    return item


def first_workable_item(transcript: handle.Session, *, items: Items | Adapters) -> tuple[str | None, str | None]:
    item, detail, _ = workable_item_or_holds(transcript, items=items)
    return item, detail


def question_waits_of(repos: Mapping[str, Any], waits: Callable[[dict[str, Any]], bool]) -> dict[str, str]:
    return {
        text.strip(): pending
        for _, entry in declared_entries(repos)
        if (text := item_text(entry)) is not None and is_open(entry) and waits(entry) and (pending := parked_id(entry))
    }


def open_question_waits(transcript: handle.Session, *, items: Items | Adapters) -> dict[str, str]:
    reads = built(items, process_items)
    try:
        repos = session_repos(transcript, reads)
        if repos is None:
            return {}
        return question_waits_of(repos, question_wait(transcript, None, reads))
    except Exception as hook_error:
        reads.record(hook_error)
        return {}


type Workable = tuple[str | None, str | None, list[str]]


def workable_item_or_holds(transcript: handle.Session, *, items: Items | Adapters) -> Workable:
    if not transcript:
        return None, None, []
    held: dict[handle.Session, Workable] = decision_cache(WORKABLE_STATE)
    if transcript not in held:
        held[transcript] = read_workable_item(transcript, built(items, process_items))
    return held[transcript]


def read_workable_item(transcript: handle.Session, reads: Items) -> Workable:
    held: list[str] = []
    try:
        cadence = reads.cadence_module()
        parsed = cadence.read_work_product(cadence.work_product_path(transcript)) if cadence is not None else None
        if cadence is None or not parsed:
            return None, None, []
        lookup = ItemWaits(transcript, reads)
        gating = reads.own_gating_repos(transcript, cadence, reads.workspace_root, reads.record)
        declared, _ = parsed
        for item in undone_items(declared, gating):
            pending = lookup.pending.get(item)
            if pending:
                held += [] if pending in held else [pending]
                continue
            workable = workable_detail(lookup, item)
            if workable is not None:
                (detail,) = workable
                return quotable_line(item), detail, held
        return None, None, held
    except Exception as hook_error:
        reads.record(hook_error)
        return None, None, []


def workable_detail(lookup: ItemWaits, item: str) -> tuple[str | None] | None:
    from harness.hooks import work_product_closure

    state, detail = lookup.waits.get(item, (None, None))
    if state == work_product_closure.WAITING:
        return None
    return (detail if state == work_product_closure.EXPIRED else None,)


def undone_items(repos: dict[str, list[tuple[str, bool, Any]]], gating: set[str]) -> list[str]:
    return [item for repo, entries in repos.items() if repo not in gating for item, done, _ in entries if not done]


def own_gating_repos(
    transcript: handle.Session,
    cadence: types.ModuleType,
    workspace_root: Callable[[], str],
    record: ErrorRecorder,
) -> set[str]:
    try:
        workspace = workspace_root()
        gates: list[dict[str, Any]] = session.otherwise(
            cadence.open_gates(transcript, cadence.caching_classifier()), []
        )
    except Exception as hook_error:
        record(hook_error)
        return set()
    repos = set()
    for gate in gates:
        found = (
            cadence.gate_checkout(gate[claude_code_protocol.COMMAND], workspace)
            if gate[cadence.STATE] == cadence.BACKGROUND
            else None
        )
        if found:
            repo, _ = found
            repos.add(repo)
    return repos


class ItemWaits:
    def __init__(self, transcript: handle.Session, items: Items) -> None:
        self.transcript = transcript
        self.items = items

    @functools.cached_property
    def pending(self) -> dict[str, str]:
        return open_question_waits(self.transcript, items=self.items)

    @functools.cached_property
    def waits(self) -> dict[str, tuple[str, str]]:
        found = self.items.declared_peer_waits(self.transcript)
        peer_waits, _ = found if found else ([], [])
        return {waited: (state, detail) for _, waited, state, detail, _ in peer_waits}


CLIPPED_MARK = "..."
QUOTED_CLAIM = '{where}: "{sentence}"'
QUOTED_CLAIM_JOIN = "; "


def quotable_line(text: object) -> str:
    printable = "".join(ch if ch.isprintable() else plain_words.SPACE for ch in str(text))
    flat = plain_words.SPACE.join(printable.replace(plain_words.DOUBLE_QUOTE, plain_words.APOSTROPHE).split())
    return flat if len(flat) <= NEXT_ITEM_CLIP else flat[: NEXT_ITEM_CLIP - len(CLIPPED_MARK)] + CLIPPED_MARK


COMMIT_ASK_REASON = messages.Message(
    "stop_check.COMMIT_ASK_REASON",
    "your stop asks the operator to put a change on origin, and carries no commit message block.\nPut the drafted "
    "commit message for each repo in this reply, in a fenced block of its subject and description, so it is never "
    "a scroll back away; or drop the ask, since committing is the operator's, and park a green repo's message with "
    "parking_lot.py commit <Repo> <message file>.\n{rules_pointer}",
)


PEER_LANDING_REASON = messages.Message(
    "stop_check.PEER_LANDING_REASON",
    "your stop asks the operator to commit, push or check in another session's change ({peer}). That session's "
    "commit message is already parked on its own page, so the ask hands the operator nothing they lack, and a "
    "peer's landing is never this session's hand-off. When your gate waits on that change, write QUEUED: naming "
    "the session by its id, which passes only while its worktree holds a change origin lacks; otherwise keep "
    "working.\n{rules_pointer}",
)


def peer_landing_asked(text: str | None, transcript: handle.Session, *, reachable: Reachable | Adapters) -> str | None:
    reads = built(reachable, process_reachable)
    return landing_claims.peer_landing_asked(
        text,
        transcript,
        lambda: registered_sessions(transcript, reads.files),
        reads.record,
        reads.name_pattern,
    )


STALE_LANDING_REASON = messages.Message(
    "stop_check.STALE_LANDING_REASON",
    'your {token} line says a change is not on origin ("{claim}") and this turn ran no git fetch, so the claim '
    "rests on origin as it was fetched before you acted. Run git fetch origin --prune in that checkout first and "
    "write what it shows, or drop the claim.\n{rules_pointer}",
)


RE_SENTENCE_SPLIT = deferred_pattern.deferred(r"(?<=[.!?])\s+|(?<![.!?])\n+")
ANSWERED_CLAIM_REASON = messages.Message(
    "stop_check.ANSWERED_CLAIM_REASON",
    "this turn calls parked question {ids} open, and a read of your page shows it answered or withdrawn. The words "
    "that say so: {quoted}. Rewrite them from the page, or drop them; words sent earlier in the turn cannot be "
    'rewritten, so settle those with a clause of this message that says each of {ids} is answered ("{ids} is '
    'answered"). Then act on the answer: it is a decision that frees you to work.\n{rules_pointer}',
)


def quoted_sources(transcript: handle.Session, *, since: Callable[[handle.Session], list[str]] | Adapters) -> list[str]:
    if not transcript:
        return []
    try:
        return built(since, since_reader)(transcript)
    except OSError:
        return []


def since_reader(adapters: Adapters) -> Callable[[handle.Session], list[str]]:
    def quotable(transcript: handle.Session) -> list[str]:
        return session.known(session.quotable_since_operator(transcript, transcripts=adapters))

    return quotable


def without_quoted_sources(
    text: str, sources: Sequence[str], operator_words: Callable[[str], list[str]] | None = None
) -> str:
    said = None if operator_words is None else functools.cache(operator_words)

    def operator_repeats(quoted: str) -> bool:
        return said is not None and bool(normalised_words(quoted).strip()) and bool(said(quoted))

    def dropped(match: re.Match[str]) -> bool:
        quoted = match.group(STRAIGHT_QUOTED_GROUP) or match.group(CURLY_QUOTED_GROUP)
        return any(quoted in source for source in sources) or operator_repeats(quoted)

    if not sources and operator_words is None:
        return text
    return without_spans(text, RE_QUOTED_SPAN, dropped)


def skip_space(text: str, at: int) -> int:
    while at < len(text) and text[at].isspace():
        at += ONE_CHARACTER
    return at


CLAUSE_MARKS = ",;"
CLAUSE_WORD = "and"


def split_clauses(sentence: str) -> list[str]:
    parts: list[str] = []
    start = at = text_lines.FILE_START
    while at < len(sentence):
        char = sentence[at]
        if char in CLAUSE_MARKS:
            parts.append(sentence[start:at])
            start = at = skip_space(sentence, at + ONE_CHARACTER)
        elif char.isspace() and (at == text_lines.FILE_START or not sentence[at - ONE_CHARACTER].isspace()):
            word = skip_space(sentence, at)
            after = word + len(CLAUSE_WORD)
            if sentence[word:after].lower() == CLAUSE_WORD and after < len(sentence) and sentence[after].isspace():
                parts.append(sentence[start:at])
                start = at = skip_space(sentence, after)
            else:
                at = word
        else:
            at += ONE_CHARACTER
    parts.append(sentence[start:])
    return parts


def answered_question_claimed_open(
    texts: Iterable[tuple[str, str | None]],
    settled: Callable[[], set[str]],
    sources: Sequence[str] = (),
    goal: str | None = None,
    operator_words: Callable[[str], list[str]] | None = None,
    parked: Callable[[], set[str]] | None = None,
) -> list[tuple[str, str, str]]:
    found = []
    ids_settled = functools.cache(lambda: {str(doc_id).lower() for doc_id in settled()})
    ids_open = functools.cache(
        lambda: {str(doc_id).lower() for doc_id in (parked() if parked else set())} - ids_settled()
    )
    for where, said in texts:
        if said is None:
            continue
        text = without_goal_text(without_quoted_sources(RE_FENCE.sub("", said), sources, operator_words), goal)
        for clause in (clause for sentence in RE_SENTENCE_SPLIT.split(text) for clause in split_clauses(sentence)):
            found += [
                (short, where, plain_words.spaced(clause))
                for short in sorted(claimed_open_ids(clause))
                if is_settled(short, ids_settled()) and not is_settled(short, ids_open())
            ]
    return found


def claimed_open_ids(clause: str) -> set[str]:
    mentioned = {mention.lower() for mention in RE_SHORT_ID_MENTION.findall(clause)}
    return mentioned if mentioned and question_mentions.claims_open(clause) else set()


def is_settled(short: str, ids_settled: set[str]) -> bool:
    return short in ids_settled or any(doc_id.startswith(short + parking_lot_fields.ID_JOIN) for doc_id in ids_settled)


def quoted_open_claims(open_claims: Iterable[tuple[str, str, str]]) -> str:
    quoted = []
    for _, where, sentence in open_claims:
        line = QUOTED_CLAIM.format(where=where, sentence=quotable_line(sentence))
        if line not in quoted:
            quoted.append(line)
    return QUOTED_CLAIM_JOIN.join(quoted)


class Claims(NamedTuple):
    cadence_module: Callable[[], Any]
    quoted_sources: Callable[[handle.Session], list[str]]
    operator_corpus: Callable[[handle.Session, str], list[str]]
    own_parked_lookup: Callable[[handle.Session], Callable[[], set[str]]]
    settled_lookup: Callable[[handle.Session], Callable[[], set[str]]]
    answered_times: Callable[[handle.Session], dict[str, Any]]
    record: ErrorRecorder


CLAIM_CHECKS = ("cadence_module", "quoted_sources", "own_parked_lookup", "settled_lookup", "answered_times")


def process_claims(adapters: Adapters) -> Claims:
    return Claims(
        **live_checks(CLAIM_CHECKS, adapters),
        operator_corpus=functools.partial(operator_corpus, checks=adapters),
        record=adapters.record,
    )


def open_claims_about_answered(
    facts: dict[str, Any],
    transcript: handle.Session,
    goal: str | None = None,
    *,
    claims: Claims | Adapters,
) -> list[tuple[str, str, str]]:
    reads = built(claims, process_claims)
    try:
        cadence = reads.cadence_module()
        if cadence is None or not transcript:
            return []
        own = facts.get(ASSISTANT_TEXT)
        texts = [(YOUR_MESSAGE, own)] + [(A_SENDMESSAGE_THIS_TURN, body) for body in facts.get(MESSAGES, ())]
        written = [said for _, said in (*texts, *facts.get(TURN_TEXTS, ()))]
        if not any(short_ids(said) for said in written):
            return []
        sources = reads.quoted_sources(transcript)
        corpus = functools.partial(reads.operator_corpus, transcript)
        parked = reads.own_parked_lookup(transcript)
        settled = reads.settled_lookup(transcript)
        found = answered_question_claimed_open(texts, settled, sources, goal, corpus, parked)
        answered = reads.answered_times(transcript)
        earlier = earlier_open_claims(facts.get(TURN_TEXTS, ()), answered, sources, goal, corpus, parked)
        corrected = corrected_ids(own)
        return found + [claim for claim in earlier if claimed_id(claim) not in corrected]
    except Exception as hook_error:
        reads.record(hook_error)
        return []


def claimed_id(claim: tuple[str, str, str]) -> str:
    short, _, _ = claim
    return short


def corrected_ids(text: str | None) -> set[str]:
    if text is None:
        return set()
    return {
        mention.lower()
        for sentence in RE_SENTENCE_SPLIT.split(RE_FENCE.sub("", text))
        for clause in split_clauses(sentence)
        if question_mentions.RE_CLAIM_CLEARED.search(clause)
        for mention in RE_SHORT_ID_MENTION.findall(clause)
    }


def parse_moment(text: object) -> datetime | None:
    try:
        moment = datetime.fromisoformat(str(text))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def earlier_open_claims(
    turn_texts: Iterable[tuple[datetime | None, str]],
    answered: dict[str, Any],
    sources: Sequence[str] = (),
    goal: str | None = None,
    operator_words: Callable[[str], list[str]] | None = None,
    parked: Callable[[], set[str]] | None = None,
) -> list[tuple[str, str, str]]:
    found = []
    for moment, text in turn_texts:
        if moment is None:
            continue
        settled = {doc_id for doc_id, at in answered.items() if (parse_moment(at) or moment) < moment}
        found += answered_question_claimed_open(
            [(EARLIER_IN_THIS_TURN, text)], settled_ids_reader(settled), sources, goal, operator_words, parked
        )
    return found


def own_parked_lookup(transcript: handle.Session, *, adapters: Adapters) -> Callable[[], set[str]]:
    return functools.cache(lambda: {str(doc_id).lower() for _, doc_id in parked_questions(transcript, parked=adapters)})


def settled_ids_reader(settled: set[str]) -> Callable[[], set[str]]:
    return lambda: settled


def answered_times(transcript: handle.Session, *, adapters: Adapters) -> dict[str, Any]:
    from harness.hooks import artifact_check

    return {
        question[parking_lot_fields.ROW_ID]: question[parking_lot_fields.ANSWERED_AT]
        for question in artifact_check.page_questions(transcript, adapters)
    }


LANDING_WORK_REASON = messages.Message(
    "stop_check.LANDING_WORK_REASON",
    "your stop asks the operator to commit or push while your declaration holds {count} open item(s) waiting on no "
    'parked question (first: "{first}"). Landing is the last step, never a hand-off from work you can still do: '
    'finish those items, or park what blocks one and mark it "pending" on that question, then ask.\n{rules_pointer}',
)
HANDOFF_CLOSURE_REASON = messages.Message(
    "stop_check.HANDOFF_CLOSURE_REASON",
    "your NEEDED: or question hands off while {reason}\nA hand-off is earned only when nothing of your own is "
    "left: a repo counts as blocked only while one of its items waits on a parked question, or while a peer's "
    "green change must land first (in another checkout, or in the main checkout the work goes in) and your ask "
    "names that checkout.\n{rules_pointer}",
)


UNPARKED_QUESTION_REASON = messages.Message(
    "stop_check.UNPARKED_QUESTION_REASON",
    "your closing question is not on your parking-lot page (stop-hook-rules.txt).\n1. Park it: db_write, op set, "
    "path questions/qN-slug, with question, context, recommendation, options (the recommended one "
    "first), authority (the authority only the operator holds: credential, production-tradeoff, scope, "
    "outward-action, operator-fact or design-choice), askedBy, askedAt (from Get-Date -AsUTC -Format o) and status "
    "open; the write's result counts as reading it. A defect in the work is never a question: fix it at its "
    "cause.\n2. End on the question as you parked it, naming its qN (it must share at least half the parked "
    "question's words).{rules_pointer}",
)
UNPARKED_NEEDED_REASON = messages.Message(
    "stop_check.UNPARKED_NEEDED_REASON",
    'your NEEDED: line names no question on your parking-lot page:\n  "{ask}"\nA NEEDED: is an ask of the '
    "operator, so it is parked first, as a closing question is: park it with the parking-lot skill (db_write "
    "set on questions, with its context and a recommendation), then name its id (such as q6) on the NEEDED: line.\n"
    "{rules_pointer}",
)
PEER_QUESTION_REASON = messages.Message(
    "stop_check.PEER_QUESTION_REASON",
    "your stop puts {ids} to the operator, and {pronoun} parked on another session's page ({urls}), not yours. "
    "That session asks its own questions on its own page; relaying one asks the operator twice. Drop the relay: "
    "say what you are doing, or name the session whose work you wait on, without its questions.\n{rules_pointer}",
)
REFUSAL_BASIS_REASON = messages.Message(
    "stop_check.REFUSAL_BASIS_REASON",
    "your REFUSING: line {problem}.\nA refusal declines what the operator just asked, in place of working it: it "
    "quotes, in double quotes and verbatim, at least four words of their newest message (the whole message when it "
    "is shorter), and no file write or changing command ran for that message. An earlier message, a written rule "
    'and the stop-hook card decline nothing alone. Write it as REFUSING: <your reason> "<four or more consecutive '
    'words copied exactly from their newest message>", or keep working.\n{rules_pointer}',
)


OPERATOR_CLAIM_REASON = messages.Message(
    "stop_check.OPERATOR_CLAIM_REASON",
    "your reply {problem}.\nAny line that says what the operator asked, said or did quotes, in double quotes and "
    "verbatim, at least four words of the operator message it rests on; words a hook or the harness wrote are "
    "never the operator's. Put four or more consecutive words copied exactly from that message in double quotes on "
    'the line, or rewrite the line without the claim ("you asked", "you stopped", "as you said").\n{rules_pointer}',
)


DONE_OPEN_REASON = messages.Message(
    "stop_check.DONE_OPEN_REASON",
    "your DONE: claims the whole ask while this session's work product is not closed ({problem}).\nDeclare it in "
    '{declaration_place}, finish the edit each open item names, and set that item\'s "done" to true; or report '
    "what you closed in plain prose without DONE:. A read-only ask that changed no file in any repo runs "
    "harness/entries/declaration_cli.py --path <that file> declare and adds no item.\n{rules_pointer}",
)


class Completion(NamedTuple):
    cadence_module: Callable[[], Any]
    declaration_problem: Callable[..., tuple[str, str] | None]
    decision_cache: Callable[[str], dict[Any, Any]]
    done_problem: Callable[..., str | None]
    workspace_root: Callable[[], str]
    record: ErrorRecorder


COMPLETION_CHECKS = ("cadence_module", "declaration_problem", "decision_cache")
DECLARATION_PROBLEM_LINE = "{repo}: {problem}"
CLOSURE_PROBLEM_LEAD = "closure: "


def process_completion(adapters: Adapters) -> Completion:
    from harness.hooks import work_product_closure

    return Completion(
        **live_checks(COMPLETION_CHECKS, adapters),
        done_problem=functools.partial(work_product_closure.done_problem, closure=adapters),
        workspace_root=functools.partial(session_home.workspace_root, adapters.environ),
        record=adapters.record,
    )


def completion_work_product_problem(
    transcript: handle.Session,
    workspace: str | None = None,
    *,
    completion: Completion | Adapters,
) -> str | None:
    if not transcript:
        return None
    try:
        reads = built(completion, process_completion)
        cadence = reads.cadence_module()
        if cadence is None:
            return None
        workspace = reads.workspace_root() if workspace is None else workspace
        problem = reads.declaration_problem(cadence, transcript, workspace)
        if problem is not None:
            repo, reason = problem
            return DECLARATION_PROBLEM_LINE.format(repo=repo, problem=reason)
        closure = reads.done_problem(
            cadence,
            transcript,
            workspace,
            cache=reads.decision_cache(GIT_STATE),
            held_edits=reads.decision_cache(SESSION_EDITS),
        )
        return None if closure is None else CLOSURE_PROBLEM_LEAD + rendered(closure)
    except Exception as hook_error:
        hook_errors.record_through(completion, hook_error)
        return None


ACCEPTANCE_MAX_CHECKS = 5
ACCEPTANCE_NOT_A_LIST = messages.Message(
    "stop_check.ACCEPTANCE_NOT_A_LIST",
    "acceptance: not a list of at most {count} checks",
)
ACCEPTANCE_INCOMPLETE = messages.Message(
    "stop_check.ACCEPTANCE_INCOMPLETE",
    "acceptance: an entry lacks check text, a command argv list or an expect pattern",
)
ACCEPTANCE_UNQUOTED = messages.Message(
    "stop_check.ACCEPTANCE_UNQUOTED",
    "{check}: its approval does not quote at least {count} of the operator's own words",
)
ACCEPTANCE_BAD_PATTERN = messages.Message(
    "stop_check.ACCEPTANCE_BAD_PATTERN",
    "{check}: expect is not a valid pattern ({error})",
)
ACCEPTANCE_NOT_RUN = messages.Message("stop_check.ACCEPTANCE_NOT_RUN", "{check}: could not run ({stderr})")
ACCEPTANCE_EXITED = messages.Message("stop_check.ACCEPTANCE_EXITED", "{check}: exited {code}")
ACCEPTANCE_NO_MATCH = messages.Message("stop_check.ACCEPTANCE_NO_MATCH", "{check}: output did not match {expect!r}")
ACCEPTANCE_KEYS = (
    declaration_fields.CHECK,
    declaration_fields.EVENT_COMMAND,
    declaration_fields.EXPECT,
    declaration_fields.APPROVAL,
)
DONE_UNACCEPTED_REASON = messages.Message(
    "stop_check.DONE_UNACCEPTED_REASON",
    "your DONE: claims the whole ask while an acceptance check in this session's work-product declaration fails "
    "({problem}).\nThe declared edits are not the goal; the acceptance list is. Run the check's command yourself, "
    "fix what keeps its output from matching expect, and stop again; or report what you closed in plain prose "
    'without DONE:. Each check is {{"check", "command": ["python", "<abs path>"], "expect": "<a Python regex>", '
    '"approval"}}, and its approval copies at least {approval_min_words} consecutive words from one operator '
    "message asking for that state.\n{rules_pointer}",
)
UNPARKED_COMMIT_REASON = messages.Message(
    "stop_check.UNPARKED_COMMIT_REASON",
    "a repo this session worked in or gated green is still uncommitted and its current commit message is not in "
    'the parking lot, gated or not (parking-lot SKILL.md, "Commit messages"):\n{problems}\nFor a missing or stale '
    'message: run git -C "<checkout>" -c core.quotePath=false status --porcelain --no-renames '
    "--untracked-files=all to see what the change holds, Write the message to a scratchpad file as a subject line "
    "and a description, never a list of file names (parking_lot.py records the files itself), run the parking-lot "
    "skill's scripts/parking_lot.py commit <Repo> <message file>, and db_write set the object it prints on "
    "commits/<Repo>, inline as data. For a message still held after its commit: run the same script with committed "
    "<Repo>, then send the landed copy it prints as a db_write update of commits/<Repo>.\n{rules_pointer}",
)
VERDICT_ACTIONS_REASON = messages.Message(
    "stop_check.VERDICT_ACTIONS_REASON",
    "a gate verdict of this session still owes its actions (harness/hooks/card_owed.py), and every stop but the "
    "operator's grant and REFUSING: waits on them:\n{problems}\nTake the step each line names.\n{rules_pointer}",
)


UNPARKED_COMMITS = "unparked_commits"
VERDICT_OWED = "verdict_owed"


def landing_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    problems = text_lines.LINE_END.join(getattr(v, UNPARKED_COMMITS))
    if getattr(v, VERDICT_OWED, False):
        return refused(VERDICT_ACTIONS_REASON, problems=problems), VERDICT_ACTIONS_TAG
    return refused(UNPARKED_COMMIT_REASON, problems=problems), UNPARKED_COMMIT_TAG


class CheckoutReads(Protocol):
    def session_command_checkouts(self, transcript: handle.Session, workspace: str) -> frozenset[str]: ...


@dataclasses.dataclass(frozen=True)
class CommandTargets(CheckoutReads):
    checkouts: frozenset[str]

    def session_command_checkouts(self, transcript: handle.Session, workspace: str) -> frozenset[str]:
        return self.checkouts


class CommandWrites(NamedTuple):
    cadence_module: Callable[[], Any]
    decision_cache: Callable[[str], dict[Any, Any]]
    changed_files: Callable[..., Iterable[tuple[str, str, str]]]
    folder: ports.WorkingFolder
    record: ErrorRecorder


COMMAND_WRITE_CHECKS = ("cadence_module", "decision_cache")


def process_command_writes(adapters: Adapters) -> CommandWrites:
    from harness.hooks import work_product_closure

    return CommandWrites(
        **live_checks(COMMAND_WRITE_CHECKS, adapters),
        changed_files=functools.partial(work_product_closure.command_changed_files, closure=adapters),
        folder=adapters.files,
        record=adapters.record,
    )


def inside_checkout(target: str, checkout: str) -> bool:
    return allowed_paths.within(target, checkout)


def command_written_files(
    commands: Iterable[str],
    transcript: handle.Session,
    workspace: str,
    *,
    writes: CommandWrites | Adapters,
) -> set[str]:
    try:
        reads = built(writes, process_command_writes)
        cadence = reads.cadence_module()
        if cadence is None:
            return set()
        targets = {
            os.path.normcase(os.path.normpath(os.path.join(reads.folder.cwd(), target)))
            for target in (cadence.command_changed_checkout(command) for command in commands)
            if target
        }
        if not targets:
            return set()
        checkouts = cadence.workspace_checkouts(workspace)
        hit = {checkout for checkout, _ in checkouts if any(inside_checkout(target, checkout) for target in targets)}
        session_id = session.session_id(transcript)
        found = reads.changed_files(
            CommandTargets(frozenset(hit)),
            transcript,
            workspace,
            reads.decision_cache(GIT_STATE),
            session_id,
            checkouts,
            set(),
        )
    except Exception as hook_error:
        hook_errors.record_through(writes, hook_error)
        return set()
    return {os.path.normpath(os.path.join(checkout, relative)) for _, checkout, relative in found}


class ParkedCommits(NamedTuple):
    checkout_of: Callable[[str, str], tuple[str, str] | None]
    remember_worked: Callable[[str, dict[str, list[str]], str | None], dict[str, list[str]]]
    problems: Callable[..., list[Any]]


def process_parked_commits(adapters: Adapters) -> ParkedCommits:
    from harness.hooks import parking_lot_commits

    return ParkedCommits(
        checkout_of=functools.partial(parking_lot_commits.checkout_of, commits=adapters),
        remember_worked=functools.partial(parking_lot_commits.remember_worked, commits=adapters),
        problems=functools.partial(parking_lot_commits.problems, commits=adapters),
    )


def worked_repos(
    facts: dict[str, Any], workspace: str, state_root: str, safe_id: str, *, commits: ParkedCommits | Adapters
) -> dict[str, list[str]]:
    parked = built(commits, process_parked_commits)
    this_turn: dict[str, list[str]] = {}
    for edited in facts.get(EDITED, ()):
        located = parked.checkout_of(edited, workspace)
        if located:
            repo, checkout, *_ = located
            checkouts = this_turn.setdefault(repo, [])
            if checkout not in checkouts:
                checkouts.append(checkout)
    return parked.remember_worked(safe_id, this_turn, state_root)


def owes_commit_message(text: str | None) -> bool:
    return landing_asked(text) or bool(completion_claims(text))


def unparked_commit_messages(
    workspace: str,
    session_id: str,
    worked: dict[str, list[str]] | None = None,
    state_root: str | None = None,
    *,
    commits: ParkedCommits | Adapters,
) -> list[str]:
    try:
        found = built(commits, process_parked_commits).problems(
            workspace, session_id, worked=worked, state_root=state_root
        )
    except Exception as error:
        return [said(PARKING_CHECK_UNRUN, error=error)]
    return [rendered(problem) for problem in found]


PARKING_CHECK_UNRUN = messages.Message("stop_check.PARKING_CHECK_UNRUN", "the parking-lot check could not run: {error}")


def merged_branch_problems(
    transcript: handle.Session, state_root: str, session_id: str, finishing: bool = True, *, adapters: Adapters
) -> list[str]:
    from harness.hooks import merged_branches, parking_lot_commits

    landing = functools.partial(parking_lot_commits.gate_status_module().landing_command, environ=adapters.environ)
    return merged_branches.problems(
        transcript,
        state_root,
        session_id,
        adapters.files,
        adapters.git,
        landing,
        finishing,
        record=adapters.record,
        made=merged_branches.process_branches(adapters),
    )


class Acceptance(NamedTuple):
    cadence_module: Callable[[], Any]
    declaration_data: Callable[[str], Any]
    said_since: Callable[..., list[str]]
    run: Callable[..., Any]


ACCEPTANCE_READ_CHECKS = ("cadence_module", "declaration_data", "said_since")


def process_acceptance(adapters: Adapters) -> Acceptance:
    return Acceptance(**live_checks(ACCEPTANCE_READ_CHECKS, adapters), run=adapters.run)


def acceptance_problem(
    transcript: handle.Session,
    runner: Callable[..., Any] | None = None,
    *,
    acceptance: Acceptance | Adapters,
) -> str | None:
    reads = built(acceptance, process_acceptance)
    cadence = reads.cadence_module() if transcript else None
    if cadence is None:
        return None
    checks = declared_acceptance(cadence.work_product_path(transcript), reads.declaration_data)
    if checks is None:
        return None
    if not isinstance(checks, list) or len(checks) > ACCEPTANCE_MAX_CHECKS:
        return said(ACCEPTANCE_NOT_A_LIST, count=ACCEPTANCE_MAX_CHECKS)
    spoken = functools.cache(functools.partial(reads.said_since, transcript, None))
    run = runner or reads.run
    for entry in checks:
        problem = acceptance_entry_problem(entry, cadence, spoken) or acceptance_run_problem(entry, run)
        if problem:
            return problem
    return None


def declared_acceptance(path: str, read: Callable[[str], Any]) -> Any:
    try:
        data = read(path)
    except OSError, ValueError:
        return None
    return data.get(declaration_fields.ACCEPTANCE) if isinstance(data, dict) else None


def acceptance_entry_problem(entry: object, cadence: Any, spoken: Callable[[str], list[str]]) -> str | None:
    fields = entry if isinstance(entry, dict) else {}
    check, command, expect, approval = (fields.get(key) for key in ACCEPTANCE_KEYS)
    if not (
        isinstance(check, str)
        and check.strip()
        and isinstance(expect, str)
        and expect.strip()
        and isinstance(command, list)
        and command
        and all(isinstance(arg, str) for arg in command)
    ):
        return said(ACCEPTANCE_INCOMPLETE)
    if (
        not isinstance(approval, str)
        or len(plain_words.normalised_words(approval).split()) < declaration_fields.ACCEPTANCE_APPROVAL_MIN_WORDS
        or not cadence.operator_approved(approval, spoken)
    ):
        return said(ACCEPTANCE_UNQUOTED, check=check, count=declaration_fields.ACCEPTANCE_APPROVAL_MIN_WORDS)
    try:
        re.compile(expect)
    except re.error as error:
        return said(ACCEPTANCE_BAD_PATTERN, check=check, error=error)
    return None


def acceptance_run_problem(entry: dict[str, Any], run: Callable[..., Any]) -> str | None:
    check, expect = entry[declaration_fields.CHECK], entry[declaration_fields.EXPECT]
    result = run(entry[declaration_fields.EVENT_COMMAND])
    if result.returncode is None:
        return said(ACCEPTANCE_NOT_RUN, check=check, stderr=result.stderr)
    if result.returncode != exit_codes.SUCCEEDED:
        return said(ACCEPTANCE_EXITED, check=check, code=result.returncode)
    printed = run_output.succeeded_output(result)
    if printed is None or not re.compile(expect).search(printed):
        return said(ACCEPTANCE_NO_MATCH, check=check, expect=expect)
    return None


class Readings(NamedTuple):
    cadence_module: Callable[[], Any]
    read_declaration: Callable[[str], Any]
    record: ErrorRecorder


READING_CHECKS = ("cadence_module",)
READING_JOIN = ";"
READING_MARK = "="
UNPARKED_READING = "unparked"
SLOT_READING = "slot"
PEER_READING = "peer"
READING_ERROR = "error"
READING_NONE = "none"
READING_SKIPPED = "skipped"
RE_READING_BREAK = deferred_pattern.deferred(r"[\t\r\n" + re.escape(READING_JOIN) + "]+")


def reading(name: str, value: str) -> str:
    return name + READING_MARK + value


UNPARKED_ERROR_SLOT_ERROR_PEER_ERROR = READING_JOIN.join(
    (
        reading(UNPARKED_READING, READING_ERROR),
        reading(SLOT_READING, READING_ERROR),
        reading(PEER_READING, READING_ERROR),
    )
)


def process_readings(adapters: Adapters) -> Readings:
    from harness.hooks import work_product_closure

    return Readings(
        **live_checks(READING_CHECKS, adapters),
        read_declaration=functools.partial(work_product_closure.read_declaration, closure=adapters),
        record=adapters.record,
    )


def unparked_standing(data: Any) -> int:
    from harness.hooks import work_product_closure

    return len(
        [
            entry
            for entry in work_product_closure.standing_entries(data)
            if entry.get(declaration_fields.DONE) is not True and not held_words(entry, declaration_fields.PENDING)
        ]
    )


def held_words(entry: object, key: str) -> bool:
    value = json_fields.text(entry, key)
    return value is not None and bool(value.strip())


def wait_readings(
    transcript: handle.Session,
    temp_root: str | None = None,
    slot_directory: str | None = None,
    peer_gate: bool = True,
    *,
    readings: Readings | Adapters,
) -> str:
    try:
        reads = built(readings, process_readings)
        cadence = reads.cadence_module()
        if cadence is None:
            return UNPARKED_ERROR_SLOT_ERROR_PEER_ERROR
        root = cadence.hook_state_root() if temp_root is None else temp_root
    except Exception as hook_error:
        hook_errors.record_through(readings, hook_error)
        return UNPARKED_ERROR_SLOT_ERROR_PEER_ERROR
    found = [
        unparked_reading(transcript, cadence, reads),
        slot_reading(slot_directory, cadence, reads),
        peer_reading(transcript, root, cadence, reads) if peer_gate else reading(PEER_READING, READING_SKIPPED),
    ]
    return READING_JOIN.join(found)


def unparked_reading(transcript: handle.Session, cadence: Any, reads: Readings) -> str:
    try:
        data = reads.read_declaration(cadence.work_product_path(transcript)) or {}
        return reading(UNPARKED_READING, str(unparked_standing(data)))
    except Exception as hook_error:
        reads.record(hook_error)
        return reading(UNPARKED_READING, READING_ERROR)


def slot_reading(slot_directory: str | None, cadence: Any, reads: Readings) -> str:
    try:
        holder = cadence.gate_slot_holder(slot_directory)
        owner = (
            RE_READING_BREAK.sub(plain_words.SPACE, str(holder.get(claude_temp.GATE_SLOT_OWNER)))
            if holder
            else READING_NONE
        )
        return reading(SLOT_READING, owner)
    except Exception as hook_error:
        reads.record(hook_error)
        return reading(SLOT_READING, READING_ERROR)


def peer_reading(transcript: handle.Session, root: str, cadence: Any, reads: Readings) -> str:
    try:
        live = cadence.live_peer_gate(transcript, temp_root=root)
        if not live:
            return reading(PEER_READING, READING_NONE)
        _, peer_transcript = live
        return reading(PEER_READING, session.owner_id(peer_transcript))
    except Exception as hook_error:
        reads.record(hook_error)
        return reading(PEER_READING, READING_ERROR)


def unaccepted_wait_claim(
    text: str | None,
    messaged: bool,
    transcript: handle.Session,
    temp_root: str | None = None,
    workspace: str | None = None,
    messaged_to: Iterable[str] = (),
    slot_directory: str | None = None,
    worktrees: str | None = None,
    *,
    queues: Queues | Adapters,
    waits: Waits | Adapters,
    peer_waits: PeerWaits | Adapters,
) -> tuple[str, str] | None:
    queued = queued_claims(text)
    waiting = waiting_claims(text)
    if not queued and not waiting:
        return None
    token = QUEUED_TOKEN if queued else WAITING_TOKEN
    if not transcript:
        return token, said(UNREADABLE_WAIT_REASON)
    waits = built(waits, process_waits)
    try:
        cadence = waits.cadence_module()
        if cadence is None:
            return token, said(UNREADABLE_WAIT_REASON)
        wait = WaitClaim(
            cadence,
            token,
            text,
            transcript,
            cadence.hook_state_root() if temp_root is None else temp_root,
            waits.workspace_root() if workspace is None else workspace,
            waits=waits,
            queues=queues,
        )
        if queued:
            _, problem = measured_wait_problem(text, transcript, wait.workspace, peer_waits=peer_waits)
            if problem is not None:
                return token, problem
            return queued_claim_problem(wait, messaged, messaged_to, slot_directory, worktrees)
        return waiting_claim_problem(wait, slot_directory)
    except Exception as error:
        return token, UNREADABLE_WAIT_ERROR.format(
            reason=said(UNREADABLE_WAIT_REASON), kind=type(error).__name__, error=error
        )


UNREADABLE_WAIT_REASON = messages.Message(
    "stop_check.UNREADABLE_WAIT_REASON",
    "the wait's state could not be read, so none of its requirements could be confirmed; keep working, and tell "
    "the operator harness/hooks/gate_cadence_check.py could not judge it",
)
UNREADABLE_WAIT_ERROR = "{reason} ({kind}: {error})"
NO_SLOT_NO_MESSAGE_REASON = messages.Message(
    "stop_check.NO_SLOT_NO_MESSAGE_REASON",
    "no process holds this account's gate slot, and this turn sent no SendMessage to the session whose work it "
    "waits on; SendMessage that session in this turn and name it on the QUEUED: line",
)
NOTHING_AHEAD_REASON = messages.Message(
    "stop_check.NOTHING_AHEAD_REASON",
    "no peer's gate is running on this machine (an announced or planned gate is not one), no process holds the "
    "gate slot, and the line names no session this turn messaged that is running on this machine; nothing is ahead "
    "of you, so run your own gate now in the foreground, or keep working",
)
PEER_HOLDS_NOTHING_REASON = messages.Message(
    "stop_check.PEER_HOLDS_NOTHING_REASON",
    "the line names session {peer}, which this turn messaged, but nothing measured of that session's is in the "
    "way: no gate of its running here, no held slot, and no change of its own that origin lacks, in its worktree or "
    "a main checkout you share, of a repo your declaration names; a message alone earns nothing, so run your own "
    "gate now in the foreground, or keep working",
)


OPEN_DECLARATION_REASON = messages.Message(
    "stop_check.OPEN_DECLARATION_REASON",
    "this session's work-product declaration is not closed ({file}: {problem}); finish every item and set its "
    '"done" to true first',
)


class WaitClaim:
    def __init__(
        self,
        cadence: Any,
        token: str,
        text: str | None,
        transcript: handle.Session,
        root: str,
        workspace: str,
        *,
        waits: Waits | Adapters,
        queues: Queues | Adapters,
    ) -> None:
        self.cadence, self.token, self.text = cadence, token, text
        self.transcript, self.root, self.workspace = transcript, root, workspace
        self.waits = built(waits, process_waits)
        self.queues = built(queues, process_queues)

    def closed(self, waits_on_gate: bool, own_gate: bool = False) -> tuple[str, str] | None:
        problem = self.waits.declaration_problem(
            self.cadence,
            self.transcript,
            self.workspace,
            allow_open=own_gate,
            allow_pending_approval=self.token == QUEUED_TOKEN,
        )
        if problem is not None:
            problem_file, problem_text = problem
            return self.token, said(OPEN_DECLARATION_REASON, file=problem_file, problem=problem_text)
        reason = self.waits.closure_problem(
            self.cadence,
            self.transcript,
            self.workspace,
            self.text,
            waits_on_gate,
            own_gate_runs=waits_on_gate and self.token == WAITING_TOKEN,
        )
        return None if reason is None else (self.token, reason)


def queued_claim_problem(
    wait: WaitClaim, messaged: bool, messaged_to: Iterable[str], slot_directory: str | None, worktrees: str | None
) -> tuple[str, str] | None:
    cadence, reads = wait.cadence, wait.queues
    if cadence.gate_slot_holder(slot_directory) is not None:
        return wait.closed(True)
    if reads.queued_behind_a_turn(wait.transcript, slot_directory) is not None:
        return wait.closed(True)
    if not messaged:
        return wait.token, said(NO_SLOT_NO_MESSAGE_REASON)
    if cadence.live_peer_gate(wait.transcript, temp_root=wait.root) is not None:
        return wait.closed(True)
    peer = queued_on_a_messaged_peer(wait.text, messaged_to, wait.transcript, queues=reads)
    if peer is None:
        return wait.token, said(NOTHING_AHEAD_REASON)
    if not peer_unlanded_checkouts(peer, wait.transcript, worktrees, wait.workspace, queues=reads):
        return wait.token, said(PEER_HOLDS_NOTHING_REASON, peer=peer)
    return wait.closed(False)


def waiting_claim_problem(wait: WaitClaim, slot_directory: str | None) -> tuple[str, str] | None:
    cadence, reads = wait.cadence, wait.waits
    if not reads.own_work_running(cadence, wait.transcript, slot_directory):
        return wait.token, said(NOTHING_RUNNING_REASON)
    own_gate = reads.own_gate_holds_slot(cadence, wait.transcript, slot_directory) or reads.own_gate_running(
        cadence, wait.transcript
    )
    return wait.closed(
        own_gate,
        own_gate and reads.own_gate_covers_open_items(cadence, wait.transcript, wait.workspace),
    )


NOTHING_RUNNING_REASON = messages.Message(
    "stop_check.NOTHING_RUNNING_REASON",
    "nothing this session started is still running: no background task without its completion notice, no gate of "
    "its own holding the slot, and no permission matrix it requested still open; waiting on another session's work "
    "is QUEUED:. If you waited on your gate, read its verdict with python harness/entries/gate_status_cli.py "
    "<Repo> and act on it",
)


def work_is_complete(text: str | None, tool_calls: int) -> bool:
    if not text:
        return False
    if tool_calls == NO_COUNT:
        return False
    prose = RE_FENCE.sub("", text)
    return bool(RE_DONE_LINE.search(prose) and RE_VERIFIED.search(prose))


LOG_FIELD_JOIN = "\t"
LOGGED_ERROR_WIDTH = 500


def decision_line(moment: datetime, session_id: str, signal: str) -> str:
    return LOG_FIELD_JOIN.join((moment.isoformat(), session_id, signal)) + text_lines.LINE_END


def error_entry(moment: datetime, session_id: str, exc: BaseException) -> str:
    import traceback

    head = LOG_FIELD_JOIN.join(
        (moment.isoformat(), session_id, type(exc).__name__ + ERROR_JOIN + str(exc)[:LOGGED_ERROR_WIDTH])
    )
    trace = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    return head + text_lines.LINE_END + trace + text_lines.LINE_END


def write_decision(
    root: str,
    session_id: str,
    signal: str,
    *,
    files: ports.LogAppends,
    record: ErrorRecorder,
    now: datetime | None = None,
) -> None:
    try:
        line = decision_line(now or datetime.now(UTC), session_id, signal)
        files.append_text(os.path.join(root, claude_temp.DECISIONS_LOG), line)
    except Exception as hook_error:
        record(hook_error)


def write_error(
    root: str,
    session_id: str,
    exc: BaseException,
    *,
    files: ports.LogAppends,
    record: ErrorRecorder,
    now: datetime | None = None,
) -> None:
    try:
        entry = error_entry(now or datetime.now(UTC), session_id, exc)
        files.append_text(os.path.join(root, ERRORS_LOG), entry)
    except Exception as hook_error:
        record(hook_error)


def record_age_seconds(stamp: datetime | None, moment: datetime) -> float | None:
    return None if stamp is None else (moment - stamp).total_seconds()


FACT_HEAD_WIDTH = 80
RE_FACT_HEAD_BREAK = deferred_pattern.deferred(r"[\r\n\t]+")
FACT_JOIN = "\t"
FACT_UNKNOWN_AGE = "?"
FACT_NONE = "-"
FACT_GOAL_SET = "set"
FACT_HEAD_FIELD = "ahead="
FACT_AGE = "{age:.1f}s"
FACT_LINE = (
    FACT_JOIN.join(
        (
            "{moment}",
            "{session}",
            "{signal}",
            "size={size}",
            "endsnl={endsnl}",
            "badjson={badjson}",
            "tc={tc}",
            "newest={newest_type}/{newest_blocks}",
            "newest_ts={newest_ts}",
            "age={age}",
            "file={file}",
            "src={src}",
            "goal={goal}",
            "repos={repos}",
            FACT_HEAD_FIELD + "{head}",
            "wait={wait}",
        )
    )
    + text_lines.LINE_END
)


def facts_line(
    moment: datetime, session_id: str, signal: str, facts: Mapping[str, Any], transcript: handle.Session
) -> str:
    said = facts.get(ASSISTANT_TEXT)
    head = RE_FACT_HEAD_BREAK.sub(plain_words.SPACE, said[:FACT_HEAD_WIDTH]) if said else FACT_NONE
    newest = facts.get(NEWEST) or {}
    stamp = newest.get(TS_FIELD)
    age = record_age_seconds(stamp, moment)
    return FACT_LINE.format(
        moment=moment.isoformat(),
        session=session_id,
        signal=signal,
        size=facts.get(FACT_SIZE),
        endsnl=facts.get(ENDS_ON_LINE),
        badjson=facts.get(BAD_JSON),
        tc=facts.get(TOOL_CALLS),
        newest_type=newest.get(claude_code_protocol.TYPE),
        newest_blocks=newest.get(BLOCKS),
        newest_ts=None if stamp is None else utc_marks.record_stamp(stamp),
        age=FACT_UNKNOWN_AGE if age is None else FACT_AGE.format(age=age),
        file=session.known_session_id(transcript) or FACT_NONE,
        src=facts.get(TEXT_SOURCE),
        goal=FACT_GOAL_SET if facts.get(GOAL_IN_FORCE) else FACT_NONE,
        repos=facts.get(REPOS_FACT),
        head=head,
        wait=facts.get(WAIT_FACT) or FACT_NONE,
    )


def write_facts(
    root: str, session_id: str, signal: str, facts: dict[str, Any], transcript: handle.Session, *, refused: Refused
) -> None:
    if refused.deferred.get(DEFER_FACTS):
        refused.deferred[FACTS_ROW] = facts
        return
    try:
        line = facts_line(refused.clock(), session_id, signal, facts, transcript)
        refused.files.append_text(os.path.join(root, FACTS_LOG), line)
    except (OSError, TypeError, ValueError) as hook_error:
        refused.record(hook_error)


type Loader = Callable[[str, str], types.ModuleType]

LOADED_CADENCE: dict[Loader, types.ModuleType | None] = {}
LOADED_PEER_MESSAGE: dict[Loader, types.ModuleType] = {}
PEER_MESSAGE_MODULE = "peer_message_for_stop"
PEER_MESSAGE_FILE = "peer_message_check.py"
CADENCE_FILE = "gate_cadence_check.py"
MODULE_NAME_JOIN = "."
HOOKS_PACKAGE, _, _ = declaration_fields.__name__.rpartition(MODULE_NAME_JOIN)
CADENCE_MODULE = HOOKS_PACKAGE + MODULE_NAME_JOIN + path_parts.stem(CADENCE_FILE)


def sibling_module(adapters: Adapters, module_name: str, file_name: str) -> types.ModuleType:
    return adapters.load(module_name, os.path.join(os.path.dirname(os.path.abspath(__file__)), file_name))


def peer_reply_owed(transcript: handle.Session, *, adapters: Adapters) -> str | None:
    if not transcript:
        return None
    try:
        if adapters.load not in LOADED_PEER_MESSAGE:
            LOADED_PEER_MESSAGE[adapters.load] = sibling_module(adapters, PEER_MESSAGE_MODULE, PEER_MESSAGE_FILE)
        module = LOADED_PEER_MESSAGE[adapters.load]
        decision, reason = module.decide(transcript, claude_code_protocol.STOP_EVENT, peers=adapters)
        return reason if decision == module.DENY else None
    except Exception as hook_error:
        adapters.record(hook_error)
        return None


def cadence_module(*, adapters: Adapters) -> Any:
    handed = DECISION_STATE.get(CADENCE_LOADER)
    if handed is not None:
        return handed()
    module = loaded_cadence(adapters)
    return None if module is None else module.bound_view(module, adapters)


def loaded_cadence(adapters: Adapters) -> types.ModuleType | None:
    if adapters.load not in LOADED_CADENCE:
        try:
            module = sibling_module(adapters, CADENCE_MODULE, CADENCE_FILE)
            stop_timings.wrap(
                vars(module),
                stop_timings.two_levels([module.work_product_problem], vars(module), skip=(WORK_PRODUCT_PROBLEM,))
                + list(CADENCE_READS),
                CADENCE_TIMING_PREFIX,
            )
            LOADED_CADENCE[adapters.load] = module
        except Exception as hook_error:
            adapters.record(hook_error)
            LOADED_CADENCE[adapters.load] = None
    return LOADED_CADENCE[adapters.load]


def names_head(to: str | None, head: dict[str, Any]) -> bool:
    if not to:
        return False
    target = to.lower()
    socket = json_fields.text(head, claude_code_protocol.REGISTRY_SOCKET)
    session = json_fields.text(head, claude_code_protocol.REGISTRY_SESSION_ID)
    return bool((socket and target.endswith(socket.lower())) or (session and session.lower() in target))


def messaged(sent: Iterable[str], head: dict[str, Any]) -> bool:
    return any(names_head(to, head) for to in sent)


def head_entry(head_id: str, peers: Iterable[dict[str, Any]]) -> dict[str, Any]:
    entry = next((peer for peer in peers if entry_session(peer) == head_id.lower()), {})
    return {
        claude_code_protocol.REGISTRY_SESSION_ID: head_id,
        claude_code_protocol.REGISTRY_SOCKET: json_fields.text(entry, claude_code_protocol.REGISTRY_SOCKET),
    }


class Reachable(NamedTuple):
    files: session_name_check.RegistryFiles
    process_status: Callable[[int], ports.ProcessState]
    record: ErrorRecorder
    name_pattern: Callable[[], re.Pattern[str]]


def process_reachable(adapters: Adapters) -> Reachable:
    return Reachable(
        files=adapters.files,
        process_status=adapters.process_status,
        record=adapters.record,
        name_pattern=functools.partial(session_home.session_name_pattern_in, adapters.environ),
    )


def registered_sessions(
    transcript: handle.Session, files: session_name_check.RegistryFiles
) -> Iterator[dict[str, Any]]:
    yield from session_name_check.registry_entries(session.registry_folder(transcript), files)


def reachable_peers(transcript: handle.Session, *, reachable: Reachable | Adapters) -> list[dict[str, Any]]:
    reach = built(reachable, process_reachable)
    return running_beside(
        session.session_id(transcript),
        list(registered_sessions(transcript, reach.files)),
        reach.process_status,
    )


def running_addresses(session_id: str, *, adapters: Adapters) -> dict[str, str]:
    registry = session_name_check.registry_in(adapters.environ)
    entries = list(session_name_check.registry_entries(registry, adapters.files))
    return {
        peer: claude_code_protocol.UDS_SCHEME + socket
        for entry in running_beside(session_id, entries, adapters.process_status)
        for peer, socket in ((peer_session_id(entry), json_fields.text(entry, claude_code_protocol.REGISTRY_SOCKET)),)
        if peer and socket
    }


def running_beside(
    own_id: str | None, entries: Sequence[dict[str, Any]], process_status: Callable[[int], ports.ProcessState]
) -> list[dict[str, Any]]:
    domain = next(
        (
            entry.get(claude_code_protocol.PID_DOMAIN)
            for entry in entries
            if entry.get(claude_code_protocol.REGISTRY_SESSION_ID) == own_id
        ),
        None,
    )
    if not domain:
        return []
    return [
        entry
        for entry in entries
        if entry.get(claude_code_protocol.REGISTRY_SESSION_ID) != own_id
        and entry.get(claude_code_protocol.PID_DOMAIN) == domain
        and isinstance(entry.get(claude_code_protocol.REGISTRY_PID), int)
        and process_liveness.runs(
            process_status(entry[claude_code_protocol.REGISTRY_PID]),
            entry.get(claude_code_protocol.REGISTRY_PROC_START),
            process_liveness.written_at(entry.get(claude_code_protocol.REGISTRY_UPDATED_AT)),
        )
    ]


RE_EXCESS_FRACTION = deferred_pattern.deferred(r"(\.\d{6})\d+")
KEPT_FRACTION = r"\1"


def iso_seconds(text: object) -> float:
    return datetime.fromisoformat(RE_EXCESS_FRACTION.sub(KEPT_FRACTION, str(text))).timestamp()


def sent_messages(transcript: handle.Session, since: float | None, *, adapters: Adapters) -> list[str]:
    moment = None if since is None else datetime.fromtimestamp(since, UTC)
    return session.known(session.sent_since(transcript, moment, transcripts=adapters))


def owed_handover(
    session_id: str | None,
    transcript: handle.Session,
    slot_directory: str | None = None,
    *,
    handovers: Handovers | Adapters,
) -> dict[str, Any] | None:
    reads = built(handovers, process_handovers)
    try:
        directory = reads.slot_root() if slot_directory is None else slot_directory
        record = handover_record(directory, reads.files)
        if not isinstance(record, dict) or record.get(gate_handover.DELIVERED) or not session_id:
            return None
        if not json_fields.same_text(record, gate_handover.FROM, session_id):
            return None
        head_id = json_fields.text(record, gate_handover.TO)
        if head_id is None or head_id.lower() == session_id.lower():
            return None
        if not still_queued(directory, head_id, handovers=reads) or reads.slot_held(directory):
            return None
        head = head_entry(head_id, reads.reachable_peers(transcript))
        if messaged(reads.sent_messages(transcript, iso_seconds(record.get(gate_handover.SINCE))), head):
            return None
        return {claude_code_protocol.COMMAND: said(RELEASED_HANDOVER), NEXT_HEAD: head}
    except Exception as hook_error:
        reads.record(hook_error)
        return None


def handover_record(directory: str, files: SlotFiles) -> Any:
    try:
        return slot_record(directory, gate_handover.HANDOVER_FILE, files)
    except FileNotFoundError:
        return None


GATE_QUEUE_FILE = "gate-queue.json"
GATE_SLOT_FILE = "gate-slot.json"
NEXT_HEAD = "next"
RELEASED_HANDOVER = messages.Message(
    "stop_check.RELEASED_HANDOVER",
    "you released the gate slot or left its queue",
)
KILLED_HANDOVER = messages.Message(
    "stop_check.KILLED_HANDOVER",
    "your gate stopped before it released the slot, which owes every running session on this machine a message",
)
EXPIRED_HANDOVER = messages.Message(
    "stop_check.EXPIRED_HANDOVER",
    "your turn as first in the gate queue expired with the slot free",
)


def slot_folder(slot_directory: str | None, *, adapters: Adapters) -> str:
    from harness.shared import claude_temp

    return claude_temp.gate_slot_root_of(adapters) if slot_directory is None else slot_directory


def killed_gate_broadcast(
    session_id: str | None, transcript: handle.Session, directory: str, *, handovers: Handovers | Adapters
) -> list[dict[str, Any]]:
    if not session_id:
        return []
    reads = built(handovers, process_handovers)
    try:
        holder = slot_record(directory, GATE_SLOT_FILE, reads.files)
    except OSError, ValueError:
        return []
    owner = json_fields.text(holder, claude_temp.GATE_SLOT_OWNER)
    if owner is None or session_id.lower() not in owner.lower() or reads.slot_held(directory):
        return []
    try:
        since = iso_seconds(holder.get(claude_temp.GATE_SLOT_ACQUIRED_AT))
    except ValueError:
        return []
    peers = reads.reachable_peers(transcript)
    sent = reads.sent_messages(transcript, since)
    running = [head_entry(peer_id, peers) for peer_id in filter(None, map(peer_session_id, peers))]
    return [peer for peer in running if not messaged(sent, peer)]


def peer_session_id(peer: dict[str, Any]) -> str | None:
    return json_fields.text(peer, claude_code_protocol.REGISTRY_SESSION_ID)


def killed_gate_handover(
    session_id: str | None, transcript: handle.Session, directory: str, *, handovers: Handovers | Adapters
) -> dict[str, Any] | None:
    owed = killed_gate_broadcast(session_id, transcript, directory, handovers=handovers)
    if not owed:
        return None
    first, *_ = owed
    return {claude_code_protocol.COMMAND: said(KILLED_HANDOVER), NEXT_HEAD: first}


def expired_head_handover(
    session_id: str | None, transcript: handle.Session, directory: str, *, handovers: Handovers
) -> dict[str, Any] | None:
    if not session_id or handovers.slot_held(directory):
        return None
    try:
        queue = queue_entries(directory, handovers.files)
    except OSError, ValueError:
        return None
    peers = handovers.reachable_peers(transcript)
    own_id, live = session_id.lower(), entry_sessions(peers)
    waiting = [entry for entry in queue if entry_session(entry) in live | {own_id}]
    first, second, *_ = [*waiting, None, None]
    next_id = entry_session(second) if second is not None else None
    if first is None or next_id is None or entry_session(first) != own_id:
        return None
    if not head_expired(first, handovers.expiry, handovers.clock()):
        return None
    head = head_entry(next_id, peers)
    try:
        since = iso_seconds(first[HEAD_SINCE])
    except ValueError:
        return None
    if messaged(handovers.sent_messages(transcript, since), head):
        return None
    return {claude_code_protocol.COMMAND: said(EXPIRED_HANDOVER), NEXT_HEAD: head}


def still_queued(directory: str, session: str, *, handovers: Handovers | Adapters) -> bool:
    reads = built(handovers, process_handovers)
    try:
        entries = queue_entries(directory, reads.files)
    except OSError:
        return False
    return any(entry_session(entry) == session.lower() for entry in entries)


def cadence_slot_held(cadence: Any, directory: str) -> bool:
    return cadence is not None and cadence.gate_slot_holder(directory) is not None


def slot_held(directory: str, *, adapters: Adapters) -> bool:
    return cadence_slot_held(cadence_module(adapters=adapters), directory)


UNREPORTED_GATE_BLOCK = messages.Message(
    "stop_check.UNREPORTED_GATE_BLOCK",
    "{command}, and session {session} was never told the slot is free.\n"
    "SendMessage it once at {address}. Every other session that waited on that run, behind it in "
    "the queue or stopped on a QUEUED: line naming you, is owed the verdict too, and each one still untold is named "
    "to you until you message it.\n{rules_card}",
)


TOKEN_SWITCH_REASON = messages.Message(
    "stop_check.TOKEN_SWITCH_REASON",
    "your last stop was refused ({tag}) and no tool call has run since, so this {kind} is a switch to another stop "
    "instead of the work that refusal named. Do that work with a tool call; a stop counts again once one has run.\n"
    "{rules_pointer}",
)
REPEAT_REFUSED_TAG = "repeat-refused-stop:"
REPEAT_REFUSED_OPENING = messages.Message(
    "stop_check.REPEAT_REFUSED_OPENING",
    "this repeats a refused stop with no working tool call between them (a read, a listing or a measuring command "
    "is no work, unless the refusal named that read). Sending another stop does not answer a refusal; the work it "
    "names does, and when that work is a read, the read is it. If you did exactly what every refusal named and "
    "this one still stands, that is a defect in this hook: report it with a BUGGED: line and its review (python "
    'harness/entries/review_bugged_stop.py --claim "<the payload>"), never another stop or a tool call made to '
    "pass it. This refusal names:\n",
)


VERB_END = r"(?![-\w])"
GAP = r"\s+"
ASK_PLEASE = "please"
LEADING_ACTIONS = ("run", "paste", "restart", "install", "approve", "click", "reboot")
TYPED_ACTIONS = ("type", "enter", "sign in")
OPERATOR_ACTIONS = (*LEADING_ACTIONS, *TYPED_ACTIONS)
WILL = "will"
CONTRACTED_WILL = "'ll"
ASKING_MODALS = ("can", "could", "would", WILL)
ASKED_SUBJECT = "you"
OWING_VERBS = ("need", "have")
OWING_LINK = "to"
BULLET_MARKS = "-*"


def spaced_alternation(phrases: Iterable[str]) -> str:
    return "(?:" + "|".join(GAP.join(map(re.escape, phrase.split())) for phrase in phrases) + ")"


OPERATOR_ACTION_VERBS = spaced_alternation(OPERATOR_ACTIONS) + VERB_END
LEADING_ACTION_VERBS = spaced_alternation(LEADING_ACTIONS) + VERB_END
OPTIONAL_PLEASE = "(?:" + ASK_PLEASE + GAP + ")?"
RE_PROSE_OPERATOR_ASK = deferred_pattern.deferred(
    r"^\s*(?:["
    + re.escape(BULLET_MARKS)
    + "]"
    + GAP
    + ")?"
    + OPTIONAL_PLEASE
    + LEADING_ACTION_VERBS
    + GAP
    + r"(?!\d)|\b"
    + spaced_alternation(ASKING_MODALS)
    + GAP
    + ASKED_SUBJECT
    + GAP
    + OPTIONAL_PLEASE
    + OPERATOR_ACTION_VERBS
    + r"|\b"
    + ASKED_SUBJECT
    + "(?:"
    + re.escape(CONTRACTED_WILL)
    + "|"
    + GAP
    + WILL
    + ")?"
    + GAP
    + spaced_alternation(OWING_VERBS)
    + GAP
    + OWING_LINK
    + GAP
    + OPERATOR_ACTION_VERBS
    + r"|\b"
    + ASK_PLEASE
    + GAP
    + OPERATOR_ACTION_VERBS,
    re.IGNORECASE,
)
PROSE_ASK_TAG = "prose-ask:"
PROSE_ASK_REASON = messages.Message(
    "stop_check.PROSE_ASK_REASON",
    'your reply asks the operator to act in prose: "{line}". An ask of the operator is parked first: park it with '
    "the parking-lot skill (db_write set on questions, with its context and a recommendation), then end with a "
    "NEEDED: line naming its id (such as q6).\n{rules_pointer}",
)


def prose_operator_ask(text: str | None) -> str | None:
    for line in unfenced_lines(text):
        if RE_TOKEN_AT_START.match(line) or RE_SHORT_ID_MENTION.search(line.lower()) or asks_to_land(line):
            continue
        if RE_PROSE_OPERATOR_ASK.search(RE_DOUBLE_QUOTED.sub("", line)):
            return line.strip()
    return None


def stop_kind(text: str | None) -> str | None:
    if text is None:
        return None
    stripped = RE_FENCE.sub("", text)
    found: list[str] = RE_TOKEN_AT_START.findall(stripped)
    if found:
        return next(iter(found))
    return parking_lot_fields.QUESTION if closing_question(stripped) else None


STATE_TAG = "tag"
STATE_KIND = "kind"
STATE_IDLE = "idle"
STATE_FACT = "fact"


def refused_stop_state(state_file: str, stop_hook_active: bool, *, refused: Refused) -> dict[str, Any]:
    if not stop_hook_active:
        return {}
    try:
        return stored_mapping(refused.files.read_text(state_file))
    except OSError, ValueError:
        return {}


PEER_UNNAMED_TAG = "peer-unnamed:"
WORDING_ONLY_REMEDIES = (ANSWERED_CLAIM, WAKE_LOUD, OPERATOR_CLAIM, PEER_UNNAMED_TAG)


def wait_claim_tag(why: str) -> str:
    from harness.hooks import work_product_closure

    unnamed = (
        opening(work_product_closure.STANDING_OPERATOR_UNNAMED_REASON),
        opening(work_product_closure.STANDING_UNNAMED_REASON),
    )
    return PEER_UNNAMED_TAG if str(why).startswith(unnamed) else WAIT_CLAIM


def followed_wording_remedy(prior_tag: object) -> bool:
    return isinstance(prior_tag, str) and prior_tag.endswith(WORDING_ONLY_REMEDIES)


def added_missing_token(prior: Mapping[str, Any], stop_made: str | None) -> bool:
    return STATE_KIND in prior and not prior.get(STATE_KIND) and bool(stop_made)


def token_switch(
    prior: dict[str, Any],
    text: str | None,
    tool_uses_since_block: int | None,
    asks: Sequence[str] = (),
    refused_pending: bool = False,
) -> tuple[str, str] | None:
    if not prior or STATE_KIND not in prior or tool_uses_since_block != NO_COUNT:
        return None
    if followed_wording_remedy(prior.get(STATE_TAG)) or not prior.get(STATE_KIND):
        return None
    kind = stop_kind(text)
    refused = (prior.get(STATE_TAG) or NO_STOP_TAG).rstrip(stop_tokens.TOKEN_COLON)
    if kind and kind != prior.get(STATE_KIND):
        return refused, kind
    if kind and asks and refused_pending:
        return refused, ASK_PUT_AGAIN_AFTER_THE_REFUSED_STOP_S
    return None


EJECT_OWED_REASON = messages.Message(
    "stop_check.EJECT_OWED_REASON",
    "your last turn was ended by the filler-streak eject ({tag}), and no tool call has run since, so the refusal "
    "before it is still owed. An eject ends a turn; it is never a stop you earned. Do the work that refusal named "
    "with a tool call.\n{rules_pointer}",
)


def eject_owed(state_file: str, tool_calls_since: int, operator_marker: str | None, *, refused: Refused) -> str | None:
    try:
        state = stored_mapping(refused.files.read_text(state_file))
    except OSError, ValueError:
        return None
    if not state.get(EJECTED):
        return None
    if tool_calls_since == NONE_COUNTED and state.get(EJECTMARKER) == operator_marker:
        return (state.get(STATE_TAG) or NO_STOP_TAG).rstrip(":")
    state.pop(EJECTED, None)
    try:
        refused.files.write_text(state_file, json.dumps(state, separators=json_fields.COMPACT_SEPARATORS))
    except OSError as hook_error:
        refused.record(hook_error)
    return None


PAST_BUDGET_TAG = "past-budget:"
FILLER_STREAK_LIMIT = 4
FILLER_STREAK_TAG = EJECT_PREFIX + "filler-streak:"
FILLER_STREAK_REASON = messages.Message(
    "stop_check.FILLER_STREAK_REASON",
    "this turn was ended by the hook, not earned. {count} stops in a row were refused with no working "
    "tool call between them (a read, a listing or a measuring command is not work), {streak} such refusals since "
    "the operator last wrote, which outlasts the hook with filler instead of doing the work or earning a stop; the "
    "last refusal was {tag}. The count carries into the next turn and is logged with every eject, so an ejected "
    "turn is a recorded failure, not an exit: do the work, or, only when nothing is workable (no open item waits "
    "on nothing and no verdict action is owed), write one plain sentence of state and no token; if every refusal's "
    "own remedy was followed, report the hook defect with a BUGGED: line and python "
    "harness/entries/review_bugged_stop.py. It is logged as eject:filler-streak in the Stop hook's decisions.log.",
)


def declaration_digest(transcript: handle.Session, *, bugged: Bugged | Adapters) -> str:
    from harness.hooks import stop_bugged

    try:
        reads = built(bugged, process_bugged)
        cadence = reads.cadence_module()
        if cadence is None:
            return stop_bugged.NO_DECLARATION_DIGEST
        return sha256_digest.hex_of(reads.files.read_bytes(cadence.work_product_path(transcript)))
    except Exception as hook_error:
        hook_errors.record_through(bugged, hook_error)
        return stop_bugged.NO_DECLARATION_DIGEST


def reset_refusal_streak(state_root: str, safe_id: str, *, refused: Refused) -> None:
    try:
        path = os.path.join(state_root, safe_id + session_home.JSON_SUFFIX)
        state = stored_mapping(refused.files.read_text(path)) if refused.files.is_file(path) else {}
        state[STREAK] = NO_COUNT
        state[IDLE_RUN] = NO_COUNT
        refused.files.write_text(path, json.dumps(state, separators=json_fields.COMPACT_SEPARATORS))
    except (OSError, ValueError) as hook_error:
        refused.record(hook_error)


FAILED_REASON = messages.Message(
    "stop_check.FAILED_REASON",
    "the stop hook itself failed ({error}), so this stop is unjudged and blocked. Tell the operator in plain prose "
    "that harness/hooks/stop_check.py raised this error, quoting it, and what you were finishing; write no stop "
    "token, which cannot be judged either. Claude Code ends the turn after its block limit.",
)


HAND_OFF_SIGNALS = (BLOCKER_SIGNAL, QUESTION_SIGNAL)
CANNOT_CONTINUE_SIGNALS = (
    *HAND_OFF_SIGNALS,
    QUEUED_GATE_SIGNAL,
    QUEUED_PEER_SIGNAL,
    OWN_GATE_SIGNAL,
    MASTER_IDLE_SIGNAL,
    BUGGED_SIGNAL,
)


class SessionVetoes(NamedTuple):
    told_to_end_on_needed: Callable[[handle.Session], bool]
    start_obligations: Callable[[str | None, handle.Session, str | None], tuple[bool, str | None]]
    unpushed_parked_ids: Callable[..., list[str]]
    idle_audit_problems: Callable[..., list[str]]
    registration_hold: Callable[..., tuple[str | None, str | None]]
    undeclared_under_goal: Callable[[handle.Session, str, str, ports.FileChecks], bool]
    master: bool


def process_session_vetoes(adapters: Adapters) -> SessionVetoes:
    return SessionVetoes(
        told_to_end_on_needed=live_check(told_to_end_on_needed, adapters),
        start_obligations=live_check(start_obligations, adapters),
        unpushed_parked_ids=live_check(unpushed_parked_ids, adapters),
        idle_audit_problems=live_check(idle_audit_problems, adapters),
        registration_hold=registration_hold,
        undeclared_under_goal=live_check(undeclared_under_goal, adapters),
        master=runs_as(MASTER_SESSION_VARIABLE, adapters.environ),
    )


def session_obligation_vetoes(
    text: str | None,
    signal: str | None,
    transcript: handle.Session,
    page_url: str | None,
    require_parked: bool,
    goal_ask: bool,
    goal_question: bool,
    session_id: str,
    state_root: str,
    board: coordination.Board | Adapters,
    files: ports.FileChecks,
    *,
    vetoes: SessionVetoes | Adapters,
) -> types.SimpleNamespace:
    checks = built(vetoes, process_session_vetoes)
    found = types.SimpleNamespace(
        no_page=False,
        start_decision=None,
        unpushed=[],
        unregistered=False,
        unconsented=False,
        undeclared=False,
        idle_audits=[],
    )
    owed_stop = bool(signal) and signal not in (*OPERATOR_ENDINGS, NO_TEXT_SIGNAL) and signal not in MESSENGER_SIGNALS
    if (
        require_parked
        and owed_stop
        and signal is not None
        and not signal.startswith(REFUSAL_PREFIX)
        and not goal_ask
        and not goal_question
        and not checks.told_to_end_on_needed(transcript)
    ):
        found.no_page, found.start_decision = checks.start_obligations(text, transcript, page_url)
    if owed_stop and checks.master:
        found.unpushed = checks.unpushed_parked_ids(transcript, page_url)
    if signal == MASTER_IDLE_SIGNAL or (checks.master and master_waits(signal)):
        found.idle_audits = checks.idle_audit_problems(transcript, page_url=page_url)
    found.unregistered_problem, found.unconsented_problem = checks.registration_hold(
        signal, transcript, session_id, state_root, board
    )
    found.unregistered = bool(found.unregistered_problem)
    found.unconsented = bool(found.unconsented_problem)
    if owed_stop and signal is not None and not signal.startswith(REFUSAL_PREFIX) and not goal_ask:
        found.undeclared = checks.undeclared_under_goal(transcript, state_root, session_id, files)
    return found


class Undeclared(NamedTuple):
    active_goal: Callable[[handle.Session, str, str], str | None]
    declaration_path: Callable[[str], str]
    record: ErrorRecorder


def process_undeclared(adapters: Adapters) -> Undeclared:
    return Undeclared(
        active_goal=functools.partial(active_goal_command, pins=goal_pin.process_pins(adapters)),
        declaration_path=functools.partial(session_home.declaration_path, adapters=adapters),
        record=adapters.record,
    )


def undeclared_under_goal(
    transcript: handle.Session,
    state_root: str,
    session_id: str,
    files: ports.FileChecks,
    *,
    undeclared: Undeclared | Adapters,
) -> bool:
    try:
        reads = built(undeclared, process_undeclared)
        safe_id = session.safe_id(transcript, session_id)
        if not reads.active_goal(transcript, state_root, safe_id):
            return False
        return not files.is_file(reads.declaration_path(safe_id))
    except Exception as hook_error:
        hook_errors.record_through(undeclared, hook_error)
        return False


def start_obligations(
    text: str | None, transcript: handle.Session, page_url: str | None, *, adapters: Adapters
) -> tuple[bool, str | None]:
    start, start_text = session_start_context(transcript, adapters)
    if start is None:
        return False, None
    if page_url is None:
        return True, None
    if text is None or not RE_DONE_LINE.search(text):
        return False, None
    return False, unparked_start_decision(start_text, transcript, page_url, obligations=adapters)


class LandingChecks(NamedTuple):
    commit_ask_without_message: Callable[[str | None], bool]
    peer_landing_asked: Callable[[str | None, handle.Session], str | None]
    unlanded_claim_without_fetch: Callable[[str | None, Iterable[str]], tuple[str, str] | None]


def process_landing_checks(adapters: Adapters) -> LandingChecks:
    return LandingChecks(
        commit_ask_without_message=commit_ask_without_message,
        peer_landing_asked=live_check(peer_landing_asked, adapters),
        unlanded_claim_without_fetch=unlanded_claim_without_fetch,
    )


def landing_claim_vetoes(
    text: str | None,
    signal: str | None,
    transcript: handle.Session,
    commands: Iterable[str],
    *,
    landings: LandingChecks | Adapters,
) -> tuple[str | None, types.SimpleNamespace]:
    checks = built(landings, process_landing_checks)
    cannot_continue = signal in CANNOT_CONTINUE_SIGNALS or refused_signal(signal)
    found = types.SimpleNamespace(
        commit_ask=cannot_continue and checks.commit_ask_without_message(text),
        peer_landing=cannot_continue and checks.peer_landing_asked(text, transcript),
        stale_landing=cannot_continue and checks.unlanded_claim_without_fetch(text, commands),
    )
    if found.commit_ask or found.peer_landing or found.stale_landing:
        signal = None
    return signal, found


class ClosureVetoes(NamedTuple):
    unworked_open_items: Callable[..., list[str]]
    unblocked_open_items: Callable[..., int]
    handoff_problem: Callable[..., str | None]
    first_open_item: Callable[..., str | None]
    first_workable_item: Callable[..., tuple[str | None, str | None]]
    worked_newest_request: Callable[[handle.Session], bool]
    completion_work_product_problem: Callable[..., str | None]
    acceptance_problem: Callable[..., str | None]
    refusal_basis_problem: Callable[..., str | None]
    operator_claim_problem: Callable[..., str | None]
    files: ports.FolderChecks
    told_to_end_on_needed: Callable[[handle.Session], bool]


CLOSURE_VETO_CHECKS = (
    "unworked_open_items",
    "unblocked_open_items",
    "handoff_problem",
    "first_open_item",
    "first_workable_item",
    "worked_newest_request",
    "completion_work_product_problem",
    "acceptance_problem",
    "told_to_end_on_needed",
)


def process_closure_vetoes(adapters: Adapters) -> ClosureVetoes:
    return ClosureVetoes(
        **live_checks(CLOSURE_VETO_CHECKS, adapters),
        refusal_basis_problem=functools.partial(refusal_basis_problem, checks=adapters),
        operator_claim_problem=functools.partial(operator_claim_problem, checks=adapters),
        files=adapters.files,
    )


def ordered_needed(signal: str | None, transcript: handle.Session, reads: ClosureVetoes) -> bool:
    return signal == BLOCKER_SIGNAL and reads.told_to_end_on_needed(transcript)


def work_product_vetoes(
    text: str | None,
    signal: str | None,
    transcript: handle.Session,
    workspace: str,
    hook_workspace: str | None,
    waiting: bool,
    goal_ask: bool,
    settled: SettledIds | None,
    acceptance_runner: Callable[..., Any] | None,
    home: str | None = None,
    *,
    items: Items | Adapters,
    vetoes: ClosureVetoes | Adapters,
) -> tuple[str | None, types.SimpleNamespace]:
    reads = built(vetoes, process_closure_vetoes)
    found = types.SimpleNamespace(
        undone=[],
        landing_left=NONE_COUNTED,
        handoff_left=None,
        refusal_problem=None,
        claim_problem=None,
        done_open=None,
        unaccepted=None,
    )
    ordered = ordered_needed(signal, transcript, reads)
    if signal in HAND_OFF_SIGNALS and not waiting and not goal_ask and not ordered:
        found.undone = reads.unworked_open_items(text, transcript)
    if signal in HAND_OFF_SIGNALS and not goal_ask and not ordered:
        found.landing_left, found.handoff_left = hand_off_left(
            text, transcript, workspace, hook_workspace, settled, reads
        )
    found.landing_first = (reads.first_open_item(transcript, items=items) or UNREADABLE) if found.landing_left else None
    found.refusal_problem = refusal_veto(text, signal, transcript, workspace, home, items=items, vetoes=reads)
    found.claim_problem = rendered_problem(reads.operator_claim_problem(text, transcript))
    if signal == WORK_COMPLETE_SIGNAL:
        found.done_open, found.unaccepted = completion_problems(transcript, hook_workspace, acceptance_runner, reads)
    fired = (
        found.undone
        or found.landing_left
        or found.handoff_left
        or found.refusal_problem
        or found.claim_problem
        or found.done_open
        or found.unaccepted
    )
    return (None if fired else signal), found


def hand_off_left(
    text: str | None,
    transcript: handle.Session,
    workspace: str,
    hook_workspace: str | None,
    settled: SettledIds | None,
    vetoes: ClosureVetoes,
) -> tuple[int, str | None]:
    landing = (
        vetoes.unblocked_open_items(transcript, hook_workspace or workspace, text, settled)
        if landing_asked(text)
        else NONE_COUNTED
    )
    return landing, None if landing else vetoes.handoff_problem(text, transcript, hook_workspace, settled)


def refusal_veto(
    text: str | None,
    signal: str | None,
    transcript: handle.Session,
    workspace: str,
    home: str | None,
    *,
    items: Items | Adapters,
    vetoes: ClosureVetoes | Adapters,
) -> str | None:
    if not signal or not signal.startswith(REFUSAL_PREFIX):
        return None
    reads = built(vetoes, process_closure_vetoes)
    worked = (lambda: reads.worked_newest_request(transcript)) if reads.files.is_dir(workspace) else None
    return rendered_problem(
        reads.refusal_basis_problem(text, transcript, workspace, home, worked)
        or refusal_with_work_left(workable_item_of(reads, transcript, items))
    )


def workable_item_of(reads: ClosureVetoes, transcript: handle.Session, items: Items | Adapters) -> str | None:
    item, _ = reads.first_workable_item(transcript, items=items)
    return item


def completion_problems(
    transcript: handle.Session,
    hook_workspace: str | None,
    acceptance_runner: Callable[..., Any] | None,
    vetoes: ClosureVetoes,
) -> tuple[str | None, str | None]:
    done_open = vetoes.completion_work_product_problem(transcript, hook_workspace)
    return done_open, None if done_open else vetoes.acceptance_problem(transcript, acceptance_runner)


class PageChecks(NamedTuple):
    asks_for_the_goal: Callable[[str, str, str | None, handle.Session], bool]
    is_parked: Callable[[str | None, handle.Session, str | None], bool]
    unparked_needed: Callable[[str, str, handle.Session, str | None], str | None]
    told_to_end_on_needed: Callable[[handle.Session], bool]


def process_page_checks(adapters: Adapters) -> PageChecks:
    return PageChecks(
        asks_for_the_goal=live_check(asks_for_the_goal, adapters),
        is_parked=live_check(is_parked, adapters),
        unparked_needed=live_check(unparked_needed, adapters),
        told_to_end_on_needed=live_check(told_to_end_on_needed, adapters),
    )


def parked_question_vetoes(
    text: str | None,
    signal: str | None,
    transcript: handle.Session,
    page_url: str | None,
    goal: str | None,
    goal_ask: bool,
    waiting: bool,
    require_parked: bool,
    *,
    pages: PageChecks | Adapters,
) -> types.SimpleNamespace:
    checks = built(pages, process_page_checks)
    goal_question = text is not None and signal is not None and checks.asks_for_the_goal(text, signal, goal, transcript)
    found = types.SimpleNamespace(
        goal_question=goal_question,
        unparked=False,
        unparked_ask=None,
        prose_ask=None,
    )
    if not require_parked:
        return found
    found.unparked = (
        not goal_question
        and signal == QUESTION_SIGNAL
        and not checks.is_parked(closing_question(text), transcript, page_url)
    )
    if (
        text is not None
        and signal is not None
        and not goal_ask
        and not waiting
        and not checks.told_to_end_on_needed(transcript)
    ):
        found.unparked_ask = checks.unparked_needed(text, signal, transcript, page_url)
    if not goal_question and not found.unparked_ask:
        found.prose_ask = prose_operator_ask(text)
    return found


class Allows(NamedTuple):
    operator_granted_stop: Callable[..., Any]
    continuing_is_impossible: Callable[..., Any]
    work_is_complete: Callable[..., Any]
    queued_for_a_gate: Callable[..., Any]
    queued_on_peer_waits: Callable[..., Any]
    waiting_on_own_gate: Callable[..., Any]
    master_idle: Callable[..., Any]
    master_wake_sent: Callable[..., Any]
    poke_sent: Callable[..., Any]
    bugged_claims: Callable[..., Any]
    bugged_problem: Callable[..., Any]


ENVIRONMENT_ALLOWS = ("master_idle", "master_wake_sent", "poke_sent")


def process_allows(adapters: Adapters) -> Allows:
    checks = live_checks(Allows._fields, adapters)
    for name in ENVIRONMENT_ALLOWS:
        checks[name] = functools.partial(checks[name], environ=adapters.environ)
    return Allows(**checks)


class StopFiles(CommitFiles, ports.FileChecks, Protocol): ...


class Decision(NamedTuple):
    files: StopFiles | None = None
    git: CommitGit | None = None
    allows: Allows | None = None
    queues: Queues | None = None
    waits: Waits | None = None
    items: Items | None = None
    closure: ClosureVetoes | None = None
    readings: Readings | None = None
    board: coordination.Board | None = None
    refused: Refused | None = None
    turns: gate_turn.Turns | None = None
    handovers: Handovers | None = None
    quarantine: Any = None
    achieved: Callable[[handle.Session], bool] | None = None
    auto_react: Callable[[handle.Session], bool] | None = None
    landing: LandingObligations | None = None
    peer_waits: PeerWaits | None = None


ALLOW_SIGNALS: tuple[tuple[str | None, Callable[[Any, Allows], Any]], ...] = (
    (NO_TEXT_SIGNAL, lambda v, a: not v.facts[ASSISTANT_TEXT]),
    (GRANT_SIGNAL, lambda v, a: a.operator_granted_stop(v.facts[LAST_USER_TEXT])),
    (None, lambda v, a: a.continuing_is_impossible(v.facts[ASSISTANT_TEXT])),
    (WORK_COMPLETE_SIGNAL, lambda v, a: a.work_is_complete(v.facts[ASSISTANT_TEXT], v.facts[TOOL_CALLS])),
    (
        QUEUED_GATE_SIGNAL,
        lambda v, a: (
            not v.queued_open
            and a.queued_for_a_gate(
                v.facts[ASSISTANT_TEXT],
                v.facts[MESSAGED],
                v.transcript,
                v.temp_root,
                v.hook_workspace,
                v.facts[MESSAGED_TO],
                v.slot_directory,
                v.worktrees,
                queues=v.decision.queues or v.adapters,
            )
        ),
    ),
    (
        QUEUED_PEER_SIGNAL,
        lambda v, a: (
            not v.queued_open and a.queued_on_peer_waits(v.facts[ASSISTANT_TEXT], v.transcript, v.hook_workspace)
        ),
    ),
    (
        OWN_GATE_SIGNAL,
        lambda v, a: a.waiting_on_own_gate(
            v.facts[ASSISTANT_TEXT],
            v.transcript,
            v.hook_workspace,
            v.slot_directory,
            waits=v.decision.waits or v.adapters,
        ),
    ),
    (
        MASTER_IDLE_SIGNAL,
        lambda v, a: a.master_idle(v.facts[ASSISTANT_TEXT], v.transcript, v.hook_workspace),
    ),
    (MASTER_WAKE_SIGNAL, lambda v, a: a.master_wake_sent(v.facts[MESSAGED])),
    (POKE_SIGNAL, lambda v, a: a.poke_sent(v.facts[MESSAGED])),
    (
        BUGGED_SIGNAL,
        lambda v, a: (
            a.bugged_claims(v.facts[ASSISTANT_TEXT])
            and a.bugged_problem(
                v.facts[ASSISTANT_TEXT],
                v.transcript,
                v.state_root,
                v.session_id,
                v.hook_workspace or v.workspace,
            )
            is None
        ),
    ),
)


def allow_signal(v: types.SimpleNamespace, allows: Allows | None = None) -> str | None:
    checks = allows or v.decision.allows or process_allows(v.adapters)
    for signal, holds in ALLOW_SIGNALS:
        found = holds(v, checks)
        if found:
            return signal if signal is not None else ALLOW_PREFIX + found
    return None


def repeated_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    if v.repeated_on_wake:
        return turn_reason(
            refused(REPEATED_ON_WAKE_REASON, question=v.repeated.strip()), v.refused_turn
        ), REPEAT_QUESTION_TAG
    return refused(REPEATED_QUESTION_REASON, question=v.repeated.strip()), REPEAT_QUESTION_TAG


def merged_branch_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    from harness.hooks import merged_branches

    return refused(
        merged_branches.MERGED_BRANCH_REASON, problems=text_lines.LINE_END.join(v.merged_left)
    ), MERGED_BRANCH_TAG


def unreported_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    head = v.unreported.get(NEXT_HEAD) or {}
    socket = head.get(claude_code_protocol.REGISTRY_SOCKET)
    return refused(
        UNREPORTED_GATE_BLOCK,
        command=v.unreported.get(claude_code_protocol.COMMAND, "?"),
        session=head.get(claude_code_protocol.REGISTRY_SESSION_ID, "?"),
        address=claude_code_protocol.UDS_SCHEME + socket if socket else REGISTRY_ADDRESS,
    ), UNREPORTED_GATE_TAG


def gate_turn_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    return refused(GATE_TURN_BLOCK, repo=v.gate_turn_open), GATE_TURN_TAG


def relayed_page_urls(
    relayed: list[str], transcript: handle.Session, page_url: str | None, *, adapters: Adapters
) -> list[str]:
    shorts = {short_question_id(doc_id) for doc_id in relayed}
    peers = peer_page_questions(transcript, page_url, shorts, adapters=adapters)
    return sorted({peers[doc_id] for doc_id in relayed})


def relayed_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    return refused(
        PEER_QUESTION_REASON,
        ids=LIST_JOIN.join(v.relayed),
        pronoun=ONE_RELAYED if len(v.relayed) == ONE_COUNTED else MANY_RELAYED,
        urls=LIST_JOIN.join(v.relayed_pages),
    ), PEER_QUESTION_TAG


def landing_work_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    return refused(LANDING_WORK_REASON, count=v.landing_left, first=v.landing_first), LANDING_WORK_TAG


def unregistered_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    return refused(UNREGISTERED_REASON, problem=v.unregistered_problem), UNREGISTERED_TAG


def unconsented_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    return refused(UNCONSENTED_REASON, problem=v.unconsented_problem), UNCONSENTED_TAG


def peer_owed_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    return refused(PEER_OWED_REASON, peer=v.peer_owed), PEER_OWED_TAG


def unpushed_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    return refused(MASTER_PUSH_REASON, ids=LIST_JOIN.join(v.unpushed)), MASTER_PUSH


def switched_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    tag, kind, *_ = v.switched
    return refused(TOKEN_SWITCH_REASON, tag=tag, kind=kind), TOKEN_SWITCH


def undone_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    return refused(OPEN_ITEM_REASON, count=len(v.undone), first=next(iter(v.undone))), OPEN_ITEM


def stale_landing_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    token, claim, *_ = v.stale_landing
    return refused(STALE_LANDING_REASON, token=token, claim=claim), STALE_LANDING_TAG


def open_claims_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    return (
        refused(
            ANSWERED_CLAIM_REASON,
            ids=LIST_JOIN.join(sorted({claimed_id(claim) for claim in v.open_claims})),
            quoted=quoted_open_claims(v.open_claims),
        ),
        ANSWERED_CLAIM,
    )


def start_decision_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    line = v.start_decision[:START_DECISION_WIDTH]
    return refused(UNPARKED_START_DECISION_REASON, line=line), UNPARKED_START_DECISION_TAG


def idle_audits_refusal(v: types.SimpleNamespace) -> tuple[str, str]:
    return refused(IDLE_AUDITS_REASON, rows=text_lines.LINE_END.join(v.idle_audits)), IDLE_AUDITS


REFUSALS = (
    (WORKSPACE_MISSING, lambda v: (refused(WORKSPACE_MISSING_REASON, path=v.workspace), WORKSPACE_MISSING_TAG)),
    (MASTER_DONE, lambda v: (refused(MASTER_DONE_REASON), MASTER_DONE_TAG)),
    (
        FALSE_WRITE_BLOCK,
        lambda v: (refused(FALSE_WRITE_BLOCK_REASON, line=v.false_write_block), FALSE_WRITE_BLOCK_TAG),
    ),
    (PEER_OWED, peer_owed_refusal),
    (OWED_EJECT, lambda v: (refused(EJECT_OWED_REASON, tag=v.owed_eject), REPEAT_REFUSED_TAG)),
    (SWITCHED, switched_refusal),
    (REPEATED, repeated_refusal),
    (
        WOKEN_LOUD,
        lambda v: (turn_reason(refused(LOUD_WAKE_REASON, problem=v.woken_loud), v.refused_turn), WAKE_LOUD),
    ),
    (REASKED_WAIT, lambda v: (refused(PENDING_REASK_REASON), PENDING_REASK_TAG)),
    (QUEUED_OPEN, queued_open_refusal),
    (UNDONE, undone_refusal),
    (LANDING_LEFT, landing_work_refusal),
    (HANDOFF_LEFT, lambda v: (refused(HANDOFF_CLOSURE_REASON, reason=v.handoff_left), HANDOFF_CLOSURE_TAG)),
    (REFUSAL_PROBLEM, lambda v: (refused(REFUSAL_BASIS_REASON, problem=v.refusal_problem), REFUSAL_UNQUOTED_TAG)),
    (CLAIM_PROBLEM, lambda v: (refused(OPERATOR_CLAIM_REASON, problem=v.claim_problem), OPERATOR_CLAIM)),
    (DONE_OPEN, lambda v: (refused(DONE_OPEN_REASON, problem=v.done_open), DONE_OPEN_TAG)),
    (UNACCEPTED, lambda v: (refused(DONE_UNACCEPTED_REASON, problem=v.unaccepted), DONE_UNACCEPTED_TAG)),
    (PEER_LANDING, lambda v: (refused(PEER_LANDING_REASON, peer=v.peer_landing), PEER_LANDING_TAG)),
    (STALE_LANDING, stale_landing_refusal),
    (COMMIT_ASK, lambda v: (refused(COMMIT_ASK_REASON), COMMIT_ASK_TAG)),
    (UNPARKED_COMMITS, landing_refusal),
    (MERGED_LEFT, merged_branch_refusal),
    (UNREPORTED, unreported_refusal),
    (GATE_TURN_OPEN, gate_turn_refusal),
    (TRAILER, lambda v: (refused(TRAILER_REASON), TRAILER_TAG)),
    (SESSION_NAMES, lambda v: (refused(SESSION_NAME_REASON, names=LIST_JOIN.join(v.session_names)), SESSION_NAME_TAG)),
    (OPEN_CLAIMS, open_claims_refusal),
    (MISSTATED, lambda v: (goal_reason(v.goal), GOAL_TAG)),
    (DEFERRAL, lambda v: (v.deferral, DEFERRAL_TAG)),
    (
        MISSING_BLOCK,
        lambda v: (
            commit_state_reason(v.owed, v.stale, v.missing, v.ambiguous),
            STALE_TAG if v.stale else COMMIT_BLOCK_TAG,
        ),
    ),
    (RELAYED, relayed_refusal),
    (UNPARKED, lambda v: (refused(UNPARKED_QUESTION_REASON), UNPARKED_QUESTION_TAG)),
    (UNPARKED_ASK, lambda v: (refused(UNPARKED_NEEDED_REASON, ask=v.unparked_ask.strip()), UNPARKED_NEEDED_TAG)),
    (PROSE_ASK, lambda v: (refused(PROSE_ASK_REASON, line=v.prose_ask), PROSE_ASK_TAG)),
    (GATE_WAIT, lambda v: (refused(GATE_WAIT_CLAIM_REASON, problem=v.gate_wait), GATE_WAIT_CLAIM_TAG)),
    (NO_PAGE, lambda v: (refused(NO_PAGE_STOP_REASON), NO_PAGE_TAG)),
    (START_DECISION, start_decision_refusal),
    (UNREGISTERED, unregistered_refusal),
    (UNDECLARED, lambda v: (refused(UNDECLARED_REASON), UNDECLARED_TAG)),
    (UNCONSENTED, unconsented_refusal),
    (IDLE_AUDITS_2, idle_audits_refusal),
    (UNPUSHED, unpushed_refusal),
)


def fired_refusals(v: types.SimpleNamespace) -> list[str]:
    return [name for name, _ in REFUSALS if getattr(v, name)]


def every_refusal(v: types.SimpleNamespace) -> list[tuple[str, str]]:
    return [build(v) for name, build in REFUSALS if getattr(v, name)]


LISTED_ITEM = "{number}. {item}"
FIRST_LISTED = 1


def listed_refusals(refusals: list[tuple[str, str]]) -> tuple[str, str] | None:
    if not refusals:
        return None
    first = next(iter(refusals))
    if len(refusals) == ONE_COUNTED:
        return first
    items = [
        LISTED_ITEM.format(number=index, item=reason.removeprefix(hook_marks.STOP_HOOK_MARK).strip())
        for index, (reason, _) in enumerate(refusals, FIRST_LISTED)
    ]
    _, first_tag = first
    return said(EVERY_REFUSAL_REASON, count=len(refusals), items=text_lines.LINE_END.join(items)), first_tag


class MachineState(NamedTuple):
    workspace: str | None = None
    hook_workspace: str | None = None
    temp_root: str | None = None
    quarantine_root: str | None = None
    slot_directory: str | None = None
    home: str | None = None
    worktrees: str | None = None


Verdict = tuple[str, str | None]


def decide(
    payload: dict[str, Any],
    transcript: handle.Session,
    state_root: str,
    max_blocks: int,
    machine: MachineState | None = None,
    require_parked: bool = True,
    acceptance_runner: Callable[..., Any] | None = None,
    answer_stop: bool = False,
    load_cadence: Callable[[], types.ModuleType | None] | None = None,
    decision: Decision | None = None,
    *,
    adapters: Adapters,
) -> Verdict:
    with decision_loader(load_cadence, functools.cache(functools.partial(messages.process_catalog, adapters))):
        return decided(
            payload,
            transcript,
            state_root,
            max_blocks,
            machine,
            require_parked,
            acceptance_runner,
            answer_stop,
            decision or Decision(),
            adapters,
        )


@contextlib.contextmanager
def decision_loader(
    load_cadence: Callable[[], types.ModuleType | None] | None,
    decided_catalog: Callable[[], Mapping[str, object]] | None = None,
) -> Iterator[None]:
    DECISION_STATE.clear()
    DECISION_STATE[DECIDING] = True
    DECISION_STATE[CADENCE_LOADER] = load_cadence
    DECISION_STATE[CATALOG] = decided_catalog
    try:
        yield
    finally:
        DECISION_STATE.pop(CADENCE_LOADER, None)
        DECISION_STATE.pop(CATALOG, None)


def decided(
    payload: dict[str, Any],
    transcript: handle.Session,
    state_root: str,
    max_blocks: int,
    machine: MachineState | None,
    require_parked: bool,
    acceptance_runner: Callable[..., Any] | None,
    answer_stop: bool,
    decision: Decision,
    adapters: Adapters,
) -> Verdict:
    v = types.SimpleNamespace(**dict.fromkeys(name for name, _ in REFUSALS), decision=decision, adapters=adapters)
    state_files = (decision.refused or process_refused(adapters)).files
    vars(v).update(
        decision_inputs(
            payload,
            transcript,
            state_root,
            machine or MachineState(),
            require_parked,
            acceptance_runner,
            adapters,
        )
    )
    stop_timings.spanned(STATE_ROOT_SPAN, lambda: state_files.make_dirs(state_root))
    judged = judged_before_verdict(v, payload)
    if judged is not None:
        return judged
    unsaved = None
    earned = bool(v.signal) and not fired_refusals(v)
    if earned:
        allowed, unsaved = allowed_verdict(v)
        if allowed is not None:
            return allowed
    if not earned:
        save_refused_asks(v)
    return refused_verdict(
        v, bool(payload.get(claude_code_protocol.STOP_HOOK_ACTIVE, False)), max_blocks, unsaved, answer_stop
    )


def judged_before_verdict(v: types.SimpleNamespace, payload: dict[str, Any]) -> Verdict | None:
    early = early_verdict(v)
    if early:
        return early
    vars(v).update(stop_shape(v))
    v.signal = allow_signal(v)
    v.claimed = v.signal
    run_phases(v)
    vars(v).update(streak_state(v, bool(payload.get(claude_code_protocol.STOP_HOOK_ACTIVE, False))))
    return None


def run_phases(v: Any) -> None:
    for phase in (
        wait_state,
        ask_state,
        closure_state,
        remembered_writes,
        landing_obligations,
        question_state,
        message_state,
        commit_block_state,
    ):
        refused_before = v.signal is None and v.claimed is not None
        vars(v).update(phase(v))
        if refused_before:
            v.signal = None
        elif v.signal is not None:
            v.claimed = v.signal


def allowed_verdict(v: Any) -> tuple[Verdict | None, Any]:
    refused = refused_store(v)
    unsaved = (
        save_pending_asks(v.state_root, v.safe_id, v.operator_marker, v.asked, refused=refused)
        if v.asked is not None
        else None
    )
    if unsaved is not None and not names_unsaved_path(v.facts[ASSISTANT_TEXT], unsaved):
        return None, unsaved
    reset_refusal_streak(v.state_root, v.safe_id, refused=refused)
    write_decision(v.state_root, v.safe_id, v.signal, files=refused.files, now=refused.clock(), record=refused.record)
    write_facts(v.state_root, v.safe_id, v.signal, v.facts, v.transcript, refused=refused)
    return (v.signal, None), unsaved


STATE_ROOT_SPAN = "decide.makedirs"


TEXT_SOURCE = "text_source"
PAYLOAD_SOURCE = "payload"


def supplied_text(payload: Mapping[str, Any]) -> str | None:
    supplied = payload.get(claude_code_protocol.LAST_ASSISTANT_MESSAGE)
    stripped = supplied.strip() if isinstance(supplied, str) else None
    return stripped if stripped else None


def decision_inputs(
    payload: dict[str, Any],
    transcript: handle.Session,
    state_root: str,
    machine: MachineState,
    require_parked: bool,
    acceptance_runner: Callable[..., Any] | None,
    adapters: Adapters,
) -> dict[str, Any]:
    facts = read_facts(transcript, files=adapters.files, lines=adapters, held=adapters, record=adapters.record)
    supplied = supplied_text(payload)
    facts[TEXT_SOURCE] = PAYLOAD_SOURCE if supplied else TRANSCRIPT
    if supplied:
        facts[ASSISTANT_TEXT] = supplied
    session_id = session.known_session_id(transcript, payload.get(claude_code_protocol.SESSION_ID)) or UNKNOWN_SESSION
    inputs = machine._asdict()
    inputs.update(
        workspace=machine.workspace if machine.workspace is not None else session_home.workspace_root(adapters.environ),
        facts=facts,
        transcript=transcript,
        state_root=state_root,
        require_parked=require_parked,
        acceptance_runner=acceptance_runner,
        session_id=session_id,
        safe_id=session.safe_id(transcript, session_id),
    )
    inputs[ASK_OPEN] = operator_ask_open(transcript, state_root, inputs[SAFE_ID], adapters=adapters)
    return inputs


AUTO_REACT_SIGNAL = "allow:auto-react-notice"
AUTO_REACT_MARKER = "<task-type>artifact-auto-react</task-type>"


def bare_auto_react(opening: session.Opening | None) -> bool:
    return (
        opening is not None
        and opening.origin == claude_code_protocol.TASK_NOTIFICATION
        and AUTO_REACT_MARKER in opening.text
        and not opening.called
    )


def opening_of(adapters: Adapters) -> Callable[[handle.Session], session.Opening | None]:
    def opening(transcript: handle.Session) -> session.Opening | None:
        return session.otherwise(session.turn_opening(transcript, transcripts=adapters), None)

    return opening


def bare_auto_react_turn(
    transcript: handle.Session, *, opening: Callable[[handle.Session], session.Opening | None] | Adapters
) -> bool:
    if not transcript:
        return False
    return bare_auto_react(built(opening, opening_of)(transcript))


def streak_clear(state_root: str, safe_id: str, *, refused: Refused) -> bool:
    path = os.path.join(state_root, safe_id + session_home.JSON_SUFFIX)
    if not refused.files.is_file(path):
        return True
    try:
        return int(stored_mapping(refused.files.read_text(path)).get(STREAK, NO_COUNT) or NO_COUNT) == NO_COUNT
    except (OSError, ValueError, TypeError) as hook_error:
        refused.record(hook_error)
        return False


def early_verdict(v: types.SimpleNamespace) -> Verdict | None:
    refused = refused_store(v)
    logged = functools.partial(
        write_decision, v.state_root, v.safe_id, files=refused.files, now=refused.clock(), record=refused.record
    )
    halted = quarantine_halt(
        v.session_id, v.quarantine_root, v.transcript, adapters=v.adapters, place=v.decision.quarantine
    )
    if halted:
        halt_signal, *_ = halted
        logged(halt_signal)
        return halted
    bare = v.decision.auto_react or functools.partial(bare_auto_react_turn, opening=v.adapters)
    if bare(v.transcript) and streak_clear(v.state_root, v.safe_id, refused=refused):
        logged(AUTO_REACT_SIGNAL)
        return AUTO_REACT_SIGNAL, None
    if not (v.decision.achieved or goal_reader(v.adapters))(v.transcript):
        return None
    reset_refusal_streak(v.state_root, v.safe_id, refused=refused)
    logged(GOAL_ACHIEVED_SIGNAL)
    write_facts(v.state_root, v.safe_id, GOAL_ACHIEVED_SIGNAL, v.facts, v.transcript, refused=refused)
    return GOAL_ACHIEVED_SIGNAL, None


def stop_shape(v: types.SimpleNamespace) -> dict[str, Any]:
    text = v.facts[ASSISTANT_TEXT]
    queued = queued_claims(text)
    stop_made = stop_kind(text)
    open_items = (
        open_unwaited_items(v.transcript, items=v.decision.items or v.adapters)
        if stop_made in SAME_REFUSAL_KINDS or queued
        else []
    )
    return {STOP_MADE: stop_made, OPEN_ITEMS: open_items, QUEUED_OPEN: open_items if queued else []}


def wait_state(v: types.SimpleNamespace) -> dict[str, Any]:
    text, signal = v.facts[ASSISTANT_TEXT], v.claimed
    page_url = recorded_parking_url(v.session_id, v.adapters)
    goal = goal_in_force(v.transcript, v.state_root, v.safe_id, pins=goal_pin.process_pins(v.adapters))
    waiting = waits_on_parked_answers(text, signal, v.transcript, page_url, goal, pending=v.adapters)
    reasked_wait = not waiting and reasks_a_declared_wait(
        text, signal, v.transcript, page_url, goal, pending=v.adapters
    )
    operator_marker = last_operator_marker(v.transcript, adapters=v.adapters)
    refused = refused_store(v)
    pending = load_pending_asks(v.state_root, v.safe_id, operator_marker, refused=refused)
    page_answered, _ = parked_ask_states(pending, v.transcript, page_url, parked=v.adapters)
    pending = [ask for ask in pending if ask not in page_answered]
    refused_pending = bool(pending) and pending_asks_from_refused_stop(
        v.state_root, v.safe_id, operator_marker, refused=refused
    )
    return {
        PAGE_URL: page_url,
        GOAL: goal,
        WAITING: waiting,
        REASKED_WAIT: reasked_wait,
        OPERATOR_MARKER: operator_marker,
        PENDING: pending,
        PAGE_ANSWERED: page_answered,
        REFUSED_PENDING: refused_pending,
        REFUSED_TURN: refused_pending and not v.facts[MACHINE_WOKE],
        GOAL_ASK: asks_for_a_goal(text, signal, goal),
        SETTLED: settled_reader(v.transcript, items=v.decision.items or v.adapters),
    }


def settled_reader(transcript: handle.Session, *, items: Items | Adapters) -> Callable[[], set[str]]:
    @functools.cache
    def settled() -> set[str]:
        reads = built(items, process_items)
        try:
            return settled_question_ids(transcript, items=reads)
        except Exception as hook_error:
            reads.record(hook_error)
            return set()

    return settled


def ask_state(v: types.SimpleNamespace) -> dict[str, Any]:
    text, signal = v.facts[ASSISTANT_TEXT], v.claimed
    woken = (
        quiet_wake_possible(signal, v.facts[MACHINE_WOKE], v.refused_pending, v.pending)
        and not own_work_left(v.transcript, v.slot_directory, waits=v.decision.waits or v.adapters)
        and handoff_problem(None, v.transcript, v.hook_workspace, v.settled, handoffs=v.adapters) is None
    )
    woken_loud = woken and loud_wake_problem(text, v.pending)
    shown = stop_asks(text, signal)
    asked, repeated = ask_outcome(v, [] if v.waiting and not v.refused_pending else list(shown))
    woken_quietly = woken and not woken_loud
    signal = asked_signal(signal, woken_quietly, bool(repeated))
    repeated_on_wake = (
        bool(repeated)
        and (v.facts[MACHINE_WOKE] or v.refused_pending)
        and not own_work_left(v.transcript, v.slot_directory, waits=v.decision.waits or v.adapters)
    )
    return {
        WOKEN: woken,
        WOKEN_LOUD: woken_loud,
        WOKEN_QUIETLY: woken_quietly,
        SHOWN: shown,
        ASKED: asked,
        REPEATED: repeated,
        REPEATED_ON_WAKE: repeated_on_wake,
        SIGNAL: signal,
    }


def quiet_wake_possible(signal: str | None, machine_woke: bool, refused_pending: bool, pending: object) -> bool:
    return signal is None and (machine_woke or refused_pending) and bool(pending)


def asked_signal(signal: str | None, woken_quietly: bool, repeated: bool) -> str | None:
    if woken_quietly:
        return QUIET_WAKE_SIGNAL
    return None if repeated else signal


def stop_asks(text: str | None, signal: str | None) -> list[str]:
    shown = earning_asks(text, signal) if text is not None and signal is not None else []
    beside = closing_question(text) if signal == BLOCKER_SIGNAL else None
    return [*shown, beside] if beside and beside not in shown else shown


def ask_outcome(v: types.SimpleNamespace, asks: list[str]) -> tuple[list[str] | None, str | None]:
    if not asks:
        return None, None
    if v.goal_ask:
        return v.pending + [ask for ask in asks if not any(same_question(ask, earlier) for earlier in v.pending)], None
    parked_ids = (
        {
            plain_words.before(doc_id, parking_lot_fields.ID_JOIN).lower()
            for _, doc_id in parked_questions(v.transcript, v.page_url, parked=v.adapters)
        }
        if v.pending
        else set()
    )
    repeated = next(
        (
            earlier
            for ask in asks
            for earlier in v.pending
            if same_question(ask, earlier) or same_parked_ask(ask, earlier, parked_ids)
        ),
        None,
    )
    return (None, repeated) if repeated else (v.pending + asks, None)


def closure_state(v: types.SimpleNamespace) -> dict[str, Any]:
    text = v.facts[ASSISTANT_TEXT]
    kept, closure = work_product_vetoes(
        text,
        v.claimed,
        v.transcript,
        v.workspace,
        v.hook_workspace,
        v.waiting,
        v.goal_ask,
        v.settled,
        v.acceptance_runner,
        v.home,
        items=v.decision.items or v.adapters,
        vetoes=v.decision.closure or v.adapters,
    )
    landed, landing = landing_claim_vetoes(
        text, v.claimed, v.transcript, v.facts.get(COMMANDS, ()), landings=v.adapters
    )
    return dict(vars(closure), **vars(landing), signal=kept if kept and landed else None)


def remembered_writes(v: types.SimpleNamespace) -> dict[str, Any]:
    v.facts[REPOS_FACT] = "-"
    v.facts[EDITED] |= command_written_files(
        v.facts.get(COMMANDS, ()), v.transcript, v.hook_workspace or v.workspace, writes=v.adapters
    )
    if not COMMIT_BLOCK_VETO_ENABLED:
        return {SESSION_PATHS: {}, WRITTEN: {}}
    files, record = v.decision.files or v.adapters.files, v.adapters.record
    touched, digests = edited_digests(v.facts.get(EDITED, ()), v.workspace, files, record)
    session_paths = remember_edited_paths(v.state_root, v.safe_id, touched, files=files, record=record)
    written = remember_written_digests(v.state_root, v.safe_id, digests, files=files, record=record)
    v.facts[REPOS_FACT] = ",".join(sorted(session_paths)) or "-"
    return {SESSION_PATHS: session_paths, WRITTEN: written}


def edited_digests(
    edited: Iterable[str], workspace: str, files: StopFiles, record: ErrorRecorder
) -> tuple[dict[str, set[str]], dict[str, dict[str, str | None]]]:
    touched: dict[str, set[str]] = {}
    digests: dict[str, dict[str, str | None]] = {}
    for path in edited:
        located = repo_relative(path, workspace, files=files, record=record)
        if located:
            repo, relative, *_ = located
            touched.setdefault(repo, set()).add(relative)
            digests.setdefault(repo, {})[relative] = file_digest(path, files, record)
    return touched, digests


def file_digest(path: str, files: StopFiles, record: ErrorRecorder) -> str | None:
    try:
        return content_digest(files.read_bytes(path))
    except Exception as hook_error:
        record(hook_error)
        return None


def verdict_actions_owed(session_id: str, *, adapters: Adapters) -> list[str]:
    if adapters.environ.get(MASTER_SESSION_VARIABLE):
        return []
    try:
        from harness.hooks import card_owed

        return [*card_owed.owed(session_id, adapters)]
    except Exception as hook_error:
        adapters.record(hook_error)
        return []


def landing_owed(signal: str | None, goal_ask: bool) -> bool:
    return (
        bool(signal)
        and signal not in (*OPERATOR_ENDINGS, NO_TEXT_SIGNAL)
        and not cast(str, signal).startswith(REFUSAL_PREFIX)
        and not goal_ask
    )


def finishing_stop(text: str) -> bool:
    return bool(RE_DONE_LINE.search(text))


class LandingObligations(NamedTuple):
    parked_commit_problems: Callable[[types.SimpleNamespace], list[str]]
    master_write_held: Callable[[handle.Session], bool]
    verdict_actions_owed: Callable[[str], list[str]]
    merged_branch_problems: Callable[..., list[str]]


def process_landing_obligations(adapters: Adapters) -> LandingObligations:
    return LandingObligations(
        parked_commit_problems=parked_commit_problems,
        master_write_held=functools.partial(
            master_write_held, environ=adapters.environ, turns=adapters, record=adapters.record
        ),
        verdict_actions_owed=live_check(verdict_actions_owed, adapters),
        merged_branch_problems=live_check(merged_branch_problems, adapters),
    )


def landing_obligations(v: types.SimpleNamespace) -> dict[str, Any]:
    debts = v.decision.landing or process_landing_obligations(v.adapters)
    signal = v.claimed
    owing = landing_owed(signal, v.goal_ask)
    unparked_commits = (
        debts.parked_commit_problems(v)
        if owing and owes_commit_message(v.facts[ASSISTANT_TEXT]) and not debts.master_write_held(v.transcript)
        else []
    )
    verdict_owed = False
    if owing and v.session_id and not unparked_commits:
        unparked_commits = debts.verdict_actions_owed(v.session_id)
        verdict_owed = bool(unparked_commits)
    signal = None if unparked_commits else signal
    merged_left = (
        debts.merged_branch_problems(
            v.transcript, v.state_root, v.safe_id, finishing=finishing_stop(v.facts[ASSISTANT_TEXT])
        )
        if owing and signal
        else []
    )
    return {
        UNPARKED_COMMITS: unparked_commits,
        VERDICT_OWED: verdict_owed,
        MERGED_LEFT: merged_left,
        SIGNAL: None if merged_left else signal,
    }


def parked_commit_problems(v: types.SimpleNamespace, commits: ParkedCommits | None = None) -> list[str]:
    parked: ParkedCommits | Adapters = commits or v.adapters
    workspace = v.hook_workspace or v.workspace
    try:
        worked = worked_repos(v.facts, workspace, v.state_root, v.safe_id, commits=parked)
    except Exception as hook_error:
        v.adapters.record(hook_error)
        worked = {}
    return unparked_commit_messages(workspace, str(v.session_id), worked, v.state_root, commits=parked)


def hands_off(signal: str | None) -> bool:
    return signal is not None and signal not in OPERATOR_ENDINGS and not signal.startswith(REFUSAL_PREFIX)


def open_gate_turn(v: types.SimpleNamespace) -> str | None:
    if not isinstance(v.session_id, str) or not v.session_id:
        return None
    from harness.hooks import gate_turn

    try:
        turns = v.decision.turns or gate_turn.process_turns(v.adapters)
        entry = gate_turn.open_turn(v.session_id, v.transcript, turns)
    except Exception as hook_error:
        hook_errors.record_through(v.decision.turns or v.adapters, hook_error)
        return None
    return json_fields.text(entry, claude_temp.GATE_QUEUE_REPO)


def unreported_handover(v: types.SimpleNamespace) -> dict[str, Any] | None:
    if v.claimed in OPERATOR_ENDINGS or v.goal_ask:
        return None
    handovers = v.decision.handovers or v.adapters
    return owed_handover(v.session_id, v.transcript, v.slot_directory, handovers=handovers) or killed_gate_handover(
        v.session_id, v.transcript, slot_folder(v.slot_directory, adapters=v.adapters), handovers=handovers
    )


def question_state(v: types.SimpleNamespace) -> dict[str, Any]:
    text, signal = v.facts[ASSISTANT_TEXT], v.claimed
    parked = parked_question_vetoes(
        text,
        signal,
        v.transcript,
        v.page_url,
        v.goal,
        v.goal_ask,
        v.waiting,
        v.require_parked,
        pages=v.adapters,
    )
    relayed = (
        relayed_peer_questions(text, v.transcript, v.page_url, adapters=v.adapters)
        if signal and not runs_as(MASTER_SESSION_VARIABLE, v.adapters.environ)
        else []
    )
    relayed_pages = relayed_page_urls(relayed, v.transcript, v.page_url, adapters=v.adapters) if relayed else []
    owed = session_obligation_vetoes(
        text,
        signal,
        v.transcript,
        v.page_url,
        v.require_parked,
        v.goal_ask,
        parked.goal_question,
        v.session_id,
        v.state_root,
        v.decision.board or v.adapters,
        v.decision.files or v.adapters.files,
        vetoes=v.adapters,
    )
    unreported = unreported_handover(v)
    return dict(
        vars(parked),
        **vars(owed),
        relayed=relayed,
        relayed_pages=relayed_pages,
        unreported=unreported,
        gate_turn_open=open_gate_turn(v) if hands_off(signal) and not v.goal_ask else None,
        gate_wait=unmeasured_gate_wait(
            text, v.transcript, v.temp_root, v.slot_directory, waits=v.decision.waits or v.adapters
        )
        if signal
        else None,
        master_done=master_claims_done(text, v.adapters.environ),
    )


def carves_out(signal: str | None) -> bool:
    return signal in (NO_TEXT_SIGNAL, *OPERATOR_ENDINGS) or (signal is not None and signal.startswith(REFUSAL_PREFIX))


def owes_no_peer_reply(carved_out: bool, goal_ask: bool, signal: str | None) -> bool:
    return carved_out or goal_ask or signal in MESSENGER_SIGNALS


def vetoes_trailer(text: str | None, signal: str | None, enabled: bool) -> bool:
    return enabled and not carves_out(signal) and carries_attribution_trailer(text)


def message_state(v: types.SimpleNamespace) -> dict[str, Any]:
    text, signal = v.facts[ASSISTANT_TEXT], v.claimed
    carved_out = carves_out(signal)
    trailer = vetoes_trailer(text, signal, TRAILER_VETO_ENABLED)
    session_names = (
        []
        if carved_out
        else named_sessions(text, functools.partial(session_home.session_name_pattern_in, v.adapters.environ))
    )
    open_claims = [] if carved_out else open_claims_about_answered(v.facts, v.transcript, v.goal, claims=v.adapters)
    peer_owed = (
        None
        if owes_no_peer_reply(carved_out, v.goal_ask, signal)
        else peer_reply_owed(v.transcript, adapters=v.adapters)
    )
    v.facts[GOAL_IN_FORCE] = v.goal
    misstated = not carved_out and not trailer and stop_misstates_the_goal(text, signal, v.goal)
    return {
        CARVED_OUT: carved_out,
        WORKSPACE_MISSING: workspace_missing(v, carved_out),
        TRAILER: trailer,
        SESSION_NAMES: session_names,
        OPEN_CLAIMS: open_claims,
        PEER_OWED: peer_owed,
        MISSTATED: misstated,
        FALSE_WRITE_BLOCK: None if carved_out else false_write_block(text, v.transcript, turn=v.adapters),
        DEFERRAL: None if carved_out else deferral_refusal(text, v.transcript, v.session_id, adapters=v.adapters),
    }


def stop_misstates_the_goal(text: str | None, signal: str | None, goal: str | None) -> bool:
    if misstates_the_goal(text, goal):
        return True
    return signal in (BLOCKER_SIGNAL, QUESTION_SIGNAL) and ask_misstates_the_goal(text, goal)


def deferral_refusal(
    text: str | None, transcript: handle.Session, session_id: object, *, adapters: Adapters
) -> str | None:
    try:
        from harness.hooks import deferral

        return deferral.session_problem(text, transcript, session_id if isinstance(session_id, str) else None, adapters)
    except Exception as hook_error:
        adapters.record(hook_error)
        return None


def workspace_missing(v: types.SimpleNamespace, carved_out: bool) -> bool:
    return not carved_out and not (v.decision.files or v.adapters.files).is_dir(v.workspace)


def dirty_and_landed(v: types.SimpleNamespace) -> tuple[dict[str, list[str]], dict[str, set[str]]]:
    from harness.hooks import parking_lot_commits

    git, record = v.decision.git or v.adapters.git, v.adapters.record
    dirty = dirty_paths(v.session_paths, v.workspace, git=git, record=record)
    files = v.decision.files or v.adapters.files
    since = written_since(os.path.join(v.state_root, v.safe_id + WRITTEN_SUFFIX), files=files)
    kept = functools.partial(parking_lot_commits.gate_status_module().kept_answers, statuses=v.adapters)
    return dirty, landed_writes(dirty, v.written, v.workspace, since, files=files, git=git, record=record, kept=kept)


def refused_store(v: types.SimpleNamespace) -> Refused:
    return v.decision.refused or process_refused(v.adapters)


def commit_block_state(v: types.SimpleNamespace) -> dict[str, Any]:
    text = v.facts[ASSISTANT_TEXT]
    found = {MISSING_BLOCK: False, OWED_FILES: {}, STALE_FILES: {}, MISSING: [], AMBIGUOUS_FILES: {}}
    if v.carved_out or v.trailer or v.misstated or not v.session_paths or not completion_claims(text):
        return found
    dirty, landed = dirty_and_landed(v)
    verdict, described = commit_block_verdict(
        text, v.session_paths, dirty, landed, parked_subjects(v.transcript, commits=v.adapters)
    )
    if described:
        v.facts[REPOS_FACT] = " ".join(described)
    return dict(found, **verdict)


def commit_block_verdict(
    text: str,
    session_paths: SessionPaths,
    dirty: RepoPaths,
    landed: dict[str, set[str]],
    subjects: RepoPaths,
) -> tuple[dict[str, Any], list[str]]:
    owed, stale, missing, ambiguous = judge_commit_blocks(text, session_paths, dirty, landed, subjects)
    described = commit_block_readings(owed, stale, landed, sorted(repo for repo in session_paths if repo not in dirty))
    verdict = {
        OWED_FILES: owed,
        STALE_FILES: stale,
        MISSING: missing,
        AMBIGUOUS_FILES: ambiguous,
        MISSING_BLOCK: bool(stale or missing or (owed and withholds_a_commit_block(text))),
    }
    return verdict, described


def landed_writes(
    dirty: dict[str, list[str]],
    written: dict[str, dict[str, str]],
    workspace: str,
    since: float | None,
    *,
    files: CommitFiles,
    git: CommitGit,
    record: ErrorRecorder,
    kept: KeptLandings,
) -> dict[str, set[str]]:
    landed = {}
    for repo, present in dirty.items():
        candidates = {
            rel: digest
            for rel, digest in written.get(repo, {}).items()
            if any(same_file(path, rel) for path in present)
        }
        if candidates:
            repo_path = os.path.join(workspace, repo)
            landed[repo] = landed_in_head(repo_path, candidates, git=git, record=record) | superseded_after_landing(
                repo_path, candidates, since, files=files, git=git, record=record, kept=kept
            )
    return landed


def commit_block_readings(
    owed: dict[str, list[str]], stale: dict[str, list[str]], landed: dict[str, set[str]], unjudged: list[str]
) -> list[str]:
    described = []
    if owed:
        described.append(OWED_READING + READING_REPOS.join(reading_pairs(owed)))
    if stale:
        described.append(STALE_READING + READING_REPOS.join(reading_pairs(stale)))
    if any(landed.values()):
        described.append(LANDED_READING + READING_REPOS.join(reading_pairs(landed)))
    if unjudged:
        described.append(UNJUDGED_READING + READING_PATHS.join(unjudged))
    return described


OWED_READING = "owed:"
STALE_READING = "stale:"
LANDED_READING = "landed:"
UNJUDGED_READING = "commitblock:unjudged="
READING_REPOS = ";"
READING_PATHS = ","


def reading_pairs(paths: Mapping[str, Iterable[str]]) -> list[str]:
    return [
        KEY_VALUE.format(repo, READING_PATHS.join(sorted(listed))) for repo, listed in sorted(paths.items()) if listed
    ]


def streak_state(v: types.SimpleNamespace, stop_hook_active: bool) -> dict[str, Any]:
    refused = refused_store(v)
    state_path = os.path.join(v.state_root, v.safe_id + session_home.JSON_SUFFIX)
    after = session.saved_work_mark(read_stop_state(state_path, refused=refused).get(WORK_MARK))
    found = held_records.work_since(v.transcript, after, counted=v.adapters)
    since_block, work_since = work_since_saved_mark(work_since_block(v.facts), after, found)
    kept = after if found is None else found.mark
    return {
        WORK_MARK_KEY: None if kept is None else kept.saved(),
        SINCE_BLOCK: since_block,
        WORK_SINCE: work_since,
        OWED_EJECT: eject_owed(state_path, work_since, v.operator_marker, refused=refused),
        SWITCHED: token_switch(
            refused_stop_state(state_path, stop_hook_active, refused=refused),
            v.facts[ASSISTANT_TEXT],
            since_block,
            v.shown,
            v.refused_pending,
        ),
    }


def work_since_saved_mark(
    counted: tuple[int | None, int], after: session.WorkMark | None, found: session.WorkSince | None
) -> tuple[int | None, int]:
    since_block, work_since = counted
    if found is None or after is None or not found.count:
        return since_block, work_since
    moved = found.count
    return (moved if since_block == NO_COUNT else since_block), (moved if work_since == NO_COUNT else work_since)


def save_refused_asks(v: types.SimpleNamespace) -> None:
    if (
        v.signal in (BLOCKER_SIGNAL, QUESTION_SIGNAL)
        and v.shown
        and not v.unparked
        and not v.unparked_ask
        and not v.relayed
    ):
        delivered = v.pending + [
            ask for ask in v.shown if not any(same_question(ask, earlier) for earlier in v.pending)
        ]
        refused = refused_store(v)
        save_pending_asks(v.state_root, v.safe_id, v.operator_marker, delivered, was_refused=True, refused=refused)


def refused_counts(
    v: types.SimpleNamespace, state: dict[str, Any], stop_hook_active: bool, answer_stop: bool
) -> tuple[int, int, int, int]:
    blocks, idle_before = block_counts(state) if stop_hook_active else (NO_COUNT, NO_COUNT)
    if answer_stop:
        return blocks, NO_COUNT, refusal_streak(state, v.operator_marker), NO_COUNT
    remedied = stop_hook_active and (
        followed_wording_remedy(state.get(STATE_TAG)) or added_missing_token(state, v.stop_made)
    )
    same_operator = state.get(STREAKMARKER) == v.operator_marker
    counted = stop_hook_active and v.since_block == NO_COUNT and not remedied and same_operator
    idle = idle_before + ONE_REFUSAL if counted else ONE_REFUSAL
    streak = refusal_streak(state, v.operator_marker) + (ONE_REFUSAL if v.work_since == NO_COUNT else NO_COUNT)
    return blocks, idle, streak, idle_run(state, v.operator_marker, v.since_block)


def refused_verdict(
    v: types.SimpleNamespace,
    stop_hook_active: bool,
    max_blocks: int,
    unsaved: str | None,
    answer_stop: bool = False,
) -> tuple[str, str]:
    refused = refused_store(v)
    state_file = os.path.join(v.state_root, v.safe_id + session_home.JSON_SUFFIX)
    state = read_stop_state(state_file, refused=refused)
    blocks, idle, streak, run = refused_counts(v, state, stop_hook_active, answer_stop)
    reason, tag = refusal_reason(v, unsaved)
    fact = refusal_fact(v.stop_made, v.open_items)
    if resends_refused_fact(v.state_root, v.safe_id, v.stop_made, fact, refused=refused):
        reason, tag = same_refusal_reason(v.stop_made, v.open_items, reason), prefixed(SAME_REFUSAL_TAG, tag)
    save_refused_fact(v.state_root, v.safe_id, v.stop_made, fact, refused=refused)
    reason, tag = repeated_stop(reason, tag, idle, v.switched, v.owed_eject)
    tag = budget_tag(tag, blocks, max_blocks)
    refused.files.write_text(
        state_file,
        json.dumps(refused_state(v, blocks, tag, idle, streak, run), separators=json_fields.COMPACT_SEPARATORS),
    )
    logged = functools.partial(
        write_decision, v.state_root, v.safe_id, files=refused.files, now=refused.clock(), record=refused.record
    )
    ending = turn_ending(tag, idle, streak, run)
    if ending is not None:
        logged(ending.signal + SINCE_OPERATOR + str(ending.since))
        write_facts(v.state_root, v.safe_id, ending.signal, v.facts, v.transcript, refused=refused)
        return ending.signal, ending.reason
    signal = block_signal(tag, blocks + ONE_COUNTED)
    logged(logged_block_signal(tag, blocks + ONE_COUNTED))
    write_facts(v.state_root, v.safe_id, signal, v.facts, v.transcript, refused=refused)
    return signal, reason


REPEATED_IDLE = 2


def repeated_stop(
    reason: str, tag: str | None, idle: int, switched: object, owed_eject: object
) -> tuple[str, str | None]:
    if idle >= REPEATED_IDLE and not switched and not owed_eject:
        return refused(REPEAT_REFUSED_OPENING) + reason, prefixed(REPEAT_REFUSED_TAG, tag)
    return reason, tag


def budget_tag(tag: str | None, blocks: int, max_blocks: int) -> str | None:
    return prefixed(PAST_BUDGET_TAG, tag) if blocks >= max_blocks else tag


def refused_state(
    v: types.SimpleNamespace, blocks: int, tag: str | None, idle: int, streak: int, run: int
) -> dict[str, Any]:
    return {
        BLOCKS: blocks + ONE_REFUSAL,
        STATE_TAG: tag,
        STATE_IDLE: idle,
        STREAK: streak,
        STREAKMARKER: v.operator_marker,
        STATE_KIND: v.stop_made,
        EJECTED: idle >= FILLER_STREAK_LIMIT or run >= IDLE_RUN_LIMIT or bool(v.owed_eject),
        EJECTMARKER: v.operator_marker,
        IDLE_RUN: run,
        WORK_MARK: v.work_mark,
    }


class Ending(NamedTuple):
    signal: str
    reason: str
    since: int


def turn_ending(tag: str | None, idle: int, streak: int, run: int) -> Ending | None:
    if idle_run_ended(run, idle):
        return Ending(prefixed(IDLE_RUN_TAG, tag), refused(IDLE_RUN_REASON, count=run), run)
    if idle >= FILLER_STREAK_LIMIT:
        named = tag.rstrip(TAG_END) if tag else None
        reason = ENDED_HEAD + said(FILLER_STREAK_REASON, count=idle, streak=streak, tag=named or NO_STOP_TAG)
        return Ending(prefixed(FILLER_STREAK_TAG, tag), reason, streak)
    return None


def read_stop_state(state_file: str, *, refused: Refused) -> dict[str, Any]:
    if not refused.files.is_file(state_file):
        return {}
    try:
        return stored_mapping(refused.files.read_text(state_file))
    except (OSError, ValueError) as hook_error:
        refused.record(hook_error)
        return {}


def block_counts(state: dict[str, Any]) -> tuple[int, int]:
    try:
        return int(state.get(BLOCKS, NO_COUNT)), int(state.get(STATE_IDLE, NO_COUNT))
    except TypeError, ValueError:
        return NO_COUNT, NO_COUNT


IDLE_RUN = "idleRun"
IDLE_RUN_LIMIT = 6
NO_COUNT = 0
ONE_REFUSAL = 1
NO_EXPIRY = 0.0
IDLE_RUN_TAG = EJECT_PREFIX + "idle-run:"
IDLE_RUN_REASON = messages.Message(
    "stop_check.IDLE_RUN_REASON",
    "ended the turn: {count} refused stops in a row with no working tool call between them, whatever reopened them "
    "and however they were worded. Another stop changes nothing the hook reads, so the turn ends here instead of "
    "running on until the operator interrupts it. What it waits on is in the last stop; the operator's next "
    "message starts the next turn. {bugged_option} {hook_helps}",
)


def idle_run_ended(run: int, idle: int) -> bool:
    return run >= IDLE_RUN_LIMIT and idle < FILLER_STREAK_LIMIT


def idle_run(state: dict[str, Any], operator_marker: str | None, since_block: int | None) -> int:
    if state.get(STREAKMARKER) != operator_marker or since_block != NO_COUNT:
        return ONE_REFUSAL
    try:
        return int(state.get(IDLE_RUN, NO_COUNT) or NO_COUNT) + ONE_REFUSAL
    except TypeError, ValueError:
        return ONE_REFUSAL


def refusal_streak(state: dict[str, Any], operator_marker: str | None) -> int:
    if state.get(STREAKMARKER) != operator_marker:
        return NO_COUNT
    try:
        return int(state.get(STREAK, NO_COUNT) or NO_COUNT)
    except TypeError, ValueError:
        return NO_COUNT


OTHER_VETO = messages.Message("stop_check.OTHER_VETO", "another veto refused it")
BUGGED_REFUSAL_TAG = "bugged:"


def refusal_reason(
    v: types.SimpleNamespace,
    unsaved: str | None,
    *,
    generic: Callable[[types.SimpleNamespace], tuple[str, str | None]] | None = None,
) -> tuple[str, str | None]:
    judge = generic or generic_refusal
    if unsaved:
        return refused(PENDING_UNSAVED_REASON, path=unsaved), PENDING_UNSAVED_TAG
    refusals = every_refusal(v)
    if refusals:
        kind = stop_kind(v.facts[ASSISTANT_TEXT])
        if kind is not None and kind + TAG_END in (QUEUED_TOKEN, WAITING_TOKEN):
            token_tag, token_reason = judge(v)
            if token_reason:
                refusals = [*refusals, (token_tag, token_reason)]
        listed = listed_refusals(refusals)
        if listed:
            return listed
    if bugged_claims(v.facts[ASSISTANT_TEXT]):
        problem = bugged_problem(
            v.facts[ASSISTANT_TEXT],
            v.transcript,
            v.state_root,
            v.session_id,
            v.hook_workspace or v.workspace,
            bugged=v.adapters,
        )
        return refused(BUGGED_REASON, problem=problem or said(OTHER_VETO)), BUGGED_REFUSAL_TAG
    return judge(v)


def generic_refusal(v: types.SimpleNamespace) -> tuple[str, str | None]:
    text = v.facts[ASSISTANT_TEXT]
    items = v.decision.items or v.adapters
    next_item, expired, held = workable_item_or_holds(v.transcript, items=items)
    action = next_item_action(next_item, v.transcript, expired, items=items, ask_open=v.ask_open) if next_item else None
    rejected = unaccepted_wait_claim(
        text,
        v.facts[MESSAGED],
        v.transcript,
        v.temp_root,
        v.hook_workspace,
        v.facts[MESSAGED_TO],
        v.slot_directory,
        v.worktrees,
        queues=v.decision.queues or v.adapters,
        waits=v.decision.waits or v.adapters,
        peer_waits=v.decision.peer_waits or v.adapters,
    )
    if rejected:
        rejected_token, _ = rejected
        v.facts[WAIT_FACT] = wait_readings(
            v.transcript,
            v.temp_root,
            v.slot_directory,
            peer_gate=rejected_token == QUEUED_TOKEN,
            readings=v.decision.readings or v.adapters,
        )
    return generic_reason(text, action, rejected, held)


ASK_OPEN = "ask_open"
SAFE_ID = "safe_id"


def operator_ask_open(transcript: handle.Session, state_root: str, safe_id: str, *, adapters: Adapters) -> bool:
    try:
        found = last_operator_record(transcript, adapters=adapters)
        if found is None:
            return True
        return ask_open_since(found.start, answer_owed.stopped_before(state_root, safe_id, adapters.files))
    except Exception as hook_error:
        adapters.record(hook_error)
        return True


def ask_open_since(operator_offset: session.TranscriptMark, previous_stop: session.TranscriptMark | None) -> bool:
    return previous_stop is None or previous_stop < operator_offset


def generic_reason(
    text: str | None, action: str | None, rejected: tuple[str, str] | None, held: list[str]
) -> tuple[str, str | None]:
    reason = refused(UNEARNED_REASON) if action is None else refused(UNEARNED_REASON, action=action)
    if rejected:
        token, why = rejected
        note = said(WAIT_CLAIM_NOTE, token=token, why=why).rstrip(plain_words.FULL_STOP)
        head = UNEARNED_REASON_HEAD.rstrip(plain_words.FULL_STOP)
        return reason.replace(head, note, ONE_REPLACEMENT), wait_claim_tag(why)
    if held and action is None:
        reason = refused(UNEARNED_REASON, action=said(PENDING_WAIT_ACTION, ids=LIST_JOIN.join(held)))
    missed = near_miss_note(text)
    if not missed:
        return reason, None
    head = UNEARNED_REASON_HEAD.rstrip(plain_words.FULL_STOP) + NOTE_LEAD + missed + plain_words.FULL_STOP
    return reason.replace(UNEARNED_REASON_HEAD, head, ONE_REPLACEMENT), None


DECIDE_PHASES = (
    decision_inputs,
    early_verdict,
    stop_shape,
    wait_state,
    ask_state,
    closure_state,
    remembered_writes,
    landing_obligations,
    question_state,
    message_state,
    commit_block_state,
    streak_state,
    save_refused_asks,
    refused_verdict,
    refusal_reason,
    generic_refusal,
)


def envelope(
    signal: str | None,
    reason: str | None,
    end_turn: bool = False,
    text: str | None = None,
    reason_file: str | None = None,
    deferred: bool = False,
    workable: str | None = None,
) -> str | None:
    if signal and signal.startswith(EJECT_PREFIX):
        return json.dumps({CONTINUE: False, claude_code_protocol.STOP_REASON: reason}, separators=(",", ":"))
    if reason and deferred and routine_refusal(signal, reason):
        notice = unearned_text(reason, text, reason_file) + " " + said(DEFERRED_TO_GOAL)
        return json.dumps({claude_code_protocol.SYSTEM_MESSAGE: notice}, separators=(",", ":"))
    if reason and routine_refusal(signal, reason):
        return json.dumps(
            {
                claude_code_protocol.HOOK_SPECIFIC_OUTPUT: {
                    claude_code_protocol.HOOK_EVENT_NAME_OUTPUT: claude_code_protocol.STOP_EVENT,
                    claude_code_protocol.ADDITIONAL_CONTEXT: "\n".join(
                        part for part in (unearned_text(reason, text, reason_file), workable) if part
                    ),
                }
            },
            separators=(",", ":"),
        )
    if reason:
        return json.dumps(
            {claude_code_protocol.DECISION: claude_code_protocol.DECISION_BLOCK, REASON: reason}, separators=(",", ":")
        )
    if end_turn and signal is not None:
        return json.dumps(
            {
                CONTINUE: False,
                claude_code_protocol.STOP_REASON: earned_text(text, signal) + ENDED_JOIN + goal_held_reason(signal),
            },
            separators=(",", ":"),
        )
    if signal and signal.startswith(ALLOW_PREFIX):
        return json.dumps({claude_code_protocol.SYSTEM_MESSAGE: earned_text(text, signal)}, separators=(",", ":"))
    return None


STOP_BOILERPLATE = (STOP_RULES_POINTER, TOKEN_MENU, HOOK_HELPS, BUGGED_OPTION, RULES_CARD)
RE_BLANK_RUN = deferred_pattern.deferred(r"\n\s*\n+")


NO_STOP_TOKEN = "no stop token"
CLAIMED_TRAILING_MARKS = "*_` "
FULL_REASON_LEAD = "Full reason: "
EARNED_LINE = "{mark} ({claimed})"
UNEARNED_LINE = "{head} {mark} ({claimed}): {body}"
ENDED_JOIN = ". "
HEADING_COLON = ":"
ELLIPSIS = "..."


def claimed_stop(text: str | None) -> str:
    found = RE_TOKEN_AT_START.search(text) if text is not None else None
    if found:
        return found.group(TOKEN_GROUP)
    lines = [line.strip().rstrip(CLAIMED_TRAILING_MARKS) for line in text.splitlines() if line.strip()] if text else []
    last = next(reversed(lines), None)
    return parking_lot_fields.QUESTION if last and last.endswith(stop_tokens.QUESTION_MARK) else NO_STOP_TOKEN


def earned_text(text: str | None, signal: str | None) -> str:
    claimed = claimed_stop(text)
    if claimed == NO_STOP_TOKEN and signal:
        _, found, kind = signal.partition(SIGNAL_KIND_SEPARATOR)
        claimed = (kind if found else signal) or claimed
    return EARNED_LINE.format(mark=EARNED_MARK, claimed=claimed)


def unearned_text(reason: str, text: str | None, reason_file: str | None = None) -> str:
    body = reason
    for repeated in (said(boilerplate) for boilerplate in STOP_BOILERPLATE):
        body = body.replace(repeated, "")
    body = RE_BLANK_RUN.sub(text_lines.LINE_END, body).strip()
    if body.startswith(hook_marks.STOP_HOOK_MARK):
        body = body[len(hook_marks.STOP_HOOK_MARK) :].strip()
    if reason_file:
        shown = listed_first_sentences(body)
        parts = (shown, next_step_text(body, shown), FULL_REASON_LEAD + reason_file)
        body = plain_words.SPACE.join(part for part in parts if part is not None)
    return UNEARNED_LINE.format(
        head=hook_marks.STOP_HOOK_MARK, mark=UNEARNED_MARK, claimed=claimed_stop(text), body=body
    )


def next_step_text(body: str, shown: str) -> str | None:
    from harness.hooks import work_product_closure

    leads = (
        said(NEXT_ITEM_LEAD),
        opening(ASKED_ITEM_ACTION),
        opening(EXPIRED_WAIT_ACTION),
        work_product_closure.WRITE_THIS_LINE,
    )
    found = re.search("(?:" + "|".join(re.escape(lead) for lead in leads) + r")[^\n]*", body)
    if not found or found.group().strip() in shown:
        return None
    return found.group().strip()


def listed_first_sentences(body: str) -> str:
    items = RE_LISTED_REFUSAL.findall(body) if RE_LISTED_HEADER.match(body) else []
    if len(items) <= ONE_COUNTED:
        return first_sentence(body)
    lines = [first_sentence(body)]
    lines += [LISTED_ITEM.format(number=number, item=first_sentence(item)) for number, item in items]
    return text_lines.LINE_END.join(lines)


def first_sentence(body: str) -> str:
    line = plain_words.before(body, text_lines.LINE_END).strip()
    end = RE_SENTENCE_END.search(line)
    if end:
        line = line[: end.start() + ONE_CHARACTER]
    line = line.rstrip(HEADING_COLON).rstrip()
    if len(line) > REASON_LINE_CHARS:
        line = line[: REASON_LINE_CHARS - len(ELLIPSIS)].rstrip() + ELLIPSIS
    return line if line.endswith((plain_words.FULL_STOP, ELLIPSIS)) else line + plain_words.FULL_STOP


EARNED_MARK = "\U0001f7e2 EARNED"
UNEARNED_MARK = "\U0001f534 UNEARNED"
REFUSAL_FILE_SUFFIX = ".refusal.txt"
REFUSAL_HISTORY_SUFFIX = ".refusal-history.txt"
REASON_LINE_CHARS = 160
RE_SENTENCE_END = deferred_pattern.deferred(r"[.!?](?=\s)")
EVERY_REFUSAL_REASON = messages.Message(
    "stop_check.EVERY_REFUSAL_REASON",
    "{count} checks refuse this stop. Work every one before the next stop, since each is a separate refusal:\n{items}",
)
RE_LISTED_REFUSAL = deferred_pattern.deferred(r"^(\d+)\. (.+)$", re.MULTILINE)
RE_LISTED_HEADER = deferred_pattern.deferred(r"\d+ checks refuse this stop\. ")


HISTORY_ENTRY_MARK = "--- "


def save_full_reason(
    state_root: str | None, session_id: str, reason: str, text: str | None, *, refused: Refused
) -> str | None:
    if not state_root:
        return None
    path = os.path.join(state_root, session_id + REFUSAL_FILE_SUFFIX)
    body = unearned_text(reason, text)
    try:
        refused.files.write_text(path, body + text_lines.LINE_END + said(HOOK_HELPS) + text_lines.LINE_END)
        refused.files.append_text(
            os.path.join(state_root, session_id + REFUSAL_HISTORY_SUFFIX),
            HISTORY_ENTRY_MARK + refused.clock().isoformat() + text_lines.LINE_END + body + text_lines.LINE_END,
        )
    except OSError:
        return None
    return path


GOAL_HELD_STOP_REASON = messages.Message(
    "stop_check.GOAL_HELD_STOP_REASON",
    "the turn ended on an earned stop ({signal}) while /goal is not met, because {clause}. {rule}",
)
GOAL_FEEDBACK_RULE = messages.Message(
    "stop_check.GOAL_FEEDBACK_RULE",
    "This stop was judged on the work the session declared. When goal feedback beside this line names unfinished work "
    "that waits on no gate, landing or answer, declare that work and start it in the next turn. When everything it "
    "names waits, act on whatever started the turn and end it on the same stop.",
)
ENDED_HEAD = "Stop hook: "
GOAL_HELD_CLAUSES = {
    BLOCKER_SIGNAL: "what is left of it waits on the operator's answer",
    QUESTION_SIGNAL: "what is left of it waits on the operator's answer",
    QUEUED_GATE_SIGNAL: "what is left of it waits on a gate another session runs or the gate slot it holds",
    QUEUED_PEER_SIGNAL: "what is left of it waits on a peer session's unlanded change",
    OWN_GATE_SIGNAL: "what is left of it waits on a run this session started, which must finish first",
    QUIET_WAKE_SIGNAL: "what is left of it waits on the operator's answer to an ask already made",
    MASTER_IDLE_SIGNAL: "the master's next cycle starts from its wake task",
    BUGGED_SIGNAL: "a reviewing session agreed this hook refused every honest stop",
    WORK_COMPLETE_SIGNAL: "the operator said the goal is finished",
    GRANT_SIGNAL: "the operator granted the stop and the reply names the wait it ends on",
}
REFUSAL_CLAUSE = messages.Message(
    "stop_check.REFUSAL_CLAUSE",
    "the stop declines the request, so it waits on nothing",
)


def goal_held_reason(signal: str) -> str:
    clause = said(REFUSAL_CLAUSE) if refused_signal(signal) else GOAL_HELD_CLAUSES[signal]
    return ENDED_HEAD + said(
        GOAL_HELD_STOP_REASON, signal=signal[len(ALLOW_PREFIX) :], clause=clause, rule=said(GOAL_FEEDBACK_RULE)
    )


class GoalEnds(NamedTuple):
    cadence_module: Callable[[], Any]
    active_goal_command: Callable[[handle.Session, str, str], str | None]
    goal_set_time: Callable[[handle.Session], Any]
    said_since: Callable[..., list[str]]
    record: ErrorRecorder


GOAL_END_CHECKS = ("cadence_module", "said_since")


def process_goal_ends(adapters: Adapters) -> GoalEnds:
    pins = goal_pin.process_pins(adapters)
    return GoalEnds(
        **live_checks(GOAL_END_CHECKS, adapters),
        active_goal_command=functools.partial(active_goal_command, pins=pins),
        goal_set_time=functools.partial(goal_pin.goal_set_time, pins=pins),
        record=adapters.record,
    )


def names_a_wait(text: str | None) -> bool:
    if not text:
        return False
    return any(pattern.search(text) for pattern in (RE_QUEUED_LINE, RE_WAITING_LINE))


def ends_over_goal(
    signal: str | None,
    transcript: handle.Session,
    state_root: str,
    session_id: str | None,
    text: str | None = None,
    *,
    ends: GoalEnds | Adapters,
) -> bool:
    retired = signal == WORK_COMPLETE_SIGNAL
    if signal not in GOAL_HELD_CLAUSES and not refused_signal(signal):
        return False
    if signal == GRANT_SIGNAL and not names_a_wait(text):
        return False
    try:
        reads = built(ends, process_goal_ends)
        goal = reads.active_goal_command(transcript, state_root, session.safe_id(transcript, session_id))
        if not goal:
            return False
        return not retired or goal_retired_by_operator(text, transcript, goal, ends=reads)
    except Exception as hook_error:
        hook_errors.record_through(ends, hook_error)
        return False


GOAL_RETIRE_WORDS = frozenset({FINISHED, COMPLETE, COMPLETED, "done", "retired", "over"})
GOAL_RETIRE_CONTRACTIONS = ("isn't",)
GOAL_RETIRE_NEGATIONS = frozenset({"not", "no", "never", "isnt", "yet", "almost", "nearly", *GOAL_RETIRE_CONTRACTIONS})
GOAL_RETIRE_MIN_WORDS = 4


def goal_retired_by_operator(
    text: str | None, transcript: handle.Session, goal: str, *, ends: GoalEnds | Adapters
) -> bool:
    reads = built(ends, process_goal_ends)
    cadence = reads.cadence_module()
    if cadence is None or not text:
        return False
    since = reads.goal_set_time(transcript)
    spoken = functools.cache(functools.partial(reads.said_since, transcript, since))
    goal_words = plain_words.SPACE + plain_words.normalised_words(goal) + plain_words.SPACE
    return any(
        cadence.operator_approved(quote, spoken)
        for payload in RE_DONE_LINE.findall(text)
        for quote in RE_QUOTE_SPAN.findall(payload)
        if retiring_quote(quote, goal_words)
    )


def retiring_quote(quote: str, goal_words: str) -> bool:
    words = plain_words.normalised_words(quote).split()
    if (
        len(words) < GOAL_RETIRE_MIN_WORDS
        or plain_words.SPACE + plain_words.SPACE.join(words) + plain_words.SPACE in goal_words
    ):
        return False
    stems = {plain_words.before(word, plain_words.APOSTROPHE) for word in words}
    return GOAL_WORD in stems and bool(GOAL_RETIRE_WORDS & stems) and not GOAL_RETIRE_NEGATIONS & set(words)


def sweep_cleared_goal(
    session_id: str | None,
    transcript: handle.Session,
    *,
    adapters: Adapters,
    sweep: Callable[..., object] | None = None,
) -> None:
    try:
        if sweep is None:
            from harness.hooks import goal_clear

            sweep = goal_clear.sweep
        sweep(session_id, transcript, adapters)
    except Exception as hook_error:
        adapters.record(hook_error)


DEFAULT_MAX_BLOCKS = 100
STOP_ARGUMENT_VALUES = {
    cli_paths.TRANSCRIPT_FLAG: "transcript",
    STATE_DIRECTORY: "state_directory",
    MAX_BLOCKS: "max_blocks",
    LOAD_STARTED: "load_started",
}
STOP_ARGUMENT_TYPES = {MAX_BLOCKS: int, LOAD_STARTED: float}
STOP_ARGUMENT_USAGE = (
    f"usage: stop_check.py [{cli_paths.TRANSCRIPT_FLAG} PATH] [{STATE_DIRECTORY} DIR] [{MAX_BLOCKS} N] "
    f"[{LOAD_STARTED} PERF_COUNTER] [{SKIP_STDIN}]"
)


INLINE_VALUE = "="


class StopUsageError(ValueError): ...


def stop_arguments(argv: Sequence[str]) -> types.SimpleNamespace:
    args = types.SimpleNamespace(
        transcript=None,
        state_directory=None,
        max_blocks=DEFAULT_MAX_BLOCKS,
        load_started=None,
        skip_stdin=False,
    )
    remaining = collections.deque(argv)
    while remaining:
        flag, _, inline = remaining.popleft().partition(INLINE_VALUE)
        if flag == SKIP_STDIN and not inline:
            args.skip_stdin = True
            continue
        if flag not in STOP_ARGUMENT_VALUES or not (inline or remaining):
            raise StopUsageError(flag)
        value = inline or remaining.popleft()
        if flag in STOP_ARGUMENT_TYPES:
            try:
                value = STOP_ARGUMENT_TYPES[flag](value)
            except ValueError as error:
                raise StopUsageError(flag) from error
        setattr(args, STOP_ARGUMENT_VALUES[flag], value)
    return args


ERROR_JOIN = ": "
ERROR_WIDTH = 200


def error_summary(error: BaseException) -> str:
    return type(error).__name__ + ERROR_JOIN + str(error)[:ERROR_WIDTH]


DECIDE_CALLEES = stop_timings.callees(
    [decided.__code__] + [phase.__code__ for phase in DECIDE_PHASES] + [check.__code__ for _, check in ALLOW_SIGNALS],
    globals(),
    skip=(DECIDE, DECIDED),
)
TIMED_CHECKS = tuple(
    sorted(
        set(DECIDE_CALLEES)
        | set(
            stop_timings.callees(
                [globals()[name].__code__ for name in DECIDE_CALLEES], globals(), skip=(DECIDE, DECIDED)
            )
        )
    )
)
stop_timings.wrap(globals(), TIMED_CHECKS)


USAGE_EXIT = 2


SWEEP_SPAN = "sweep"
LOAD_CADENCE_SPAN = "load_cadence"
ANSWERING_SPAN = "answering"
MARK_STOPPED_SPAN = "mark_stopped"
FACTS_ROW_SPAN = "facts_row"
NOTE_WAIT_SPAN = "note_wait"
READ_AHEAD_SPAN = "read_ahead"
KEEP_READ_SPAN = "keep_read"


class StopEntry(NamedTuple):
    read_stdin: Callable[[], bytes]
    judge: Callable[[dict[str, Any], handle.Session, str, int], str | None]
    fail: Callable[[BaseException, dict[str, Any] | None, handle.Session, str | None], str | None]
    live_root: Callable[[], str]
    sweep: Callable[[str | None, handle.Session], None]
    loaded: Callable[[float], None]


def run(argv: Sequence[str], entry: StopEntry) -> tuple[int, str | None, str | None]:
    stop_timings.reset()
    try:
        args = stop_arguments(argv)
    except StopUsageError:
        return USAGE_EXIT, None, STOP_ARGUMENT_USAGE + text_lines.LINE_END
    if args.load_started is not None:
        entry.loaded(args.load_started)
    state_root = None
    payload = None
    transcript = handle.named(args.transcript)
    try:
        given = (
            {}
            if args.skip_stdin
            else stop_payload(entry.read_stdin().decode(text_lines.UTF8, errors=text_lines.REPLACE))
        )
        carried, payload = handle.split(given)
        transcript = transcript or carried
        state_root = args.state_directory or entry.live_root()
        with session.one_read():
            if not args.state_directory:
                session_id = payload.get(claude_code_protocol.SESSION_ID)
                stop_timings.spanned(SWEEP_SPAN, lambda: entry.sweep(session_id, transcript))
            judged = entry.judge(payload, transcript, state_root, args.max_blocks)
        return ALLOW_STOP, judged, None
    except Exception as exc:
        return ALLOW_STOP, entry.fail(exc, payload, transcript, state_root), None


def stop_payload(raw: str) -> dict[str, Any]:
    payload = json.loads(raw) if raw else None
    return payload if isinstance(payload, dict) else {}


def live_state_root(adapters: Adapters) -> str:
    from harness.shared import claude_temp

    return claude_temp.stop_hook_state_root_of(adapters)


def judged_stop(
    payload: dict[str, Any],
    transcript: handle.Session,
    state_root: str,
    max_blocks: int,
    *,
    load_cadence: Callable[[], types.ModuleType | None] | None = None,
    decision: Decision | None = None,
    stop: Judging | Adapters,
) -> str | None:
    stop = built(stop, process_judging)
    cadence = stop_timings.spanned(LOAD_CADENCE_SPAN, load_cadence or stop.load_cadence)
    if cadence is not None:
        cadence.begin_decision()
    stopping_id = session.safe_id(transcript, payload.get(claude_code_protocol.SESSION_ID))
    final = [ERROR_SIGNAL]
    try:
        with decision_statuses(stop.statuses), checkouts_read_ahead(stop, state_root, stopping_id):
            text = payload.get(claude_code_protocol.LAST_ASSISTANT_MESSAGE)
            asked = (transcript, state_root, stopping_id, text)
            answered = stop_timings.timed(ANSWERING_SPAN, stop.answering)(*asked)
            token_answer = stop_timings.timed(ANSWERING_SPAN, stop.answering_token)(*asked)
            stop_timings.timed(MARK_STOPPED_SPAN, stop.mark_stopped)(state_root, stopping_id, transcript)
            DEFERRED_FACTS.clear()
            DEFERRED_FACTS[DEFER_FACTS] = True
            return stop.envelope(
                payload,
                transcript,
                state_root,
                max_blocks,
                answered,
                final,
                load_cadence=load_cadence,
                decision=decision,
                deciding=stop.decide,
                token_answer=token_answer,
            )
    finally:
        settled = (stopping_id, next(iter(final)))
        stop_timings.settled(*settled)
        stop_timings.timed(FACTS_ROW_SPAN, stop.facts_row)(state_root, *settled, payload, transcript)
        stop_timings.timed(NOTE_WAIT_SPAN, stop.note_wait)(*settled, payload, transcript)


class DecisionStatuses(Protocol):
    def begin_decision(self) -> None: ...

    def end_decision(self) -> None: ...


class Judging(NamedTuple):
    load_cadence: Callable[[], types.ModuleType | None]
    statuses: DecisionStatuses
    read_ahead: Callable[[str, str], None]
    keep_read: Callable[[str, str], None]
    answering: Callable[[handle.Session, str, str, Any], bool]
    answering_token: Callable[[handle.Session, str, str, Any], bool]
    mark_stopped: Callable[[str, str, handle.Session], None]
    envelope: Callable[..., str | None]
    facts_row: Callable[[str, str, str, dict[str, Any], handle.Session], None]
    note_wait: Callable[[str, str, dict[str, Any], handle.Session], None]
    decide: Callable[..., Verdict]


def process_judging(adapters: Adapters) -> Judging:
    from harness.hooks import parking_lot_commits

    return Judging(
        load_cadence=functools.partial(cadence_module, adapters=adapters),
        statuses=parking_lot_commits.gate_status_module(),
        read_ahead=functools.partial(read_kept_checkouts, adapters=adapters),
        keep_read=functools.partial(keep_read_checkouts, adapters=adapters),
        answering=functools.partial(answered_ask, adapters=adapters),
        answering_token=functools.partial(answered_token, adapters=adapters),
        mark_stopped=functools.partial(answer_owed.mark_stopped, owed=adapters),
        envelope=functools.partial(stop_envelope, adapters=adapters),
        facts_row=functools.partial(stop_facts_row, adapters=adapters),
        note_wait=functools.partial(note_stop_wait, waits=adapters),
        decide=functools.partial(decide, adapters=adapters),
    )


class StopWaits(NamedTuple):
    reachable_peers: Callable[[handle.Session], list[dict[str, Any]]]
    note: Callable[[str, list[str]], None]
    record: ErrorRecorder


def process_stop_waits(adapters: Adapters) -> StopWaits:
    def note(waiter: str, peers: list[str]) -> None:
        from harness.hooks import card_owed

        card_owed.note_stop(waiter, peers, adapters)

    return StopWaits(
        reachable_peers=live_check(reachable_peers, adapters),
        note=note,
        record=adapters.record,
    )


def waited_peers(text: str | None, peers: Callable[[], list[dict[str, Any]]]) -> list[str]:
    claims = queued_claims(text)
    if not claims:
        return []
    named = text_lines.LINE_END.join(claims)
    return [peer for peer in registered_ids(peers()) if names_session_id(named, peer)]


def note_stop_wait(
    stopping_id: str,
    signal: str,
    payload: dict[str, Any],
    transcript: handle.Session,
    *,
    waits: StopWaits | Adapters,
) -> None:
    if not signal.startswith((ALLOW_PREFIX, EJECT_PREFIX)):
        return
    try:
        reads = built(waits, process_stop_waits)
        peers = functools.partial(reads.reachable_peers, transcript)
        reads.note(stopping_id, waited_peers(supplied_text(payload), peers))
    except Exception as hook_error:
        hook_errors.record_through(waits, hook_error)


@contextlib.contextmanager
def decision_statuses(statuses: DecisionStatuses) -> Iterator[None]:
    statuses.begin_decision()
    try:
        yield
    finally:
        statuses.end_decision()


@contextlib.contextmanager
def checkouts_read_ahead(stop: Judging, state_root: str, session_id: str) -> Iterator[None]:
    stop_timings.timed(READ_AHEAD_SPAN, stop.read_ahead)(state_root, session_id)
    try:
        yield
    finally:
        stop_timings.timed(KEEP_READ_SPAN, stop.keep_read)(state_root, session_id)


READ_CHECKOUTS_SUFFIX = ".checkouts.json"


def read_checkouts_path(state_root: str, session_id: str) -> str:
    return os.path.join(state_root, session_id + READ_CHECKOUTS_SUFFIX)


def read_kept_checkouts(state_root: str, session_id: str, *, adapters: Adapters) -> None:
    from harness.hooks import work_product_closure

    try:
        kept = json.loads(adapters.files.read_text(read_checkouts_path(state_root, session_id)))
    except OSError, ValueError:
        return
    if isinstance(kept, list):
        work_product_closure.plan_ahead(map(str, kept), closure=adapters)


def keep_read_checkouts(state_root: str, session_id: str, *, adapters: Adapters) -> None:
    checkout_status.finish_ahead()
    read = checkout_status.read_checkouts()
    if not read:
        return
    try:
        adapters.files.make_dirs(state_root)
        adapters.files.write_text(read_checkouts_path(state_root, session_id), json.dumps(read))
    except OSError as hook_error:
        adapters.record(hook_error)


DEFERRED_FACTS: dict[str, Any] = {}
DEFER_FACTS = "defer"
FACTS_ROW = "row"
ANSWER_CHECKPOINT_SIGNAL = "continue:answer-checkpoint"
ANSWER_DELIVERED_NOTE = messages.Message(
    "stop_check.ANSWER_DELIVERED_NOTE",
    "Your answer to the operator reached them before this hook ran, so do not write it again: this refusal is "
    "about how the turn ends, and an answer alone ends nothing while the goal is open.",
)


def stop_facts_row(
    state_root: str,
    session_id: str,
    signal: str,
    payload: dict[str, Any],
    transcript: handle.Session,
    *,
    adapters: Adapters,
    refused: Refused | None = None,
) -> None:
    refusals = refused or process_refused(adapters)
    facts = refusals.deferred.get(FACTS_ROW)
    refusals.deferred.clear()
    if facts is None:
        facts = read_facts(transcript, files=adapters.files, lines=adapters, held=adapters, record=adapters.record)
        supplied = supplied_text(payload)
        if supplied:
            facts[ASSISTANT_TEXT] = supplied
    write_facts(state_root, session_id, signal, facts, transcript, refused=refusals)


def refusal_listing(
    transcript: handle.Session, state_root: str, session_id: str, lists_work: bool, answered: bool, *, output: Output
) -> tuple[str | None, str | None]:
    workable = output.workable(transcript, session_id) if lists_work else []
    if not workable:
        return None, said(ANSWER_DELIVERED_NOTE) if answered else None
    work = output.work_mark(transcript)
    marker = output.operator_marker(transcript)
    if workable_now.repeats(state_root, session_id, workable, work, marker, files=output.files):
        reason = hook_marks.STOP_HOOK_MARK + plain_words.SPACE + rendered(workable_now.repeat_reason(workable))
        return envelope(WORKABLE_REPEAT_SIGNAL, reason), None
    workable_now.remember(state_root, session_id, workable, work, marker, files=output.files)
    return None, rendered(workable_now.listing(workable))


def stop_envelope(
    payload: dict[str, Any],
    transcript: handle.Session,
    state_root: str,
    max_blocks: int,
    answered: bool,
    final: list[str],
    *,
    load_cadence: Callable[[], types.ModuleType | None] | None = None,
    decision: Decision | None = None,
    deciding: Callable[..., Verdict],
    adapters: Adapters,
    token_answer: bool = False,
    report: Callable[[handle.Session, str, str | None], str | None] | None = None,
) -> str | None:
    decided = deciding(
        payload, transcript, state_root, max_blocks, answer_stop=answered, load_cadence=load_cadence, decision=decision
    )
    signal, reason = vetoed(
        decided,
        payload.get(claude_code_protocol.LAST_ASSISTANT_MESSAGE),
        token_answer,
        functools.partial(
            report or functools.partial(report_owed, adapters=adapters),
            transcript,
            state_root,
            payload.get(claude_code_protocol.SESSION_ID),
        ),
        asked=functools.partial(newest_operator_text, transcript, adapters=adapters),
    )
    final[:] = [signal]
    session_id = session.safe_id(transcript, payload.get(claude_code_protocol.SESSION_ID))
    return stop_output(payload, transcript, state_root, signal, reason, session_id, answered, final, output=adapters)


def log_settled(state_root: str, session_id: str, signal: str, refused: Refused) -> None:
    write_decision(state_root, session_id, signal, files=refused.files, now=refused.clock(), record=refused.record)


def stop_output(
    payload: dict[str, Any],
    transcript: handle.Session,
    state_root: str,
    signal: str,
    reason: str | None,
    session_id: str,
    answered: bool,
    final: list[str],
    *,
    output: Output | Adapters,
) -> str | None:
    out = built(output, process_output)
    text = payload.get(claude_code_protocol.LAST_ASSISTANT_MESSAGE)
    routine = routine_refusal(signal, reason)
    yields = goal_yields_on(signal, reason, functools.partial(out.goal_yields, payload, transcript, state_root))
    deferred = yields is not None
    if checkpoint_owed(answered, routine, deferred):
        workable = out.workable(transcript, session_id)
        checkpoint = answer_checkpoint(workable)
        if checkpoint:
            workable_now.remember(
                state_root,
                session_id,
                workable,
                out.work_mark(transcript),
                out.operator_marker(transcript),
                files=out.files,
            )
            final[:] = [ANSWER_CHECKPOINT_SIGNAL]
            log_settled(state_root, session_id, ANSWER_CHECKPOINT_SIGNAL, out.refused)
            return checkpoint
    ended, listing = refusal_listing(
        transcript,
        state_root,
        session_id,
        routine and yields != GOAL_MET_SIGNAL_PREFIX,
        answered and routine,
        output=out,
    )
    if ended is not None:
        final[:] = [WORKABLE_REPEAT_SIGNAL]
        log_settled(state_root, session_id, WORKABLE_REPEAT_SIGNAL, out.refused)
        return ended
    if listing is not None and reason is not None:
        reason = text_lines.LINE_END.join((reason, listing))
    reason_file = (
        save_full_reason(state_root, session_id, reason, text, refused=out.refused)
        if routine and reason is not None
        else None
    )
    if yields is not None and reason is not None:
        yielded = yields + signal.removeprefix(BLOCK_SIGNAL_PREFIX)
        final[:] = [yielded]
        log_settled(state_root, session_id, yielded, out.refused)
        defer_refusal(
            state_root,
            session_id,
            out.operator_marker(transcript),
            deferred_notice(reason, text),
            out.files,
            out.refused.record,
        )
    return envelope(
        signal,
        reason,
        not reason and out.ends(signal, transcript, state_root, payload.get(claude_code_protocol.SESSION_ID), text),
        text,
        reason_file,
        deferred,
        listing,
    )


WORKABLE_REPEAT_SIGNAL = "eject:workable-repeat"
GOAL_MET_SIGNAL_PREFIX = "yield:goal-met:"
GOAL_JUDGING_SIGNAL_PREFIX = "yield:goal-judging:"


def answered_ask(
    transcript: handle.Session, state_root: str, safe_id: str, text: str | None, *, adapters: Adapters
) -> bool:
    try:
        return answer_owed.answering_stop(transcript, state_root, safe_id, text, adapters)
    except Exception as hook_error:
        adapters.record(hook_error)
        return False


def answered_token(
    transcript: handle.Session, state_root: str, safe_id: str, text: str | None, *, adapters: Adapters
) -> bool:
    try:
        return answer_owed.token_beside_answer(transcript, state_root, safe_id, text, adapters)
    except Exception as hook_error:
        adapters.record(hook_error)
        return False


ANSWER_TOKEN_SIGNAL = "block:answer-token"
ANSWER_TOKEN_REASON = messages.Message(
    "stop_check.ANSWER_TOKEN_REASON",
    "this reply answers the operator's question and also carries a stop token. The answer is the turn's text and "
    "ends nothing, so a token beside it ends the turn the answer owed a continuation of. Your answer already "
    "reached the operator: do not write it again. Take the next step of the work with a tool call; a stop token "
    "belongs on a later reply that answers nothing.\n{rules_pointer}",
)
WAIT_PROMISE_SIGNAL = "block:wait-promise"
WAIT_PROMISE_REASON = messages.Message(
    "stop_check.WAIT_PROMISE_REASON",
    "this QUEUED:/WAITING: stop also promises more work ({promise!r}), which a turn ending here never does, so the "
    "promise is false. Do that work now with a tool call, or drop the promise; a plan that waits on the same thing "
    "(once, when, after, as soon as, until, if) is no promise.\n{rules_pointer}",
)
WAIT_UNDONE_SIGNAL = "block:wait-undone"
WAIT_UNDONE_REASON = messages.Message(
    "stop_check.WAIT_UNDONE_REASON",
    "this QUEUED:/WAITING: stop also says work of yours is not done ({undone!r}), so the wait is not all that is "
    "left. Declare that work as an item and do it now with a tool call; leaving the sentence out hides the work and "
    "is the violation. Work that waits on something first says so in that sentence (once, when, after, as soon as, "
    "until, if).\n{rules_pointer}",
)
WAIT_TOKENS = (stop_tokens.QUEUED, stop_tokens.WAITING)
FUTURE_WORK_PHRASES = ("I'll", "I will", "I'm going to", "I am going to", "next I", "next, I")
UNDONE_WORK_PHRASES = (
    "I haven't",
    "I have not",
    "I also haven't",
    "I also have not",
    "I still haven't",
    "I still have not",
    "I still need to",
    "I still have to",
)
WAITS_FIRST_WORDS = ("once", "when", "after", "as soon as", "until", "if")
RE_FUTURE_WORK = phrase_pattern(FUTURE_WORK_PHRASES)
RE_UNDONE_WORK = phrase_pattern(UNDONE_WORK_PHRASES)
RE_WAITS_FIRST = deferred_pattern.deferred(
    r"\b(?:" + plain_words.alternation(WAITS_FIRST_WORDS) + r")\b", re.IGNORECASE
)
SENTENCE_MARKS = ".!?:"
RE_PROSE_SENTENCE = deferred_pattern.deferred(r"(?<=[" + re.escape(SENTENCE_MARKS) + r"])\s+|\n+")
AUDIT_REPORT_SIGNAL = "block:audit-report"
AUDIT_REPORT_REASON = messages.Message(
    "stop_check.AUDIT_REPORT_REASON",
    "the goal ({goal!r}) is a review or audit goal, which is met only by a published report with a verdict and "
    "evidence for every finding, and this session has published none since the goal was pinned. Write and publish "
    "that report (publish_files or publish_version, not the parking-lot page) before handing the work off.\n"
    "{rules_pointer}",
)
REPORT_OWED_SIGNALS = (QUEUED_GATE_SIGNAL, QUEUED_PEER_SIGNAL, OWN_GATE_SIGNAL, WORK_COMPLETE_SIGNAL)
RANGED_COUNT_SIGNAL = "block:ranged-count"
RANGED_COUNT_REASON = messages.Message(
    "stop_check.RANGED_COUNT_REASON",
    "the operator asked how many, and this reply answers with a range or an estimate ({found!r}). A count is one "
    "number measured from the records: measure it and state that one integer, or say it is unmeasured and name what "
    "would measure it. Never a range, never an estimate.\n{rules_pointer}",
)


def said_beside_wait(text: str | None, patterns: tuple[re.Pattern[str], ...]) -> str | None:
    if text is None or not any(stop_tokens.token_line(token).search(text) for token in WAIT_TOKENS):
        return None
    for sentence in RE_PROSE_SENTENCE.split(text):
        found = next((match for pattern in patterns if (match := pattern.search(sentence))), None)
        if found and not RE_WAITS_FIRST.search(sentence):
            return found.group()
    return None


def promise_beside_wait(text: str | None) -> str | None:
    return said_beside_wait(text, (RE_ANNOUNCE, RE_FUTURE_WORK))


def undone_beside_wait(text: str | None) -> str | None:
    return said_beside_wait(text, (RE_UNDONE_WORK,))


def vetoed(
    decided: Verdict,
    text: str | None,
    token_answer: bool,
    report: Callable[[], str | None],
    *,
    asked: Callable[[], str | None],
) -> Verdict:
    signal, reason = decided
    ending = bool(signal and signal.startswith(ALLOW_PREFIX) and signal not in OPERATOR_ENDINGS)
    found = ranged_answer(text, asked) if ending else None
    if found:
        return RANGED_COUNT_SIGNAL, refused(RANGED_COUNT_REASON, found=found)
    if token_answer and ending:
        return ANSWER_TOKEN_SIGNAL, refused(ANSWER_TOKEN_REASON)
    promise = promise_beside_wait(text) if ending else None
    if promise:
        return WAIT_PROMISE_SIGNAL, refused(WAIT_PROMISE_REASON, promise=promise)
    undone = undone_beside_wait(text) if ending else None
    if undone:
        return WAIT_UNDONE_SIGNAL, refused(WAIT_UNDONE_REASON, undone=undone)
    goal = report() if signal in REPORT_OWED_SIGNALS else None
    if goal:
        return AUDIT_REPORT_SIGNAL, refused(AUDIT_REPORT_REASON, goal=goal)
    return signal, reason


def ranged_answer(text: str | None, asked: Callable[[], str | None]) -> str | None:
    if not text or not any(pattern.search(text) for pattern in count_answers.RANGE_PATTERNS):
        return None
    return count_answers.ranged_count(asked(), text)


def newest_operator_text(transcript: handle.Session, *, adapters: Adapters) -> str | None:
    try:
        return last_operator_text(transcript, adapters=adapters)
    except Exception as hook_error:
        adapters.record(hook_error)
        return None


def report_owed(
    transcript: handle.Session, state_root: str, session_id: str | None, *, adapters: Adapters
) -> str | None:
    try:
        from harness.hooks import audit_report

        pins = goal_pin.process_pins(adapters)
        goal = active_goal_command(transcript, state_root, session.safe_id(transcript, session_id), pins=pins)
        if not transcript or not goal or not audit_report.audit_goal(goal):
            return None
        published = audit_report.published_report(
            transcript,
            goal,
            recorded_parking_url(session_id, adapters),
            reports=adapters,
        )
        return None if published else goal
    except Exception as hook_error:
        adapters.record(hook_error)
        return None


def answer_checkpoint(workable: Sequence[str]) -> str | None:
    if not workable:
        return None
    context = answer_owed.CHECKPOINT + text_lines.LINE_END + rendered(workable_now.listing(workable))
    return json.dumps(
        {
            claude_code_protocol.HOOK_SPECIFIC_OUTPUT: {
                claude_code_protocol.HOOK_EVENT_NAME_OUTPUT: claude_code_protocol.STOP_EVENT,
                claude_code_protocol.ADDITIONAL_CONTEXT: context,
            }
        },
        separators=(",", ":"),
    )


def workable_under_goal(transcript: handle.Session, session_id: str, *, adapters: Adapters) -> list[str]:
    try:
        return [*workable_now.workable(transcript, session_id, place=adapters)]
    except Exception as hook_error:
        adapters.record(hook_error)
        return []


def deferred_notice(reason: str, text: str | None) -> str:
    return unearned_text(reason, text)


def goal_yields_on(signal: str | None, reason: str | None, yields: Callable[[], str | None]) -> str | None:
    return yields() if routine_refusal(signal, reason) else None


def checkpoint_owed(answered: bool, routine: bool, deferred: bool) -> bool:
    return answered and routine and not deferred


def routine_refusal(signal: str | None, reason: str | None) -> bool:
    return bool(reason and signal and signal.startswith(BLOCK_SIGNAL_PREFIX) and not signal.startswith(ERROR_SIGNAL))


def goal_is_judged(payload: Mapping[str, Any]) -> bool:
    tasks = payload.get(claude_code_protocol.BACKGROUND_TASKS)
    return isinstance(tasks, list) and not tasks


def goal_yield(
    payload: Mapping[str, Any],
    transcript: handle.Session,
    state_root: str,
    *,
    goal: Callable[[handle.Session, str, str], str | None],
    verdict: Callable[[handle.Session], bool | None],
    record: ErrorRecorder,
) -> str | None:
    try:
        safe_id = session.safe_id(transcript, payload.get(claude_code_protocol.SESSION_ID))
        judging = goal_is_judged(payload) and bool(goal(transcript, state_root, safe_id))
        met = verdict(transcript)
    except Exception as hook_error:
        record(hook_error)
        return None
    if met is None:
        return GOAL_JUDGING_SIGNAL_PREFIX if judging else None
    return GOAL_MET_SIGNAL_PREFIX if met else None


DEFERRED_REFUSAL_SUFFIX = ".deferred-refusal.json"
DEFERRED_TO_GOAL = messages.Message(
    "stop_check.DEFERRED_TO_GOAL",
    "/goal decides whether this stop ends the turn, so this refusal does not hold it; it comes back on your next "
    "tool result.",
)


def deferred_refusal_path(state_root: str, session_id: str) -> str:
    return os.path.join(state_root, session_id + DEFERRED_REFUSAL_SUFFIX)


DEFERRED_MARKER = "marker"
DEFERRED_NOTICE = "notice"


class DeferredFiles(Protocol):
    def write_text(self, path: str, text: str) -> None: ...

    def read_text(self, path: str) -> str: ...

    def remove(self, path: str) -> None: ...


def defer_refusal(
    state_root: str,
    session_id: str,
    operator_marker: str | None,
    notice: str,
    files: DeferredFiles,
    record: ErrorRecorder,
) -> None:
    kept = json.dumps({DEFERRED_MARKER: operator_marker, DEFERRED_NOTICE: notice})
    try:
        files.write_text(deferred_refusal_path(state_root, session_id), kept)
    except OSError as hook_error:
        record(hook_error)


def take_deferred_refusal(
    state_root: str, session_id: str, operator_marker: str | None, files: DeferredFiles
) -> str | None:
    path = deferred_refusal_path(state_root, session_id)
    try:
        kept = json.loads(files.read_text(path))
        files.remove(path)
    except OSError, ValueError:
        return None
    if not isinstance(kept, dict) or kept.get(DEFERRED_MARKER) != operator_marker:
        return None
    notice = kept.get(DEFERRED_NOTICE)
    return notice if isinstance(notice, str) and notice else None


class OutputFiles(workable_now.StateFiles, DeferredFiles, Protocol): ...


class Output(NamedTuple):
    files: OutputFiles
    workable: Callable[[handle.Session, str], Sequence[str]]
    work_mark: Callable[[handle.Session], workable_now.Work | None]
    operator_marker: Callable[[handle.Session], str | None]
    goal_yields: Callable[[Mapping[str, Any], handle.Session, str], str | None]
    ends: Callable[[str | None, handle.Session, str, str | None, str | None], bool]
    refused: Refused


def process_output(adapters: Adapters) -> Output:
    pins = goal_pin.process_pins(adapters)
    return Output(
        files=adapters.files,
        workable=functools.partial(workable_under_goal, adapters=adapters),
        work_mark=functools.partial(workable_now.work_mark, place=adapters),
        operator_marker=functools.partial(last_operator_marker, adapters=adapters),
        goal_yields=functools.partial(
            goal_yield,
            goal=functools.partial(active_goal_command, pins=pins),
            verdict=functools.partial(goal_pin.stop_verdict, pins=pins),
            record=adapters.record,
        ),
        ends=functools.partial(ends_over_goal, ends=adapters),
        refused=process_refused(adapters),
    )


ERROR_DECISION_PREFIX = "block:error:"


class Failure(NamedTuple):
    write_decision: Callable[[str, str, str], None]
    write_error: Callable[[str, str, BaseException], None]
    achieved: Callable[[handle.Session], bool]


def process_failure(adapters: Adapters) -> Failure:
    return Failure(
        functools.partial(write_decision, files=adapters.files, record=adapters.record),
        functools.partial(write_error, files=adapters.files, record=adapters.record),
        functools.partial(achieved_despite_error, achieved=adapters, record=adapters.record),
    )


def failed_stop(
    exc: BaseException,
    payload: dict[str, Any] | None,
    transcript: handle.Session,
    state_root: str | None,
    *,
    failure: Failure | Adapters,
) -> str | None:
    failure = built(failure, process_failure)
    given = payload.get(claude_code_protocol.SESSION_ID) if isinstance(payload, dict) else None
    session_id = session.safe_id(transcript, given)
    if state_root:
        failure.write_decision(state_root, session_id, ERROR_DECISION_PREFIX + type(exc).__name__)
        failure.write_error(state_root, session_id, exc)
    if failure.achieved(transcript):
        return envelope(
            GOAL_ACHIEVED_SIGNAL, None, text=(payload or {}).get(claude_code_protocol.LAST_ASSISTANT_MESSAGE)
        )
    return envelope(ERROR_SIGNAL, refused(FAILED_REASON, error=error_summary(exc)))
