from collections.abc import Callable
from dataclasses import dataclass

from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle, session


@dataclass(frozen=True)
class Turns:
    origin: Callable[[handle.Session], session.TurnOrigin | None]


def turn_state(transcript: handle.Session, *, turns: Turns | Adapters) -> session.TurnOrigin | None:
    turns = built(turns, process_turns)
    return turns.origin(transcript) if transcript else None


def current_turn_origin(transcript: handle.Session, *, turns: Turns | Adapters) -> str | None:
    state = turn_state(transcript, turns=turns)
    return None if state is None else state.kind


def holds_writes(transcript: handle.Session, *, turns: Turns | Adapters) -> bool:
    state = turn_state(transcript, turns=turns)
    return state is not None and state.typed is False


def process_turns(adapters: Adapters) -> Turns:
    def origin(transcript: handle.Session) -> session.TurnOrigin | None:
        found = session.turn_origin(transcript, transcripts=adapters)
        return None if found is session.Unavailable.MISSING else session.otherwise(found, session.UNOPENED)

    return Turns(origin=origin)
