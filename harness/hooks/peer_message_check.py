import functools
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.hooks import declaration_fields, mid_turn, session_name_check
from harness.shared import claude_code_protocol, claude_temp, json_fields, messages, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import folding, queries, store

SESSION = "session "

TO = "to"
PID = "pid"

DENY = "deny"
DEFER = "defer"

FOLD_KIND = "peer messages"
QUOTE_LIMIT = 300
ELLIPSIS = "..."

MESSAGE_TAG = "cross-session-message"
MESSAGE_OPEN = "<" + MESSAGE_TAG
SEEN = "seen"
FROM_ATTRIBUTE = "from"
NAME_ATTRIBUTE = "from-name"
MARKERS = (MESSAGE_TAG.encode(), json.dumps(claude_code_protocol.SEND_MESSAGE).encode())
PEER_LINES = store.Query(
    either=(
        store.Query(origin_kinds=frozenset({claude_code_protocol.PEER})),
        queries.QUEUE,
        store.Query(
            types=queries.ASSISTANT.types, tool_names=frozenset({claude_code_protocol.SEND_MESSAGE})
        ),
    )
)
NO_REPLY_WORDS = ("no reply", "needed")
NO_REPLY_VERB = "is"
CODE_SPAN_MARK = "`"
GATE_STARTING = "GATE STARTING"
ADDRESSED_TO = "to"
SIGN_OFF_END = ":"

ADDRESS_GROUP = "address"
NAME_GROUP = "name"
BODY_GROUP = "body"
WORD_JOIN = " "
RE_PEER_MESSAGE = re.compile(
    "<"
    + re.escape(MESSAGE_TAG)
    + rf'\s+{FROM_ATTRIBUTE}="(?P<{ADDRESS_GROUP}>[^"]+)"'
    + rf'(?:\s+{NAME_ATTRIBUTE}="(?P<{NAME_GROUP}>[^"]*)")?[^>]*>'
    + rf"(?P<{BODY_GROUP}>.*?)</"
    + re.escape(MESSAGE_TAG)
    + ">",
    re.S,
)
CLOSERS = "\"')"
RE_NEEDS_REPLY = re.compile(r"\?(?=[" + re.escape(CLOSERS) + r"]*(?:\s|$))")
RE_NO_REPLY = re.compile(
    r"\b" + re.escape(NO_REPLY_WORDS[0]) + rf" (?:{NO_REPLY_VERB} )?" + re.escape(NO_REPLY_WORDS[1]) + r"\b", re.I
)
RE_CODE_SPAN = re.compile(CODE_SPAN_MARK + "[^" + CODE_SPAN_MARK + r"\n]*" + CODE_SPAN_MARK)
RE_GATE_STARTING = re.compile(r"^[ \t]*" + GATE_STARTING + r"\b", re.M)
RE_ADDRESSED_GATE_STARTING = re.compile(
    rf"^[ \t]*[0-9A-Za-z][\w-]*(?:[ \t]+{ADDRESSED_TO}[ \t]+[\w-]+)?{SIGN_OFF_END}[ \t]*" + GATE_STARTING + r"\b",
    re.M,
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
type PeerFold = Callable[[str], dict[str, Any] | None]


class PeerFiles(ports.FileChecks, Protocol):
    def list_dir(self, path: str) -> list[str]: ...

    def read_text(self, path: str) -> str: ...


@dataclass(frozen=True)
class Peers:
    files: PeerFiles
    slot_holder: Holder
    registry: str
    fold: PeerFold


def live_slot_holder(*, adapters: Adapters) -> dict[str, Any] | None:
    from harness.hooks import gate_cadence_check

    return gate_cadence_check.gate_slot_holder(cadence=gate_cadence_check.process_cadence(adapters))


def process_peers(adapters: Adapters) -> Peers:
    return Peers(
        files=adapters.files,
        slot_holder=functools.partial(live_slot_holder, adapters=adapters),
        registry=session_name_check.registry_in(adapters.environ),
        fold=functools.partial(peer_state, adapters=adapters),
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


def queued_peer_text(record: dict[str, Any]) -> str | None:
    content = mid_turn.absorbed_content(record)
    return content if content is not None and content.lstrip().startswith(MESSAGE_OPEN) else None


def delivery_ids(record: dict[str, Any]) -> tuple[str | None, str | None]:
    attachment = json_fields.mapping(record, claude_code_protocol.ATTACHMENT)
    command = record.get(claude_code_protocol.COMMAND_UUID)
    source = attachment.get(claude_code_protocol.SOURCE_UUID)
    return (
        command if isinstance(command, str) and command else None,
        source if isinstance(source, str) and source else None,
    )


def peer_texts(record: dict[str, Any]) -> list[object]:
    queued = queued_peer_text(record)
    if queued is not None:
        return [queued]
    attachment = json_fields.mapping(record, claude_code_protocol.ATTACHMENT)
    origin = record.get(claude_code_protocol.ORIGIN) or attachment.get(claude_code_protocol.ORIGIN)
    if not isinstance(origin, dict) or origin.get(claude_code_protocol.ORIGIN_KIND) != claude_code_protocol.PEER:
        return []
    message = json_fields.mapping(record, claude_code_protocol.MESSAGE)
    return [message.get(claude_code_protocol.CONTENT), attachment.get(claude_code_protocol.PROMPT)]


def peer_messages(record: dict[str, Any]) -> list[tuple[str, str | None, str]]:
    found: list[tuple[str, str | None, str]] = []
    for text in peer_texts(record):
        if isinstance(text, str):
            found.extend(
                (match.group(ADDRESS_GROUP), match.group(NAME_GROUP), match.group(BODY_GROUP).strip())
                for match in RE_PEER_MESSAGE.finditer(text)
            )
    return found


def reply_targets(record: dict[str, Any]) -> list[str]:
    if record.get(claude_code_protocol.TYPE) != claude_code_protocol.ASSISTANT:
        return []
    content = json_fields.mapping(record, claude_code_protocol.MESSAGE).get(claude_code_protocol.CONTENT)
    blocks = content if isinstance(content, list) else []
    return [
        block[claude_code_protocol.TOOL_INPUT_FIELD][TO]
        for block in blocks
        if isinstance(block, dict)
        and block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_USE
        and block.get(claude_code_protocol.TOOL_NAME_FIELD) == claude_code_protocol.SEND_MESSAGE
        and isinstance(block.get(claude_code_protocol.TOOL_INPUT_FIELD), dict)
        and isinstance(block[claude_code_protocol.TOOL_INPUT_FIELD].get(TO), str)
    ]


def answers(target: str, address: str) -> bool:
    return target.strip() == address


def session_ids_by_address(registry: str, files: PeerFiles) -> dict[str, str]:
    return {
        claude_code_protocol.UDS_SCHEME + entry[claude_code_protocol.REGISTRY_SOCKET]: entry[
            claude_code_protocol.REGISTRY_SESSION_ID
        ]
        for entry in session_name_check.registry_entries(registry, files)
        if isinstance(entry.get(claude_code_protocol.REGISTRY_SOCKET), str)
        and entry.get(claude_code_protocol.REGISTRY_SESSION_ID)
    }


def fresh_state() -> dict[str, Any]:
    return {declaration_fields.PENDING: {}, SEEN: []}


def apply(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    seen = state.setdefault(SEEN, [])
    command, source = delivery_ids(record)
    delivered_before = source is not None and source in seen
    if delivered_before:
        seen.remove(source)
    elif command is not None and queued_peer_text(record) is not None:
        seen.append(command)
    for address, name, body in [] if delivered_before else peer_messages(record):
        plain = RE_CODE_SPAN.sub("", body)
        if RE_NEEDS_REPLY.search(plain) and not RE_NO_REPLY.search(plain):
            state[declaration_fields.PENDING][address] = {
                claude_code_protocol.TOOL_NAME_FIELD: name,
                claude_code_protocol.TEXT: body,
            }
    for target in reply_targets(record):
        for address in [pending for pending in state[declaration_fields.PENDING] if answers(target, pending)]:
            del state[declaration_fields.PENDING][address]
    return state


def peer_state(transcript_path: str, *, adapters: Adapters) -> dict[str, Any] | None:
    return folding.fold(transcript_path, FOLD_KIND, PEER_LINES, MARKERS, fresh_state, apply, transcripts=adapters)


def scan(transcript_path: str, peers: Peers) -> dict[str, Any]:
    state = peers.fold(transcript_path)
    if state is None:
        raise OSError(transcript_path)
    return state


def quote(text: str) -> str:
    flat = WORD_JOIN.join(text.split())
    return flat if len(flat) <= QUOTE_LIMIT else flat[:QUOTE_LIMIT] + ELLIPSIS


def pending_lines(pending: dict[str, dict[str, str]], sessions: dict[str, str]) -> messages.Text:
    return messages.joined(
        text_lines.LINE_END,
        [
            messages.text(
                PENDING_LINE,
                session=sessions.get(address) or messages.text(UNKNOWN_SESSION),
                address=address,
                text=quote(entry[claude_code_protocol.TEXT]),
            )
            for address, entry in pending.items()
        ],
    )


def decide(
    transcript_path: str | None,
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
    if not isinstance(transcript_path, str) or not peers.files.is_file(transcript_path):
        return DEFER, None
    try:
        state = scan(transcript_path, peers)
    except OSError:
        return DEFER, None
    if not state[declaration_fields.PENDING]:
        return DEFER, None
    sessions = session_ids_by_address(peers.registry, peers.files)
    return DENY, messages.text(PENDING_REASON, pending=pending_lines(state[declaration_fields.PENDING], sessions))
