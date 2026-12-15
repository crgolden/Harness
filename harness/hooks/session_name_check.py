import json
import os
import re
from collections.abc import Callable, Iterator, Mapping
from typing import Any, Protocol

from harness.shared import (
    claude_code_protocol,
    claude_temp,
    json_fields,
    messages,
    plain_words,
    session_home,
    text_lines,
)

OLD_STR = "old_str"
SUMMARY = "summary"

DENY = "deny"
DEFER = "defer"

UNKNOWN_MACHINE = "unknown machine"
PID_DOMAIN_SEPARATOR = ":"
ENTRY = messages.Message("session_name_check.ENTRY", "{session} ({machine})")
ADDRESSED_ENTRY = messages.Message(
    "session_name_check.ADDRESSED_ENTRY", "{session} ({machine}, SendMessage to uds:{socket})"
)
NO_LIVE_SESSION = messages.Message("session_name_check.NO_LIVE_SESSION", "no live session in the registry")
RESOLVED = messages.Message("session_name_check.RESOLVED", "{name} is {sessions}")
NAMES_JOIN = ", "
RESOLVED_JOIN = "; "
RECIPIENT = "to"
SEND_FIELDS = (RECIPIENT, claude_code_protocol.MESSAGE, SUMMARY)
WRITE_FIELDS = (
    claude_code_protocol.DOC_ID,
    claude_code_protocol.DOCUMENT_DATA,
    claude_code_protocol.WRITES,
    OLD_STR,
    claude_code_protocol.NEW_STR,
)

WRITE_ACTIONS = (
    claude_code_protocol.ARTIFACT_SET,
    claude_code_protocol.ARTIFACT_UPDATE,
    claude_code_protocol.STR_REPLACE,
    claude_code_protocol.ARTIFACT_BATCH,
)

REASON = messages.Message(
    "session_name_check.REASON",
    "Blocked: refer to and message another session by its session id, never by its name ({names}). A session name "
    "is not unique (two live sessions can carry the same one) and a restart or reset changes it, so it can reach "
    "the wrong session or none; the session id is unique and permanent, so audits, worktrees and gate records key "
    "on it. Use the id instead, in the message text, the summary and any board row: {resolved}. Sign your own "
    "messages with your session id, and address SendMessage by the peer's uds: address named above or in its "
    "message; a bare session id does not resolve as an address.",
)


class RegistryFiles(Protocol):
    def list_dir(self, path: str) -> list[str]: ...

    def read_text(self, path: str) -> str: ...


def registry_entries(directory: str, files: RegistryFiles) -> Iterator[dict[str, Any]]:
    try:
        names = files.list_dir(directory)
    except OSError:
        return
    for name in sorted(names):
        if not name.lower().endswith(session_home.JSON_SUFFIX):
            continue
        try:
            entry = json.loads(files.read_text(os.path.join(directory, name)))
        except OSError, ValueError:
            continue
        if isinstance(entry, dict):
            yield entry


def described(entry: Mapping[str, Any]) -> messages.Text:
    domain = json_fields.text(entry, claude_code_protocol.PID_DOMAIN)
    machine = (plain_words.after_last(domain, PID_DOMAIN_SEPARATOR) if domain else None) or UNKNOWN_MACHINE
    session = entry[claude_code_protocol.REGISTRY_SESSION_ID]
    socket = json_fields.text(entry, claude_code_protocol.REGISTRY_SOCKET)
    if socket:
        return messages.text(ADDRESSED_ENTRY, session=session, machine=machine, socket=socket)
    return messages.text(ENTRY, session=session, machine=machine)


def registry_in(environ: Mapping[str, str]) -> str:
    return os.path.join(claude_temp.home_in(environ), claude_temp.CLAUDE_FOLDER, claude_code_protocol.SESSIONS_FOLDER)


def registry_names(registry_directory: str, *, files: RegistryFiles) -> dict[str, list[str]]:
    found: dict[str, list[str]] = {}
    for entry in registry_entries(registry_directory, files):
        if isinstance(entry.get(claude_code_protocol.REGISTRY_NAME), str) and entry.get(
            claude_code_protocol.REGISTRY_SESSION_ID
        ):
            found.setdefault(entry[claude_code_protocol.REGISTRY_NAME].lower(), []).append(described(entry))
    return found


def strings(value: object) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield from strings(key)
            yield from strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from strings(item)


def inspected_text(tool_name: object, tool_input: dict[str, Any]) -> str | None:
    if tool_name == claude_code_protocol.SEND_MESSAGE:
        return text_lines.LINE_END.join(s for s in (tool_input.get(k) for k in SEND_FIELDS) if isinstance(s, str))
    if tool_name == claude_code_protocol.ARTIFACT_DATA:
        if tool_input.get(claude_code_protocol.ACTION) not in WRITE_ACTIONS:
            return None
        return text_lines.LINE_END.join(strings({k: tool_input.get(k) for k in WRITE_FIELDS}))
    if tool_name == claude_code_protocol.PUSH_NOTIFICATION:
        return text_lines.LINE_END.join(strings(tool_input))
    return None


def evaluate(
    tool_name: object,
    tool_input: object,
    registry_directory: str,
    *,
    files: RegistryFiles,
    session_name: Callable[[], re.Pattern[str]],
) -> tuple[str, messages.Text | None]:
    if not isinstance(tool_input, dict):
        return DEFER, None
    text = inspected_text(tool_name, tool_input)
    if text is None:
        return DEFER, None
    names = sorted({match.group().lower() for match in session_name().finditer(text)})
    if not names:
        return DEFER, None
    registry = registry_names(registry_directory, files=files)
    resolved = messages.joined(
        RESOLVED_JOIN,
        [
            messages.text(
                RESOLVED,
                name=name,
                sessions=NAMES_JOIN.join(registry[name]) if name in registry else messages.text(NO_LIVE_SESSION),
            )
            for name in names
        ],
    )
    return DENY, messages.text(REASON, names=NAMES_JOIN.join(names), resolved=resolved)
