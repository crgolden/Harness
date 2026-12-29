import functools
import os
from collections.abc import Callable, Iterable
from typing import Any, NamedTuple

from harness.ports import Ran
from harness.shared import git_args, plain_words, run_output, side_by_side

ARGUMENTS = (
    git_args.CONFIG_OPTION,
    git_args.NO_FSMONITOR,
    git_args.STATUS,
    git_args.PORCELAIN + "=v2",
    "--branch",
    git_args.NO_RENAMES,
    "--untracked-files=all",
    "-z",
)
SEPARATOR = "\0"
HEADER = "# "
COMMIT_HEADER = HEADER + "branch.oid "
ORDINARY_ENTRY = "1"
UNMERGED_ENTRY = "u"
UNTRACKED_ENTRY = "?"
FIELDS_BEFORE_PATH = {ORDINARY_ENTRY: 8, UNMERGED_ENTRY: 10, UNTRACKED_ENTRY: 1}
FOLDER_END = "/"
ONE_SPLIT = 1

READINGS: list[dict[str, Any]] = []


class Ahead(NamedTuple):
    stamp: Any
    status: Callable[[], Any]


AHEAD: dict[str, Ahead] = {}
EARLY: dict[str, Ahead] = {}
PLANNED: list[Callable[[], None]] = []
UNPLANNED: set[str] = set()


def begin_decision() -> None:
    READINGS[:] = [{}]
    AHEAD.clear()
    AHEAD.update(EARLY)
    PLANNED.clear()
    UNPLANNED.clear()


def end_decision() -> None:
    READINGS.clear()
    AHEAD.clear()
    EARLY.clear()
    PLANNED.clear()
    UNPLANNED.clear()


def checkout_key(checkout: str) -> str:
    return os.path.normcase(os.path.abspath(checkout))


def begun[Status: Ran](
    checkouts: Iterable[str], ask: Callable[[str], Status], stamp: Callable[[str], object]
) -> dict[str, Ahead]:
    unread = {key: checkout for checkout in checkouts if (key := checkout_key(checkout)) not in AHEAD}
    stamps = [stamp(checkout) for checkout in unread.values()]
    statuses = side_by_side.started(ask, list(unread.values()))
    return dict(zip(unread, map(Ahead, stamps, statuses, strict=True), strict=True))


def read_ahead[Status: Ran](
    checkouts: Iterable[str], ask: Callable[[str], Status], stamp: Callable[[str], object]
) -> None:
    AHEAD.update(begun(checkouts, ask, stamp))


def start_early[Status: Ran](
    checkouts: Iterable[str], ask: Callable[[str], Status], stamp: Callable[[str], object]
) -> None:
    EARLY.update(begun(checkouts, ask, stamp))


def plan_ahead[Status: Ran](
    checkouts: Iterable[str], ask: Callable[[str], Status], stamp: Callable[[str], object]
) -> None:
    PLANNED.append(functools.partial(read_ahead, list(checkouts), ask, stamp))


def start_planned() -> None:
    while PLANNED:
        PLANNED.pop()()


def finish_ahead() -> None:
    for ahead in AHEAD.values():
        ahead.status()


def is_ahead(checkout: str) -> bool:
    return checkout_key(checkout) in AHEAD


def stamp_ahead(checkout: str) -> Any:
    ahead = AHEAD.get(checkout_key(checkout))
    return None if ahead is None else ahead.stamp


def status_ahead(checkout: str) -> Callable[[], Any] | None:
    key = checkout_key(checkout)
    ahead = AHEAD.get(key) or EARLY.get(key)
    return None if ahead is None else ahead.status


def leave_unplanned(checkouts: Iterable[str]) -> None:
    UNPLANNED.update(map(checkout_key, checkouts))


def read_checkouts() -> list[str]:
    return sorted(next(iter(READINGS), {}).keys() - UNPLANNED)


def already_read(checkout: str) -> bool:
    return any(checkout_key(checkout) in readings for readings in READINGS)


def read_all[Status: Ran](checkouts: Iterable[str], ask: Callable[[str], Status]) -> dict[str, Status]:
    keys = {checkout: checkout_key(checkout) for checkout in checkouts}
    readings: dict[str, Any] = next(iter(READINGS), {})
    unread = {key: checkout for checkout, key in keys.items() if key not in readings}
    if unread:
        start_planned()
    unasked = {key: checkout for key, checkout in unread.items() if key not in AHEAD}
    readings.update(zip(unasked, side_by_side.answers(ask, list(unasked.values())), strict=True))
    readings.update({key: AHEAD[key].status() for key in unread if key in AHEAD})
    return {checkout: readings[key] for checkout, key in keys.items()}


def read[Status: Ran](checkout: str, ask: Callable[[str], Status]) -> Status:
    return read_all([checkout], ask)[checkout]


def read_afresh[Status: Ran](checkout: str, ask: Callable[[str], Status]) -> Status:
    for readings in READINGS:
        readings.pop(checkout_key(checkout), None)
    AHEAD.pop(checkout_key(checkout), None)
    return read(checkout, ask)


def printed_lines(printed: str) -> list[str]:
    return [line for line in printed.split(SEPARATOR) if line]


def commits(printed: str) -> list[str]:
    return [line for line in printed_lines(printed) if line.startswith(COMMIT_HEADER)]


def entries(printed: str) -> list[str]:
    return [line for line in printed_lines(printed) if not line.startswith(HEADER)]


def entry_path(entry: str) -> str | None:
    kind, *_ = entry.split(plain_words.SPACE, ONE_SPLIT)
    before = FIELDS_BEFORE_PATH.get(kind)
    if before is None:
        return None
    *_, path = entry.split(plain_words.SPACE, before)
    return path


def changed_paths(status: Ran) -> list[str] | None:
    printed = run_output.succeeded_output(status)
    if printed is None:
        return None
    return [path for entry in entries(printed) if (path := entry_path(entry)) is not None]
