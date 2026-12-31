import functools
import json
import os
from collections.abc import Callable, Iterable
from contextlib import AbstractContextManager
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol

from harness.hooks import (
    artifact_check,
    card_owed,
    declaration,
    declaration_fields,
    goal_pin,
    parking_lot_commits,
    parking_lot_fields,
    record_sync,
    recorded_questions,
    signed_words,
)
from harness.hooks.recorded_questions import WITHDRAWN_AT, read_doc
from harness.shared import (
    allowed_paths,
    argparse_words,
    atomic_write,
    claude_code_protocol,
    claude_temp,
    env_names,
    exit_codes,
    json_fields,
    session_home,
    text_lines,
    utc_marks,
)
from harness.shared.adapter_set import Adapters
from harness.skills.parking_lot import parking_lot
from harness.transcripts import session

if TYPE_CHECKING:
    import argparse

READ_FOLDER = "read"
RESTORE_FOLDER = "restore"

STARTED_AT = "startedAt"
LAST_SEEN_AT = "lastSeenAt"
ENDED_AT = "endedAt"
REPLIES = "replies"
COMMIT_MESSAGES = "commitMessages"
LOGGED_AT = "loggedAt"
REPOSITORY = "repository"
STATE = "state"
QUESTION_ID = "questionId"
DETAIL = "detail"
UPDATED_AT = "updatedAt"
ASKED = "asked"
COMMITTED = "committed"

START = "start"
PARK = "park"
WITHDRAW = "withdraw"
ANSWERS = "answers"
WAIT = "wait"

PROG = "session_record_cli.py"
BLOCKS = "--blocks"
FILE_ARGUMENT = "file"
REASON_ARGUMENT = "reason"
TEXT_ARGUMENT = "text"
BLOCKS_DEST = "blocks"
BLOCKS_HELP = "an open item the answer decides; repeat it for each one"
QUESTION_FILE_HELP = "a JSON file holding question, context, recommendation, options and authority"

JSON_INDENT = 1
FIRST_ENTRY = 1
LOG_ID = "{number:02d}-{slug}"
READ_KEY = "{id} {at}"
REFUSED = "REFUSED: {}"
STARTED_LINE = "started {}"
PARKED_LINE = "parked {}"
WITHDRAWN_LINE = "withdrew {}"
LOGGED_LINE = "logged {}"
REPLIED_LINE = "replied to {}"
ANSWERED_LINE = "ANSWERED {id}: {question}\n{answer}"
ASKED_LINE = "ASKED {id}: {question}"
LANDED_LINE = "LANDED {id}: this commit is on origin; run parking_lot.py committed {repo}"
NOTHING_NEW = "nothing new from the operator"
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
NO_KEY = "{} is not set, so no answer could be told from one a script wrote, and no record is started"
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
    declaration_path: str
    declarations: declaration.Store
    cards: Cards
    shown: Callable[[str, str], None]
    allowed: Callable[[], Iterable[str]]
    operator_key: int | None
    sync_problem: Callable[[], str | None]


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
        artifact_check.GOAL_DOC: None,
        STARTED_AT: at,
        LAST_SEEN_AT: at,
        ENDED_AT: None,
        parking_lot_fields.QUESTIONS: [],
        declaration_fields.ITEMS: [],
        REPLIES: [],
        artifact_check.LOG: [],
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
        artifact_check.SUMMARY: found[declaration_fields.TEXT],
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
    held = by_id(before)
    return [{**row, UPDATED_AT: updated_at(row, held.get(name), at)} for name, row in by_id(rows).items()]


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


def commit_rows(records: Records, cards: Iterable[tuple[str, Doc]], before: Iterable[Doc]) -> list[Doc]:
    written = {
        key: commit_row(key, card)
        for key, card in cards
        if all(name in card for name in (parking_lot.MESSAGE, parking_lot.READY, parking_lot.WRITTEN_AT))
    }
    landed = landings(records)
    return [
        {**row, parking_lot.LANDED_AT: row[parking_lot.LANDED_AT] or landed.get(written_message(row))}
        for row in (by_id(before) | written).values()
    ]


def save(records: Records, record: Doc) -> None:
    at, cards = stamp(records), records.cards()
    parked = set(by_id(record[parking_lot_fields.QUESTIONS]))
    rebuild_declaration(records, record[declaration_fields.ITEMS])
    write_doc(
        record_path(records),
        {
            **record,
            artifact_check.GOAL_DOC: records.goal() or record[artifact_check.GOAL_DOC],
            LAST_SEEN_AT: at,
            declaration_fields.ITEMS: item_rows(records, record[declaration_fields.ITEMS], parked, at),
            COMMIT_MESSAGES: commit_rows(records, cards, record[COMMIT_MESSAGES]),
        },
        records.files,
    )
    for key, card in cards:
        if card.get(parking_lot.LANDED_AT) is None and card.get(parking_lot.WRITTEN_AT):
            records.shown(key, card[parking_lot.WRITTEN_AT])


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


def refuse_unsynced(records: Records) -> None:
    problem = records.sync_problem()
    if problem is not None:
        raise RecordError(problem)


def start(records: Records, pause: Callable[[], None]) -> str:
    if records.files.is_file(record_path(records)):
        raise RecordError(ALREADY_STARTED)
    if records.operator_key is None:
        raise RecordError(NO_KEY.format(env_names.HARNESS_OPERATOR_PUBLIC_KEY))
    refuse_unsynced(records)
    write_doc(restore_path(records), {}, records.files)
    while records.files.is_file(restore_path(records)):
        refuse_unsynced(records)
        pause()
    restored = read_doc(record_path(records), records.files)
    save(records, new_record(stamp(records)) if restored is None else {**restored, ENDED_AT: None})
    return STARTED_LINE.format(record_path(records))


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
            artifact_check.ASKEDAT: words[signed_words.AT],
            artifact_check.REPLY: row.get(artifact_check.REPLY),
        }
        for row, words in zip(found, signed, strict=True)
        if words is not None
    ]


def landed_rows(records: Records) -> list[Doc]:
    known = {key for key, card in records.cards() if card.get(parking_lot.LANDED_AT)}
    landed = landings(records)
    return [
        {**row, parking_lot.LANDED_AT: landed[written_message(row)]}
        for row in started(records)[COMMIT_MESSAGES]
        if row[parking_lot_fields.ROW_ID] not in known and written_message(row) in landed
    ]


def refuse_question(question_id: str, asked: Doc, at: str, records: Records) -> None:
    judged = {
        **asked,
        artifact_check.ASKEDBY: records.session_id,
        artifact_check.ASKEDAT: at,
        parking_lot_fields.STATUS: parking_lot_fields.OPEN,
    }
    problem = artifact_check.question_problem(
        claude_code_protocol.ARTIFACT_SET, question_id, judged, None, answered=answered_rows(records)
    )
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
    refuse_question(question_id, asked, at, records)
    with records.files.exclusive(records.declaration_path):
        doc = declared(records)
        for item_id in item_ids:
            if declaration.item(doc, item_id).get(declaration_fields.DONE):
                raise RecordError(FINISHED_ITEM.format(item_id))
        set_pending(records, doc, item_ids, question_id)
    row = {
        parking_lot_fields.ROW_ID: question_id,
        **asked,
        artifact_check.ASKEDAT: at,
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
    entries = record[artifact_check.LOG]
    entry_id = LOG_ID.format(number=len(entries) + FIRST_ENTRY, slug=declaration.slug(summary))
    at = stamp(records)
    judged = {artifact_check.SUMMARY: summary, artifact_check.EVIDENCE: evidence, artifact_check.LOG_AT: at}
    problem = artifact_check.log_problem(claude_code_protocol.ARTIFACT_SET, entry_id, judged)
    if problem is not None:
        raise RecordError(str(problem))
    entries.append(
        {
            parking_lot_fields.ROW_ID: entry_id,
            LOGGED_AT: at,
            artifact_check.SUMMARY: summary,
            artifact_check.EVIDENCE: evidence,
        }
    )
    save(records, record)
    return LOGGED_LINE.format(entry_id)


def reply(records: Records, ask_id: str, text: str) -> str:
    record = started(records)
    if ask_id not in by_id(asked_rows(records)):
        raise RecordError(NOT_ASKED.format(ask_id))
    if ask_id in by_id(record[REPLIES]):
        raise RecordError(ALREADY_REPLIED.format(ask_id))
    given = {artifact_check.REPLY: text, artifact_check.REPLIEDAT: stamp(records)}
    problem = artifact_check.reply_problem({**given, parking_lot_fields.STATUS: parking_lot_fields.REPLIED})
    if problem is not None:
        raise RecordError(str(problem))
    record[REPLIES].append({parking_lot_fields.ROW_ID: ask_id, **given})
    save(records, record)
    return REPLIED_LINE.format(ask_id)


def read_key(row: Doc, at: str) -> str:
    return READ_KEY.format(id=row[parking_lot_fields.ROW_ID], at=row[at])


def unread(records: Records) -> dict[str, str]:
    replied = by_id(started(records)[REPLIES])
    marks = json_fields.sequence(read_doc(read_marks_path(records), records.files), READ_FOLDER)
    answered = {
        read_key(row, parking_lot_fields.ANSWERED_AT): ANSWERED_LINE.format(
            id=question_id, question=row[parking_lot_fields.QUESTION], answer=row[parking_lot_fields.ANSWER]
        )
        for question_id, row in answered_rows(records)
    }
    asked = {
        read_key(row, artifact_check.ASKEDAT): ASKED_LINE.format(
            id=row[parking_lot_fields.ROW_ID], question=row[parking_lot_fields.QUESTION]
        )
        for row in asked_rows(records)
        if row[artifact_check.REPLY] is None and row[parking_lot_fields.ROW_ID] not in replied
    }
    landed = {
        read_key(row, parking_lot.LANDED_AT): LANDED_LINE.format(
            id=row[parking_lot_fields.ROW_ID], repo=row[REPOSITORY]
        )
        for row in landed_rows(records)
    }
    return {key: line for key, line in (answered | asked | landed).items() if key not in marks}


def answers(records: Records) -> str:
    record = started(records)
    found = unread(records)
    if not found:
        return NOTHING_NEW
    marks = json_fields.sequence(read_doc(read_marks_path(records), records.files), READ_FOLDER)
    unblock(records, {question_id for question_id, _ in answered_rows(records)})
    save(records, record)
    write_doc(read_marks_path(records), {READ_FOLDER: [*marks, *found]}, records.files)
    return text_lines.LINE_END.join(found.values())


def wait(records: Records, pause: Callable[[], None]) -> str:
    while not (found := unread(records)):
        pause()
    return text_lines.LINE_END.join(found.values())


def show(records: Records) -> str:
    return json.dumps(started(records), indent=JSON_INDENT)


def parser() -> argparse.ArgumentParser:
    import argparse

    top = argparse.ArgumentParser(prog=PROG)
    commands = top.add_subparsers(dest=argparse_words.COMMAND_DEST, required=True)
    commands.add_parser(START)
    parked = commands.add_parser(PARK)
    parked.add_argument(parking_lot_fields.ROW_ID)
    parked.add_argument(FILE_ARGUMENT, help=QUESTION_FILE_HELP)
    parked.add_argument(BLOCKS, dest=BLOCKS_DEST, action=argparse_words.APPEND, required=True, help=BLOCKS_HELP)
    withdrawn = commands.add_parser(WITHDRAW)
    withdrawn.add_argument(parking_lot_fields.ROW_ID)
    withdrawn.add_argument(REASON_ARGUMENT)
    logged = commands.add_parser(artifact_check.LOG)
    logged.add_argument(artifact_check.SUMMARY)
    logged.add_argument(artifact_check.EVIDENCE)
    replied = commands.add_parser(artifact_check.REPLY)
    replied.add_argument(parking_lot_fields.ROW_ID)
    replied.add_argument(TEXT_ARGUMENT)
    commands.add_parser(ANSWERS)
    commands.add_parser(WAIT)
    commands.add_parser(declaration.SHOW)
    return top


type Verb = Callable[[Records, argparse.Namespace], str]

WRITING_VERBS: dict[str, Verb] = {
    PARK: lambda records, options: park(records, options.id, options.file, options.blocks),
    WITHDRAW: lambda records, options: withdraw(records, options.id, options.reason),
    artifact_check.LOG: lambda records, options: log(records, options.summary, options.evidence),
    artifact_check.REPLY: lambda records, options: reply(records, options.id, options.text),
    ANSWERS: lambda records, options: answers(records),
}


def ran(records: Records, options: argparse.Namespace, pause: Callable[[], None]) -> str:
    if options.command == WAIT:
        return wait(records, pause)
    if options.command == declaration.SHOW:
        return show(records)
    with records.files.exclusive(record_path(records)):
        if options.command == START:
            return start(records, pause)
        return WRITING_VERBS[options.command](records, options)


def run(arguments: list[str], records: Records | None, pause: Callable[[], None]) -> tuple[int, str]:
    options = parser().parse_args(arguments)
    if records is None:
        return exit_codes.FAILED, REFUSED.format(NO_SESSION.format(claude_code_protocol.SESSION_ENV))
    try:
        return exit_codes.SUCCEEDED, ran(records, options, pause)
    except (OSError, ValueError) as refusal:
        return exit_codes.FAILED, REFUSED.format(refusal)


def written_cards(folder: str, files: RecordFiles) -> list[tuple[str, Doc]]:
    names = sorted(files.list_dir(folder)) if files.is_dir(folder) else []
    return [
        (name.removesuffix(suffix), read_doc(os.path.join(folder, name), files) or {})
        for suffix in (parking_lot_commits.LANDED_SUFFIX, session_home.JSON_SUFFIX)
        for name in names
        if name.endswith(suffix)
    ]


def live_goal(session_id: str, adapters: Adapters) -> str | None:
    home = claude_temp.home_in(adapters.environ)
    transcript = session.transcript_for(None, session_id, adapters.environ, files=adapters.files, home=home)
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
        declaration_path=session_home.declaration_path(session_id, adapters=adapters),
        declarations=declaration.process_store(adapters),
        cards=lambda: written_cards(parking_lot_commits.commits_dir(session_id, commits=adapters), adapters.files),
        shown=lambda key, written_at: card_owed.stamp_published(session_id, key, written_at, adapters),
        allowed=functools.partial(allowed_paths.roots_of, adapters),
        operator_key=signed_words.public_key(adapters.environ),
        sync_problem=lambda: record_sync.problem(folder, adapters.files, datetime.now(UTC)),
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
