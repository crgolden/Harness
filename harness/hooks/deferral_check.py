import functools
import json
from collections.abc import Callable
from typing import Any

from harness.hooks import answer_owed, deferral
from harness.shared import claude_code_protocol as protocol
from harness.shared import messages, text_lines
from harness.shared.adapter_set import Adapters, built

DENY = "deny"
DEFER = "defer"

FOLD_KIND = "text since last call"
NEEDLES = (('"' + protocol.ASSISTANT + '"').encode(),)
CALL_NEEDLE = json.dumps(protocol.TOOL_USE).encode()
RESTART_GROUPS = ((*NEEDLES, CALL_NEEDLE),)
CALLS_BACK = 2
LAST_CALL = "last_call"
AFTER_LAST = "after_last"
BEFORE_LAST = "before_last"

type State = dict[str, Any]
type Fold = Callable[
    [str, str, tuple[bytes, ...], Callable[[], State], Callable[[State, dict[str, Any]], State]], State
]


def fresh_state() -> State:
    return {LAST_CALL: None, AFTER_LAST: [], BEFORE_LAST: []}


def fold_text_block(state: State, record: dict[str, Any]) -> State:
    is_assistant = record.get(protocol.TYPE) == protocol.ASSISTANT
    content = (record.get(protocol.MESSAGE) or {}).get(protocol.CONTENT) if is_assistant else None
    for block in content if isinstance(content, list) else []:
        if not isinstance(block, dict):
            continue
        if block.get(protocol.TYPE) == protocol.TOOL_USE and isinstance(block.get(protocol.BLOCK_ID), str):
            state[BEFORE_LAST] = state[AFTER_LAST]
            state[LAST_CALL] = block[protocol.BLOCK_ID]
            state[AFTER_LAST] = []
        elif shown := answer_owed.shown_words(block):
            state[AFTER_LAST].append(shown)
    return state


def makes_a_call(raw: bytes) -> bool:
    try:
        record = json.loads(raw)
    except ValueError:
        return False
    if not isinstance(record, dict) or record.get(protocol.TYPE) != protocol.ASSISTANT:
        return False
    content = (record.get(protocol.MESSAGE) or {}).get(protocol.CONTENT)
    return any(
        isinstance(block, dict)
        and block.get(protocol.TYPE) == protocol.TOOL_USE
        and isinstance(block.get(protocol.BLOCK_ID), str)
        for block in (content if isinstance(content, list) else [])
    )


def live_fold(
    path: str,
    kind: str,
    needles: tuple[bytes, ...],
    initial: Callable[[], State],
    step: Callable[[State, dict[str, Any]], State],
    *,
    adapters: Adapters,
) -> State:
    from harness.hooks import transcript_fold

    digest = transcript_fold.reader_digest(
        text_since_last_call,
        fold_text_block,
        fresh_state,
        answer_owed.shown_words,
        answer_owed.signature_label,
        makes_a_call,
    )
    restart = transcript_fold.Restart(RESTART_GROUPS, makes_a_call, CALLS_BACK)
    folded: State = transcript_fold.fold(path, kind, needles, initial, step, digest, folds=adapters, restart=restart)
    return folded


def process_fold(adapters: Adapters) -> Fold:
    return functools.partial(live_fold, adapters=adapters)


def text_since_last_call(transcript_path: str, current_call: object, fold: Fold) -> str:
    state = fold(transcript_path, FOLD_KIND, NEEDLES, fresh_state, fold_text_block)
    texts = list(state[AFTER_LAST])
    if current_call is not None and state[LAST_CALL] == current_call:
        texts = list(state[BEFORE_LAST]) + texts
    return text_lines.LINE_END.join(texts)


def evaluate(
    transcript_path: str | None,
    session_id: str | None,
    tool_use_id: str | None = None,
    agent_id: str | None = None,
    *,
    adapters: deferral.Session | Adapters,
    fold: Fold | Adapters,
) -> tuple[str, messages.Text | None]:
    if not transcript_path or not session_id or (agent_id is not None and agent_id.strip()):
        return DEFER, None
    text = text_since_last_call(transcript_path, tool_use_id, built(fold, process_fold))
    problem = deferral.session_problem(text, transcript_path, session_id, adapters)
    return (DENY, problem) if problem else (DEFER, None)
