import json
from collections.abc import Callable
from typing import Any

from harness.shared import claude_code_protocol as protocol
from harness.shared import text_lines

PENDING = "pending"
OLDEST = 0
FOLD_KIND = "queued input"
QUEUE_RECORD = ('"' + protocol.QUEUE_OPERATION + '"').encode()
GROUPS = ((QUEUE_RECORD,),)
REMOVALS = (protocol.REMOVE, protocol.DEQUEUE)
NOT_OPERATOR_INPUT = (protocol.PEER_MESSAGE_OPEN, "<" + protocol.TASK_NOTIFICATION)

type Fold = Callable[..., Any]


def fresh() -> dict[str, list[str]]:
    return {PENDING: []}


def step(state: dict[str, list[str]], line: bytes, _offset: int) -> dict[str, list[str]]:
    if QUEUE_RECORD not in line:
        return state
    try:
        record = json.loads(line.decode(text_lines.UTF8, errors=text_lines.REPLACE))
    except ValueError:
        return state
    if not isinstance(record, dict) or record.get(protocol.TYPE) != protocol.QUEUE_OPERATION:
        return state
    operation, content = record.get(protocol.OPERATION), record.get(protocol.CONTENT)
    pending = list(state[PENDING])
    if operation == protocol.ENQUEUE and isinstance(content, str):
        if content.lstrip().startswith(NOT_OPERATOR_INPUT):
            return state
        pending.append(content)
    elif operation == protocol.POP_ALL:
        pending = []
    elif operation in REMOVALS and pending:
        pending.remove(content) if content in pending else pending.pop(OLDEST)
    else:
        return state
    return {PENDING: pending}


def live_digest() -> str:
    from harness.hooks import transcript_fold

    return transcript_fold.reader_digest(step)


def pending_input(
    transcript_path: str | None,
    cache_root: str | None,
    fold: Fold,
    digest: Callable[[], str] = live_digest,
) -> list[str]:
    folded = fold(transcript_path, FOLD_KIND, fresh, step, digest(), cache_root, groups=GROUPS)
    pending = folded.get(PENDING) if isinstance(folded, dict) else None
    return [entry for entry in pending if isinstance(entry, str)] if isinstance(pending, list) else []
