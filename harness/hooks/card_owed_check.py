import functools
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from harness.hooks import (
    card_owed,
    command_history,
    gate_turn,
    master_session,
    parking_lot_commits,
    parking_lot_fields,
    stop_bugged,
)
from harness.ports import ErrorRecorder
from harness.shared import (
    allowed_paths,
    claude_code_protocol,
    claude_temp,
    deferred_pattern,
    gate_status,
    git_args,
    hook_errors,
    json_fields,
    messages,
    plain_words,
    pwsh_args,
    session_home,
    text_lines,
    tool_work,
    workspace_names,
)
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle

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
CHECKOUT = "checkout"
HEAD_REVISION = "HEAD"
PATHS_SEPARATOR = "--"
SET_ASIDE_WHOLE = ("add -A", "stash create")
APPLY = "apply"
APPLY_THREE_WAY = APPLY + " --3way"
UPDATE_REF = "update-ref"
DELETE_OPTION = "-d"
STASH_APPLY = "stash apply"
INDEX_OPTION = "--index"
SESSION_REFS = "refs/sessions/"
SPACED_GROUP = r"\s+(?:"


GIT_LEAD = (
    r"^\s*"
    + re.escape(git_args.GIT)
    + SPACED_GROUP
    + re.escape(tool_work.GIT_DIRECTORY_OPTION)
    + r"\s+(?:\"[^\"]*\"|\S+)\s+)?"
)
RE_CATCH_UP = deferred_pattern.deferred(
    lambda: re.compile(
        GIT_LEAD + r"(?:" + "|".join(plain_words.spaced_phrase(verb) for verb in CATCH_UP_VERBS) + r")\b"
    )
)
RE_REVERT = deferred_pattern.deferred(
    lambda: re.compile(
        GIT_LEAD
        + r"(?:"
        + plain_words.spaced_phrase(RESTORE)
        + r"\b|"
        + re.escape(CHECKOUT)
        + SPACED_GROUP
        + re.escape(HEAD_REVISION)
        + r"\s+)?"
        + re.escape(PATHS_SEPARATOR)
        + r"\s)"
    )
)
RE_SET_ASIDE = deferred_pattern.deferred(
    lambda: re.compile(
        GIT_LEAD
        + r"(?:"
        + "|".join(plain_words.spaced_phrase(command) + r"\s*$" for command in SET_ASIDE_WHOLE)
        + r"|"
        + plain_words.spaced_phrase(UPDATE_REF)
        + SPACED_GROUP
        + re.escape(DELETE_OPTION)
        + r"\s+)?"
        + re.escape(SESSION_REFS)
        + r"|"
        + plain_words.spaced_phrase(APPLY_THREE_WAY)
        + r"\s+\S"
        + r"|"
        + plain_words.spaced_phrase(STASH_APPLY)
        + r"(?:\s+"
        + re.escape(INDEX_OPTION)
        + r")?\s+"
        + re.escape(SESSION_REFS)
        + r")"
    )
)
RE_ABSOLUTE_PATH = deferred_pattern.deferred(lambda: re.compile(r"[A-Za-z]:[\\/][^\"'\s]*"))


@dataclass(frozen=True)
class Owing:
    cards: card_owed.Cards
    master: bool
    own_page: Callable[[str], str | None]
    scratch_root: str
    record: ErrorRecorder
    launch_refused: Callable[[str, handle.Session], messages.Text | None]


def process_owing(adapters: Adapters) -> Owing:
    from harness.hooks import session_obligations

    return Owing(
        cards=card_owed.process_cards(adapters),
        master=master_session.runs_as(master_session.MASTER_SESSION_VARIABLE, adapters.environ),
        own_page=functools.partial(session_obligations.recorded_parking_url, obligations=adapters),
        scratch_root=claude_temp.scratch_root_in(adapters.environ, adapters.files),
        record=adapters.record,
        launch_refused=functools.partial(launch_refusal_for_card, adapters=adapters),
    )


def scratch_write(tool_name: object, tool_input: dict[str, Any], scratch_root: str) -> bool:
    path = json_fields.text(tool_input, claude_code_protocol.FILE_PATH)
    if tool_name not in FILE_TOOLS or not path:
        return False
    root = os.path.normcase(os.path.normpath(scratch_root))
    target = os.path.normcase(os.path.normpath(path))
    return allowed_paths.beneath(target, root) and claude_code_protocol.SCRATCHPAD_FOLDER in target[len(root) :].split(
        os.sep
    )


def discharges(tool_name: object, tool_input: dict[str, Any], scratch_root: str) -> bool:
    if tool_name in DISCHARGING_TOOLS or scratch_write(tool_name, tool_input, scratch_root):
        return True
    command = json_fields.text(tool_input, claude_code_protocol.COMMAND)
    return (
        tool_name in tool_work.SHELL_TOOLS
        and command is not None
        and (
            any(name in command for name in DISCHARGING_COMMANDS)
            or bool(RE_CATCH_UP.match(command))
            or tool_work.read_only_command(command)
            or bool(RE_REVERT.match(command))
            or bool(RE_SET_ASIDE.match(command))
            or command_history.ruff_run_kind(command) is not None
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
    elif tool_name in tool_work.SHELL_TOOLS:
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
    if tool_name not in tool_work.SHELL_TOOLS:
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


STARTING_CARD_REFUSED = messages.Message(
    "card_owed_check.STARTING_CARD_REFUSED",
    "Blocked: this card shows a gate starting on {checkout}, but the launch check would refuse that launch now. Take "
    "the step it names first, then publish the card and launch, so the page never shows a gate the launch check "
    "will refuse. The launch check says: {reason}",
)


def starting_checkouts(tool_name: object, arguments: dict[str, Any]) -> list[str]:
    if tool_name != claude_code_protocol.ARTIFACT_DATA:
        return []
    from harness.hooks import invoke_card_publish_record

    found = []
    for entry in invoke_card_publish_record.writes(arguments):
        data = entry.get(claude_code_protocol.DOCUMENT_DATA)
        if (
            entry.get(claude_code_protocol.COLLECTION) == parking_lot_fields.COMMITS
            and isinstance(data, dict)
            and data.get(parking_lot_commits.GATESTATE) == parking_lot_commits.RUNNING
        ):
            checkout = json_fields.text(data, parking_lot_commits.CHECKOUT)
            found.extend([checkout] if checkout else [])
    return found


def launch_command(checkout: str) -> str:
    return pwsh_args.FILE_COMMAND.format(os.path.join(checkout, workspace_names.GATE_PS1))


def launch_refusal_for_card(checkout: str, transcript: handle.Session, *, adapters: Adapters) -> messages.Text | None:
    from harness.hooks import gate_cadence_check

    refusal = gate_cadence_check.ruff_refusal(
        launch_command(checkout),
        transcript,
        session_home.workspace_root(adapters.environ),
        cadence=gate_cadence_check.process_cadence(adapters),
    )
    if refusal is None:
        return None
    _, reason = refusal
    return reason


def starting_card_refusal(
    tool_name: object, arguments: dict[str, Any], transcript: handle.Session, owing: Owing
) -> tuple[str, messages.Text] | None:
    if not transcript:
        return None
    for checkout in starting_checkouts(tool_name, arguments):
        reason = owing.launch_refused(checkout, transcript)
        if reason is not None:
            return DENY, messages.text(STARTING_CARD_REFUSED, checkout=checkout, reason=reason)
    return None


def refusal(lines: Sequence[messages.Text]) -> tuple[str, messages.Text]:
    listed = messages.joined(text_lines.LINE_END, [messages.text(OWED_LINE, line=line) for line in lines])
    return DENY, messages.text(REFUSAL, lines=listed)


def evaluate(
    tool_name: object,
    tool_input: object,
    session_id: object,
    transcript: handle.Session,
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
        premature = starting_card_refusal(tool_name, arguments, transcript, owing)
    except Exception as hook_error:
        hook_errors.record_through(owing, hook_error)
        return None
    if premature:
        return premature
    if unshown:
        return DENY, unshown
    launches = launched_checkout(tool_name, arguments) is not None
    if discharges(tool_name, arguments, owing.scratch_root) and not launches:
        return None
    found = owed_cards(tool_name, arguments, session_id, owing)
    if found is None:
        return None
    if launches:
        untold = card_owed.untold_waiters(found)
        return refusal(untold) if untold else None
    return owed_refusal(tool_name, arguments, session_id, transcript, found, turns=turns)


def writes_into_a_card(tool_input: object, session_id: object, *, owing: Owing | Adapters) -> bool:
    arguments = tool_input if isinstance(tool_input, dict) else {}
    path = json_fields.text(arguments, claude_code_protocol.FILE_PATH) or json_fields.text(
        arguments, claude_code_protocol.NOTEBOOK_PATH
    )
    if not isinstance(session_id, str) or not session_id or not path:
        return False
    owing = built(owing, process_owing)
    return any(
        isinstance(checkout := entry.get(parking_lot_commits.CHECKOUT), str)
        and bool(checkout)
        and card_owed.inside(path, checkout)
        for _, entry in owing.cards.held_messages(session_id)
    )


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
    transcript: handle.Session,
    found: list[messages.Text],
    *,
    turns: gate_turn.Turns | None,
) -> tuple[str, messages.Text] | None:
    handover = gate_turn.handover_owed(session_id, transcript, turns) if turns is not None else []
    if handover:
        return refusal([*found, *handover])
    if not found:
        return None
    checkouts = card_owed.owed_checkouts(found)
    if checkouts is not None and elsewhere(tool_name, arguments, checkouts):
        return None
    return refusal(found)
