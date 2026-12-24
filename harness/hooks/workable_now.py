import functools
import hashlib
import json
import os
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from harness import ports
from harness.shared import messages, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.transcripts import handle

WORKABLE_SUFFIX = ".workable.json"
LISTING = messages.Message(
    "workable_now.LISTING", "Workable now, so this stop is not a wait: {items}. Take the first one with a tool call."
)
REPEAT_REASON = messages.Message(
    "workable_now.REPEAT_REASON",
    "ejected: this stop repeats the last one with nothing done between them while these stay workable: "
    "{items}. The turn ends here rather than repeat the same text again; the session takes them up when the "
    "operator writes.",
)
PAGE_WRITE = "db_write set"
ITEM_LEAD = messages.Message("workable_now.ITEM_LEAD", "the declared item {item}")
EXPIRED_LEAD = messages.Message("workable_now.EXPIRED_LEAD", "a wait whose cause is gone: {wait}")
OWED_LEAD = messages.Message("workable_now.OWED_LEAD", "owed by a gate verdict: {line}")
ITEM_JOIN = "; "
FINGERPRINT = "fingerprint"
WORK = "work"
MARKER = "marker"

type Work = list[int | str]


class StateFiles(ports.TextFiles, Protocol):
    def make_dirs(self, path: str) -> None: ...


@dataclass(frozen=True)
class Workable:
    item_or_holds: Callable[[handle.Session], tuple[str | None, str | None, Any]]
    owed: Callable[[str], Sequence[str]]
    is_master: Callable[[], bool]
    holds_writes: Callable[[handle.Session], bool]
    work_mark: Callable[[handle.Session], Work | None]
    rejected: Callable[[handle.Session], Sequence[str]]
    files: StateFiles


def process_workable(adapters: Adapters) -> Workable:
    from harness.hooks import card_owed, held_records, master_session, rejection_hold, stop_check, turn_origin

    def is_master() -> bool:
        return master_session.runs_as(master_session.MASTER_SESSION_VARIABLE, adapters.environ)

    return Workable(
        item_or_holds=functools.partial(stop_check.workable_item_or_holds, items=adapters),
        owed=functools.partial(card_owed.owed, cards=adapters),
        is_master=is_master,
        holds_writes=functools.partial(turn_origin.holds_writes, turns=adapters),
        work_mark=functools.partial(held_records.work_mark, counted=adapters),
        rejected=functools.partial(rejection_hold.refused_scripts, adapters=adapters),
        files=adapters.files,
    )


def workable(transcript: handle.Session, session_id: str, *, place: Workable | Adapters) -> list[messages.Text]:
    place = built(place, process_workable)
    found: list[messages.Text] = []
    item, expired, _held = place.item_or_holds(transcript)
    if item:
        found.append(messages.text(ITEM_LEAD, item=item))
    if expired:
        found.append(messages.text(EXPIRED_LEAD, wait=expired))
    held = page_writes_held(transcript, place)
    rejected = place.rejected(transcript)
    found += [
        messages.text(OWED_LEAD, line=line)
        for line in place.owed(session_id)
        if not (held and PAGE_WRITE in line) and not any(script in line for script in rejected)
    ]
    return found


def page_writes_held(transcript: handle.Session, place: Workable) -> bool:
    return place.is_master() and place.holds_writes(transcript)


def fingerprint(items: Sequence[str]) -> str:
    return hashlib.sha256(text_lines.LINE_END.join(sorted(items)).encode()).hexdigest()


def work_mark(transcript: handle.Session, *, place: Workable | Adapters) -> Work | None:
    return built(place, process_workable).work_mark(transcript)


def state_path(state_root: str, safe_id: str) -> str:
    return os.path.join(state_root, safe_id + WORKABLE_SUFFIX)


def state_of(items: Sequence[str], work: Work, marker: str | None) -> dict[str, Any]:
    return {FINGERPRINT: fingerprint(items), WORK: work, MARKER: marker}


def repeats(
    state_root: str,
    safe_id: str,
    items: Sequence[str],
    work: Work | None,
    marker: str | None = None,
    *,
    files: StateFiles,
) -> bool:
    if work is None:
        return False
    try:
        prior: object = json.loads(files.read_text(state_path(state_root, safe_id)))
    except OSError, ValueError:
        return False
    return prior == state_of(items, work, marker)


def remember(
    state_root: str,
    safe_id: str,
    items: Sequence[str],
    work: Work | None,
    marker: str | None = None,
    *,
    files: StateFiles,
) -> None:
    if work is None:
        return
    try:
        files.make_dirs(state_root)
        files.write_text(state_path(state_root, safe_id), json.dumps(state_of(items, work, marker)))
    except OSError:
        return


def joined_items(items: Sequence[str]) -> messages.Text:
    return messages.joined(
        ITEM_JOIN, [item if isinstance(item, messages.Text) else messages.Text(item) for item in items]
    )


def listing(items: Sequence[str]) -> messages.Text:
    return messages.text(LISTING, items=joined_items(items))


def repeat_reason(items: Sequence[str]) -> messages.Text:
    return messages.text(REPEAT_REASON, items=joined_items(items))
