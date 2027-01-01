import functools
import re
from collections.abc import Callable, Mapping
from typing import Any, NamedTuple, Protocol

from harness.hooks import parked_questions, parking_lot_fields, start_lines
from harness.ports import ErrorRecorder
from harness.shared import deferred_pattern, hook_errors, json_fields, plain_words, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.shared.plain_words import normalised_words
from harness.transcripts import handle, session

RE_START_DECISION = deferred_pattern.deferred(r"^\s*" + re.escape(start_lines.OPERATOR_ACTION))

type Record = dict[str, Any]


class ObligationFiles(Protocol):
    def read_text(self, path: str, *, errors: str) -> str: ...


class Obligations(NamedTuple):
    files: ObligationFiles
    parked: parked_questions.Parked
    newest_start: Callable[[handle.Session], session.SessionStart | None]
    payload_path: Callable[[str], str | None]
    record: ErrorRecorder


def read_text(path: str, obligations: Obligations) -> str:
    return obligations.files.read_text(path, errors=text_lines.REPLACE)


def session_start_context(
    transcript: handle.Session, obligations: Obligations | Adapters
) -> tuple[session.SessionStart | None, str | None]:
    try:
        obligations = built(obligations, process_obligations)
        start = obligations.newest_start(transcript)
        if start is None:
            return None, None
        if not start.saved:
            return start, start.text
        saved = obligations.payload_path(start.saved)
        if saved is None:
            return None, None
        return start, read_text(saved, obligations)
    except Exception as hook_error:
        hook_errors.record_through(obligations, hook_error)
        return None, None


def question_words(data: Record) -> str:
    parts = (json_fields.text(data, parking_lot_fields.QUESTION), json_fields.text(data, parking_lot_fields.CONTEXT))
    return plain_words.SPACE.join(part for part in parts if part)


def unparked_start_decision(
    start_text: str | None, transcript: handle.Session, *, obligations: Obligations | Adapters
) -> str | None:
    lines = [line.strip() for line in start_text.splitlines() if RE_START_DECISION.search(line)] if start_text else []
    if not lines:
        return None
    obligations = built(obligations, process_obligations)
    parked = [
        normalised_words(question_words(data))
        for data, _ in parked_questions.parked_writes(transcript, parked=obligations.parked)
    ]
    for line in lines:
        wanted = normalised_words(line).strip()
        if not any(wanted in text for text in parked):
            return line
    return None


def pushed_question(transcript: handle.Session, obligations: Obligations | Adapters) -> Callable[[str], bool]:
    found = built(obligations, process_obligations)

    def pushed(short: str) -> bool:
        if not transcript:
            return False
        try:
            return found.parked.pushed(transcript, short, None)
        except OSError:
            return False

    return pushed


def unpushed_parked_ids(transcript: handle.Session, *, obligations: Obligations | Adapters) -> list[str]:
    obligations = built(obligations, process_obligations)
    statuses = parked_questions.question_statuses(transcript, parked=obligations.parked)
    return unpushed_ids(statuses, pushed_question(transcript, obligations))


def unpushed_ids(statuses: Mapping[str, str], pushed: Callable[[str], bool]) -> list[str]:
    missing: list[str] = []
    for doc_id, status in statuses.items():
        short = plain_words.before(doc_id, parked_questions.ID_SEPARATOR)
        if status == parking_lot_fields.OPEN and short not in missing and not pushed(short):
            missing.append(short)
    return missing


def process_obligations(adapters: Adapters) -> Obligations:
    from harness.hooks import goal_check
    from harness.shared import allowed_paths

    def start_of(transcript: handle.Session) -> session.SessionStart | None:
        goals = goal_check.process_goals(adapters)
        start = goal_check.session_start(transcript, goals)
        return start if start is not None and goal_check.started_under_the_rule(start, goals) else None

    return Obligations(
        files=adapters.files,
        parked=parked_questions.process_parked(adapters),
        newest_start=start_of,
        payload_path=functools.partial(allowed_paths.payload_path_of, adapters=adapters),
        record=adapters.record,
    )
