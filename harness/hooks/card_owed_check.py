import functools
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from harness.hooks import card_owed, gate_turn, master_session, stop_bugged, tool_work, transcript_scan
from harness.ports import ErrorRecorder
from harness.shared import (
    claude_code_protocol,
    claude_temp,
    gate_status,
    git_args,
    hook_errors,
    json_fields,
    messages,
    plain_words,
    text_lines,
)
from harness.shared.adapter_set import Adapters, built

DISCHARGING_TOOLS = (
    claude_code_protocol.READ,
    claude_code_protocol.GREP,
    claude_code_protocol.GLOB,
    claude_code_protocol.ARTIFACT_DATA,
    claude_code_protocol.SEND_MESSAGE,
    claude_code_protocol.TOOL_SEARCH,
)
DISCHARGING_COMMANDS = (
    "parking_lot.py",
    "declaration_cli.py",
    "Join-GateQueue.ps1",
    "gate_status_cli.py",
    gate_status.LANDING_ENTRY,
    "gate.ps1",
    stop_bugged.REVIEW_SCRIPT,
)
SHELL_TOOLS = (claude_code_protocol.POWERSHELL, claude_code_protocol.BASH)
PUBLISH_ACTION = "publish"
FILE_TOOLS = (claude_code_protocol.WRITE, claude_code_protocol.EDIT)
DENY = "deny"
OWED_LINE = messages.Message("card_owed_check.OWED_LINE", "- {line}")

REFUSAL = messages.Message(
    "card_owed_check.REFUSAL",
    "Blocked: a commit card is owed. The operator reads the parking-lot page, not the chat, to know when a change "
    "can be committed, so every gate verdict reaches its card before any other work:\n{lines}",
)

CATCH_UP_VERBS = ("fetch", "merge", "pull", "rebase", git_args.STATUS)
RESTORE = "restore"
CHECKOUT_PATHS = "checkout --"
SET_ASIDE_WHOLE = ("add -A", "stash create", "reset --hard")
UPDATE_REF = "update-ref"
DELETE_OPTION = "-d"
STASH_APPLY = "stash apply --index"
SESSION_REFS = "refs/sessions/"


def spaced(phrase: str) -> str:
    return plain_words.WHITESPACE_RUN.join(re.escape(part) for part in phrase.split())


GIT_LEAD = (
    r"^\s*"
    + re.escape(git_args.GIT)
    + r"\s+(?:"
    + re.escape(tool_work.GIT_DIRECTORY_OPTION)
    + r"\s+(?:\"[^\"]*\"|\S+)\s+)?"
)
RE_CATCH_UP = re.compile(GIT_LEAD + r"(?:" + "|".join(spaced(verb) for verb in CATCH_UP_VERBS) + r")\b")
RE_REVERT = re.compile(GIT_LEAD + r"(?:" + spaced(RESTORE) + r"\b|" + spaced(CHECKOUT_PATHS) + r"\s)")
RE_SET_ASIDE = re.compile(
    GIT_LEAD
    + r"(?:"
    + "|".join(spaced(command) + r"\s*$" for command in SET_ASIDE_WHOLE)
    + r"|"
    + spaced(UPDATE_REF)
    + r"\s+(?:"
    + re.escape(DELETE_OPTION)
    + r"\s+)?"
    + re.escape(SESSION_REFS)
    + r"|"
    + spaced(STASH_APPLY)
    + r"\s+"
    + re.escape(SESSION_REFS)
    + r")"
)
RE_ABSOLUTE_PATH = re.compile(r"[A-Za-z]:[\\/][^\"'\s]*")


@dataclass(frozen=True)
class Owing:
    cards: card_owed.Cards
    master: bool
    own_page: Callable[[str], str | None]
    scratch_root: str
    record: ErrorRecorder


def process_owing(adapters: Adapters) -> Owing:
    from harness.hooks import session_obligations

    return Owing(
        cards=card_owed.process_cards(adapters),
        master=master_session.runs_as(master_session.MASTER_SESSION_VARIABLE, adapters.environ),
        own_page=functools.partial(session_obligations.recorded_parking_url, obligations=adapters),
        scratch_root=claude_temp.scratch_root_in(adapters.environ, adapters.files),
        record=adapters.record,
    )


def scratch_write(tool_name: object, tool_input: dict[str, Any], scratch_root: str) -> bool:
    path = json_fields.text(tool_input, claude_code_protocol.FILE_PATH)
    if tool_name not in FILE_TOOLS or not path:
        return False
    root = os.path.normcase(os.path.normpath(scratch_root))
    target = os.path.normcase(os.path.normpath(path))
    return target.startswith(root + os.sep) and claude_code_protocol.SCRATCHPAD_FOLDER in target[len(root) :].split(
        os.sep
    )


def discharges(tool_name: object, tool_input: dict[str, Any], scratch_root: str) -> bool:
    if tool_name in DISCHARGING_TOOLS or scratch_write(tool_name, tool_input, scratch_root):
        return True
    command = json_fields.text(tool_input, claude_code_protocol.COMMAND)
    return (
        tool_name in SHELL_TOOLS
        and command is not None
        and (
            any(name in command for name in DISCHARGING_COMMANDS)
            or bool(RE_CATCH_UP.match(command))
            or tool_work.read_only_command(command)
            or bool(RE_REVERT.match(command))
            or bool(RE_SET_ASIDE.match(command))
            or transcript_scan.ruff_run_kind(command) is not None
        )
    )


def own_page_publish(tool_name: object, tool_input: dict[str, Any], own_page: str | None) -> bool:
    action = tool_input.get(claude_code_protocol.ACTION)
    return (
        tool_name == claude_code_protocol.ARTIFACT
        and bool(own_page)
        and tool_input.get(claude_code_protocol.ARTIFACT_URL) == own_page
        and action in (None, PUBLISH_ACTION)
        and not tool_input.get(claude_code_protocol.ARTIFACT_ASSET)
    )


def elsewhere(tool_name: object, tool_input: dict[str, Any], checkouts: list[str]) -> bool:
    if tool_name in FILE_TOOLS:
        path = json_fields.text(tool_input, claude_code_protocol.FILE_PATH)
        paths = [path] if path else []
    elif tool_name in SHELL_TOOLS:
        command = json_fields.text(tool_input, claude_code_protocol.COMMAND)
        paths = RE_ABSOLUTE_PATH.findall(command) if command else []
    else:
        return False
    return (
        bool(paths)
        and all(os.path.isabs(path) for path in paths)
        and not any(card_owed.inside(path, checkout) for path in paths for checkout in checkouts)
    )


def launched_checkout(tool_name: object, tool_input: dict[str, Any]) -> str | None:
    if tool_name not in SHELL_TOOLS:
        return None
    return card_owed.launch_checkout(json_fields.text(tool_input, claude_code_protocol.COMMAND))


def unshown_change(tool_name: object, arguments: dict[str, Any], session_id: str, owing: Owing) -> messages.Text | None:
    checkout = launched_checkout(tool_name, arguments)
    if checkout is not None:
        return card_owed.launch_unshown(session_id, checkout, owing.cards)
    written = json_fields.text(arguments, claude_code_protocol.FILE_PATH) if tool_name in FILE_TOOLS else None
    if not written or scratch_write(tool_name, arguments, owing.scratch_root):
        return None
    return card_owed.edit_unshown(session_id, written, owing.cards)


def refusal(lines: Sequence[messages.Text]) -> tuple[str, messages.Text]:
    listed = messages.joined(text_lines.LINE_END, [messages.text(OWED_LINE, line=line) for line in lines])
    return DENY, messages.text(REFUSAL, lines=listed)


def evaluate(
    tool_name: object,
    tool_input: object,
    session_id: object,
    transcript_path: object = None,
    *,
    turns: gate_turn.Turns | None = None,
    owing: Owing | Adapters,
) -> tuple[str, messages.Text] | None:
    arguments = tool_input if isinstance(tool_input, dict) else {}
    if not isinstance(session_id, str) or not session_id:
        return None
    try:
        owing = built(owing, process_owing)
        if owing.master:
            return None
        unshown = unshown_change(tool_name, arguments, session_id, owing)
    except Exception as hook_error:
        hook_errors.record_through(owing, hook_error)
        return None
    if unshown:
        return DENY, unshown
    if discharges(tool_name, arguments, owing.scratch_root):
        return None
    found = owed_cards(tool_name, arguments, session_id, owing)
    if found is None:
        return None
    return owed_refusal(tool_name, arguments, session_id, transcript_path, found, turns=turns, owing=owing)


def owed_cards(
    tool_name: object, arguments: dict[str, Any], session_id: str, owing: Owing
) -> list[messages.Text] | None:
    try:
        if tool_name == claude_code_protocol.ARTIFACT and own_page_publish(
            tool_name, arguments, owing.own_page(session_id)
        ):
            return None
        return card_owed.owed(session_id, owing.cards)
    except Exception as hook_error:
        owing.record(hook_error)
        return None


def owed_refusal(
    tool_name: object,
    arguments: dict[str, Any],
    session_id: str,
    transcript_path: object,
    found: list[messages.Text],
    *,
    turns: gate_turn.Turns | None,
    owing: Owing,
) -> tuple[str, messages.Text] | None:
    handover = gate_turn.handover_owed(session_id, transcript_path, turns) if turns is not None else []
    if handover:
        return refusal([*found, *handover])
    if not found:
        return None
    checkouts = card_owed.owed_checkouts(session_id, found, owing.cards)
    if checkouts is not None and elsewhere(tool_name, arguments, checkouts):
        return None
    return refusal(found)
