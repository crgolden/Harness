import functools
import json
import os
import re
from collections.abc import Callable
from typing import Any, NamedTuple, Protocol

from harness.hooks import parked_questions, parking_lot_fields, recorded_questions, start_lines
from harness.ports import ErrorRecorder
from harness.shared import deferred_pattern, hook_errors, json_fields, plain_words, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.shared.plain_words import normalised_words
from harness.transcripts import handle, session

SETTLED_STATUSES = (parking_lot_fields.ANSWERED, parking_lot_fields.WITHDRAWN)
RE_START_DECISION = deferred_pattern.deferred(r"^\s*" + re.escape(start_lines.OPERATOR_ACTION))

type Record = dict[str, Any]


class ObligationFiles(Protocol):
    def read_text(self, path: str, *, errors: str) -> str: ...


class Obligations(NamedTuple):
    files: ObligationFiles
    parking_dirs: Callable[[str], list[str]]
    parked: parked_questions.Parked
    newest_start: Callable[[handle.Session], session.SessionStart | None]
    payload_path: Callable[[str], str | None]
    record: ErrorRecorder


def read_text(path: str, obligations: Obligations) -> str:
    return obligations.files.read_text(path, errors=text_lines.REPLACE)


def read_record(path: str, obligations: Obligations) -> Any:
    return json.loads(read_text(path, obligations).lstrip(plain_words.BYTE_ORDER_MARK))


def recorded_parking_url(session_id: str | None, obligations: Obligations | Adapters) -> str | None:
    if session_id is None:
        return None
    obligations = built(obligations, process_obligations)
    for directory in obligations.parking_dirs(session_id):
        try:
            url = read_record(os.path.join(directory, parking_lot_fields.STATE_FILE), obligations).get(
                parking_lot_fields.STATE_URL
            )
        except OSError, ValueError, AttributeError, TypeError:
            continue
        if isinstance(url, str) and url:
            return url
    return None


def question_place(session_id: str | None, *, adapters: Adapters) -> str | None:
    return recorded_questions.recorded_place(session_id, adapters=adapters) or recorded_parking_url(
        session_id, adapters
    )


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
    start_text: str | None,
    transcript: handle.Session,
    page_url: str | None = None,
    *,
    obligations: Obligations | Adapters,
) -> str | None:
    lines = [line.strip() for line in start_text.splitlines() if RE_START_DECISION.search(line)] if start_text else []
    if not lines:
        return None
    obligations = built(obligations, process_obligations)
    parked = [
        normalised_words(question_words(data))
        for data, _ in parked_questions.parked_writes(transcript, page_url, parked=obligations.parked)
    ]
    for line in lines:
        wanted = normalised_words(line).strip()
        if not any(wanted in text for text in parked):
            return line
    return None


def session_withdrawn_ids(
    transcript: handle.Session, page_url: str | None = None, *, obligations: Obligations | Adapters
) -> set[str]:
    parked = built(obligations, process_obligations).parked
    if not transcript:
        return set()
    recorded = parked.recorded(transcript)
    if recorded is not None:
        return recorded_questions.ids_with(parking_lot_fields.WITHDRAWN, recorded)
    return {call.row.doc for call in parked.question_docs(transcript, page_url, withdraws) if call.row.doc is not None}


def withdraws(call: session.DocCall) -> bool:
    data = call.data
    return (
        parked_questions.landed(call)
        and data is not None
        and data.get(parking_lot_fields.STATUS) == parking_lot_fields.WITHDRAWN
    )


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


def unpushed_parked_ids(
    transcript: handle.Session, page_url: str | None = None, *, obligations: Obligations | Adapters
) -> list[str]:
    obligations = built(obligations, process_obligations)
    parked = parked_questions.parked_questions(transcript, page_url, parked=obligations.parked)
    if not parked:
        return []
    withdrawn = session_withdrawn_ids(transcript, page_url, obligations=obligations)
    pushed = pushed_question(transcript, obligations)
    if not unpushed_ids(parked, {}, withdrawn, pushed):
        return []
    _, statuses = parked_questions.page_reads_this_turn(transcript, page_url, parked=obligations.parked)
    return unpushed_ids(parked, statuses, withdrawn, pushed)


def unpushed_ids(
    parked: list[tuple[str, str]],
    statuses: dict[str, str | None],
    withdrawn: set[str],
    pushed: Callable[[str], bool],
) -> list[str]:
    missing: list[str] = []
    for _, doc_id in parked:
        if statuses.get(doc_id) in SETTLED_STATUSES or doc_id in withdrawn:
            continue
        short = plain_words.before(doc_id, parked_questions.ID_SEPARATOR).lower()
        if short and short not in missing and not pushed(short):
            missing.append(short)
    return missing


def process_obligations(adapters: Adapters) -> Obligations:
    from harness.hooks import goal_check
    from harness.shared import allowed_paths, session_home

    def start_of(transcript: handle.Session) -> session.SessionStart | None:
        goals = goal_check.process_goals(adapters)
        start = goal_check.session_start(transcript, goals)
        return start if start is not None and goal_check.started_under_the_rule(start, goals) else None

    return Obligations(
        files=adapters.files,
        parking_dirs=functools.partial(session_home.parking_dirs, adapters=adapters),
        parked=parked_questions.process_parked(adapters),
        newest_start=start_of,
        payload_path=functools.partial(allowed_paths.payload_path_of, adapters=adapters),
        record=adapters.record,
    )
