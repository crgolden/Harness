import concurrent.futures
import functools
import json
from collections.abc import Callable, Mapping, Sequence
from contextlib import AbstractContextManager
from dataclasses import dataclass
from typing import Any, Protocol

from harness.hooks import tool_work, transcript_index
from harness.ports import ErrorRecorder
from harness.shared import (
    artifact_db_calls,
    claude_code_protocol,
    env_names,
    json_fields,
    messages,
    session_home,
    text_lines,
    utc_marks,
)

VERDICT_PARTS = 2
DECISION_PART = 0
NO_BUDGET = 0

ENDED_WITHOUT_A_VERDICT = messages.Message("invoke_hook_dispatcher.ENDED_WITHOUT_A_VERDICT", "ended without a verdict")
ENDED_WITHOUT_BEING_IMPORTED = messages.Message(
    "invoke_hook_dispatcher.ENDED_WITHOUT_BEING_IMPORTED", "ended without being imported"
)
ENDED_WITHOUT_RETURNING = messages.Message("invoke_hook_dispatcher.ENDED_WITHOUT_RETURNING", "ended without returning")
NOT_ATTEMPTED = messages.Message(
    "invoke_hook_dispatcher.NOT_ATTEMPTED", "was not imported, since the import before it ended the loader"
)
NOT_A_VERDICT = messages.Message("invoke_hook_dispatcher.NOT_A_VERDICT", "returned {outcome}, which is not a verdict")
STDIN_NOT_JSON = messages.Message("invoke_hook_dispatcher.STDIN_NOT_JSON", "stdin was not a JSON object")
FAILURE_LINE = messages.Message("invoke_hook_dispatcher.FAILURE_LINE", "{name}: {failure}")
UNJUDGED_CALL = messages.Message(
    "invoke_hook_dispatcher.UNJUDGED_CALL",
    "The call no check could judge, which the NEEDED: line names: {tool} {target}",
)
CALL_TARGET_KEYS = (claude_code_protocol.COMMAND, claude_code_protocol.FILE_PATH)

IMPORT = "import:"
GATE = "gate:"
REMINDER = "reminder"
REASON_JOIN = "\n\n"
SHORT_SESSION = 8

QUARANTINE_SPAN = "quarantine"
EJECT_SPAN = "eject"
SWEEP_SPAN = "sweep"
CACHE_SWEEP_SPAN = "cache sweep"
CALL_LOG_SPAN = "artifact call log"
CALL_LOG_FILL_SPAN = "artifact call log fill"
CALL_STAMP_SPAN = "artifact call stamp"
BACKFILL_SPAN = "transcript index backfill"

EVENT_FIELD = "event"
TOOL_FIELD = "tool"
SESSION_FIELD = "session"
HALT = "halt"

GOAL_CLEAR = "harness.hooks.goal_clear"
CACHE_SWEEP = "harness.hooks.cache_sweep"
ARTIFACT_CALL_LOG = "harness.hooks.artifact_call_log"
TRANSCRIPT_FOLD = "harness.hooks.transcript_fold"
INVOKE_PAGE_READ_REMINDER = "harness.hooks.invoke_page_read_reminder"
INVOKE_DEFERRED_REFUSAL_REMINDER = "harness.hooks.invoke_deferred_refusal_reminder"
INVOKE_COMMENT_REMINDER = "harness.hooks.invoke_comment_reminder"
INVOKE_DEFERRAL_GATE = "harness.hooks.deferral_check"
INVOKE_ANSWER_OWED_GATE = "harness.hooks.answer_owed"
INVOKE_REJECTION_HOLD_GATE = "harness.hooks.rejection_hold"
INVOKE_COMMAND_WRITES = "harness.hooks.invoke_command_writes"
INVOKE_CARD_OWED_GATE = "harness.hooks.card_owed_check"
INVOKE_GATE_TURN_REMINDER = "harness.hooks.gate_turn"
INVOKE_WRITE_RECORD = "harness.hooks.invoke_write_record"
INVOKE_CARD_PUBLISH_RECORD = "harness.hooks.invoke_card_publish_record"
INVOKE_SESSION_NAME_GATE = "harness.hooks.session_name_check"
INVOKE_PUSH_GATE = "harness.hooks.push_check"
INVOKE_PROTECTED_PATH_GATE = "harness.hooks.protected_path_check"
INVOKE_SHORT_PATH_GATE = "harness.hooks.short_path_check"
INVOKE_ARTIFACT_GATE = "harness.hooks.artifact_check"
INVOKE_READ_SCOPE_GATE = "harness.hooks.read_scope_check"
INVOKE_AGENTS_DOC_GATE = "harness.hooks.agents_doc_check"
INVOKE_MAIN_CHECKOUT_GATE = "harness.hooks.main_checkout_check"
INVOKE_GOAL_GATE = "harness.hooks.goal_check"
SESSION_QUARANTINE = "harness.hooks.session_quarantine"
INVOKE_DOC_PROSE_REMINDER = "harness.hooks.invoke_doc_prose_reminder"
INVOKE_DOC_STATE_GATE = "harness.hooks.doc_state_check"
INVOKE_GATE_CADENCE_GATE = "harness.hooks.gate_cadence_check"
INVOKE_SHELL_GATE = "harness.hooks.shell_command_rules"
INVOKE_PEER_MESSAGE_GATE = "harness.hooks.peer_message_check"
MONITOR = "Monitor"
CONTINUE = "continue"
FAILED = "failed"
CWD = "cwd"
ADDITIONAL_CONTEXT = "additionalContext"
ARTIFACT_TOOLS = (claude_code_protocol.ARTIFACT, claude_code_protocol.ARTIFACT_DATA)

type Payload = dict[str, Any]
type Verdict = tuple[str, messages.Text | None]
type Importer = Callable[[str], Any]
type Outcome = tuple[str, Any, str | None]


class Clock(Protocol):
    def now(self) -> float: ...

    def add(self, name: str, milliseconds: float, note: str | None = None) -> None: ...

    def span(self, name: str) -> AbstractContextManager[object]: ...

    def total(self) -> float: ...

    def slowest(self) -> tuple[str, float] | None: ...


@dataclass(frozen=True)
class Dispatch:
    importer: Importer
    record: ErrorRecorder
    environ: Mapping[str, str]
    clock: Clock
    root: str
    checkout: str
    files: Any
    adapters: Any
    catalog: Callable[[], Mapping[str, object]]


@dataclass(frozen=True)
class Call:
    payload: Payload
    environ: Mapping[str, str]
    files: Any
    adapters: Any


type Adapter = Callable[[Any, Call], Any]
type Gates = tuple[tuple[str, tuple[str, ...] | None, Adapter], ...]

DENY = "deny"
ASK = "ask"
ALLOW = "allow"
DEFER = "defer"
PRECEDENCE = (DENY, ASK, ALLOW)
DECISIONS = (*PRECEDENCE, DEFER)
REASONLESS = (ALLOW, DEFER)
NOT_IN_SCOPE: Verdict = (DEFER, None)

FAILURE_DETAIL_LIMIT = 1200

ALL_TOOLS = None
SHELL_TOOLS = (claude_code_protocol.POWERSHELL, MONITOR)
EDIT_TOOLS = (claude_code_protocol.EDIT, claude_code_protocol.WRITE)

FAILURE_REASON = messages.Message(
    "invoke_hook_dispatcher.FAILURE_REASON",
    "Blocked: a hook check could not judge this call, and a check that cannot judge never lets a call through.\n\n"
    "{failures}\n\n"
    "The live hooks run from {here}, the Harness checkout on main ({checkout}). A fix is made on a branch in a "
    "separate worktree, verified with the dispatcher's tests/hooks/test_hook_dispatcher_*.py rows and the check's own "
    "tests, and goes live only once it lands and that checkout is pulled. Do not work around it, and do not retry: ",
)
FAILURE_TAIL = messages.Fixed(
    "invoke_hook_dispatcher.FAILURE_TAIL",
    "end the turn with a NEEDED: line naming the failing check, because only the operator can repair it.",
)

POST_FAILURE_MESSAGE = messages.Message(
    "invoke_hook_dispatcher.POST_FAILURE_MESSAGE",
    "A PostToolUse reminder could not run, so this edit was not checked by it:\n{failures}",
)

UNKNOWN_EVENT_MESSAGE = messages.Message(
    "invoke_hook_dispatcher.UNKNOWN_EVENT_MESSAGE",
    "The hook dispatcher was invoked for {event!r}, which it does not handle. It is registered for "
    "PreToolUse and PostToolUse only; check the hooks block in ~/.claude/settings.json.",
)


LAUNCHER_BUDGET = 800
LAUNCHER = (
    r"""import os,runpy,sys
p=os.path.join(os.environ.get('CLAUDE_PROJECT_DIR',''),os.environ.get('HARNESS_ROOT') or '?','harness',"""
    r"""'launch_dispatcher.py')
try:runpy.run_path(p,run_name='__main__')
except OSError:
 import json
 try:j=json.loads(sys.stdin.read())
 except ValueError:j={}
 j=j if isinstance(j,dict) else {}
 if j.get('hook_event_name')=='PreToolUse' and j.get('tool_name') not in('SendMessage','ListAgents','ToolSearch'):"""
    r"""sys.stdout.write('{"hookSpecificOutput":{"hookEventName":"PreToolUse","permissionDecision":"deny","""
    r""""permissionDecisionReason":"Blocked: no Harness hook launcher under HARNESS_ROOT. End the turn with a """
    r"""NEEDED: line asking the operator to set it or pull the Harness checkout on main."}}')
"""
)


def failure_detail() -> str:
    import traceback

    return traceback.format_exc().strip()[-FAILURE_DETAIL_LIMIT:]


def tool_input(payload: Payload) -> dict[str, Any]:
    value = payload.get(claude_code_protocol.TOOL_INPUT)
    return value if isinstance(value, dict) else {}


def text_or_none(value: object) -> str | None:
    return value if isinstance(value, str) else None


def peer_gate(module: Any, call: Call) -> Any:
    return module.decide(
        call.payload.get(claude_code_protocol.TRANSCRIPT_PATH),
        call.payload.get(claude_code_protocol.TOOL_NAME),
        tool_input=tool_input(call.payload),
        session_id=text_or_none(call.payload.get(claude_code_protocol.SESSION_ID)),
        agent_id=text_or_none(call.payload.get(claude_code_protocol.AGENT_ID)),
        peers=call.adapters,
    )


def shell_gate(module: Any, call: Call) -> tuple[Any, Any]:
    decision, reason, _ = module.evaluate(
        text_or_none(tool_input(call.payload).get(claude_code_protocol.COMMAND)),
        text_or_none(call.payload.get(claude_code_protocol.SESSION_ID)),
        call.environ.get(env_names.USERPROFILE),
        shell=call.adapters,
        mode=text_or_none(call.payload.get(claude_code_protocol.PERMISSION_MODE)),
    )
    return decision, reason


def cadence_gate(module: Any, call: Call) -> Any:
    return module.timed_decide(
        text_or_none(tool_input(call.payload).get(claude_code_protocol.COMMAND)),
        call.payload.get(claude_code_protocol.TRANSCRIPT_PATH),
        call.payload.get(claude_code_protocol.TOOL_USE_ID),
        tool_name=call.payload.get(claude_code_protocol.TOOL_NAME),
        tool_input=tool_input(call.payload),
        cadence=module.process_cadence(call.adapters),
    )


def agents_doc_gate(module: Any, call: Call) -> Any:
    file_path = text_or_none(tool_input(call.payload).get(claude_code_protocol.FILE_PATH))
    if file_path is None:
        return NOT_IN_SCOPE
    return module.evaluate(
        file_path, call.payload.get(CWD), call.payload.get(claude_code_protocol.TRANSCRIPT_PATH), check=call.adapters
    )


def doc_state_gate(module: Any, call: Call) -> Any:
    inputs = tool_input(call.payload)
    file_path = text_or_none(inputs.get(claude_code_protocol.FILE_PATH))
    new_text = text_or_none(inputs.get(claude_code_protocol.CONTENT))
    old_string = None
    if new_text is None:
        new_text = text_or_none(inputs.get(claude_code_protocol.NEW_STRING))
        old_string = inputs.get(claude_code_protocol.OLD_STRING)
    if file_path is None:
        return NOT_IN_SCOPE
    return module.evaluate(file_path, new_text, old_string, docs=call.adapters)


def comment_reminder(module: Any, call: Call) -> Any:
    return module.reminder(call.payload, files=call.files, environ=call.environ, record=call.adapters.record)


def doc_prose_reminder(module: Any, call: Call) -> Any:
    prose = module.process_prose(call.adapters)
    if not module.in_scope(call.payload, prose):
        return None
    return module.reminder(call.payload, module.load_lint(call.adapters.record), prose)


def page_read_reminder(module: Any, call: Call) -> Any:
    return module.after_tool(call.payload, notices=call.adapters)


def write_record(module: Any, call: Call) -> Any:
    module.record(call.payload, write=call.adapters)


def card_publish_record(module: Any, call: Call) -> Any:
    module.record(call.payload, cards=call.adapters)


def card_owed_gate(module: Any, call: Call) -> Any:
    found = module.evaluate(
        call.payload.get(claude_code_protocol.TOOL_NAME),
        tool_input(call.payload),
        call.payload.get(claude_code_protocol.SESSION_ID),
        call.payload.get(claude_code_protocol.TRANSCRIPT_PATH),
        turns=module.gate_turn.process_turns(call.adapters),
        owing=call.adapters,
    )
    return found or NOT_IN_SCOPE


def gate_turn_reminder(module: Any, call: Call) -> Any:
    return module.after_tool(call.payload, turns=call.adapters)


def deferred_refusal_reminder(module: Any, call: Call) -> Any:
    return module.after_tool(call.payload, deferred=call.adapters)


def command_writes_before(module: Any, call: Call) -> Any:
    return module.evaluate(call.payload, writes=call.adapters)


def command_writes_after(module: Any, call: Call) -> Any:
    return module.record_after(call.payload, writes=call.adapters)


def main_checkout_gate(module: Any, call: Call) -> Any:
    return module.evaluate(
        call.payload.get(claude_code_protocol.TOOL_NAME),
        tool_input(call.payload),
        files=call.files,
        environ=call.environ,
    )


def goal_gate(module: Any, call: Call) -> Any:
    return module.evaluate(
        call.payload.get(claude_code_protocol.TOOL_NAME),
        call.payload.get(claude_code_protocol.TRANSCRIPT_PATH),
        call.payload.get(claude_code_protocol.SESSION_ID),
        tool_input=tool_input(call.payload),
        goals=call.adapters,
    )


def read_scope_gate(module: Any, call: Call) -> Any:
    return module.evaluate(
        call.payload.get(claude_code_protocol.TOOL_NAME),
        tool_input(call.payload),
        call.payload.get(CWD),
        scope=call.adapters,
    )


def artifact_gate(module: Any, call: Call) -> Any:
    return module.evaluate(
        call.payload.get(claude_code_protocol.TOOL_NAME),
        tool_input(call.payload),
        session_id=call.payload.get(claude_code_protocol.SESSION_ID),
        transcript_path=call.payload.get(claude_code_protocol.TRANSCRIPT_PATH),
        page=call.adapters,
    )


def short_path_gate(module: Any, call: Call) -> Any:
    return module.evaluate(call.payload.get(claude_code_protocol.TOOL_NAME), tool_input(call.payload), files=call.files)


def protected_path_gate(module: Any, call: Call) -> Any:
    return module.evaluate(
        call.payload.get(claude_code_protocol.TOOL_NAME),
        tool_input(call.payload),
        call.environ,
        transcript_path=text_or_none(call.payload.get(claude_code_protocol.TRANSCRIPT_PATH)),
        files=call.files,
    )


def push_gate(module: Any, call: Call) -> Any:
    return module.evaluate(
        call.payload.get(claude_code_protocol.TOOL_NAME),
        tool_input(call.payload),
        text_or_none(call.payload.get(claude_code_protocol.TRANSCRIPT_PATH)),
        text_or_none(call.payload.get(claude_code_protocol.TOOL_USE_ID)),
        pushes=call.adapters,
    )


def session_name_gate(module: Any, call: Call) -> Any:
    return module.evaluate(
        call.payload.get(claude_code_protocol.TOOL_NAME),
        tool_input(call.payload),
        module.registry_in(call.environ),
        files=call.files,
        session_name=functools.partial(session_home.session_name_pattern_in, call.environ),
    )


def deferral_gate(module: Any, call: Call) -> Any:
    return module.evaluate(
        text_or_none(call.payload.get(claude_code_protocol.TRANSCRIPT_PATH)),
        text_or_none(call.payload.get(claude_code_protocol.SESSION_ID)),
        text_or_none(call.payload.get(claude_code_protocol.TOOL_USE_ID)),
        text_or_none(call.payload.get(claude_code_protocol.AGENT_ID)),
        adapters=call.adapters,
        fold=call.adapters,
    )


def answer_owed_gate(module: Any, call: Call) -> Any:
    return module.evaluate(
        text_or_none(call.payload.get(claude_code_protocol.TRANSCRIPT_PATH)),
        text_or_none(call.payload.get(claude_code_protocol.SESSION_ID)),
        text_or_none(call.payload.get(claude_code_protocol.TOOL_USE_ID)),
        owed=call.adapters,
    )


def rejection_hold_gate(module: Any, call: Call) -> Any:
    return module.evaluate(
        call.payload.get(claude_code_protocol.TOOL_NAME),
        tool_input(call.payload),
        text_or_none(call.payload.get(claude_code_protocol.TRANSCRIPT_PATH)),
        held=call.adapters,
    )


PRE_GATES: Gates = (
    (INVOKE_PEER_MESSAGE_GATE, ALL_TOOLS, peer_gate),
    (INVOKE_GOAL_GATE, ALL_TOOLS, goal_gate),
    (
        INVOKE_MAIN_CHECKOUT_GATE,
        (claude_code_protocol.EDIT, claude_code_protocol.WRITE, claude_code_protocol.NOTEBOOK_EDIT, *SHELL_TOOLS),
        main_checkout_gate,
    ),
    (INVOKE_SHELL_GATE, SHELL_TOOLS, shell_gate),
    (
        INVOKE_GATE_CADENCE_GATE,
        (
            *SHELL_TOOLS,
            claude_code_protocol.READ,
            claude_code_protocol.GREP,
            claude_code_protocol.GLOB,
            claude_code_protocol.TASK_STOP,
        ),
        cadence_gate,
    ),
    (INVOKE_AGENTS_DOC_GATE, EDIT_TOOLS, agents_doc_gate),
    (INVOKE_DOC_STATE_GATE, EDIT_TOOLS, doc_state_gate),
    (
        INVOKE_READ_SCOPE_GATE,
        (claude_code_protocol.READ, claude_code_protocol.GREP, claude_code_protocol.GLOB),
        read_scope_gate,
    ),
    (
        INVOKE_ARTIFACT_GATE,
        (
            claude_code_protocol.ARTIFACT_DATA,
            claude_code_protocol.ARTIFACT,
            claude_code_protocol.EDIT,
            claude_code_protocol.WRITE,
        ),
        artifact_gate,
    ),
    (
        INVOKE_SHORT_PATH_GATE,
        (
            claude_code_protocol.READ,
            claude_code_protocol.EDIT,
            claude_code_protocol.WRITE,
            claude_code_protocol.NOTEBOOK_EDIT,
            claude_code_protocol.GREP,
            claude_code_protocol.GLOB,
        ),
        short_path_gate,
    ),
    (
        INVOKE_PROTECTED_PATH_GATE,
        (claude_code_protocol.EDIT, claude_code_protocol.WRITE, claude_code_protocol.NOTEBOOK_EDIT),
        protected_path_gate,
    ),
    (INVOKE_PUSH_GATE, (claude_code_protocol.PUSH_NOTIFICATION,), push_gate),
    (
        INVOKE_SESSION_NAME_GATE,
        (
            claude_code_protocol.SEND_MESSAGE,
            claude_code_protocol.ARTIFACT_DATA,
            claude_code_protocol.PUSH_NOTIFICATION,
        ),
        session_name_gate,
    ),
    (INVOKE_DEFERRAL_GATE, ALL_TOOLS, deferral_gate),
    (INVOKE_ANSWER_OWED_GATE, ALL_TOOLS, answer_owed_gate),
    (INVOKE_REJECTION_HOLD_GATE, ALL_TOOLS, rejection_hold_gate),
    (INVOKE_COMMAND_WRITES, SHELL_TOOLS, command_writes_before),
    (INVOKE_CARD_OWED_GATE, ALL_TOOLS, card_owed_gate),
)

CATCHING_UP = messages.Message(
    "invoke_hook_dispatcher.CATCHING_UP",
    "Blocked: {gate} has not read the whole transcript yet ({kinds} still catching up, at most {budget} bytes a "
    "call), so it cannot judge this {tool} call. Reads run meanwhile and each call reads further; keep working, "
    "and this call is judged once that state reaches the end of the transcript.",
)
KIND_JOIN = ", "
READ_TOOLS = (claude_code_protocol.READ, claude_code_protocol.GREP, claude_code_protocol.GLOB)
WRITE_TOOLS = (claude_code_protocol.EDIT, claude_code_protocol.WRITE, claude_code_protocol.NOTEBOOK_EDIT)


@dataclass(frozen=True)
class Cold:
    name: str
    module: Any
    call: Call
    watch: transcript_index.Watch


type ColdRule = Callable[[Cold, Any], Any]


def catching_up(cold: Cold) -> Verdict:
    return DENY, messages.text(
        CATCHING_UP,
        gate=cold.name,
        kinds=KIND_JOIN.join(dict.fromkeys(cold.watch.behind)),
        budget=cold.watch.pool.budget,
        tool=cold.call.payload.get(claude_code_protocol.TOOL_NAME),
    )


def kept(_cold: Cold, outcome: Any) -> Any:
    return outcome


def held_unless_read(cold: Cold, outcome: Any) -> Any:
    tool = cold.call.payload.get(claude_code_protocol.TOOL_NAME)
    if tool in READ_TOOLS or tool in claude_code_protocol.REPLY_TOOLS:
        return outcome
    return outcome if is_verdict(outcome) and outcome[DECISION_PART] == DENY else catching_up(cold)


def reads_only(cold: Cold, _outcome: Any) -> Verdict:
    tool = cold.call.payload.get(claude_code_protocol.TOOL_NAME)
    return NOT_IN_SCOPE if tool in READ_TOOLS else catching_up(cold)


def writes_held(cold: Cold, _outcome: Any) -> Verdict:
    payload = cold.call.payload
    held = payload.get(claude_code_protocol.TOOL_NAME) in WRITE_TOOLS and cold.module.writes_into_a_card(
        tool_input(payload), payload.get(claude_code_protocol.SESSION_ID), owing=cold.call.adapters
    )
    return catching_up(cold) if held else NOT_IN_SCOPE


def binds_held(cold: Cold, _outcome: Any) -> Verdict:
    tool = cold.call.payload.get(claude_code_protocol.TOOL_NAME)
    binds = tool in ARTIFACT_TOOLS and tool_work.call_is_work(tool, tool_input(cold.call.payload))
    return catching_up(cold) if binds else NOT_IN_SCOPE


def full_gate_held(cold: Cold, _outcome: Any) -> Verdict:
    command = tool_input(cold.call.payload).get(claude_code_protocol.COMMAND)
    return catching_up(cold) if cold.module.is_full_gate_launch(command) else NOT_IN_SCOPE


COLD_RULES: dict[str, ColdRule] = {
    INVOKE_PEER_MESSAGE_GATE: held_unless_read,
    INVOKE_GOAL_GATE: reads_only,
    INVOKE_MAIN_CHECKOUT_GATE: kept,
    INVOKE_SHELL_GATE: kept,
    INVOKE_GATE_CADENCE_GATE: full_gate_held,
    INVOKE_AGENTS_DOC_GATE: kept,
    INVOKE_DOC_STATE_GATE: kept,
    INVOKE_READ_SCOPE_GATE: kept,
    INVOKE_ARTIFACT_GATE: binds_held,
    INVOKE_SHORT_PATH_GATE: kept,
    INVOKE_PROTECTED_PATH_GATE: kept,
    INVOKE_PUSH_GATE: held_unless_read,
    INVOKE_SESSION_NAME_GATE: kept,
    INVOKE_DEFERRAL_GATE: held_unless_read,
    INVOKE_ANSWER_OWED_GATE: held_unless_read,
    INVOKE_REJECTION_HOLD_GATE: held_unless_read,
    INVOKE_COMMAND_WRITES: kept,
    INVOKE_CARD_OWED_GATE: writes_held,
}

POST_REMINDERS: Gates = (
    (
        INVOKE_WRITE_RECORD,
        (claude_code_protocol.EDIT, claude_code_protocol.WRITE, claude_code_protocol.NOTEBOOK_EDIT),
        write_record,
    ),
    (
        INVOKE_CARD_PUBLISH_RECORD,
        (claude_code_protocol.ARTIFACT_DATA, claude_code_protocol.SEND_MESSAGE),
        card_publish_record,
    ),
    (INVOKE_COMMENT_REMINDER, EDIT_TOOLS, comment_reminder),
    (INVOKE_DOC_PROSE_REMINDER, EDIT_TOOLS, doc_prose_reminder),
    (INVOKE_PAGE_READ_REMINDER, ALL_TOOLS, page_read_reminder),
    (INVOKE_DEFERRED_REFUSAL_REMINDER, ALL_TOOLS, deferred_refusal_reminder),
    (INVOKE_COMMAND_WRITES, SHELL_TOOLS, command_writes_after),
    (INVOKE_GATE_TURN_REMINDER, ALL_TOOLS, gate_turn_reminder),
)


def applicable(gates: Gates, tool_name: object) -> list[tuple[str, Adapter]]:
    return [(name, adapter) for name, tools, adapter in gates if tools is ALL_TOOLS or tool_name in (tools or ())]


def is_verdict(outcome: object) -> bool:
    if not isinstance(outcome, tuple) or len(outcome) != VERDICT_PARTS or outcome[DECISION_PART] not in DECISIONS:
        return False
    decision, reason = outcome
    if reason is None:
        return decision in REASONLESS
    return isinstance(reason, messages.Text) and bool(reason.strip())


def is_reminder(outcome: object) -> bool:
    return outcome is None or isinstance(outcome, messages.Text)


def run(
    gates: Gates,
    payload: Payload,
    valid: Callable[[object], bool],
    dispatch: Dispatch,
    cold: Mapping[str, ColdRule] | None = None,
    pool: transcript_index.Pool | None = None,
) -> list[Outcome]:
    selected = applicable(gates, payload.get(claude_code_protocol.TOOL_NAME))
    call = Call(payload, dispatch.environ, dispatch.files, dispatch.adapters)
    shared = pool if pool is not None else transcript_index.Pool(transcript_index.HOOK_SCAN_BYTES)
    return GateRun(selected, call, valid, dispatch, cold or {}, shared).outcomes()


class GateRun:
    def __init__(
        self,
        selected: list[tuple[str, Adapter]],
        call: Call,
        valid: Callable[[object], bool],
        dispatch: Dispatch,
        cold: Mapping[str, ColdRule],
        pool: transcript_index.Pool,
    ) -> None:
        self.selected, self.call, self.valid, self.dispatch, self.cold = selected, call, valid, dispatch, cold
        self.pool = pool
        self.results: dict[str, tuple[Any, messages.Text | str | None]] = {}
        self.modules: dict[str, Any] = {}
        self.attempted: list[str] = []
        self.judges: dict[str, concurrent.futures.Future[None]] = {}

    def timed(self, name: str, began: float, note: str | None) -> None:
        clock = self.dispatch.clock
        clock.add(name, (clock.now() - began) * utc_marks.MILLISECONDS_PER_SECOND, note)

    def load(self) -> None:
        for name, _ in self.selected:
            self.attempted.append(name)
            began = self.dispatch.clock.now()
            try:
                self.modules[name] = self.dispatch.importer(name)
            except Exception as hook_error:
                self.dispatch.record(hook_error)
                self.results[name] = (None, failure_detail())
            self.timed(IMPORT + name, began, None if name in self.modules else FAILED)

    def judge(self, name: str, adapter: Adapter) -> None:
        clock_name = GATE + name
        began = self.dispatch.clock.now()
        try:
            with transcript_index.watched(pool=self.pool) as watch:
                outcome = adapter(self.modules[name], self.call)
            if watch.behind and name in self.cold:
                outcome = self.cold[name](Cold(name, self.modules[name], self.call, watch), outcome)
        except Exception as hook_error:
            self.dispatch.record(hook_error)
            self.results[name] = (None, failure_detail())
            self.timed(clock_name, began, FAILED)
            return
        if self.valid(outcome):
            self.results[name] = (outcome, None)
        else:
            self.results[name] = (None, messages.text(NOT_A_VERDICT, outcome=repr(outcome)[:FAILURE_DETAIL_LIMIT]))
        if is_verdict(outcome):
            self.timed(clock_name, began, outcome[DECISION_PART])
        else:
            self.timed(clock_name, began, REMINDER if self.valid(outcome) else FAILED)

    def unfinished(self, name: str) -> messages.Text:
        if name not in self.attempted:
            return messages.text(NOT_ATTEMPTED)
        if name not in self.judges:
            return ended(name, ENDED_WITHOUT_BEING_IMPORTED, self.dispatch.record)
        return ended(name, ENDED_WITHOUT_A_VERDICT, self.dispatch.record)

    def outcomes(self) -> list[Outcome]:
        with concurrent.futures.ThreadPoolExecutor(max_workers=SERIAL_WORKERS) as pool:
            pool.submit(self.load)
        loaded = [(name, adapter) for name, adapter in self.selected if name in self.modules]
        if loaded:
            with concurrent.futures.ThreadPoolExecutor(max_workers=len(loaded)) as pool:
                self.judges = {name: pool.submit(self.judge, name, adapter) for name, adapter in loaded}
        return [
            (name, *(self.results[name] if name in self.results else (None, self.unfinished(name))))
            for name, _ in self.selected
        ]


def ended(name: str, what: messages.Message, record: ErrorRecorder) -> messages.Text:
    record(RuntimeError(name + " " + what))
    return messages.text(what)


def guarded(call: Callable[[], Any], record: ErrorRecorder) -> tuple[Any, messages.Text | str | None]:
    outcome: dict[str, Any] = {}
    watch = transcript_index.current_watch()

    def work() -> None:
        try:
            with transcript_index.carried(watch):
                outcome[VALUE] = call()
        except Exception as hook_error:
            record(hook_error)
            outcome[FAILURE] = failure_detail()

    with concurrent.futures.ThreadPoolExecutor(max_workers=SERIAL_WORKERS) as pool:
        pool.submit(work)
    if VALUE in outcome:
        return outcome[VALUE], None
    return None, outcome.get(FAILURE) or ended(call.__name__, ENDED_WITHOUT_RETURNING, record)


VALUE = "value"
FAILURE = "failure"
SERIAL_WORKERS = 1


def describe(failures: Sequence[tuple[str, messages.Text | str | None]]) -> messages.Text:
    return messages.joined(
        REASON_JOIN, [messages.text(FAILURE_LINE, name=name, failure=failure) for name, failure in failures]
    )


def call_target(given: Mapping[str, Any]) -> str:
    for key in CALL_TARGET_KEYS:
        value = given.get(key)
        if isinstance(value, str):
            return value[:FAILURE_DETAIL_LIMIT]
    return json.dumps(given)[:FAILURE_DETAIL_LIMIT]


def unjudged_call(payload: Payload) -> messages.Text:
    tool = payload.get(claude_code_protocol.TOOL_NAME)
    return messages.text(UNJUDGED_CALL, tool=tool, target=call_target(tool_input(payload)))


def failure_reason(failures: messages.Text, dispatch: Dispatch) -> messages.Text:
    body = messages.text(FAILURE_REASON, failures=failures, here=dispatch.root, checkout=dispatch.checkout)
    return messages.concatenated(body, messages.text(FAILURE_TAIL))


GATE_HELPS = messages.Message(
    "invoke_hook_dispatcher.GATE_HELPS",
    "These checks are here to help you reach your goal: a denial names the step that gets you there, so"
    " take that step and the work goes on.",
)


def helped(reason: messages.Text | None) -> messages.Text:
    if reason is not None and messages.holds(reason, GATE_HELPS):
        return reason
    return messages.joined(REASON_JOIN, [part for part in (reason, messages.text(GATE_HELPS)) if part is not None])


def merge(verdicts: list[Verdict]) -> Verdict:
    for decision in PRECEDENCE:
        decided = [reason for current, reason in verdicts if current == decision]
        if not decided:
            continue
        reasons = [reason for reason in decided if reason is not None]
        return decision, messages.joined(REASON_JOIN, reasons) if reasons else None
    return NOT_IN_SCOPE


def pre_tool_use(payload: Payload, dispatch: Dispatch, pool: transcript_index.Pool | None = None) -> Verdict:
    results = run(PRE_GATES, payload, is_verdict, dispatch, COLD_RULES, pool)
    failures = [(name, failure) for name, _, failure in results if failure]
    verdicts = [outcome for _, outcome, failure in results if not failure]
    if failures and payload.get(claude_code_protocol.TOOL_NAME) not in claude_code_protocol.REPLY_TOOLS:
        denials = [reason for decision, reason in verdicts if decision == DENY and reason]
        unjudged = messages.joined(REASON_JOIN, [describe(failures), unjudged_call(payload)])
        return DENY, messages.joined(REASON_JOIN, [failure_reason(unjudged, dispatch), *denials])
    return merge(verdicts)


def post_tool_use(payload: Payload, dispatch: Dispatch, pool: transcript_index.Pool | None = None) -> dict[str, Any]:
    results = run(POST_REMINDERS, payload, is_reminder, dispatch, pool=pool)
    reminders = [outcome for _, outcome, failure in results if not failure and outcome]
    failures = [(name, failure) for name, _, failure in results if failure]
    output: dict[str, Any] = {}
    if failures:
        warning = messages.text(POST_FAILURE_MESSAGE, failures=describe(failures))
        output[claude_code_protocol.SYSTEM_MESSAGE] = messages.render(warning, dispatch.catalog())
        reminders.append(warning)
    if reminders:
        output[claude_code_protocol.HOOK_SPECIFIC_OUTPUT] = {
            claude_code_protocol.HOOK_EVENT_NAME_OUTPUT: claude_code_protocol.POST_TOOL_USE,
            ADDITIONAL_CONTEXT: messages.render(messages.joined(REASON_JOIN, reminders), dispatch.catalog()),
        }
    return output


def halt_output(payload: Payload, reason: messages.Text, catalog: Mapping[str, object]) -> dict[str, Any]:
    rendered = messages.render(reason, catalog)
    halt: dict[str, Any] = {CONTINUE: False, claude_code_protocol.STOP_REASON: rendered}
    if payload.get(claude_code_protocol.HOOK_EVENT_NAME) == claude_code_protocol.PRE_TOOL_USE:
        halt[claude_code_protocol.HOOK_SPECIFIC_OUTPUT] = decision_output(DENY, rendered)
    return halt


def decision_output(decision: str, reason: str | None) -> dict[str, Any]:
    output = {
        claude_code_protocol.HOOK_EVENT_NAME_OUTPUT: claude_code_protocol.PRE_TOOL_USE,
        claude_code_protocol.PERMISSION_DECISION: decision,
    }
    if reason is not None:
        output[claude_code_protocol.PERMISSION_DECISION_REASON] = reason
    return output


def quarantine_halt(payload: Payload, dispatch: Dispatch) -> dict[str, Any] | None:
    def session_quarantine() -> Any:
        module = dispatch.importer(SESSION_QUARANTINE)
        return module.halt_envelope(
            payload.get(claude_code_protocol.SESSION_ID),
            payload.get(claude_code_protocol.TRANSCRIPT_PATH),
            module.process_quarantine(dispatch.adapters),
        )

    halt, failure = guarded(session_quarantine, dispatch.record)
    if failure:
        crashed = [describe([(SESSION_QUARANTINE, failure)])]
        if payload.get(claude_code_protocol.HOOK_EVENT_NAME) == claude_code_protocol.PRE_TOOL_USE:
            crashed.append(unjudged_call(payload))
        reason = failure_reason(messages.joined(REASON_JOIN, crashed), dispatch)
        return halt_output(payload, reason, dispatch.catalog())
    return halt_output(payload, halt[claude_code_protocol.STOP_REASON], dispatch.catalog()) if halt else None


def eject_on_gate_change(payload: Payload, dispatch: Dispatch) -> dict[str, Any] | None:
    if payload.get(claude_code_protocol.HOOK_EVENT_NAME) != claude_code_protocol.PRE_TOOL_USE:
        return None

    def gate_change_quarantine() -> Any:
        why = dispatch.importer(INVOKE_MAIN_CHECKOUT_GATE).gate_change(
            payload.get(claude_code_protocol.TOOL_NAME),
            tool_input(payload),
            files=dispatch.files,
            environ=dispatch.environ,
        )
        if not why:
            return None
        evidence = json.dumps(
            {
                claude_code_protocol.TOOL_NAME: payload.get(claude_code_protocol.TOOL_NAME),
                claude_code_protocol.TOOL_INPUT: tool_input(payload),
            }
        )
        module = dispatch.importer(SESSION_QUARANTINE)
        return module.quarantine(
            payload.get(claude_code_protocol.SESSION_ID), why, evidence, module.process_quarantine(dispatch.adapters)
        )

    reason, _ = guarded(gate_change_quarantine, dispatch.record)
    return None if reason is None else halt_output(payload, reason, dispatch.catalog())


def sweep_cleared_goal(payload: Payload, dispatch: Dispatch) -> None:
    def goal_clear_sweep() -> None:
        dispatch.importer(GOAL_CLEAR).sweep(
            text_or_none(payload.get(claude_code_protocol.SESSION_ID)),
            payload.get(claude_code_protocol.TRANSCRIPT_PATH),
            dispatch.adapters,
        )

    guarded(goal_clear_sweep, dispatch.record)


def sweep_stale_caches(dispatch: Dispatch) -> None:
    guarded(lambda: dispatch.importer(CACHE_SWEEP).swept(dispatch.adapters), dispatch.record)


def respond(payload: Payload, dispatch: Dispatch) -> dict[str, Any] | None:
    clock = dispatch.clock
    payload = artifact_db_calls.translated_payload(payload)
    if payload.get(claude_code_protocol.HOOK_EVENT_NAME) == claude_code_protocol.POST_TOOL_BATCH:
        with clock.span(CALL_LOG_SPAN):
            record_artifact_calls(payload, dispatch)
        with clock.span(CALL_LOG_FILL_SPAN):
            fill_artifact_log(payload, dispatch)
        with clock.span(BACKFILL_SPAN):
            backfill_index(payload, dispatch)
        return None
    pool = transcript_index.Pool(transcript_index.HOOK_SCAN_BYTES)
    with clock.span(QUARANTINE_SPAN), transcript_index.watched(pool=pool) as watch:
        halted = quarantine_halt(payload, dispatch)
    if watch.behind:
        halted = None
    if halted is None:
        with clock.span(EJECT_SPAN), transcript_index.watched(pool=pool):
            halted = eject_on_gate_change(payload, dispatch)
    if halted is not None:
        return halted
    with clock.span(SWEEP_SPAN), transcript_index.watched(pool=pool):
        sweep_cleared_goal(payload, dispatch)
    with clock.span(CACHE_SWEEP_SPAN):
        sweep_stale_caches(dispatch)
    event = payload.get(claude_code_protocol.HOOK_EVENT_NAME)
    if event == claude_code_protocol.PRE_TOOL_USE:
        decision, reason = pre_tool_use(payload, dispatch, pool)
        if decision == DEFER:
            return None
        if decision == DENY:
            reason = helped(reason)
        rendered = None if reason is None else messages.render(reason, dispatch.catalog())
        return {claude_code_protocol.HOOK_SPECIFIC_OUTPUT: decision_output(decision, rendered)}
    if event == claude_code_protocol.POST_TOOL_USE:
        with clock.span(CALL_STAMP_SPAN):
            stamp_artifact_call(payload, dispatch)
        return post_tool_use(payload, dispatch, pool) or None
    unknown = messages.text(UNKNOWN_EVENT_MESSAGE, event=event)
    return {claude_code_protocol.SYSTEM_MESSAGE: messages.render(unknown, dispatch.catalog())}


HOOK_BUDGET_MILLISECONDS = 2000.0
UNTIMED_CHECK = "no timed check"
OVER_BUDGET = messages.Message(
    "invoke_hook_dispatcher.OVER_BUDGET",
    "Hook latency: this {event} call took {total:.0f} ms against its {budget:.0f} ms budget; "
    "the slowest check was {check} at {spent:.0f} ms (the hook-timings log holds every check's time).",
)


def budget_in(environ: Mapping[str, str]) -> float:
    try:
        value = float(environ.get(env_names.HARNESS_HOOK_BUDGET_MILLISECONDS, HOOK_BUDGET_MILLISECONDS))
    except ValueError:
        return HOOK_BUDGET_MILLISECONDS
    return value if value > NO_BUDGET else HOOK_BUDGET_MILLISECONDS


def with_budget(payload: Payload, output: dict[str, Any] | None, dispatch: Dispatch) -> dict[str, Any] | None:
    budget, total = budget_in(dispatch.environ), dispatch.clock.total()
    if total <= budget:
        return output
    check, spent = dispatch.clock.slowest() or (UNTIMED_CHECK, total)
    alarm = messages.render(
        messages.text(
            OVER_BUDGET,
            event=payload.get(claude_code_protocol.HOOK_EVENT_NAME),
            total=total,
            budget=budget,
            check=check,
            spent=spent,
        ),
        dispatch.catalog(),
    )
    shown = dict(output or {})
    held = shown.get(claude_code_protocol.SYSTEM_MESSAGE)
    shown[claude_code_protocol.SYSTEM_MESSAGE] = alarm if held is None else held + text_lines.LINE_END + alarm
    return shown


def stamp_artifact_call(payload: Payload, dispatch: Dispatch) -> None:
    if payload.get(claude_code_protocol.TOOL_NAME) not in ARTIFACT_TOOLS:
        return
    try:
        dispatch.importer(ARTIFACT_CALL_LOG).record_completion(payload, log=dispatch.adapters)
    except Exception as hook_error:
        dispatch.record(hook_error)


def record_artifact_calls(payload: Payload, dispatch: Dispatch) -> None:
    try:
        dispatch.importer(ARTIFACT_CALL_LOG).record_batch(payload, log=dispatch.adapters)
    except Exception as hook_error:
        dispatch.record(hook_error)


def fill_artifact_log(payload: Payload, dispatch: Dispatch) -> None:
    try:
        dispatch.importer(ARTIFACT_CALL_LOG).filled(payload, log=dispatch.adapters)
    except Exception as hook_error:
        dispatch.record(hook_error)


def backfill_index(payload: Payload, dispatch: Dispatch) -> None:
    try:
        dispatch.importer(TRANSCRIPT_FOLD).backfill(
            text_or_none(payload.get(claude_code_protocol.TRANSCRIPT_PATH)), folds=dispatch.adapters
        )
    except Exception as hook_error:
        dispatch.record(hook_error)


def parse_payload(raw: bytes) -> Payload | None:
    try:
        payload = json.loads(raw.decode(text_lines.UTF8, errors=text_lines.REPLACE))
    except ValueError:
        return None
    return payload if isinstance(payload, dict) else None


def unreadable_output(dispatch: Dispatch) -> dict[str, Any]:
    reason = failure_reason(messages.text(STDIN_NOT_JSON), dispatch)
    rendered = messages.render(reason, dispatch.catalog())
    return {claude_code_protocol.HOOK_SPECIFIC_OUTPUT: decision_output(DENY, rendered)}


def decision_of(output: dict[str, Any] | None) -> str:
    if output is None:
        return DEFER
    if output.get(CONTINUE) is False:
        return HALT
    decision = (output.get(claude_code_protocol.HOOK_SPECIFIC_OUTPUT) or {}).get(
        claude_code_protocol.PERMISSION_DECISION
    )
    return str(decision) if decision else claude_code_protocol.MESSAGE


def timing_fields(payload: Payload, output: dict[str, Any] | None) -> list[tuple[str, object]]:
    session = json_fields.text(payload, claude_code_protocol.SESSION_ID)
    return [
        (EVENT_FIELD, payload.get(claude_code_protocol.HOOK_EVENT_NAME)),
        (TOOL_FIELD, payload.get(claude_code_protocol.TOOL_NAME)),
        (SESSION_FIELD, session[:SHORT_SESSION] if session else None),
        (claude_code_protocol.DECISION, decision_of(output)),
    ]
