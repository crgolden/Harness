from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.shared import claude_code_protocol as protocol
from harness.shared import json_fields
from harness.shared.adapter_set import Adapters, built

KIND = "kind"
TYPED = "typed"
TURN_KIND = "turn origin"
QUOTE = b'"'
NEEDLES = tuple(QUOTE + word.encode() + QUOTE for word in (protocol.USER, protocol.ATTACHMENT))

type Record = dict[str, Any]
type Step = Callable[[Record, Record], Record]
type Fold = Callable[[str, str, Sequence[bytes], Callable[[], Record], Step], Record]


class TurnFiles(ports.FileChecks, Protocol): ...


@dataclass(frozen=True)
class Turns:
    files: TurnFiles
    fold: Fold


def origin_kind(record: Record) -> str | None:
    for holder in (record, json_fields.mapping(record, protocol.ATTACHMENT)):
        origin = holder.get(protocol.ORIGIN)
        kind = origin.get(protocol.ORIGIN_KIND) if isinstance(origin, dict) else None
        if isinstance(kind, str) and kind.strip():
            return kind
    return None


def starts_turn(record: object) -> bool:
    if not isinstance(record, dict) or record.get(protocol.TYPE) != protocol.USER:
        return False
    if record.get(protocol.IS_META) and origin_kind(record) is None:
        return False
    content = json_fields.mapping(record, protocol.MESSAGE).get(protocol.CONTENT)
    if isinstance(content, list):
        return not any(isinstance(part, dict) and part.get(protocol.TYPE) == protocol.TOOL_RESULT for part in content)
    return True


def record_origin(record: Record) -> str:
    return origin_kind(record) or protocol.HUMAN


def queued_operator_message(record: Record) -> bool:
    if record.get(protocol.TYPE) != protocol.ATTACHMENT or origin_kind(record) != protocol.HUMAN:
        return False
    prompt = json_fields.text(json_fields.mapping(record, protocol.ATTACHMENT), protocol.PROMPT)
    return prompt is None or protocol.PEER_MESSAGE_OPEN not in prompt


def unopened() -> Record:
    return {KIND: None, TYPED: None}


def fold_turn_origin(state: Record, record: Record) -> Record:
    if queued_operator_message(record):
        return {KIND: state[KIND], TYPED: True}
    if not starts_turn(record):
        return state
    kind = origin_kind(record)
    if kind:
        return {KIND: kind, TYPED: kind == protocol.HUMAN}
    return {KIND: state[KIND] or protocol.HUMAN, TYPED: state[TYPED] is not False}


def turn_state(transcript_path: str | None, *, turns: Turns | Adapters) -> Record | None:
    turns = built(turns, process_turns)
    if not transcript_path or not turns.files.is_file(transcript_path):
        return None
    return turns.fold(transcript_path, TURN_KIND, NEEDLES, unopened, fold_turn_origin)


def current_turn_origin(transcript_path: str | None, *, turns: Turns | Adapters) -> str | None:
    state = turn_state(transcript_path, turns=turns)
    kind = state[KIND] if state else None
    return kind if isinstance(kind, str) else None


def holds_writes(transcript_path: str | None, *, turns: Turns | Adapters) -> bool:
    state = turn_state(transcript_path, turns=turns)
    return state is not None and state[TYPED] is False


def process_turns(adapters: Adapters) -> Turns:
    from harness.hooks import transcript_fold

    def fold(path: str, kind: str, needles: Sequence[bytes], initial: Callable[[], Record], step: Step) -> Record:
        digest = transcript_fold.reader_digest(
            turn_state, fold_turn_origin, starts_turn, origin_kind, queued_operator_message
        )
        folded: Record = transcript_fold.fold(path, kind, tuple(needles), initial, step, digest, folds=adapters)
        return folded

    return Turns(files=adapters.files, fold=fold)
