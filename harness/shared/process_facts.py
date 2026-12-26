import re
from dataclasses import dataclass
from datetime import timedelta

from harness.shared import deferred_pattern

NO_PROCESS = 0
SIGNAL_DELIVERED = "delivered"
SIGNAL_REFUSED = "refused"
SIGNAL_NO_PROCESS = "no-process"
PROC_NAME_END = ")"
STATE_FIELD = 0
ZOMBIE_STATE = "Z"
DEAD_STATE = "X"
GONE_STATES = frozenset({ZOMBIE_STATE, DEAD_STATE})
START_TICKS_FIELD = 19
UPTIME_FIELD = 0
RE_ELAPSED = deferred_pattern.deferred(
    lambda: re.compile(r"\s*(?:(?:(?P<days>\d+)-)?(?P<hours>\d+):)?(?P<minutes>\d+):(?P<seconds>\d+)\s*")
)


@dataclass(frozen=True)
class Liveness:
    opened: bool
    access_denied: bool
    active: bool


def may_signal(pid: int) -> bool:
    return pid > NO_PROCESS


def field_after_name(stat_text: str | None, field: int) -> str | None:
    if stat_text is None:
        return None
    _, _, after_name = stat_text.rpartition(PROC_NAME_END)
    fields = after_name.split()
    return fields[field] if len(fields) > field else None


def run_state(stat_text: str | None) -> str | None:
    return field_after_name(stat_text, STATE_FIELD)


def age_from_proc(stat_text: str | None, uptime_text: str | None, ticks_per_second: int) -> float | None:
    ticks = field_after_name(stat_text, START_TICKS_FIELD)
    if ticks is None or not uptime_text:
        return None
    return float(uptime_text.split()[UPTIME_FIELD]) - int(ticks) / ticks_per_second


def age_from_elapsed(text: str | None) -> float | None:
    found = RE_ELAPSED.fullmatch(text) if text else None
    if found is None:
        return None
    parts = {name: int(value) for name, value in found.groupdict().items() if value}
    return timedelta(**parts).total_seconds()


def liveness(signal: str, stat_text: str | None) -> Liveness:
    if signal == SIGNAL_REFUSED:
        return Liveness(opened=False, access_denied=True, active=False)
    if signal != SIGNAL_DELIVERED:
        return Liveness(opened=False, access_denied=False, active=False)
    return Liveness(opened=True, access_denied=False, active=run_state(stat_text) not in GONE_STATES)
