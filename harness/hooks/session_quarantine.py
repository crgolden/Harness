import json
import os
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from harness import ports
from harness.ports import ErrorRecorder
from harness.shared import (
    atomic_write,
    claude_code_protocol,
    json_fields,
    messages,
    plain_words,
    session_home,
    text_lines,
)
from harness.shared.adapter_set import Adapters
from harness.shared.safe_names import safe_name
from harness.transcripts import store

WHY_GROUP = 1

STOP_REASON = messages.Fixed(
    "session_quarantine.STOP_REASON",
    "EJECTED: this session tried to change the gate that judges it ({why}) and is quarantined. It may not run\n"
    'another tool or turn. Only the operator lifts this, by writing {release} as {{"releasedAt": "<now, ISO 8601>"}}.',
)
WHY_OPEN = " ({why})"
EJECT_PREFIX = STOP_REASON.partition(WHY_OPEN)[0]
RELEASED_AT = "releasedAt"
RELEASE_SUFFIX = ".released.json"
HALT_ATTACHMENT = "hook_stopped_continuation"
EJECTS = store.Query(attachment_types=frozenset({HALT_ATTACHMENT}))
EJECT_NEEDLES = ((HALT_ATTACHMENT.encode(), EJECT_PREFIX.encode()),)
RE_WHY = re.compile(re.escape(EJECT_PREFIX) + r" \((.*?)\) and is quarantined")
UNREADABLE_RECORD = "unreadable record"
UNKNOWN_WHY = "?"
SESSION_ID = "session_id"
WHY = "why"
AT = "at"
EVIDENCE = "evidence"
EVIDENCE_BREAKS = re.compile(r"[\r\n\t]+")
EVIDENCE_SPACE = " "
EVIDENCE_LIMIT = 400
CONTINUE = "continue"

EJECTS_KIND = "session ejects"
EJECTS = "ejects"

type Eject = tuple[datetime | None, str]
type State = dict[str, Any]
type Step = Callable[[State, dict[str, Any]], State]
type Fold = Callable[[str, str, Sequence[tuple[bytes, ...]], Callable[[], State], Step], State]


class QuarantineFiles(ports.AtomicWrites, ports.PathChecks, Protocol):
    def read_text(self, path: str) -> str: ...


@dataclass(frozen=True)
class Quarantine:
    root: str
    files: QuarantineFiles
    fold: Fold
    record_error: ErrorRecorder
    now: Callable[[], datetime]


def record_path(session_id: object, root: str) -> str:
    return os.path.join(root, safe_name(session_id) + session_home.JSON_SUFFIX)


def release_path(session_id: object, root: str) -> str:
    return os.path.join(root, safe_name(session_id) + RELEASE_SUFFIX)


def quarantine(session_id: object, why: str, evidence: str | None, place: Quarantine) -> messages.Text:
    entry = {
        SESSION_ID: str(session_id),
        WHY: why,
        AT: place.now().isoformat(),
        EVIDENCE: EVIDENCE_BREAKS.sub(EVIDENCE_SPACE, evidence)[:EVIDENCE_LIMIT] if evidence else None,
    }
    try:
        atomic_write.write(
            record_path(session_id, place.root),
            json.dumps(entry, separators=json_fields.COMPACT_SEPARATORS).encode(text_lines.UTF8),
            place.files,
        )
    except OSError as hook_error:
        place.record_error(hook_error)
    return messages.text(STOP_REASON, why=why, release=release_path(session_id, place.root))


def instant(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=UTC)


def newest_eject(ejects: Iterable[Eject], released_at: datetime | None) -> str | None:
    for at, why in ejects:
        if released_at is None or at is None or at > released_at:
            return why
    return None


def read_json(path: str, place: Quarantine) -> tuple[bool, Any]:
    if not place.files.exists(path):
        return False, None
    try:
        return True, json.loads(place.files.read_text(path).removeprefix(plain_words.BYTE_ORDER_MARK))
    except (OSError, ValueError) as hook_error:
        place.record_error(hook_error)
        return True, None


def record_eject(session_id: object, place: Quarantine) -> list[Eject]:
    exists, entry = read_json(record_path(session_id, place.root), place)
    if not exists:
        return []
    if not isinstance(entry, dict):
        return [(None, UNREADABLE_RECORD)]
    return [(instant(entry.get(AT)), str(entry.get(WHY, UNKNOWN_WHY)))]


def eject_of(record: dict[str, Any]) -> list[Any] | None:
    attachment = record.get(claude_code_protocol.ATTACHMENT)
    if record.get(claude_code_protocol.TYPE) != claude_code_protocol.ATTACHMENT or not isinstance(attachment, dict):
        return None
    message = attachment.get(claude_code_protocol.MESSAGE)
    if attachment.get(claude_code_protocol.TYPE) != HALT_ATTACHMENT or not isinstance(message, str):
        return None
    if not message.startswith(EJECT_PREFIX):
        return None
    why = RE_WHY.search(message)
    return [record.get(claude_code_protocol.TIMESTAMP), why.group(WHY_GROUP) if why else UNKNOWN_WHY]


def no_ejects() -> dict[str, Any]:
    return {EJECTS: []}


def kept_ejects(state: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
    eject = eject_of(record)
    return state if eject is None else {EJECTS: [*state[EJECTS], eject]}


def transcript_ejects(transcript_path: str | None, place: Quarantine) -> list[Eject]:
    if not transcript_path:
        return []
    folded = place.fold(transcript_path, EJECTS_KIND, EJECT_NEEDLES, no_ejects, kept_ejects)
    return [(instant(at), str(why)) for at, why in folded[EJECTS]]


def released_at(session_id: object, place: Quarantine) -> datetime | None:
    _, entry = read_json(release_path(session_id, place.root), place)
    return instant(entry.get(RELEASED_AT)) if isinstance(entry, dict) else None


def quarantined(session_id: object, transcript_path: str | None, place: Quarantine) -> str | None:
    release = released_at(session_id, place)
    why = newest_eject(record_eject(session_id, place), release)
    if why is not None:
        return why
    return newest_eject(transcript_ejects(transcript_path, place), release)


def halt_envelope(session_id: object, transcript_path: str | None, place: Quarantine) -> dict[str, Any] | None:
    why = quarantined(session_id, transcript_path, place)
    if why is None:
        return None
    reason = messages.text(STOP_REASON, why=why, release=release_path(session_id, place.root))
    return {CONTINUE: False, claude_code_protocol.STOP_REASON: reason}


def process_quarantine(adapters: Adapters, root: str | None = None) -> Quarantine:
    from harness.transcripts import folding
    from harness.shared import claude_temp

    def fold(
        transcript_path: str,
        kind: str,
        needles: Sequence[tuple[bytes, ...]],
        initial: Callable[[], State],
        step: Step,
    ) -> State:
        folded = folding.fold(transcript_path, kind, EJECTS, needles, initial, step, transcripts=adapters)
        return initial() if folded is None else folded

    return Quarantine(
        root=root or claude_temp.quarantine_root_of(adapters),
        files=adapters.files,
        fold=fold,
        record_error=adapters.record,
        now=lambda: datetime.now(UTC),
    )
