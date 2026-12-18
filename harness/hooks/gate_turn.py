import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from harness.ports import ErrorRecorder
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, json_fields, messages, plain_words, safe_names, session_home
from harness.shared.adapter_set import Adapters

LATCH_FOLDER = "gate-turn"
HANDOVER_LINE = messages.Message(
    "gate_turn.HANDOVER_LINE",
    "your gate stopped before it released the gate slot, and every running session on this machine is owed word of "
    "it, queued or not: SendMessage session {session} once at {address}, saying the gate was cancelled and the slot "
    "is free, and that it needs no reply",
)
RELEASED_LINE = messages.Message(
    "gate_turn.RELEASED_LINE",
    "your gate released the gate slot, and session {session} is first in the gate queue: "
    "SendMessage it once at {address}, saying the slot is free",
)
EXPIRED_LINE = messages.Message(
    "gate_turn.EXPIRED_LINE",
    "your turn as first in the gate queue expired with the gate slot free, and session {session} is next: "
    "SendMessage it once at {address}, saying the slot is free",
)
TURN_NOTICE = messages.Message(
    "gate_turn.TURN_NOTICE",
    "GATE TURN: the gate slot is free and this session is first in the gate queue for {repo}: launch its gate now, "
    "publishing its card with --gate-starting first",
)

type Record = dict[str, Any]


class TurnFiles(Protocol):
    def read_text(self, path: str) -> str: ...

    def make_dirs(self, path: str) -> None: ...

    def write_text(self, path: str, text: str) -> None: ...


@dataclass(frozen=True)
class Turns:
    files: TurnFiles
    slot_root: str
    latch_root: str
    released: Callable[[str, str, str], tuple[str, str] | None]
    killed: Callable[[str, str, str], list[tuple[str, str]]]
    expired: Callable[[str, str, str], tuple[str, str] | None]
    ahead: Callable[[str, str], str | None]
    held: Callable[[str], bool]
    launched: Callable[[str], bool]
    record: ErrorRecorder


def read_record(path: str, files: TurnFiles) -> Any:
    try:
        return json.loads(files.read_text(path).removeprefix(plain_words.BYTE_ORDER_MARK))
    except OSError, ValueError:
        return None


def slot_holder(turns: Turns) -> Record | None:
    found = read_record(os.path.join(turns.slot_root, claude_temp.GATE_SLOT_RECORD), turns.files)
    return found if isinstance(found, dict) else None


def owns_slot_record(session_id: str, turns: Turns) -> bool:
    owner = json_fields.text(slot_holder(turns), claude_temp.GATE_SLOT_OWNER)
    return owner is not None and session_id.lower() in owner.lower()


def own_entry(session_id: str, turns: Turns) -> Record | None:
    queue = read_record(os.path.join(turns.slot_root, claude_temp.GATE_QUEUE_RECORD), turns.files)
    entries = queue if isinstance(queue, list) else [queue]
    return next(
        (entry for entry in entries if json_fields.same_text(entry, claude_temp.GATE_QUEUE_SESSION, session_id)),
        None,
    )


def handover_owed(session_id: object, transcript_path: object, turns: Turns) -> list[messages.Text]:
    if not isinstance(session_id, str) or not session_id or not isinstance(transcript_path, str):
        return []
    try:
        owed = owed_peers(session_id, transcript_path, turns)
    except Exception as hook_error:
        turns.record(hook_error)
        return []
    return [messages.text(line, session=session, address=address) for line, (session, address) in owed]


def owed_peers(session_id: str, transcript_path: str, turns: Turns) -> list[tuple[messages.Message, tuple[str, str]]]:
    released = turns.released(session_id, transcript_path, turns.slot_root)
    if released is not None:
        return [(RELEASED_LINE, released)]
    killed = turns.killed(session_id, transcript_path, turns.slot_root) if owns_slot_record(session_id, turns) else []
    if killed:
        return [(HANDOVER_LINE, peer) for peer in killed]
    expired = turns.expired(session_id, transcript_path, turns.slot_root)
    return [(EXPIRED_LINE, expired)] if expired is not None else []


def open_turn(session_id: str, transcript_path: str, turns: Turns) -> Record | None:
    entry = own_entry(session_id, turns)
    if entry is None:
        return None
    try:
        if (
            turns.held(turns.slot_root)
            or turns.launched(transcript_path)
            or turns.ahead(transcript_path, turns.slot_root) is not None
        ):
            return None
    except Exception as hook_error:
        turns.record(hook_error)
        return None
    return entry


def turn_key(entry: Record, turns: Turns) -> list[str | None]:
    return [
        json_fields.text(entry, claude_temp.GATE_QUEUE_JOINED_AT),
        json_fields.text(slot_holder(turns), claude_temp.GATE_SLOT_ACQUIRED_AT),
    ]


def latch_path(session_id: str, turns: Turns) -> str:
    return os.path.join(turns.latch_root, LATCH_FOLDER, safe_names.safe_name(session_id) + session_home.JSON_SUFFIX)


def turn_notice(session_id: object, transcript_path: object, turns: Turns) -> messages.Text | None:
    if not isinstance(session_id, str) or not session_id or not isinstance(transcript_path, str):
        return None
    entry = open_turn(session_id, transcript_path, turns)
    repo = json_fields.text(entry, claude_temp.GATE_QUEUE_REPO)
    if entry is None or repo is None:
        return None
    key, path = turn_key(entry, turns), latch_path(session_id, turns)
    if read_record(path, turns.files) == key:
        return None
    try:
        turns.files.make_dirs(os.path.dirname(path))
        turns.files.write_text(path, json.dumps(key))
    except OSError as hook_error:
        turns.record(hook_error)
    return messages.text(TURN_NOTICE, repo=repo)


def after_tool(payload: Record, *, turns: Turns | Adapters) -> messages.Text | None:
    reads = process_turns(turns) if isinstance(turns, Adapters) else turns
    return turn_notice(payload.get(protocol.SESSION_ID), payload.get(protocol.TRANSCRIPT_PATH), reads)


def addressed(peer: Record) -> tuple[str, str]:
    session = str(peer.get(protocol.REGISTRY_SESSION_ID))
    return session, json_fields.text(peer, protocol.REGISTRY_SOCKET) or session


def process_turns(adapters: Adapters) -> Turns:
    def handovers() -> Any:
        from harness.hooks import stop_check

        return stop_check.process_handovers(adapters)

    def next_head(found: Record | None) -> tuple[str, str] | None:
        from harness.hooks import stop_check

        if found is None:
            return None
        return addressed(found[stop_check.NEXT_HEAD])

    def released(session_id: str, transcript_path: str, directory: str) -> tuple[str, str] | None:
        from harness.hooks import stop_check

        return next_head(stop_check.owed_handover(session_id, transcript_path, directory, handovers=handovers()))

    def killed(session_id: str, transcript_path: str, directory: str) -> list[tuple[str, str]]:
        from harness.hooks import stop_check

        owed = stop_check.killed_gate_broadcast(session_id, transcript_path, directory, handovers=handovers())
        return [addressed(peer) for peer in owed]

    def expired(session_id: str, transcript_path: str, directory: str) -> tuple[str, str] | None:
        from harness.hooks import stop_check

        return next_head(
            stop_check.expired_head_handover(session_id, transcript_path, directory, handovers=handovers())
        )

    def ahead(transcript_path: str, directory: str) -> str | None:
        from harness.hooks import stop_check

        reads = handovers()
        return stop_check.queue_turn_holder(
            transcript_path, reads.reachable_peers(transcript_path), directory, handovers=reads
        )

    def held(directory: str) -> bool:
        return bool(handovers().slot_held(directory))

    def launched(transcript_path: str) -> bool:
        from harness.hooks import stop_check

        reads = stop_check.process_waits(adapters)
        cadence = reads.cadence_module()
        return cadence is not None and bool(reads.own_gate_running(cadence, transcript_path, cadence.hook_state_root()))

    return Turns(
        files=adapters.files,
        slot_root=claude_temp.gate_slot_root_of(adapters),
        latch_root=claude_temp.account_root_of(adapters),
        released=released,
        killed=killed,
        expired=expired,
        ahead=ahead,
        held=held,
        launched=launched,
        record=adapters.record,
    )
