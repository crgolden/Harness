import functools
import json
import os
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any, Protocol

from harness.hooks import parked_questions, parking_lot_fields, session_start
from harness.ports import ErrorRecorder
from harness.shared import claude_code_protocol as protocol
from harness.shared import hook_errors, json_fields, plain_words, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.shared.plain_words import normalised_words
from harness.transcripts import handle, session

SETTLED_STATUSES = (parking_lot_fields.ANSWERED, parking_lot_fields.WITHDRAWN)
RE_START_DECISION = re.compile(r"^\s*" + re.escape(session_start.OPERATOR_ACTION))
SHORT_ID_OPEN = r"(?<![a-z0-9])"
SHORT_ID_CLOSE = r"(?![0-9])"

type Record = dict[str, Any]


class ObligationFiles(Protocol):
    def read_text(self, path: str, *, errors: str) -> str: ...


@dataclass(frozen=True)
class Obligations:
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
    return {
        doc_id
        for call in parked_questions.landed_page_writes(transcript, page_url, parked)
        for doc_id in withdrawal_ids(call.input)
    }


def withdrawal_ids(call: Mapping[str, Any]) -> set[str]:
    action = call.get(protocol.ACTION)
    writes = call.get(protocol.WRITES) if action == protocol.ARTIFACT_BATCH else [{**call, protocol.WRITE_OP: action}]
    found = set()
    for write in writes if isinstance(writes, list) else []:
        data = write.get(protocol.DOCUMENT_DATA) if isinstance(write, dict) else None
        doc_id = json_fields.text(write, protocol.DOC_ID)
        if (
            write.get(protocol.COLLECTION) == parking_lot_fields.QUESTIONS
            and isinstance(data, dict)
            and data.get(parking_lot_fields.STATUS) == parking_lot_fields.WITHDRAWN
            and doc_id
        ):
            found.add(doc_id)
    return found


def pushed_text(transcript: handle.Session, obligations: Obligations | Adapters) -> str | None:
    obligations = built(obligations, process_obligations)
    if not transcript:
        return None
    try:
        messages = obligations.parked.pushes(transcript)
    except OSError:
        return None
    return text_lines.LINE_END.join(messages).lower() if messages else None


def unpushed_parked_ids(
    transcript: handle.Session, page_url: str | None = None, *, obligations: Obligations | Adapters
) -> list[str]:
    obligations = built(obligations, process_obligations)
    parked = parked_questions.parked_questions(transcript, page_url, parked=obligations.parked)
    if not parked:
        return []
    withdrawn = session_withdrawn_ids(transcript, page_url, obligations=obligations)
    pushed = pushed_text(transcript, obligations)
    if not unpushed_ids(parked, {}, withdrawn, pushed):
        return []
    _, statuses = parked_questions.page_reads_this_turn(transcript, page_url, parked=obligations.parked)
    return unpushed_ids(parked, statuses, withdrawn, pushed)


def unpushed_ids(
    parked: list[tuple[str, str]], statuses: dict[str, str | None], withdrawn: set[str], pushed: str | None
) -> list[str]:
    missing: list[str] = []
    for _, doc_id in parked:
        if statuses.get(doc_id) in SETTLED_STATUSES or doc_id in withdrawn:
            continue
        short = plain_words.before(doc_id, parked_questions.ID_SEPARATOR).lower()
        if short and short not in missing and not names_short_id(pushed, short):
            missing.append(short)
    return missing


def names_short_id(pushed: str | None, short: str) -> bool:
    return pushed is not None and bool(re.search(SHORT_ID_OPEN + re.escape(short) + SHORT_ID_CLOSE, pushed))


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
