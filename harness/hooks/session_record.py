import functools
import json
import os
import uuid
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol

from harness.hooks import (
    card_owed,
    declaration,
    declaration_fields,
    goal_pin,
    operator_approval,
    parking_lot_commits,
    parking_lot_fields,
    record_rules,
    record_sync,
    recorded_questions,
    redaction,
    session_board,
    signed_words,
)
from harness.hooks.recorded_questions import WITHDRAWN_AT, read_doc
from harness.hooks.session_board import DETAIL, ENDED_AT, LAST_SEEN_AT, REPOSITORY
from harness.shared import (
    allowed_paths,
    argparse_words,
    atomic_write,
    claude_code_protocol,
    claude_temp,
    env_names,
    exit_codes,
    json_fields,
    plain_words,
    run_queue,
    session_home,
    text_lines,
    tool_work,
    utc_marks,
)
from harness.shared.adapter_set import Adapters
from harness.skills.parking_lot import parking_lot
from harness.transcripts import handle, session

if TYPE_CHECKING:
    import argparse

READ_FOLDER = "read"
RESTORE_FOLDER = "restore"

STARTED_AT = "startedAt"
REPLIES = "replies"
COMMIT_MESSAGES = "commitMessages"
LOGGED_AT = "loggedAt"
STATE = "state"
QUESTION_ID = "questionId"
UPDATED_AT = "updatedAt"
ASKED = "asked"
COMMITTED = "committed"
MARKED = "marked"
MARKED_AT = "markedAt"
MOVED = "moved"
MOVED_AT = "movedAt"
GOAL_ASKED_AT = "goalAskedAt"
CHAT_ASKS = "chatAsks"

START = "start"
PARK = "park"
WITHDRAW = "withdraw"
ANSWERS = "answers"
CLAIM = "claim"
RELEASE = "release"
TAKEN = "taken"
REPORT = "report"
CHAT = "chat"

BLOCKS = "--blocks"
FILE_ARGUMENT = "file"
REASON_ARGUMENT = "reason"
TEXT_ARGUMENT = "text"
BLOCKS_DEST = "blocks"
FINDINGS_FLAG = "--findings"
TO_ARGUMENT = "to"
FROM_ARGUMENT = "giver"
BLOCKS_HELP = "an open item the answer decides; repeat it for each one"
QUESTION_FILE_HELP = "a JSON file holding question, context, recommendation, options and authority"
PAGE_FILE_HELP = "the report's page, one HTML file"
FINDINGS_HELP = "a JSON file whose rows, each a key and a detail, are what the report found still open"

JSON_INDENT = 1
FIRST_ENTRY = 1
LOG_ID = "{number:02d}-{slug}"
READ_KEY = "{id} {at}"
MARK_LEAD = "{id} marked {written} "
TAKEN_BACK = " taken back"
REFUSED = "REFUSED: {}"
STARTED_LINE = "started {}"
STARTED_HERE_LINE = "started {path} on this machine only; it is sent once the sync works again. {problem}"
PARKED_LINE = "parked {}"
WITHDRAWN_LINE = "withdrew {}"
LOGGED_LINE = "logged {}"
REPLIED_LINE = "replied to {}"
CHAT_LINE = "recorded {}"
ANSWERED_LINE = "ANSWERED {id}: {question}\n{answer}"
ASKED_LINE = "ASKED {id}: {question}"
LANDED_LINE = "LANDED {id}: this commit is on origin; run parking_lot.py committed {repo}"
MOVED_LINE = (
    "MOVED {id}: origin moved after this message was written, so its card is out of date; fetch, then run "
    "parking_lot.py commit {repo} for what is still uncommitted, or parking_lot.py committed {repo} when nothing is"
)
MARKED_LINE = (
    "MARKED {id}: the operator marked this message as committed; once its commit is on origin, "
    "run parking_lot.py committed {repo}"
)
UNMARKED_LINE = "UNMARKED {id}: the operator took that mark back, so this message is still to be committed"
TURN_LINE = (
    "TURN {repo}: this session is first in the run queue since {since} and nothing is running; start that run now"
)
NOTHING_NEW = "nothing new for this session"
NO_SESSION = "{} names no session, so no record is named"
NOT_STARTED = "this session has no record; run start first"
ALREADY_STARTED = "this session's record is already started"
NOT_A_QUESTION_FILE = "{} holds no JSON object"
UNKNOWN_FIELDS = "a question file holds only {allowed}, not {found}"
ALREADY_PARKED = "{} is already parked"
NOT_PARKED = "{} is not an open question of this session"
NO_REASON = "withdrawing a question needs its reason"
NO_DECLARATION = "this session has no declaration, so a question can name no item it blocks"
FINISHED_ITEM = "{} is done, so no question blocks it"
NOT_ASKED = "the operator asked nothing under {}"
ALREADY_REPLIED = "{} already has its reply"
NOT_SAID = (
    "no chat message of the operator holds these words, so quote the question exactly as they wrote it, "
    "at least {} words of it: {}"
)
NO_KEY = "{} is not set, so no answer given in the operator's app can be told from one a script wrote, and none counts"
LIST_JOIN = ", "

QUESTION_FILE_FIELDS = (
    parking_lot_fields.QUESTION,
    parking_lot_fields.CONTEXT,
    parking_lot_fields.RECOMMENDATION,
    parking_lot_fields.OPTIONS,
    parking_lot_fields.AUTHORITY,
)
CARD_FIELDS = (parking_lot.MESSAGE, parking_lot.READY, parking_lot.WRITTEN_AT, parking_lot.LANDED_AT)

type Doc = dict[str, Any]
type Cards = Callable[[], list[tuple[str, Doc]]]


class RecordError(ValueError): ...


class RecordFiles(declaration.DeclarationFiles, Protocol):
    def exclusive(self, path: str) -> AbstractContextManager[None]: ...


class Records(NamedTuple):
    session_id: str
    folder: str
    files: RecordFiles
    clock: Callable[[], datetime]
    goal: Callable[[], str | None]
    goal_asked: Callable[[], str | None]
    said: Callable[[str], list[declaration.OperatorRecord]]
    declaration_path: str
    declarations: declaration.Store
    cards: Cards
    outdated: Callable[[str, Doc], str | None]
    allowed: Callable[[], Iterable[str]]
    operator_key: int | None
    sync_problem: Callable[[], str | None]
    clean: Callable[[str], str]


def record_path(records: Records) -> str:
    return recorded_questions.record_path(records.folder, records.session_id)


def operator_path(records: Records) -> str:
    return recorded_questions.operator_path(records.folder, records.session_id)


def read_marks_path(records: Records) -> str:
    return recorded_questions.record_path(os.path.join(records.folder, READ_FOLDER), records.session_id)


def restore_path(records: Records) -> str:
    return recorded_questions.record_path(os.path.join(records.folder, RESTORE_FOLDER), records.session_id)


def write_doc(path: str, doc: object, files: RecordFiles) -> None:
    atomic_write.write(path, json.dumps(doc, indent=JSON_INDENT).encode(), files)


def stamp(records: Records) -> str:
    return utc_marks.record_stamp(records.clock())


def new_record(at: str) -> Doc:
    return {
        record_rules.GOAL: None,
        STARTED_AT: at,
        LAST_SEEN_AT: at,
        ENDED_AT: None,
        parking_lot_fields.QUESTIONS: [],
        declaration_fields.ITEMS: [],
        REPLIES: [],
        record_rules.LOG: [],
        COMMIT_MESSAGES: [],
    }


def by_id(rows: Iterable[Doc]) -> dict[str, Doc]:
    return {row[parking_lot_fields.ROW_ID]: row for row in rows}


def item_row(item_id: str, found: Doc, state: str, parked: set[str]) -> Doc:
    repo = found[declaration_fields.REPO]
    pending = found.get(declaration_fields.PENDING)
    return {
        parking_lot_fields.ROW_ID: item_id,
        REPOSITORY: None if repo == declaration.ASK_REPO else repo,
        record_rules.SUMMARY: found[declaration_fields.TEXT],
        STATE: state,
        QUESTION_ID: pending if pending in parked else None,
        DETAIL: found,
    }


def item_state(found: Doc) -> str:
    return declaration_fields.DONE if found.get(declaration_fields.DONE) else parking_lot_fields.OPEN


def item_rows(records: Records, before: Iterable[Doc], parked: set[str], at: str) -> list[Doc]:
    current = declaration.load(records.declaration_path, records.declarations) or declaration.empty()
    archived = (
        declaration.load(records.declaration_path + declaration.ARCHIVE_SUFFIX, records.declarations)
        or declaration.empty()
    )
    rows = [
        *(
            item_row(name, found, declaration_fields.DONE, parked)
            for name, found in archived[declaration_fields.ITEMS].items()
        ),
        *(
            item_row(name, found, item_state(found), parked)
            for name, found in current[declaration_fields.ITEMS].items()
        ),
        *(
            item_row(name, found, declaration_fields.DROPPED, parked)
            for name, found in current.get(declaration_fields.DROPPED, {}).items()
        ),
    ]
    held, shown = by_id(before), by_id(redaction.redacted_values(rows, records.clean))
    return [{**row, UPDATED_AT: updated_at(row, held.get(name), at)} for name, row in shown.items()]


def updated_at(row: Doc, held: Doc | None, at: str) -> str:
    unchanged = held is not None and {**row, UPDATED_AT: held[UPDATED_AT]} == held
    return str(held[UPDATED_AT]) if held is not None and unchanged else at


def declaration_kept(records: Records) -> bool:
    path = records.declaration_path
    return records.files.is_file(path) or records.files.is_file(path + declaration.ARCHIVE_SUFFIX)


def rebuild_declaration(records: Records, items: list[Doc]) -> None:
    if not items or declaration_kept(records):
        return
    doc = declaration.empty()
    for row in items:
        dropped = row[STATE] == declaration_fields.DROPPED
        held = doc[declaration_fields.DROPPED if dropped else declaration_fields.ITEMS]
        held[row[parking_lot_fields.ROW_ID]] = row[DETAIL]
    event = {declaration_fields.EVENT_COMMAND: declaration.DECLARE}
    with records.files.exclusive(records.declaration_path):
        if not declaration_kept(records):
            declaration.save(records.declaration_path, doc, event, records.declarations)


def judged_card(key: str, card: Doc, records: Records) -> Doc:
    if not card[parking_lot.READY] or card.get(parking_lot.LANDED_AT):
        return card
    reason = records.outdated(key, card)
    return card if reason is None else {**card, parking_lot.READY: False, parking_lot.NOT_READY_REASON: reason}


def commit_row(key: str, card: Doc) -> Doc:
    return {
        parking_lot_fields.ROW_ID: key,
        REPOSITORY: parking_lot_commits.key_repo(key, card),
        parking_lot.MESSAGE: card[parking_lot.MESSAGE],
        parking_lot.READY: card[parking_lot.READY],
        DETAIL: {name: value for name, value in card.items() if name not in CARD_FIELDS},
        parking_lot.WRITTEN_AT: card[parking_lot.WRITTEN_AT],
        parking_lot.LANDED_AT: card.get(parking_lot.LANDED_AT),
    }


def written_message(row: Doc) -> tuple[str, datetime]:
    return row[parking_lot_fields.ROW_ID], datetime.fromisoformat(row[parking_lot.WRITTEN_AT])


def landings(records: Records) -> dict[tuple[str, datetime], str]:
    seen = json_fields.sequence(operator_doc(records), COMMITTED)
    return {written_message(row): row[parking_lot.LANDED_AT] for row in seen}


def with_kept_time(row: Doc, held: Doc | None) -> Doc:
    if held is None or held[parking_lot.MESSAGE] != row[parking_lot.MESSAGE]:
        return row
    landed = None if row[parking_lot.LANDED_AT] else held[parking_lot.LANDED_AT]
    if landed and datetime.fromisoformat(row[parking_lot.WRITTEN_AT]) > datetime.fromisoformat(landed):
        return row
    return {**row, parking_lot.WRITTEN_AT: held[parking_lot.WRITTEN_AT]}


def commit_rows(records: Records, cards: Iterable[tuple[str, Doc]], before: Iterable[Doc]) -> list[Doc]:
    held, landed = by_id(before), landings(records)
    written = {
        key: with_kept_time(
            redaction.redacted_values(commit_row(key, judged_card(key, card, records)), records.clean), held.get(key)
        )
        for key, card in cards
        if all(name in card for name in (parking_lot.MESSAGE, parking_lot.READY, parking_lot.WRITTEN_AT))
    }
    return [
        {**row, parking_lot.LANDED_AT: row[parking_lot.LANDED_AT] or landed.get(written_message(row))}
        for row in (held | written).values()
    ]


def goal_fields(records: Records, record: Doc) -> Doc:
    goal = records.goal()
    if goal is None:
        return {}
    held = record.get(GOAL_ASKED_AT) if goal == record[record_rules.GOAL] else None
    asked = records.goal_asked() or held
    if asked is None and GOAL_ASKED_AT not in record:
        return {record_rules.GOAL: goal}
    return {record_rules.GOAL: goal, GOAL_ASKED_AT: asked}


def save(records: Records, record: Doc) -> None:
    at = stamp(records)
    parked = set(by_id(record[parking_lot_fields.QUESTIONS]))
    rebuild_declaration(records, record[declaration_fields.ITEMS])
    current = {
        **record,
        **goal_fields(records, record),
        LAST_SEEN_AT: at,
        declaration_fields.ITEMS: item_rows(records, record[declaration_fields.ITEMS], parked, at),
        COMMIT_MESSAGES: commit_rows(records, records.cards(), record[COMMIT_MESSAGES]),
    }
    write_doc(record_path(records), redaction.redacted_values(current, records.clean), records.files)


def started(records: Records) -> Doc:
    record = read_doc(record_path(records), records.files)
    if record is None:
        raise RecordError(NOT_STARTED)
    return record


def refresh(records: Records) -> None:
    if not records.files.is_file(record_path(records)):
        return
    with records.files.exclusive(record_path(records)):
        save(records, started(records))


def take_goal(records: Records, goal: str) -> None:
    with records.files.exclusive(record_path(records)):
        save(records, {**started(records), record_rules.GOAL: goal, GOAL_ASKED_AT: stamp(records)})


def cut_off(records: Records) -> str | None:
    if records.operator_key is None:
        return NO_KEY.format(env_names.HARNESS_OPERATOR_PUBLIC_KEY)
    return records.sync_problem()


def await_stored(records: Records, pause: Callable[[], None]) -> None:
    write_doc(restore_path(records), {}, records.files)
    while records.files.is_file(restore_path(records)) and records.sync_problem() is None:
        pause()


def start(records: Records, pause: Callable[[], None]) -> str:
    if records.files.is_file(record_path(records)):
        raise RecordError(ALREADY_STARTED)
    if records.sync_problem() is None:
        await_stored(records, pause)
    restored = read_doc(record_path(records), records.files)
    save(records, new_record(stamp(records)) if restored is None else {**restored, ENDED_AT: None})
    problem = cut_off(records)
    if problem is None:
        return STARTED_LINE.format(record_path(records))
    return STARTED_HERE_LINE.format(path=record_path(records), problem=problem)


def question_file(path: str, records: Records) -> Doc:
    confined = allowed_paths.confined_in(path, records.allowed(), records.files)
    found = json.loads(records.files.read_text(confined))
    if not isinstance(found, dict):
        raise RecordError(NOT_A_QUESTION_FILE.format(path))
    unknown = sorted(set(found) - set(QUESTION_FILE_FIELDS))
    if unknown:
        raise RecordError(
            UNKNOWN_FIELDS.format(allowed=LIST_JOIN.join(QUESTION_FILE_FIELDS), found=LIST_JOIN.join(unknown))
        )
    return found


def operator_doc(records: Records) -> Doc | None:
    return read_doc(operator_path(records), records.files)


def answered_rows(records: Records) -> list[tuple[str, Doc]]:
    found = signed_words.answers(operator_doc(records), records.session_id, records.operator_key)
    return [(row[parking_lot_fields.ROW_ID], row) for row in found]


def asked_rows(records: Records) -> list[Doc]:
    found = json_fields.sequence(operator_doc(records), ASKED)
    signed = (
        signed_words.words_of(row, signed_words.ASK_KIND, records.session_id, records.operator_key) for row in found
    )
    return [
        {
            parking_lot_fields.ROW_ID: words[parking_lot_fields.ROW_ID],
            parking_lot_fields.QUESTION: words[signed_words.TEXT],
            record_rules.ASKEDAT: words[signed_words.AT],
            record_rules.REPLY: row.get(record_rules.REPLY),
        }
        for row, words in zip(found, signed, strict=True)
        if words is not None
    ]


def landed_rows(records: Records) -> list[Doc]:
    known = {key for key, card in dict(records.cards()).items() if card.get(parking_lot.LANDED_AT)}
    landed = landings(records)
    return [
        {**row, parking_lot.LANDED_AT: landed[written_message(row)]}
        for row in started(records)[COMMIT_MESSAGES]
        if row[parking_lot_fields.ROW_ID] not in known and written_message(row) in landed
    ]


def mark_news(mark: Doc, repo: str, told: list[str]) -> dict[str, str]:
    row_id = mark[parking_lot_fields.ROW_ID]
    lead = MARK_LEAD.format(id=row_id, written=mark[parking_lot.WRITTEN_AT])
    if mark[MARKED_AT] is not None:
        return {lead + mark[MARKED_AT]: MARKED_LINE.format(id=row_id, repo=repo)}
    earlier = [key for key in told if key.startswith(lead)]
    if not earlier:
        return {}
    *_, newest = earlier
    return {newest.removesuffix(TAKEN_BACK) + TAKEN_BACK: UNMARKED_LINE.format(id=row_id)}


def waiting_messages(records: Records, record: Doc) -> dict[tuple[str, datetime], str]:
    landed = landings(records)
    return {
        written_message(row): row[REPOSITORY]
        for row in record[COMMIT_MESSAGES]
        if row[parking_lot.LANDED_AT] is None and written_message(row) not in landed
    }


def moved_lines(records: Records, record: Doc) -> dict[str, str]:
    waiting = waiting_messages(records, record)
    return {
        read_key(row, MOVED_AT): MOVED_LINE.format(
            id=row[parking_lot_fields.ROW_ID], repo=waiting[written_message(row)]
        )
        for row in json_fields.sequence(operator_doc(records), MOVED)
        if written_message(row) in waiting
    }


def marked_lines(records: Records, record: Doc, told: list[str]) -> dict[str, str]:
    waiting = waiting_messages(records, record)
    found: dict[str, str] = {}
    for mark in json_fields.sequence(operator_doc(records), MARKED):
        if written_message(mark) in waiting:
            found |= mark_news(mark, waiting[written_message(mark)], told)
    return found


def refuse_question(question_id: str, asked: Doc, records: Records) -> None:
    problem = record_rules.question_problem(question_id, asked, answered_rows(records))
    if problem is not None:
        raise RecordError(str(problem))


def declared(records: Records) -> Doc:
    doc = declaration.load(records.declaration_path, records.declarations)
    if doc is None:
        raise RecordError(NO_DECLARATION)
    return doc


def set_pending(records: Records, doc: Doc, item_ids: Iterable[str], question_id: str | None) -> None:
    for item_id in item_ids:
        declaration.set_pending(doc, item_id, question_id)
        event = {declaration_fields.EVENT_COMMAND: declaration_fields.PENDING, declaration_fields.ID: item_id}
        declaration.save(records.declaration_path, doc, event, records.declarations)


def unblock(records: Records, question_ids: set[str]) -> None:
    with records.files.exclusive(records.declaration_path):
        doc = declaration.load(records.declaration_path, records.declarations)
        if doc is None:
            return
        waiting = [
            item_id
            for item_id, found in doc[declaration_fields.ITEMS].items()
            if found.get(declaration_fields.PENDING) in question_ids
        ]
        set_pending(records, doc, waiting, None)


def park(records: Records, question_id: str, path: str, item_ids: list[str]) -> str:
    record = started(records)
    asked = question_file(path, records)
    at = stamp(records)
    if question_id in by_id(record[parking_lot_fields.QUESTIONS]):
        raise RecordError(ALREADY_PARKED.format(question_id))
    refuse_question(question_id, asked, records)
    with records.files.exclusive(records.declaration_path):
        doc = declared(records)
        for item_id in item_ids:
            if declaration.item(doc, item_id).get(declaration_fields.DONE):
                raise RecordError(FINISHED_ITEM.format(item_id))
        set_pending(records, doc, item_ids, question_id)
    row = {
        parking_lot_fields.ROW_ID: question_id,
        **asked,
        record_rules.ASKEDAT: at,
        WITHDRAWN_AT: None,
        parking_lot_fields.WITHDRAWN_REASON: None,
    }
    record[parking_lot_fields.QUESTIONS].append(row)
    save(records, record)
    return PARKED_LINE.format(question_id)


def open_questions(records: Records, record: Doc) -> dict[str, Doc]:
    answered = {question_id for question_id, _ in answered_rows(records)}
    return {
        question_id: row
        for question_id, row in by_id(record[parking_lot_fields.QUESTIONS]).items()
        if row[WITHDRAWN_AT] is None and question_id not in answered
    }


def withdraw(records: Records, question_id: str, reason: str) -> str:
    record = started(records)
    row = open_questions(records, record).get(question_id)
    if row is None:
        raise RecordError(NOT_PARKED.format(question_id))
    if not reason.strip():
        raise RecordError(NO_REASON)
    row[WITHDRAWN_AT] = stamp(records)
    row[parking_lot_fields.WITHDRAWN_REASON] = reason.strip()
    unblock(records, {question_id})
    save(records, record)
    return WITHDRAWN_LINE.format(question_id)


def log(records: Records, summary: str, evidence: str) -> str:
    record = started(records)
    entries = record[record_rules.LOG]
    entry_id = LOG_ID.format(number=len(entries) + FIRST_ENTRY, slug=declaration.slug(records.clean(summary)))
    said = {record_rules.SUMMARY: summary, record_rules.EVIDENCE: evidence}
    problem = record_rules.log_problem(entry_id, said)
    if problem is not None:
        raise RecordError(str(problem))
    entries.append({parking_lot_fields.ROW_ID: entry_id, LOGGED_AT: stamp(records), **said})
    save(records, record)
    return LOGGED_LINE.format(entry_id)


def reply(records: Records, ask_id: str, text: str) -> str:
    record = started(records)
    if ask_id not in by_id(asked_rows(records)):
        raise RecordError(NOT_ASKED.format(ask_id))
    if ask_id in by_id(record[REPLIES]):
        raise RecordError(ALREADY_REPLIED.format(ask_id))
    problem = record_rules.reply_problem(text)
    if problem is not None:
        raise RecordError(str(problem))
    record[REPLIES].append(
        {parking_lot_fields.ROW_ID: ask_id, record_rules.REPLY: text, record_rules.REPLIEDAT: stamp(records)}
    )
    save(records, record)
    return REPLIED_LINE.format(ask_id)


def chat_id(records: Records, asked_at: str, question: str) -> str:
    return str(uuid.uuid5(uuid.NAMESPACE_OID, plain_words.SPACE.join((records.session_id, asked_at, question))))


def chat(records: Records, question: str, text: str) -> str:
    record = started(records)
    said = [at for _, at, message in records.said(question) if at and declaration.says_quoted(message, question)]
    if not said:
        raise RecordError(NOT_SAID.format(operator_approval.MIN_QUOTED_WORDS, question))
    asked_at = max(said)
    ask_id = chat_id(records, asked_at, question)
    asks = record.setdefault(CHAT_ASKS, [])
    if ask_id in by_id(asks):
        raise RecordError(ALREADY_REPLIED.format(ask_id))
    problem = record_rules.reply_problem(text)
    if problem is not None:
        raise RecordError(str(problem))
    asks.append(
        {
            parking_lot_fields.ROW_ID: ask_id,
            parking_lot_fields.QUESTION: question,
            record_rules.ASKEDAT: asked_at,
            record_rules.REPLY: text,
            record_rules.REPLIEDAT: stamp(records),
        }
    )
    save(records, record)
    return CHAT_LINE.format(ask_id)


def board(records: Records) -> session_board.Board:
    return session_board.Board(records.session_id, records.folder, records.files, stamp(records), operator_doc(records))


type BoardStep = Callable[[session_board.Board, Doc], list[str]]


def boarded(records: Records, step: BoardStep) -> str:
    record = started(records)
    lines = step(board(records), record)
    save(records, record)
    return text_lines.LINE_END.join(lines)


def confined_text(records: Records, path: str) -> str:
    return records.files.read_text(allowed_paths.confined_in(path, records.allowed(), records.files))


def report(records: Records, options: argparse.Namespace) -> str:
    page = session_board.page_text(options.file, confined_text(records, options.file))
    found = (
        session_board.findings(options.findings, confined_text(records, options.findings)) if options.findings else []
    )

    def filed(held: session_board.Board, record: Doc) -> list[str]:
        lines = session_board.report(held, record, options.kind, options.title, options.summary, found)
        target = session_board.report_path(records.folder, records.session_id, options.kind)
        atomic_write.write(target, records.clean(page).encode(), records.files)
        return lines

    return boarded(records, filed)


def read_key(row: Doc, at: str) -> str:
    return READ_KEY.format(id=row[parking_lot_fields.ROW_ID], at=row[at])


def turn_line(records: Records) -> dict[str, str]:
    turn = read_doc(recorded_questions.turn_path(records.folder), records.files)
    if turn is None or not json_fields.same_text(turn, run_queue.SESSION_FIELD, records.session_id):
        return {}
    since = turn[run_queue.HEAD_SINCE_FIELD]
    line = TURN_LINE.format(repo=turn[run_queue.REPOSITORY_FIELD], since=since)
    return {READ_KEY.format(id=recorded_questions.TURN_NAME, at=since): line}


def unread(records: Records) -> dict[str, str]:
    record = started(records)
    replied = by_id(record[REPLIES])
    marks = json_fields.sequence(read_doc(read_marks_path(records), records.files), READ_FOLDER)
    answered = {
        read_key(row, parking_lot_fields.ANSWERED_AT): ANSWERED_LINE.format(
            id=question_id, question=row[parking_lot_fields.QUESTION], answer=row[parking_lot_fields.ANSWER]
        )
        for question_id, row in answered_rows(records)
    }
    asked = {
        read_key(row, record_rules.ASKEDAT): ASKED_LINE.format(
            id=row[parking_lot_fields.ROW_ID], question=row[parking_lot_fields.QUESTION]
        )
        for row in asked_rows(records)
        if row[record_rules.REPLY] is None and row[parking_lot_fields.ROW_ID] not in replied
    }
    landed = {
        read_key(row, parking_lot.LANDED_AT): LANDED_LINE.format(
            id=row[parking_lot_fields.ROW_ID], repo=row[REPOSITORY]
        )
        for row in landed_rows(records)
    }
    commits = landed | moved_lines(records, record) | marked_lines(records, record, marks)
    found = answered | asked | commits | turn_line(records) | session_board.news(board(records), record)
    return {key: line for key, line in found.items() if key not in marks}


def answers(records: Records, tell: Callable[[str], None]) -> None:
    record = started(records)
    found = unread(records)
    if not found:
        tell(NOTHING_NEW)
        return
    marks = json_fields.sequence(read_doc(read_marks_path(records), records.files), READ_FOLDER)
    unblock(records, {question_id for question_id, _ in answered_rows(records)})
    save(records, record)
    tell(text_lines.LINE_END.join(found.values()))
    write_doc(read_marks_path(records), {READ_FOLDER: [*marks, *found]}, records.files)


def show(records: Records) -> str:
    return json.dumps(started(records), indent=JSON_INDENT)


def parser() -> argparse.ArgumentParser:
    import argparse

    top = argparse.ArgumentParser(prog=tool_work.SESSION_RECORD_SCRIPT)
    commands = top.add_subparsers(dest=argparse_words.COMMAND_DEST, required=True)
    commands.add_parser(START)
    parked = commands.add_parser(PARK)
    parked.add_argument(parking_lot_fields.ROW_ID)
    parked.add_argument(FILE_ARGUMENT, help=QUESTION_FILE_HELP)
    parked.add_argument(BLOCKS, dest=BLOCKS_DEST, action=argparse_words.APPEND, required=True, help=BLOCKS_HELP)
    withdrawn = commands.add_parser(WITHDRAW)
    withdrawn.add_argument(parking_lot_fields.ROW_ID)
    withdrawn.add_argument(REASON_ARGUMENT)
    logged = commands.add_parser(record_rules.LOG)
    logged.add_argument(record_rules.SUMMARY)
    logged.add_argument(record_rules.EVIDENCE)
    replied = commands.add_parser(record_rules.REPLY)
    replied.add_argument(parking_lot_fields.ROW_ID)
    replied.add_argument(TEXT_ARGUMENT)
    chatted = commands.add_parser(CHAT)
    chatted.add_argument(parking_lot_fields.QUESTION)
    chatted.add_argument(TEXT_ARGUMENT)
    claimed = commands.add_parser(CLAIM)
    claimed.add_argument(session_board.REPOSITORY)
    claimed.add_argument(session_board.PATHS, nargs=argparse_words.ONE_OR_MORE)
    released = commands.add_parser(RELEASE)
    released.add_argument(parking_lot_fields.ROW_ID)
    handed = commands.add_parser(declaration_fields.HANDOFF)
    handed.add_argument(TO_ARGUMENT)
    handed.add_argument(record_rules.SUMMARY)
    handed.add_argument(session_board.DETAIL)
    taken = commands.add_parser(TAKEN)
    taken.add_argument(FROM_ARGUMENT)
    taken.add_argument(parking_lot_fields.ROW_ID)
    taken.add_argument(session_board.OUTCOME)
    reported = commands.add_parser(REPORT)
    reported.add_argument(signed_words.KIND)
    reported.add_argument(session_board.TITLE)
    reported.add_argument(record_rules.SUMMARY)
    reported.add_argument(FILE_ARGUMENT, help=PAGE_FILE_HELP)
    reported.add_argument(FINDINGS_FLAG, dest=session_board.FINDINGS, help=FINDINGS_HELP)
    commands.add_parser(ANSWERS)
    commands.add_parser(declaration.SHOW)
    return top


type Verb = Callable[[Records, argparse.Namespace], str]

WRITING_VERBS: dict[str, Verb] = {
    PARK: lambda records, options: park(records, options.id, options.file, options.blocks),
    WITHDRAW: lambda records, options: withdraw(records, options.id, options.reason),
    record_rules.LOG: lambda records, options: log(records, options.summary, options.evidence),
    record_rules.REPLY: lambda records, options: reply(records, options.id, options.text),
    CHAT: lambda records, options: chat(records, options.question, options.text),
    CLAIM: lambda records, options: boarded(
        records, lambda held, record: session_board.claim(held, record, options.repository, options.paths)
    ),
    RELEASE: lambda records, options: boarded(
        records, lambda held, record: session_board.release(held, record, options.id)
    ),
    declaration_fields.HANDOFF: lambda records, options: boarded(
        records,
        lambda held, record: session_board.hand_over(held, record, options.to, options.summary, options.detail),
    ),
    TAKEN: lambda records, options: boarded(
        records, lambda held, record: session_board.take(held, record, options.giver, options.id, options.outcome)
    ),
    REPORT: report,
}


def carry_out(
    records: Records, options: argparse.Namespace, pause: Callable[[], None], tell: Callable[[str], None]
) -> None:
    if options.command == declaration.SHOW:
        tell(show(records))
        return
    with records.files.exclusive(record_path(records)):
        if options.command == ANSWERS:
            answers(records, tell)
        elif options.command == START:
            tell(start(records, pause))
        else:
            tell(WRITING_VERBS[options.command](records, options))


def run(arguments: list[str], records: Records | None, pause: Callable[[], None], tell: Callable[[str], None]) -> int:
    options = parser().parse_args(arguments)
    if records is None:
        tell(REFUSED.format(NO_SESSION.format(claude_code_protocol.SESSION_ENV)))
        return exit_codes.FAILED
    try:
        carry_out(records, options, pause, tell)
    except (OSError, ValueError) as refusal:
        tell(REFUSED.format(refusal))
        return exit_codes.FAILED
    return exit_codes.SUCCEEDED


def written_cards(folder: str, files: RecordFiles) -> list[tuple[str, Doc]]:
    names = sorted(files.list_dir(folder)) if files.is_dir(folder) else []
    return [
        (name.removesuffix(suffix), read_doc(os.path.join(folder, name), files) or {})
        for suffix in (parking_lot_commits.LANDED_SUFFIX, session_home.JSON_SUFFIX)
        for name in names
        if name.endswith(suffix)
    ]


def live_transcript(session_id: str, adapters: Adapters) -> handle.Session:
    home = claude_temp.home_in(adapters.environ)
    return session.transcript_for(None, session_id, adapters.environ, files=adapters.files, home=home)


def live_goal_asked(session_id: str, adapters: Adapters) -> str | None:
    at = goal_pin.goal_set_time(live_transcript(session_id, adapters), goal_pin.process_pins(adapters))
    return None if at is None else utc_marks.record_stamp(datetime.fromtimestamp(at, UTC))


def live_said(session_id: str, adapters: Adapters, quote: str) -> list[declaration.OperatorRecord]:
    return declaration.chat_records(live_transcript(session_id, adapters), quote, adapters=adapters)


def live_goal(session_id: str, adapters: Adapters) -> str | None:
    transcript = live_transcript(session_id, adapters)
    state_root = claude_temp.stop_hook_state_root_of(adapters)
    return goal_pin.goal_in_force(transcript, state_root, session_id, pins=goal_pin.process_pins(adapters))


def process_records(adapters: Adapters) -> Records | None:
    return records_of(adapters.environ.get(claude_code_protocol.SESSION_ENV), adapters)


def records_of(session_id: str | None, adapters: Adapters) -> Records | None:
    if not session_id or not session_home.RE_SESSION_ID.fullmatch(session_id):
        return None
    folder = recorded_questions.records_folder(claude_temp.account_root_of(adapters))
    return Records(
        session_id=session_id,
        folder=folder,
        files=adapters.files,
        clock=lambda: datetime.now(UTC),
        goal=functools.partial(live_goal, session_id, adapters),
        goal_asked=functools.partial(live_goal_asked, session_id, adapters),
        said=functools.partial(live_said, session_id, adapters),
        declaration_path=session_home.declaration_path(session_id, adapters=adapters),
        declarations=declaration.process_store(adapters),
        cards=lambda: written_cards(parking_lot_commits.commits_dir(session_id, commits=adapters), adapters.files),
        outdated=lambda key, card: card_owed.outdated(session_id, key, card, adapters),
        allowed=functools.partial(allowed_paths.roots_of, adapters),
        operator_key=signed_words.public_key(adapters.environ),
        sync_problem=lambda: record_sync.problem(folder, adapters.files, datetime.now(UTC)),
        clean=redaction.cleaner(adapters),
    )


def refresh_live(adapters: Adapters) -> None:
    records = process_records(adapters)
    if records is not None:
        refresh_or_record(records, adapters)


def refresh_or_record(records: Records, adapters: Adapters) -> None:
    try:
        refresh(records)
    except (OSError, ValueError) as failure:
        adapters.record(failure)
