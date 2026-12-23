import json
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.hooks import stop_tokens
from harness.shared import atomic_write, claude_code_protocol, json_fields, plain_words, text_lines
from harness.shared.adapter_set import Adapters
from harness.transcripts import handle, session

TEXT_START = 0
QUOTE_PAIR = 2
UNPAIRED_QUOTE = 1
GOAL_GROUP = 1

GOAL_JSON = ".goal.json"

COMMAND = "command"
TEXT_PIN = "text"

QUOTE_MARKS = (plain_words.DOUBLE_QUOTE, plain_words.CURLY_OPEN, plain_words.CURLY_CLOSE)
RE_QUOTE_MARK = re.compile("[" + "".join(QUOTE_MARKS) + "]")
RE_PEER_MESSAGE = re.compile(re.escape(claude_code_protocol.PEER_MESSAGE_OPEN) + r"\b", re.IGNORECASE)
RETIRING_WORDS = ("none", "clear", "cleared", "retire", "retired", "unset", "off")
RE_GOAL_RETIRED = re.compile(r"^[\s*_`\-]*(" + "|".join(RETIRING_WORDS) + r")[\s.!]*$", re.IGNORECASE)
RE_NOT_ALNUM = re.compile(r"[^a-z0-9]+")

type Record = dict[str, Any]


class PinFiles(ports.LatchFiles, ports.FileChecks, Protocol): ...


@dataclass(frozen=True)
class Pins:
    files: PinFiles
    events: Callable[[handle.Session], list[session.GoalEvent] | None]
    verdict: Callable[[handle.Session], bool | None]


def normalised_words(text: str) -> str:
    return plain_words.SPACE + RE_NOT_ALNUM.sub(plain_words.SPACE, text.lower()).strip() + plain_words.SPACE


def goal_pin(text: str | None) -> str | None:
    if text is None:
        return None
    for match in stop_tokens.RE_GOAL_LINE.finditer(text):
        opened = len(RE_QUOTE_MARK.findall(text, TEXT_START, match.start())) % QUOTE_PAIR == UNPAIRED_QUOTE
        if not (opened and RE_QUOTE_MARK.search(text, match.start(GOAL_GROUP))):
            return match.group(GOAL_GROUP)
    return None


def absorb(state: Record, event: session.GoalEvent) -> None:
    if isinstance(event, session.GoalStatus):
        if event.met is True:
            state[COMMAND] = None
        elif event.met is False and event.condition is not None:
            state[COMMAND] = event.condition
        return
    pin_text(state, event.text)


def pin_text(state: Record, text: str | None) -> None:
    pin = goal_pin(text) if text else None
    if pin:
        state[TEXT_PIN] = None if RE_GOAL_RETIRED.match(pin) else pin


def in_force(state: Record) -> str | None:
    return state.get(COMMAND) or state.get(TEXT_PIN)


def unpinned() -> Record:
    return {COMMAND: None, TEXT_PIN: None}


def latch_path(state_root: str | None, session_id: str | None, transcript: handle.Session) -> str | None:
    if not state_root:
        return None
    return os.path.join(state_root, session.safe_id(transcript, session_id) + GOAL_JSON)


def read_latch(path: str, files: PinFiles) -> Record | None:
    try:
        state = json.loads(files.read_text(path))
    except OSError, ValueError, TypeError:
        return None
    if not isinstance(state, dict) or not all(key in state for key in unpinned()):
        return None
    return state


def write_latch(path: str, state: Record, files: PinFiles) -> None:
    try:
        atomic_write.write(
            path, json.dumps(state, separators=json_fields.COMPACT_SEPARATORS).encode(text_lines.UTF8), files
        )
    except OSError:
        return


def goal_in_force(
    transcript: handle.Session, state_root: str | None = None, session_id: str | None = None, *, pins: Pins
) -> str | None:
    events = pinned_events(transcript, pins)
    return in_force_of(events, latch_path(state_root, session_id, transcript), pins.files)


def pinned_events(transcript: handle.Session, pins: Pins) -> list[session.GoalEvent] | None:
    return pins.events(transcript) if transcript else None


def goal_set_time(transcript: handle.Session, pins: Pins) -> float | None:
    events = pins.events(transcript) if transcript else None
    if events is None:
        return None
    state = unpinned()
    current: str | None = None
    since: float | None = None
    for event in events:
        absorb(state, event)
        goal = in_force(state)
        if goal != current:
            current = goal
            since = event.at.timestamp() if event.at is not None else None
    return since if current else None


def active_goal_command(
    transcript: handle.Session, state_root: str | None = None, session_id: str | None = None, *, pins: Pins
) -> str | None:
    state = goal_state(transcript, state_root, session_id, pins=pins)
    return state.get(COMMAND) if state else None


def goal_state(
    transcript: handle.Session, state_root: str | None = None, session_id: str | None = None, *, pins: Pins
) -> Record | None:
    events = pinned_events(transcript, pins)
    return state_of(events, latch_path(state_root, session_id, transcript), pins.files)


def state_of(events: Sequence[session.GoalEvent] | None, path: str | None, files: PinFiles) -> Record | None:
    latched = read_latch(path, files) if path else None
    if events is None:
        return latched
    state = pinned_state(events)
    if path and state != latched:
        write_latch(path, state, files)
    return state


def in_force_of(events: Sequence[session.GoalEvent] | None, path: str | None, files: PinFiles) -> str | None:
    state = state_of(events, path, files)
    return in_force(state) if state else None


def pinned_state(events: Sequence[session.GoalEvent]) -> Record:
    state = unpinned()
    for event in events:
        absorb(state, event)
    return state


def goal_achieved(events: Sequence[session.GoalEvent]) -> bool:
    statuses = [
        event
        for event in events
        if isinstance(event, session.GoalStatus)
        and (event.met is True or (event.met is False and event.condition is not None))
    ]
    return bool(statuses) and statuses[-1].met is True and not in_force(pinned_state(events))


def stop_verdict(transcript: handle.Session, pins: Pins) -> bool | None:
    return pins.verdict(transcript) if transcript else None


def process_pins(adapters: Adapters) -> Pins:
    def events(transcript: handle.Session) -> list[session.GoalEvent] | None:
        return session.otherwise(session.goal_events(transcript, transcripts=adapters), None)

    def verdict(transcript: handle.Session) -> bool | None:
        return session.otherwise(session.stop_goal_verdict(transcript, transcripts=adapters), None)

    return Pins(files=adapters.files, events=events, verdict=verdict)
