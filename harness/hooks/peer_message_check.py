import functools
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.hooks import session_name_check
from harness.shared import claude_code_protocol, claude_temp, deferred_pattern, messages, plain_words, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session

SESSION = "session "

TO = "to"
PID = "pid"

DENY = "deny"
DEFER = "defer"

QUOTE_LIMIT = 300
ELLIPSIS = "..."

NO_REPLY_WORDS = ("no reply", "needed")
NO_REPLY_VERB = "is"
CODE_SPAN_MARK = "`"
GATE_STARTING = "GATE STARTING"
ADDRESSED_TO = "to"
SIGN_OFF_END = ":"

CLOSERS = "\"')"
RE_NEEDS_REPLY = deferred_pattern.deferred(lambda: re.compile(r"\?(?=[" + re.escape(CLOSERS) + r"]*(?:\s|$))"))
RE_NO_REPLY = deferred_pattern.deferred(
    lambda: re.compile(
        r"\b" + re.escape(NO_REPLY_WORDS[0]) + rf" (?:{NO_REPLY_VERB} )?" + re.escape(NO_REPLY_WORDS[1]) + r"\b", re.I
    )
)
RE_CODE_SPAN = deferred_pattern.deferred(
    lambda: re.compile(CODE_SPAN_MARK + "[^" + CODE_SPAN_MARK + r"\n]*" + CODE_SPAN_MARK)
)
RE_GATE_STARTING = deferred_pattern.deferred(lambda: re.compile(r"^[ \t]*" + GATE_STARTING + r"\b", re.M))
RE_ADDRESSED_GATE_STARTING = deferred_pattern.deferred(
    lambda: re.compile(
        rf"^[ \t]*[0-9A-Za-z][\w-]*(?:[ \t]+{ADDRESSED_TO}[ \t]+[\w-]+)?{SIGN_OFF_END}[ \t]*" + GATE_STARTING + r"\b",
        re.M,
    )
)

UNKNOWN_SESSION = messages.Message("peer_message_check.UNKNOWN_SESSION", "unknown to the registry")
PENDING_LINE = messages.Message(
    "peer_message_check.PENDING_LINE",
    '  session {session} (SendMessage to "{address}"): "{text}"',
)
PENDING_REASON = messages.Message(
    "peer_message_check.PENDING_REASON",
    "Blocked: a peer session is waiting on you and has had no reply. Answer it with SendMessage before any other "
    "tool call: answer the question directly, and if nothing of yours is running, say so and release the machine "
    "in the same message. A peer that ListAgents no longer lists is gone: one SendMessage attempt to it still "
    "clears its message, whether or not the send is delivered.\n{pending}",
)
SLOT_HELD_REASON = messages.Message(
    "peer_message_check.SLOT_HELD_REASON",
    "Blocked: this message announces GATE STARTING while this account's gate slot is held by {owner} (pid {pid}, "
    "since {since}), so your gate cannot start. Read the holder with Get-GateSlotHolder or the hook-status skill, "
    "and announce only once the slot is free.",
)

type Holder = Callable[[], dict[str, Any] | None]
type Unanswered = Callable[[handle.Session], dict[str, session.PeerMessage]]


class PeerFiles(ports.FileChecks, Protocol):
    def list_dir(self, path: str) -> list[str]: ...

    def read_text(self, path: str) -> str: ...


@dataclass(frozen=True)
class Peers:
    files: PeerFiles
    slot_holder: Holder
    registry: str
    unanswered: Unanswered


def live_slot_holder(*, adapters: Adapters) -> dict[str, Any] | None:
    from harness.hooks import gate_cadence_check

    return gate_cadence_check.gate_slot_holder(cadence=gate_cadence_check.process_cadence(adapters))


def process_peers(adapters: Adapters) -> Peers:
    return Peers(
        files=adapters.files,
        slot_holder=functools.partial(live_slot_holder, adapters=adapters),
        registry=session_name_check.registry_in(adapters.environ),
        unanswered=functools.partial(unanswered_messages, adapters=adapters),
    )


def slot_held_by_another(session_id: str | None, holder: Holder) -> dict[str, Any] | None:
    found = holder()
    if not found:
        return None
    if (
        isinstance(session_id, str)
        and session_id
        and SESSION + session_id in str(found.get(claude_temp.GATE_SLOT_OWNER))
    ):
        return None
    return found


def announcement_problem(tool_input: object, session_id: str | None, holder: Holder) -> messages.Text | None:
    message = tool_input.get(claude_code_protocol.MESSAGE) if isinstance(tool_input, dict) else None
    if not isinstance(message, str) or not (
        RE_GATE_STARTING.search(message) or RE_ADDRESSED_GATE_STARTING.search(message)
    ):
        return None
    found = slot_held_by_another(session_id, holder)
    if found is None:
        return None
    return messages.text(
        SLOT_HELD_REASON,
        owner=found.get(claude_temp.GATE_SLOT_OWNER),
        pid=found.get(PID),
        since=found.get(claude_temp.GATE_SLOT_ACQUIRED_AT),
    )


def session_ids_by_address(registry: str, files: PeerFiles) -> dict[str, str]:
    return {
        claude_code_protocol.UDS_SCHEME + entry[claude_code_protocol.REGISTRY_SOCKET]: entry[
            claude_code_protocol.REGISTRY_SESSION_ID
        ]
        for entry in session_name_check.registry_entries(registry, files)
        if isinstance(entry.get(claude_code_protocol.REGISTRY_SOCKET), str)
        and entry.get(claude_code_protocol.REGISTRY_SESSION_ID)
    }


def needs_reply(body: str) -> bool:
    plain = RE_CODE_SPAN.sub("", body)
    return bool(RE_NEEDS_REPLY.search(plain)) and not RE_NO_REPLY.search(plain)


def unanswered_messages(transcript: handle.Session, *, adapters: Adapters) -> dict[str, session.PeerMessage]:
    found = session.unanswered_peer_messages(transcript, needs_reply, transcripts=adapters)
    return session.known_unless_missing(found, {})


def quote(text: str) -> str:
    flat = plain_words.spaced(text)
    return flat if len(flat) <= QUOTE_LIMIT else flat[:QUOTE_LIMIT] + ELLIPSIS


def pending_lines(pending: dict[str, session.PeerMessage], sessions: dict[str, str]) -> messages.Text:
    return messages.joined(
        text_lines.LINE_END,
        [
            messages.text(
                PENDING_LINE,
                session=sessions.get(address) or messages.text(UNKNOWN_SESSION),
                address=address,
                text=quote(message.body),
            )
            for address, message in pending.items()
        ],
    )


def decide(
    transcript: handle.Session,
    tool_name: object,
    tool_input: object = None,
    session_id: str | None = None,
    agent_id: object = None,
    *,
    peers: Peers | Adapters,
) -> tuple[str, messages.Text | None]:
    peers = built(peers, process_peers)
    if tool_name == claude_code_protocol.SEND_MESSAGE:
        reason = announcement_problem(tool_input, session_id, peers.slot_holder)
        if reason:
            return DENY, reason
    if tool_name in claude_code_protocol.REPLY_TOOLS or (isinstance(agent_id, str) and agent_id.strip()):
        return DEFER, None
    if not transcript:
        return DEFER, None
    try:
        pending = peers.unanswered(transcript)
    except OSError:
        return DEFER, None
    if not pending:
        return DEFER, None
    sessions = session_ids_by_address(peers.registry, peers.files)
    return DENY, messages.text(PENDING_REASON, pending=pending_lines(pending, sessions))
