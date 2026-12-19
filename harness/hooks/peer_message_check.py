import functools
import hashlib
import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.hooks import declaration_fields, session_name_check, transcript_index
from harness.shared import claude_code_protocol, claude_temp, json_fields, messages, session_home, text_lines
from harness.shared.adapter_set import Adapters, built

SESSION = "session "

TO = "to"
PID = "pid"

DENY = "deny"
DEFER = "defer"

CACHE_FOLDER = "peer-message-cache"
OFFSET = "offset"
HEAD = "head"
HEAD_BYTES = 4096
PEER_KIND = "peer messages"
QUOTE_LIMIT = 300
ELLIPSIS = "..."
LINE_END = b"\n"

MESSAGE_TAG = "cross-session-message"
FROM_ATTRIBUTE = "from"
NAME_ATTRIBUTE = "from-name"
MARKERS = (MESSAGE_TAG.encode(), json.dumps(claude_code_protocol.SEND_MESSAGE).encode())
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


class PeerFiles(ports.OpenedFiles, Protocol):
    def is_file(self, path: str) -> bool: ...

    def list_dir(self, path: str) -> list[str]: ...

    def read_text(self, path: str) -> str: ...

    def make_dirs(self, path: str) -> None: ...

    def write_text(self, path: str, text: str) -> None: ...


@dataclass(frozen=True)
class Peers:
    files: PeerFiles
    slot_holder: Holder
    registry: str
    cache: str


def live_slot_holder(*, adapters: Adapters) -> dict[str, Any] | None:
    from harness.hooks import gate_cadence_check

    return gate_cadence_check.gate_slot_holder(cadence=gate_cadence_check.process_cadence(adapters))


def process_peers(adapters: Adapters) -> Peers:
    return Peers(
        files=adapters.files,
        slot_holder=functools.partial(live_slot_holder, adapters=adapters),
        registry=session_name_check.registry_in(adapters.environ),
        cache=os.path.join(claude_temp.account_root_of(adapters), CACHE_FOLDER),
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


def peer_messages(record: dict[str, Any]) -> list[tuple[str, str | None, str]]:
    attachment = json_fields.mapping(record, claude_code_protocol.ATTACHMENT)
    origin = record.get(claude_code_protocol.ORIGIN) or attachment.get(claude_code_protocol.ORIGIN)
    if not isinstance(origin, dict) or origin.get(claude_code_protocol.ORIGIN_KIND) != claude_code_protocol.PEER:
        return []
    message = json_fields.mapping(record, claude_code_protocol.MESSAGE)
    found: list[tuple[str, str | None, str]] = []
    for text in (message.get(claude_code_protocol.CONTENT), attachment.get(claude_code_protocol.PROMPT)):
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


def fresh_state(head: str | None) -> dict[str, Any]:
    return {OFFSET: text_lines.FILE_START, HEAD: head, declaration_fields.PENDING: {}}


def apply(state: dict[str, Any], record: dict[str, Any]) -> None:
    for address, name, body in peer_messages(record):
        plain = RE_CODE_SPAN.sub("", body)
        if RE_NEEDS_REPLY.search(plain) and not RE_NO_REPLY.search(plain):
            state[declaration_fields.PENDING][address] = {
                claude_code_protocol.TOOL_NAME_FIELD: name,
                claude_code_protocol.TEXT: body,
            }
    for target in reply_targets(record):
        for address in [pending for pending in state[declaration_fields.PENDING] if answers(target, pending)]:
            del state[declaration_fields.PENDING][address]


def cache_path(transcript_path: str, cache_directory: str) -> str:
    key = hashlib.sha256(os.path.normcase(os.path.normpath(transcript_path)).encode(text_lines.UTF8)).hexdigest()
    return os.path.join(cache_directory, key + session_home.JSON_SUFFIX)


def cached_state(cached_file: str, files: PeerFiles) -> dict[str, Any]:
    try:
        loaded = json.loads(files.read_text(cached_file))
    except OSError, ValueError:
        return fresh_state(None)
    well_formed = (
        isinstance(loaded, dict)
        and isinstance(loaded.get(OFFSET), int)
        and isinstance(loaded.get(declaration_fields.PENDING), dict)
    )
    return loaded if well_formed else fresh_state(None)


def marked_record(raw: bytes) -> dict[str, Any] | None:
    if raw.startswith(claude_code_protocol.BOOKKEEPING_LINE_STARTS) or not any(marker in raw for marker in MARKERS):
        return None
    try:
        record = json.loads(raw.decode(text_lines.UTF8, errors=text_lines.REPLACE))
    except ValueError:
        return None
    return record if isinstance(record, dict) else None


def scan(transcript_path: str, peers: Peers) -> dict[str, Any]:
    files = peers.files
    cached_file = cache_path(transcript_path, peers.cache)
    state = cached_state(cached_file, files)
    with transcript_index.opened_file(transcript_path, files) as (handle, size, _):
        head = hashlib.sha256(handle.read(HEAD_BYTES)).hexdigest()
        if state.get(HEAD) != head or state[OFFSET] > size:
            state = fresh_state(head)
        handle.seek(state[OFFSET])
        begin = state[OFFSET]
        stop = transcript_index.claim(begin, size)
        for raw in handle:
            if not raw.endswith(LINE_END):
                break
            if stop is not None and state[OFFSET] >= stop:
                transcript_index.mark_behind(PEER_KIND)
                break
            state[OFFSET] += len(raw)
            record = marked_record(raw)
            if record is not None:
                apply(state, record)
        transcript_index.settle_claim(stop, state[OFFSET])
    try:
        files.make_dirs(peers.cache)
        files.write_text(cached_file, json.dumps(state))
    except OSError:
        pass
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
