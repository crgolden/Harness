import functools
import json
import os
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from harness.hooks import artifact_call_log, parked_questions, parking_lot_fields, session_start
from harness.hooks.question_mentions import content_parts, page_artifact_call
from harness.ports import ErrorRecorder
from harness.shared import claude_code_protocol as protocol
from harness.shared import hook_errors, json_fields, plain_words, text_lines
from harness.shared.adapter_set import Adapters, built
from harness.shared.plain_words import normalised_words

WORD_SPACE = " "
WITHDRAWN_KIND = "withdrawn ids"
WITHDRAWN = "withdrawn"
LANDED = "landed"
SETTLED_STATUSES = (parking_lot_fields.ANSWERED, parking_lot_fields.WITHDRAWN)
QUOTE = '"'
PUSH_NEEDLES = ((QUOTE + protocol.PUSH_NOTIFICATION + QUOTE).encode(),)
RE_START_DECISION = re.compile(r"^\s*" + re.escape(session_start.OPERATOR_ACTION))
SHORT_ID_OPEN = r"(?<![a-z0-9])"
SHORT_ID_CLOSE = r"(?![0-9])"

type Record = dict[str, Any]
type Records = Callable[[str | None, Sequence[bytes]], list[Record]]


class ObligationFiles(Protocol):
    def read_text(self, path: str, *, errors: str) -> str: ...


@dataclass(frozen=True)
class Obligations:
    files: ObligationFiles
    parking_dirs: Callable[[str], list[str]]
    parked: parked_questions.Parked
    records: Records
    newest_start: Callable[[str | None], Record | None]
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
    transcript_path: str | None, obligations: Obligations | Adapters
) -> tuple[Record | None, str | None]:
    try:
        obligations = built(obligations, process_obligations)
        start = obligations.newest_start(transcript_path)
        if start is None:
            return None, None
        if not start[session_start.START_SAVED]:
            return start, start[session_start.START_TEXT]
        saved = obligations.payload_path(start[session_start.START_SAVED])
        if saved is None:
            return None, None
        return start, read_text(saved, obligations)
    except Exception as hook_error:
        hook_errors.record_through(obligations, hook_error)
        return None, None


def question_words(data: Record) -> str:
    parts = (json_fields.text(data, parking_lot_fields.QUESTION), json_fields.text(data, parking_lot_fields.CONTEXT))
    return WORD_SPACE.join(part for part in parts if part)


def unparked_start_decision(
    start_text: str | None,
    transcript_path: str,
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
        for data, _ in parked_questions.parked_writes(transcript_path, page_url, parked=obligations.parked)
    ]
    for line in lines:
        wanted = normalised_words(line).strip()
        if not any(wanted in text for text in parked):
            return line
    return None


def session_withdrawn_ids(
    transcript_path: str | None, page_url: str | None = None, *, obligations: Obligations | Adapters
) -> set[str]:
    parked = built(obligations, process_obligations).parked
    session = parked.session_of(transcript_path)
    if parked.log_complete(session):
        return {
            doc_id
            for record in parked.logged_calls(str(session))
            if not record[artifact_call_log.IS_ERROR]
            for call in [page_artifact_call(artifact_call_log.tool_use_part(record), page_url)]
            if call is not None
            for doc_id in withdrawal_ids(call)
        }
    if not transcript_path:
        return set()

    def step(state: Record, record: Record) -> Record:
        for part in content_parts(record):
            if part.get(protocol.TYPE) == protocol.TOOL_RESULT and not part.get(protocol.IS_ERROR):
                state[LANDED][str(part.get(protocol.TOOL_USE_ID))] = True
            call = page_artifact_call(part, page_url)
            if call is not None:
                state[WITHDRAWN].setdefault(str(part.get(protocol.BLOCK_ID)), []).extend(sorted(withdrawal_ids(call)))
        return state

    state = parked.view(
        transcript_path,
        WITHDRAWN_KIND + parked_questions.KIND_SEPARATOR + str(page_url),
        unwithdrawn,
        step,
        (session_withdrawn_ids, withdrawal_ids, page_artifact_call, content_parts),
    )
    return {doc_id for use_id, ids in state[WITHDRAWN].items() if use_id in state[LANDED] for doc_id in ids}


def unwithdrawn() -> Record:
    return {WITHDRAWN: {}, LANDED: {}}


def withdrawal_ids(call: Record) -> set[str]:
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


def pushed_text(transcript_path: str | None, obligations: Obligations | Adapters) -> str | None:
    obligations = built(obligations, process_obligations)
    messages: list[str] = []
    try:
        records = obligations.records(transcript_path, PUSH_NEEDLES)
    except OSError, TypeError:
        records = []
    for record in records:
        content = (record.get(protocol.MESSAGE) or {}).get(protocol.CONTENT)
        for part in content if isinstance(content, list) else []:
            if (
                isinstance(part, dict)
                and part.get(protocol.TYPE) == protocol.TOOL_USE
                and part.get(protocol.TOOL_NAME_FIELD) == protocol.PUSH_NOTIFICATION
                and (message := json_fields.text(part.get(protocol.TOOL_INPUT_FIELD), protocol.MESSAGE)) is not None
            ):
                messages.append(message)
    return text_lines.LINE_END.join(messages).lower() if messages else None


def unpushed_parked_ids(
    transcript_path: str, page_url: str | None = None, *, obligations: Obligations | Adapters
) -> list[str]:
    obligations = built(obligations, process_obligations)
    parked = parked_questions.parked_questions(transcript_path, page_url, parked=obligations.parked)
    if not parked:
        return []
    withdrawn = session_withdrawn_ids(transcript_path, page_url, obligations=obligations)
    pushed = pushed_text(transcript_path, obligations)
    if not unpushed_ids(parked, {}, withdrawn, pushed):
        return []
    _, statuses = parked_questions.page_reads_this_turn(transcript_path, page_url, parked=obligations.parked)
    return unpushed_ids(parked, statuses, withdrawn, pushed)


def unpushed_ids(
    parked: list[tuple[str, str]], statuses: dict[str, str | None], withdrawn: set[str], pushed: str | None
) -> list[str]:
    missing: list[str] = []
    for _, doc_id in parked:
        if statuses.get(doc_id) in SETTLED_STATUSES or doc_id in withdrawn:
            continue
        short = doc_id.split(parked_questions.ID_SEPARATOR, 1)[0].lower()
        if short and short not in missing and not names_short_id(pushed, short):
            missing.append(short)
    return missing


def names_short_id(pushed: str | None, short: str) -> bool:
    return pushed is not None and bool(re.search(SHORT_ID_OPEN + re.escape(short) + SHORT_ID_CLOSE, pushed))


def process_obligations(adapters: Adapters) -> Obligations:
    from harness.hooks import goal_check, transcript_index
    from harness.shared import allowed_paths, session_home

    def records(path: str | None, needles: Sequence[bytes]) -> list[Record]:
        return transcript_index.candidate_records(path, tuple(needles), indexes=adapters)

    def start_of(transcript_path: str | None) -> Record | None:
        goals = goal_check.process_goals(adapters)
        session_id = os.path.splitext(os.path.basename(transcript_path))[0] if transcript_path else None
        cache = goal_check.start_cache_path(goals.state_root, session_id) if session_id else None
        start = goal_check.session_start(transcript_path, cache, goals)
        return start if start is not None and goal_check.started_under_the_rule(start, goals) else None

    return Obligations(
        files=adapters.files,
        parking_dirs=functools.partial(session_home.parking_dirs, adapters=adapters),
        parked=parked_questions.process_parked(adapters),
        records=records,
        newest_start=start_of,
        payload_path=functools.partial(allowed_paths.payload_path_of, adapters=adapters),
        record=adapters.record,
    )
