from harness import ports
from harness.shared import utc_marks

START_RESOLUTION_SECONDS = 2.0


def written_at(milliseconds: object) -> float | None:
    return milliseconds / utc_marks.MILLISECONDS_PER_SECOND if isinstance(milliseconds, (int, float)) else None


def began_after(state: ports.ProcessState, written: float | None) -> bool:
    return state.began is not None and written is not None and state.began > written + START_RESOLUTION_SECONDS


def runs(state: ports.ProcessState, started: object, written: float | None = None) -> bool:
    if not state.opened:
        return state.access_denied
    if started is not None and state.created is not None and str(state.created) != str(started):
        return False
    return state.active and not began_after(state, written)
