import functools
import re
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from typing import Any

from harness import ports
from harness.hooks import artifact_call_log, parking_lot_fields, question_mentions, stop_feedback
from harness.hooks.goal_pin import RE_PEER_MESSAGE, block_text, normalised_words
from harness.hooks.landing_claims import asks_to_land
from harness.hooks.question_mentions import (
    COVERS_ALL,
    FULL_AT,
    RE_FENCE,
    RE_PARKED_SHORT_ID,
    RE_SHORT_ID_MENTION,
    STATUSES,
    PageReads,
    ReadHistory,
    content_parts,
    page_artifact_call,
)
from harness.hooks.stop_tokens import STOP_HOOK_MARK, closing_question, token_line
from harness.shared import artifact_db_calls, json_fields, plain_words
from harness.shared import claude_code_protocol as protocol
from harness.shared.adapter_set import Adapters, built

ONE_RECORD = 1
NOT_WORD_BEFORE = r"(?<![a-z0-9])"
NON_WORD_RUN = r"[^a-z0-9]+"
NOT_WORD_AFTER = r"(?![a-z0-9])"

QUEUED = "QUEUED:"
LANDED = "landed"
PENDING = "pending"
TOLD = "told"
HISTORY = "history"
READS = "reads"
KIND_SEPARATOR = "\0"
ID_SEPARATOR = "-"

ALLOW_QUEUED_FOR_GATE = "allow:queued-for-gate"

QUESTION_SIGNAL = "allow:question-mark"
BLOCKER_SIGNAL = "allow:blocker-token"

NEEDED_TOKEN = "NEEDED"
RE_NEEDED_LINE = token_line(NEEDED_TOKEN)
NEGATED_WORD = "nothing"
NEGATIONS = (NEGATED_WORD, r"none", r"no", r"nil", r"n/?a", r"zero", r"nada", r"not\s+a\s+thing")
RE_NEEDED_NEGATED = re.compile(r"^[\s*_`\-]*(" + "|".join(NEGATIONS) + r")\b", re.IGNORECASE)

MACHINE_WAKE_ORIGINS = (protocol.PEER, protocol.TASK_NOTIFICATION)
RE_TASK_NOTIFICATION = re.compile(r"^\s*" + re.escape(protocol.NOTIFICATION_OPEN), re.IGNORECASE)
IDLE_NOTICE = "[Cross-session idle notice]"
RE_IDLE_NOTICE = re.compile(r"^\s*" + re.escape(IDLE_NOTICE), re.IGNORECASE)
RE_QUESTION_WORD = re.compile(r"[a-z0-9']+")
REPEAT_QUESTION_SIMILARITY = 0.8
GOAL_WORD = "goal"
RE_GOAL_WORD = re.compile(r"\b" + GOAL_WORD + r"\b", re.IGNORECASE)
GOAL_FEEDBACK_OPENER = "["
PARKED_ID_SIMILARITY = 0.5
PARKED_NEEDED_MIN_WORDS = 4
OPENING_OPERATOR_RECORDS = 1
TOLD_TO_END_ON_NEEDED = "end the turn with a needed:"
QUOTE = '"'
HUMAN_NEEDLE = (QUOTE + protocol.HUMAN + QUOTE).encode()
ARTIFACT_NEEDLE = (QUOTE + protocol.ARTIFACT_DATA + QUOTE).encode()
RESULT_NEEDLE = (QUOTE + protocol.TOOL_RESULT + QUOTE).encode()
OPERATOR_RECORDS_KIND = "operator records"
PARKED_WRITES_KIND = "parked writes"
TOLD_KIND = "told to end on needed"
PAGE_READS_KIND = "page reads this turn"
TYPED_TURN_KIND = "newest typed turn"

type Record = dict[str, Any]
type Step = Callable[[Any, Record], Any]
type Readers = tuple[Callable[..., Any], ...]
type Fold = Callable[[str, str, Sequence[bytes], Callable[[], Any], Step, Readers], Any]
type ViewFold = Callable[[str, str, Callable[[], Any], Step, Readers], Any]


@dataclass(frozen=True)
class Parked:
    files: ports.FileChecks
    fold: Fold
    view: ViewFold
    log_complete: Callable[[str | None], bool]
    logged_calls: Callable[[str], list[Record]]
    session_of: Callable[[str | None], str | None]


def is_machine_wake(record: Record, text: str) -> bool:
    kind = json_fields.mapping(record, protocol.ORIGIN).get(protocol.ORIGIN_KIND)
    if kind:
        return kind in MACHINE_WAKE_ORIGINS
    if record.get(protocol.IS_META) is True and RE_IDLE_NOTICE.match(text):
        return True
    return bool(RE_PEER_MESSAGE.search(text) or RE_TASK_NOTIFICATION.match(text))


def question_words(text: str | None) -> set[str]:
    return set(RE_QUESTION_WORD.findall(text.lower())) if text else set()


def same_question(first: str | None, second: str | None, similarity: float = REPEAT_QUESTION_SIMILARITY) -> bool:
    first_words, second_words = question_words(first), question_words(second)
    if not first_words or not second_words:
        return False
    return len(first_words & second_words) / len(first_words | second_words) >= similarity


def is_human_record(record: Record) -> bool:
    attachment = json_fields.mapping(record, protocol.ATTACHMENT)
    origin = record.get(protocol.ORIGIN) or attachment.get(protocol.ORIGIN)
    return isinstance(origin, dict) and origin.get(protocol.ORIGIN_KIND) == protocol.HUMAN


def is_typed_turn(record: Record) -> bool:
    origin = record.get(protocol.ORIGIN)
    return (
        record.get(protocol.TYPE) == protocol.USER
        and isinstance(origin, dict)
        and origin.get(protocol.ORIGIN_KIND) == protocol.HUMAN
    )


def counted_operator_record(count: int, record: Record) -> int:
    return count + ONE_RECORD if is_human_record(record) else count


def operator_records_at_most(transcript_path: str | None, limit: int, *, parked: Parked | Adapters) -> bool:
    parked = built(parked, process_parked)
    if not transcript_path or not parked.files.is_file(transcript_path):
        return False
    readers = (operator_records_at_most, counted_operator_record, is_human_record)
    total = int(
        parked.fold(transcript_path, OPERATOR_RECORDS_KIND, (HUMAN_NEEDLE,), int, counted_operator_record, readers)
    )
    return total <= limit


def asks_for_the_goal(
    text: str, signal: str, goal: str | None, transcript_path: str | None, *, parked: Parked | Adapters
) -> bool:
    if signal != QUESTION_SIGNAL:
        return False
    question = closing_question(text)
    if not question or not RE_GOAL_WORD.search(question):
        return False
    return goal is None or operator_records_at_most(transcript_path, OPENING_OPERATOR_RECORDS, parked=parked)


def asks_for_a_goal(text: str, signal: str, goal: str | None) -> bool:
    if goal is not None or signal not in (BLOCKER_SIGNAL, QUESTION_SIGNAL):
        return False
    asks = earning_asks(text, signal)
    return bool(asks) and all(RE_GOAL_WORD.search(ask) for ask in asks)


def parked_questions(
    transcript_path: str, page_url: str | None = None, *, parked: Parked | Adapters
) -> list[tuple[str, str]]:
    return [
        (data[parking_lot_fields.QUESTION], doc_id)
        for data, doc_id in parked_writes(transcript_path, page_url, parked=parked)
    ]


def parked_writes(
    transcript_path: str, page_url: str | None = None, *, parked: Parked | Adapters
) -> list[tuple[Record, str]]:
    parked = built(parked, process_parked)
    if not transcript_path or not parked.files.is_file(transcript_path):
        return []
    session = parked.session_of(transcript_path)
    if parked.log_complete(session):
        return logged_parked_writes(str(session), page_url, parked)
    return folded_parked_writes(transcript_path, page_url, parked)


def logged_parked_writes(session: str, page_url: str | None, parked: Parked) -> list[tuple[Record, str]]:
    return [
        (data, doc_id)
        for record in parked.logged_calls(session)
        if not record[artifact_call_log.IS_ERROR]
        for call in [page_artifact_call(artifact_call_log.tool_use_part(record), page_url)]
        if call is not None
        for data, doc_id in question_writes(call)
    ]


def unwritten() -> Record:
    return {PENDING: {}, LANDED: {}}


def folded_parked_writes(transcript_path: str, page_url: str | None, parked: Parked) -> list[tuple[Record, str]]:
    def step(state: Record, record: Record) -> Record:
        for part in content_parts(record):
            call = page_artifact_call(part, page_url)
            if call is not None and isinstance(part.get(protocol.BLOCK_ID), str):
                writes = [[data, doc_id] for data, doc_id in question_writes(call)]
                state[PENDING].setdefault(part[protocol.BLOCK_ID], []).extend(writes)
            elif part.get(protocol.TYPE) == protocol.TOOL_RESULT and not part.get(protocol.IS_ERROR):
                if part.get(protocol.TOOL_USE_ID) in state[PENDING]:
                    state[LANDED][part[protocol.TOOL_USE_ID]] = True
        return state

    state = parked.fold(
        transcript_path,
        PARKED_WRITES_KIND + KIND_SEPARATOR + str(page_url),
        (ARTIFACT_NEEDLE, protocol.ARTIFACTS_SERVER_NEEDLE, RESULT_NEEDLE),
        unwritten,
        step,
        (folded_parked_writes, page_artifact_call, question_writes, content_parts),
    )
    return [
        (data, doc_id)
        for use_id, entries in state[PENDING].items()
        if use_id in state[LANDED]
        for data, doc_id in entries
    ]


def question_writes(call: Record) -> list[tuple[Record, str]]:
    writes = call.get(protocol.WRITES) if call.get(protocol.ACTION) == protocol.ARTIFACT_BATCH else [call]
    found: list[tuple[Record, str]] = []
    for write in writes if isinstance(writes, list) else []:
        data = write.get(protocol.DOCUMENT_DATA) if isinstance(write, dict) else None
        doc_id = json_fields.text(write, protocol.DOC_ID)
        if (
            write.get(protocol.COLLECTION) == parking_lot_fields.QUESTIONS
            and isinstance(data, dict)
            and isinstance(data.get(parking_lot_fields.QUESTION), str)
            and doc_id
        ):
            found.append((data, doc_id))
    return found


def short_id(doc_id: str) -> str:
    return plain_words.before(doc_id, ID_SEPARATOR).lower()


def is_parked(
    question: str | None, transcript_path: str, page_url: str | None = None, *, parked: Parked | Adapters
) -> bool:
    mentioned = RE_SHORT_ID_MENTION.findall(question.lower()) if question else []
    for text, doc_id in parked_questions(transcript_path, page_url, parked=parked):
        lead = short_id(doc_id)
        if RE_PARKED_SHORT_ID.match(lead) and lead in mentioned and same_question(question, text, PARKED_ID_SIMILARITY):
            return True
        if same_question(question, text):
            return True
    return False


def unparked_needed(
    text: str, signal: str, transcript_path: str, page_url: str | None = None, *, parked: Parked | Adapters
) -> str | None:
    if signal != BLOCKER_SIGNAL:
        return None
    named = [
        (question, short_id(doc_id)) for question, doc_id in parked_questions(transcript_path, page_url, parked=parked)
    ]
    for ask in earning_asks(text, signal):
        if asks_to_land(ask):
            continue
        mentions = set(RE_SHORT_ID_MENTION.findall(ask.lower()))
        if any(
            (
                RE_PARKED_SHORT_ID.match(lead)
                and lead in mentions
                and len(set(RE_QUESTION_WORD.findall(question.lower()))) >= PARKED_NEEDED_MIN_WORDS
            )
            or same_question(ask, question)
            for question, lead in named
        ):
            continue
        return ask
    return None


def untold() -> Record:
    return {TOLD: False}


def told_to_end_on_needed(transcript_path: str, *, parked: Parked | Adapters) -> bool:
    parked = built(parked, process_parked)
    try:
        state = parked.fold(
            transcript_path,
            TOLD_KIND,
            (RESULT_NEEDLE,),
            untold,
            fold_newest_result,
            (told_to_end_on_needed, fold_newest_result),
        )
    except OSError, TypeError:
        return False
    return bool(state[TOLD])


def fold_newest_result(state: dict[str, bool], record: Record) -> dict[str, bool]:
    content = (record.get(protocol.MESSAGE) or {}).get(protocol.CONTENT)
    parts = [
        part
        for part in (content if isinstance(content, list) else [])
        if isinstance(part, dict) and part.get(protocol.TYPE) == protocol.TOOL_RESULT
    ]
    if not parts:
        return state
    *_, last = parts
    told = block_text(last.get(protocol.CONTENT))
    return {TOLD: bool(last.get(protocol.IS_ERROR) and told is not None and TOLD_TO_END_ON_NEEDED in told.lower())}


def is_stop_feedback(record: Record) -> bool:
    body = stop_feedback.feedback_text(record)
    if body is None:
        return False
    goal_only = body.startswith(GOAL_FEEDBACK_OPENER) and not any(
        line.strip().startswith(STOP_HOOK_MARK) for line in body.splitlines()
    )
    return not goal_only


def starts_a_woken_turn(record: Record) -> bool:
    content = json_fields.mapping(record, protocol.MESSAGE).get(protocol.CONTENT)
    return record.get(protocol.TYPE) == protocol.USER and isinstance(content, str) and is_machine_wake(record, content)


def fresh_history() -> Record:
    return {FULL_AT: None, STATUSES: {}}


def unread() -> Record:
    return {HISTORY: fresh_history(), READS: question_mentions.fresh_reads_state()}


def page_reads_this_turn(
    transcript_path: str, page_url: str | None = None, *, parked: Parked | Adapters
) -> tuple[bool, Record]:
    parked = built(parked, process_parked)
    session = parked.session_of(transcript_path)
    if parked.log_complete(session):
        return logged_page_reads(str(session), newest_typed_turn_at(transcript_path, parked), page_url, parked)

    def step(state: Record, record: Record) -> Record:
        if is_typed_turn(record):
            state[READS] = question_mentions.fresh_reads_state()
            return state
        reads = PageReads(page_url, ReadHistory(state[HISTORY]), state[READS])
        for part in content_parts(record):
            reads.take(part, record.get(protocol.TIMESTAMP))
        return state

    state = parked.view(
        transcript_path,
        PAGE_READS_KIND + KIND_SEPARATOR + str(page_url),
        unread,
        step,
        (page_reads_this_turn, is_typed_turn, PageReads.take, ReadHistory.record, question_mentions.question_write),
    )
    return bool(state[READS][COVERS_ALL]), dict(state[READS][STATUSES])


def newer_typed_turn(stamp: str | None, record: Record) -> str | None:
    found = record.get(protocol.TIMESTAMP)
    return found if is_typed_turn(record) and isinstance(found, str) else stamp


def no_turn() -> None:
    return None


def newest_typed_turn_at(transcript_path: str, parked: Parked) -> str | None:
    newest = parked.fold(
        transcript_path,
        TYPED_TURN_KIND,
        (HUMAN_NEEDLE,),
        no_turn,
        newer_typed_turn,
        (newest_typed_turn_at, newer_typed_turn, is_typed_turn),
    )
    return newest if isinstance(newest, str) else None


def logged_page_reads(session: str, turn_at: str | None, page_url: str | None, parked: Parked) -> tuple[bool, Record]:
    history = ReadHistory(fresh_history())
    reads = PageReads(page_url, history, question_mentions.fresh_reads_state())
    boundary = question_mentions.parse_time(turn_at) if turn_at else None
    started = boundary is None
    for record in parked.logged_calls(session):
        landed_at = record.get(artifact_call_log.COMPLETED_AT)
        order_at = question_mentions.parse_time(landed_at or record.get(artifact_call_log.AT))
        if not started and boundary is not None and order_at is not None and order_at > boundary:
            reads = PageReads(page_url, history, question_mentions.fresh_reads_state())
            started = True
        reads.take(artifact_call_log.tool_use_part(record), landed_at)
        result = {
            protocol.TYPE: protocol.TOOL_RESULT,
            protocol.TOOL_USE_ID: record.get(artifact_call_log.ID),
            protocol.CONTENT: artifact_db_calls.result_text(record.get(artifact_call_log.RESPONSE)),
            protocol.IS_ERROR: record[artifact_call_log.IS_ERROR],
        }
        reads.take(result, landed_at)
    if not started:
        reads = PageReads(page_url, history, question_mentions.fresh_reads_state())
    return bool(reads.state[COVERS_ALL]), dict(reads.state[STATUSES])


def parked_ids_named(ask: str, parked: Iterable[tuple[str, str]]) -> set[str]:
    mentions = set(RE_SHORT_ID_MENTION.findall(ask.lower()))
    named: set[str] = set()
    for question, doc_id in parked:
        lead = short_id(doc_id)
        if (RE_PARKED_SHORT_ID.match(lead) and lead in mentions) or same_question(ask, question):
            named.add(doc_id.lower())
    return named


def parked_ask_states(
    asks: list[str], transcript_path: str, page_url: str | None = None, *, parked: Parked | Adapters
) -> tuple[list[str], list[str]]:
    if not asks:
        return [], []
    parked = built(parked, process_parked)
    questions = parked_questions(transcript_path, page_url, parked=parked)
    covers_all, statuses = page_reads_this_turn(transcript_path, page_url, parked=parked)
    answered: list[str] = []
    unread_asks: list[str] = []
    for ask in asks:
        named = parked_ids_named(ask, questions)
        if any(statuses.get(doc_id) == parking_lot_fields.ANSWERED for doc_id in named):
            answered.append(ask)
        elif not covers_all and any(doc_id not in statuses for doc_id in named):
            unread_asks.append(ask)
    return answered, unread_asks


def without_goal_text(line: str, goal: str | None) -> str:
    words = normalised_words(goal).split() if goal else []
    if not words:
        return line
    pattern = NOT_WORD_BEFORE + NON_WORD_RUN.join(re.escape(word) for word in words) + NOT_WORD_AFTER
    return re.sub(pattern, " ", line, flags=re.IGNORECASE)


WAIT_SIGNALS = (ALLOW_QUEUED_FOR_GATE, "allow:waiting-on-own-gate", "allow:queued-on-peer-wait")


def earning_asks(text: str, signal: str) -> list[str]:
    if signal == BLOCKER_SIGNAL:
        return [p.strip() for p in RE_NEEDED_LINE.findall(RE_FENCE.sub("", text)) if not RE_NEEDED_NEGATED.match(p)]
    if signal == QUESTION_SIGNAL:
        question = closing_question(text)
        return [question] if question else []
    return []


def process_parked(adapters: Adapters) -> Parked:
    from harness.hooks import transcript_fold, transcript_view

    def fold(
        path: str, kind: str, needles: Sequence[bytes], initial: Callable[[], Any], step: Step, readers: Readers
    ) -> Any:
        return transcript_fold.fold(
            path, kind, tuple(needles), initial, step, transcript_fold.reader_digest(*readers), folds=adapters
        )

    def view(path: str, kind: str, initial: Callable[[], Any], step: Step, readers: Readers) -> Any:
        return transcript_view.folded(path, kind, initial, step, transcript_fold.reader_digest(*readers), fold=adapters)

    return Parked(
        files=adapters.files,
        fold=fold,
        view=view,
        log_complete=functools.partial(artifact_call_log.is_complete, log=adapters),
        logged_calls=functools.partial(artifact_call_log.calls, log=adapters),
        session_of=artifact_call_log.session_of,
    )
