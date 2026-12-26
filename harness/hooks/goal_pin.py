import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol

from harness import ports
from harness.shared import atomic_write, deferred_pattern, json_fields, plain_words, text_lines
from harness.shared.adapter_set import Adapters
from harness.transcripts import handle, session

GOAL_JSON = ".goal.json"

COMMAND = "command"
TEXT_PIN = "text"

RETIRING_WORDS = ("none", "clear", "cleared", "retire", "retired", "unset", "off")
RE_GOAL_RETIRED = deferred_pattern.deferred(
    lambda: re.compile(r"^[\s*_`\-]*(" + "|".join(RETIRING_WORDS) + r")[\s.!]*$", re.IGNORECASE)
)
RE_NOT_ALNUM = deferred_pattern.deferred(lambda: re.compile(r"[^a-z0-9]+"))

type Record = dict[str, Any]


class PinFiles(ports.LatchFiles, ports.FileChecks, Protocol): ...


@dataclass(frozen=True)
class Pins:
    files: PinFiles
    set_at: Callable[[handle.Session], datetime | None]
    pinned: Callable[[handle.Session], session.PinnedGoal | None]
    verdict: Callable[[handle.Session], bool | None]


def normalised_words(text: str) -> str:
    return plain_words.SPACE + RE_NOT_ALNUM.sub(plain_words.SPACE, text.lower()).strip() + plain_words.SPACE


def pin_goal(state: Record, pin: str | None) -> None:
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
    return in_force_of(pinned_read(transcript, pins), latch_path(state_root, session_id, transcript), pins.files)


def pinned_read(transcript: handle.Session, pins: Pins) -> session.PinnedGoal | None:
    return pins.pinned(transcript) if transcript else None


def goal_set_time(transcript: handle.Session, pins: Pins) -> float | None:
    pinned = pinned_read(transcript, pins)
    if pinned is None or not in_force(pinned_of(pinned)):
        return None
    since = pins.set_at(transcript)
    return None if since is None else since.timestamp()


def active_goal_command(
    transcript: handle.Session, state_root: str | None = None, session_id: str | None = None, *, pins: Pins
) -> str | None:
    state = goal_state(transcript, state_root, session_id, pins=pins)
    return state.get(COMMAND) if state else None


def goal_state(
    transcript: handle.Session, state_root: str | None = None, session_id: str | None = None, *, pins: Pins
) -> Record | None:
    return state_of(pinned_read(transcript, pins), latch_path(state_root, session_id, transcript), pins.files)


def state_of(pinned: session.PinnedGoal | None, path: str | None, files: PinFiles) -> Record | None:
    latched = read_latch(path, files) if path else None
    if pinned is None:
        return latched
    state = pinned_of(pinned)
    if path and state != latched:
        write_latch(path, state, files)
    return state


def in_force_of(pinned: session.PinnedGoal | None, path: str | None, files: PinFiles) -> str | None:
    state = state_of(pinned, path, files)
    return in_force(state) if state else None


def pinned_of(pinned: session.PinnedGoal) -> Record:
    state = unpinned()
    state[COMMAND] = pinned.command
    pin_goal(state, pinned.pin)
    return state


def goal_achieved(pinned: session.PinnedGoal) -> bool:
    return pinned.achieved and not in_force(pinned_of(pinned))


def stop_verdict(transcript: handle.Session, pins: Pins) -> bool | None:
    return pins.verdict(transcript) if transcript else None


def process_pins(adapters: Adapters) -> Pins:
    def set_at(transcript: handle.Session) -> datetime | None:
        return session.otherwise(session.goal_set_at(transcript, transcripts=adapters), None)

    def pinned(transcript: handle.Session) -> session.PinnedGoal | None:
        return session.otherwise(session.pinned_goal(transcript, transcripts=adapters), None)

    def verdict(transcript: handle.Session) -> bool | None:
        return session.otherwise(session.stop_goal_verdict(transcript, transcripts=adapters), None)

    return Pins(files=adapters.files, set_at=set_at, pinned=pinned, verdict=verdict)
