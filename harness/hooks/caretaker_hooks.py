from collections.abc import Callable, Mapping
from typing import Any

from harness.hooks import caretaker_state, parking_lot_fields
from harness.shared import claude_code_protocol, json_fields, messages, plain_words, session_home
from harness.shared.adapter_set import Adapters
from harness.transcripts import session

ASK = "ask"
STOP = "stop"
FAILED = "failed"
DEFER = "defer"
UPDATED_INPUT = "updatedInput"
QUESTIONS = "questions"
ANSWERS = "answers"
MARKER = "CARETAKER STOP HOOK:"
MAX_BLOCKS = 3
NO_BLOCKS = 0
LIST_JOIN = ", "
AFTER_THE_ID = ":,."

NOT_PARKED = messages.Message(
    "caretaker_hooks.NOT_PARKED",
    "Blocked: ask one question at a time, and park it first. Run session_record_cli.py park, naming the item it "
    "blocks, then call AskUserQuestion once with a question that opens with the parked id (such as q2-which-branch). "
    "The run then ends, and it resumes here with the operator's answer. Finish every other item before you ask.",
)
STILL_OPEN = messages.Message(
    "caretaker_hooks.STILL_OPEN",
    "These declared items can still be worked: {items}. Finish each one and close it with declaration_cli.py done. "
    "Where only the operator can decide, park the question naming the item it blocks. If an item cannot be finished, "
    "say exactly what stops it.",
)

type Doc = dict[str, Any]


def named_question(asked: str, parked: Mapping[str, Doc]) -> str | None:
    first = next(iter(asked.split()), None)
    return next((name for name in parked if first is not None and first.rstrip(AFTER_THE_ID) == name), None)


def decision(behavior: str, more: Doc) -> Doc:
    return {
        claude_code_protocol.HOOK_SPECIFIC_OUTPUT: {
            claude_code_protocol.HOOK_EVENT_NAME_OUTPUT: claude_code_protocol.PRE_TOOL_USE,
            claude_code_protocol.PERMISSION_DECISION: behavior,
            **more,
        }
    }


def denied(reason: messages.Text, catalog: Mapping[str, object]) -> Doc:
    said = messages.render(reason, catalog)
    return decision(claude_code_protocol.DENY, {claude_code_protocol.PERMISSION_DECISION_REASON: said})


def ask(session_id: str, payload: Mapping[str, Any], adapters: Adapters, catalog: Mapping[str, object]) -> Doc:
    asked = json_fields.sequence(json_fields.mapping(payload, claude_code_protocol.TOOL_INPUT), QUESTIONS)
    texts = [str(row.get(parking_lot_fields.QUESTION)) for row in asked]
    parked = caretaker_state.questions(session_id, adapters)
    named = [name for text in texts if (name := named_question(text, parked)) is not None]
    status = parked[named[0]][parking_lot_fields.STATUS] if len(texts) == len(named) == 1 else None
    left = caretaker_state.workable(session_id, adapters)
    if status == parking_lot_fields.OPEN and left:
        return denied(messages.text(STILL_OPEN, items=LIST_JOIN.join(left)), catalog)
    if status == parking_lot_fields.OPEN:
        caretaker_state.change(session_id, adapters, lambda doc: {**doc, caretaker_state.DEFERRED: named[0]})
        return decision(DEFER, {})
    if status == parking_lot_fields.ANSWERED:
        caretaker_state.change(session_id, adapters, lambda doc: {**doc, caretaker_state.DEFERRED: None})
        answers = {texts[0]: parked[named[0]][parking_lot_fields.ANSWER]}
        return decision(claude_code_protocol.ALLOW, {UPDATED_INPUT: {QUESTIONS: asked, ANSWERS: answers}})
    return denied(messages.text(NOT_PARKED), catalog)


def blocks_so_far(session_id: str, adapters: Adapters) -> int:
    transcript = session.by_id(session_id, adapters.environ, files=adapters.files)
    counted = session.marked_feedback_count(transcript, MARKER, MAX_BLOCKS, transcripts=adapters)
    return MAX_BLOCKS if isinstance(counted, session.Unavailable) else counted


def stop(session_id: str, payload: Mapping[str, Any], adapters: Adapters, catalog: Mapping[str, object]) -> Doc | None:
    left = caretaker_state.workable(session_id, adapters)
    if not left or blocks_so_far(session_id, adapters) >= MAX_BLOCKS:
        return None
    reason = messages.render(messages.text(STILL_OPEN, items=LIST_JOIN.join(left)), catalog)
    return {
        claude_code_protocol.DECISION: claude_code_protocol.DECISION_BLOCK,
        claude_code_protocol.DECISION_REASON: MARKER + plain_words.SPACE + reason,
    }


def failed(session_id: str, payload: Mapping[str, Any], adapters: Adapters, catalog: Mapping[str, object]) -> None:
    caretaker_state.change(session_id, adapters, lambda doc: {**doc, caretaker_state.TRY_LATER: True})


type Handler = Callable[[str, Mapping[str, Any], Adapters, Mapping[str, object]], Doc | None]

HANDLERS: dict[str, Handler] = {ASK: ask, STOP: stop, FAILED: failed}


def respond(name: str, payload: Mapping[str, Any], adapters: Adapters, catalog: Mapping[str, object]) -> Doc | None:
    session_id = json_fields.text(payload, claude_code_protocol.SESSION_ID)
    if session_id is None or not session_home.RE_SESSION_ID.fullmatch(session_id):
        return None
    return HANDLERS[name](session_id, payload, adapters, catalog)
