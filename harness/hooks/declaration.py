import collections
import contextlib
import copy
import functools
import json
import os
import re
from collections.abc import Callable, Iterable, Mapping
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, NamedTuple, Protocol

from harness.hooks import (
    declaration_fields,
    operator_approval,
    operator_words,
    parking_lot_fields,
    shell_command_rules,
    work_product_items,
)
from harness.ports import GitCalls
from harness.shared import (
    allowed_paths,
    atomic_write,
    claude_code_protocol,
    claude_temp,
    cli_paths,
    deferred_pattern,
    exit_codes,
    git_args,
    plain_words,
    session_home,
    text_lines,
    utc_marks,
    workspace_names,
)
from harness.shared.adapter_set import Adapters, built
from harness.shared.stop_tokens import RE_GOAL_LINE
from harness.transcripts import handle, session

if TYPE_CHECKING:
    import argparse

HELD_STAMP = 0
INCLUSIVE_END = 1
RECORD_AT = 1
ONE_WORD = 1

CLEAR = "clear_"
OPTION_PREFIX = "--"
CLEAR_OPTION = "--clear-"


FILES_KEY = "files"
NEWFILES = "newFiles"
DROP_APPROVAL = "dropApproval"
DROPPED_ACCEPTANCE = "droppedAcceptance"
MESSAGEID = "messageId"
OPTIONS = "options"
DEFERRED = "deferred"
KEY = "key"
REASON = "reason"
ARCHIVED = "archived"
ASK_SCOPED = "askScoped"

DECLARE = "declare"
ASK = "ask"
ATTACH = "attach"
REWORD = "reword"
FILES = "files"
DONE_COMMAND = "done"
ACCEPT = "accept"
DEFER = "defer"
UNDEFER = "undefer"
SHOW = "show"
OPEN = "open"

PATH = "--path"
TRANSCRIPT_NAMED = "transcript_named"
TEXT_FILE = "--text-file"
FILE = "--file"
NEW_FILE = "--new-file"
DROP_FILE = "--drop-file"
PEER = "--peer"
APPROVAL = "--approval"
APPROVED_BY = "--approved-by"
APPROVED_BY_DEST = "approved_by"
UNDO = "--undo"
UNDO_DEST = "undo"
WAITS_ON_PEER = "--waits-on-peer"
WAITS_ON_FILE = "--waits-on-file"
WAITS_ON_HANDOFF = "--waits-on-handoff"
CLEAR_WAITS_ON = "--clear-waits-on"
COMMAND = "--command"
COMMAND_ARGV = "command_argv"
EXPECT = "--expect"
REASON_2 = "--reason"
WORDS_ARG = "words"
TEXT_ARG = "text"
FILE_ARG = "file"
STORE_TRUE = "store_true"
APPEND = "append"
ONE_OR_MORE = "+"
ANY_NUMBER = "*"
OPTIONAL = "?"
PROG = "declaration_cli.py"
WORDS_HELP = "the deliverable, or a repo and the deliverable"
COMMAND_HELP = "one argv element per --command"

type Doc = dict[str, Any]
type Approval = dict[str, Any]
type OperatorRecord = tuple[str | None, str | None, str]
type Answer = dict[str, Any]
type ShapeProblem = Callable[[str, list[str], set[str]], str | None]
type DirectiveProblem = Callable[[str, str, str, bool], str | None]
type Declines = Callable[[str, Iterable[str]], bool]
type Stamp = tuple[int, int]
type Record = dict[str, Any]

ARCHIVE_SUFFIX = ".archive.json"
JSON_INDENT = 1
SLUG_WORDS = 4
MOST_ADD_WORDS = 2
CURLY_APOSTROPHES = (chr(0x2019), chr(0x2018))
RE_WORD = deferred_pattern.deferred(r"[a-z0-9']+")
RE_GOAL_COMMAND = deferred_pattern.deferred(r"^\s*" + re.escape(claude_code_protocol.GOAL_COMMAND) + r"\b")
RE_PARKED_ID = deferred_pattern.deferred("^" + parking_lot_fields.QUESTION_LETTER + r"\d+(-[a-z0-9-]+)?$")
LINK_FIELDS = (declaration_fields.AFTER, declaration_fields.UNTIL, declaration_fields.PLANT)
VIEW_FIELDS = (
    declaration_fields.PENDING,
    declaration_fields.AFTER,
    declaration_fields.UNTIL,
    declaration_fields.PLANT,
    declaration_fields.WAITS_ON,
    declaration_fields.BASELINE,
)
ASK_REPO = "*"
ASK_FILE_SEPARATOR = ":"
ID_JOIN = "-"
ITEM_SLUG = "item"
FIRST_NUMBER = 1
NUMBER_STEP = 1
QUEUED_MESSAGE_ID = "queued"
GOAL_MESSAGE_ID = "goal"
LIST_JOIN = ", "
BACKTICK = "`"
OPEN_TEXT_CHARS = 120
OPEN_LINE = "{} | {} | {} | {}"
WAITS_ON_LINE = "waitsOn {}"
NO_WAIT = "-"
NO_OPEN_ITEMS = "none"
COMMAND_LINE = "{} {}"
REFUSED = "REFUSED: {}"
PATH_SEPARATOR = "/"
WORKTREE = "worktree"
LIST = "list"
COUNT = "--count"
AHEAD_RANGE = git_args.ORIGIN_HEAD + ".." + git_args.HEAD
WORKTREE_LINE = WORKTREE + plain_words.SPACE
LEVEL = "0"

NO_TEXT = "an item needs text"
ASK_NO_TEXT = "an ask needs text"
STANDING_NAMES_FILES = "a standing item edits no file; name the files on a repo item instead"
GATE_WORD_FORMS = ("gate", "gates", "gated", "gating")
RE_GATE_WORD = deferred_pattern.deferred(plain_words.phrase_alternation(GATE_WORD_FORMS))
GATE_WORD_ITEM = (
    "an item never names the gate, in any form ('{}'): an item is the edit that makes its deliverable, finished "
    "only when that edit is in the tree, and a gate run proves the tree afterwards, never an item; word it as the "
    "fix and put any run's verdict in acceptance"
)
NEEDS_WORDS = (
    "the operator has written since this declaration was started, so an added item needs "
    "their words (--approval or --approved-by)"
)
ASK_NEEDS_WORDS = (
    "the operator has written since this declaration was started, so an ask needs their words "
    "(--approval or --approved-by)"
)
NOT_AN_ASK = "{} is a repo item, not an ask; name its files with files"
ATTACH_NAMES_NOTHING = "attach names a repo and at least one file"
STANDING_EDITS_NO_FILE = "a standing item edits no file"
FILES_NAME_NOTHING = "files names a file to add (--file, --new-file) or one to drop (--drop-file)"
NO_FILE_TO_DROP = "{} names no file {} to drop"
NOT_A_PARKED_ID = "'{}' is not a parked question id (qN-slug)"
NOT_A_LINK_FIELD_ERROR = "{} is not a link field"
WAIT_INCOMPLETE = "a wait names its peer and either its files or its hand-off's id"
WAIT_BOTH = "a wait names its files or its hand-off's id, never both"
ACCEPTANCE_FEW_WORDS = "an acceptance check quotes at least {} of the operator's words"
ACCEPTANCE_INCOMPLETE = "an acceptance check needs its name, its command and its expected output"
ACCEPTANCE_BAD_PATTERN = "expect is not a valid pattern ({})"
ACCEPTANCE_EXISTS = "an acceptance check named '{}' exists"
ACCEPTANCE_NAMES_ITEM = "'{}' is an item's id, and a drop names either by it: give the check another name"
DROP_NEEDS_WORDS = "dropping an item or an acceptance check needs the operator's words"
DROP_SAME_MESSAGE = (
    "a drop needs a newer operator message withdrawing the item, never the message that directed it, and {} is that "
    "message"
)
DROP_NOT_NEWER = (
    "a drop needs an operator message newer than the item's last direction at {}, and the words quoted are from {}"
)
NO_MOMENT = "no recorded time"
REWORD_LOSES_WORDS = "a reword keeps every word of the old item, and the new text loses: {}"
DEFER_INCOMPLETE = "a deferred finding needs its key and a reason naming where it waits"
NO_DEFERRAL = "'{}' has no deferral to remove"
NO_SUCH_ITEM_ERROR = "no item {}"
NOT_JSON = "{} is not JSON: {}"
NO_ITEMS_OBJECT = (
    "{} holds no items object: a declaration written before declaration_cli.py, which no hook reads until it is"
    " migrated to items keyed by id"
)
NOT_DIRECTED = "'{}' does not ask for this change: {}"
NOT_VERBATIM = "no operator message holds '{}' verbatim"
SHORT_QUOTE = (
    "'{}' is under {} words, so it counts only from a message that approves a question and refuses nothing: quote more"
    " of the operator's sentence"
)
UNNAMEABLE_ID = (
    "the new item's id '{}' holds a name the shell rule refuses in any command, so no later done, drop, pending or "
    "reword could name it: reword the item so its first words avoid that name"
)
ANSWER_DECLINES = "the session record's answer to {} declines its proposal: '{}'; it approves no change"
NO_ANSWER = "the session record holds no answer to {}"
GOAL_APPROVES_NO_OTHER = (
    "the operator's words are only in a pinned /goal, which approves an added item its sentence directs or a drop, "
    "never a {}"
)
NOT_PARKED_HERE = "'{}' is not a question in this session's record: park it with session_record_cli.py park first"
DOCS_ONLY = "a {key} item names only {index} or a {suffix} file under {key}, not {names}"
NOT_A_WORKSPACE_REPO_ERROR = "{} is no git repo directly under the workspace"
NOT_IN_CHECKOUT = "{} is in no checkout of {}; mark a file the edit creates with --new-file"
ADD_SHAPE = "an add takes the deliverable, or a repo and the deliverable"
ADD_TEXT_ONCE = "an add takes its text as the positional argument or --text-file, exactly one of them"
TEXT_FILE_REFUSED = "--text-file {}"
TEXT_FILE_UNREADABLE = "--text-file {} could not be read: {}"
NO_TRANSCRIPT = (
    "an approval is checked against this session's transcript, and none was found: {} is unset or names no "
    "transcript under the projects folder, so pass --transcript"
)
OWN_PEER = (
    "--peer {} is this declaration's own session, and a session watching itself is no peer: add its work for its "
    "repo, or with no repo when it reaches several"
)
NO_PATH = "no --path given and {} is unset, so no declaration is named"
ALREADY_DECLARED = "{} is already declared"
NOT_DECLARED = "{} holds no declaration; run declare first"


class DeclarationError(ValueError): ...


class DeclarationFiles(Protocol):
    def stamp(self, path: str) -> Stamp | None: ...

    def is_file(self, path: str) -> bool: ...

    def is_dir(self, path: str) -> bool: ...

    def exists(self, path: str) -> bool: ...

    def list_dir(self, path: str) -> list[str]: ...

    def modified(self, path: str) -> float: ...

    def real_path(self, path: str) -> str: ...

    def read_text(self, path: str) -> str: ...

    def read_lines(self, path: str) -> list[str]: ...

    def make_dirs(self, path: str) -> None: ...

    def write_temp_bytes(self, folder: str, suffix: str, data: bytes) -> str: ...

    def replace(self, source: str, target: str) -> None: ...

    def remove(self, path: str) -> None: ...

    def append_text(self, path: str, text: str) -> None: ...


class Store(NamedTuple):
    files: DeclarationFiles
    clock: Callable[[], datetime]
    parsed: dict[str, tuple[Stamp, Any]]
    views: dict[str, tuple[Stamp, dict[str, Any]]]


DECLARATION_PARSES: dict[str, tuple[Stamp, Any]] = {}
DECLARATION_VIEWS: dict[str, tuple[Stamp, dict[str, Any]]] = {}


def process_store(adapters: Adapters) -> Store:
    return Store(adapters.files, lambda: datetime.now(UTC), DECLARATION_PARSES, DECLARATION_VIEWS)


def empty() -> Doc:
    return {declaration_fields.ITEMS: {}, declaration_fields.DROPPED: {}}


def parsed_once(store: Store, path: str, stamp: Stamp, parse: Callable[[], Any]) -> Any:
    held = store.parsed.get(path)
    if held is None or held[HELD_STAMP] != stamp:
        held = (stamp, parse())
        store.parsed[path] = held
    _, value = held
    return copy.deepcopy(value)


def load(path: str, store: Store | Adapters) -> Doc | None:
    store = built(store, process_store)
    stamp = store.files.stamp(path)
    if stamp is None or not store.files.is_file(path):
        return None
    doc: Doc = parsed_once(store, path, stamp, lambda: parse_declaration(path, store.files))
    return doc


def parse_declaration(path: str, files: DeclarationFiles) -> Doc:
    try:
        doc = json.loads(files.read_text(path))
    except ValueError as error:
        raise DeclarationError(NOT_JSON.format(path, error)) from error
    if not isinstance(doc, dict) or not isinstance(doc.get(declaration_fields.ITEMS), dict):
        raise DeclarationError(NO_ITEMS_OBJECT.format(path))
    return doc


def parse_at(text: object) -> datetime | None:
    if not isinstance(text, str) or not text:
        return None
    try:
        moment = datetime.fromisoformat(text.replace(utc_marks.ZULU, utc_marks.UTC_OFFSET))
    except ValueError:
        return None
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def words(text: str | None) -> list[str]:
    if not text:
        return []
    lowered = text.lower()
    for curly in CURLY_APOSTROPHES:
        lowered = lowered.replace(curly, plain_words.APOSTROPHE)
    return RE_WORD.findall(lowered)


def without_goal(text: str | None) -> str | None:
    if not text or RE_GOAL_COMMAND.match(text):
        return None
    kept = RE_GOAL_LINE.sub("", text).strip()
    return kept or None


def runs_in(wanted: list[str], said: list[str]) -> bool:
    return any(said[start : start + len(wanted)] == wanted for start in range(len(said) - len(wanted) + INCLUSIVE_END))


def quotes(approval: str | None, message: str | None) -> bool:
    wanted, said = words(approval), words(message)
    if not wanted:
        return False
    if len(wanted) < operator_approval.MIN_QUOTED_WORDS:
        return (
            operator_approval.question_approval(wanted)
            and operator_approval.question_approval(said)
            and set(wanted) <= set(said)
        )
    return runs_in(wanted, said)


def after(at: str | None, since: str | None) -> bool:
    if since is None:
        return True
    moment, floor = parse_at(at), parse_at(since)
    return moment is not None and floor is not None and moment > floor


def quoted(approval: str | None, message: str | None) -> bool:
    wanted, said = words(approval), words(message)
    if len(wanted) >= operator_approval.MIN_QUOTED_WORDS:
        return runs_in(wanted, said)
    return quotes(approval, message)


def bind_approval(
    approval: str, records: Iterable[OperatorRecord], directs: Callable[[str], str | None] | None = None
) -> Approval:
    timed = sorted(
        records, key=lambda record: parse_at(record[RECORD_AT]) or datetime.min.replace(tzinfo=UTC), reverse=True
    )
    refusal = None
    for message_id, at, text in timed:
        if not quoted(approval, text):
            continue
        refusal = directs(text) if directs is not None else None
        if refusal is None:
            return {declaration_fields.WORDS: approval, MESSAGEID: message_id, declaration_fields.EVENT_AT: at}
    if refusal is not None:
        raise DeclarationError(NOT_DIRECTED.format(approval, refusal))
    if len(words(approval)) < operator_approval.MIN_QUOTED_WORDS:
        raise DeclarationError(SHORT_QUOTE.format(approval, operator_approval.MIN_QUOTED_WORDS))
    raise DeclarationError(NOT_VERBATIM.format(approval))


def bind_question(
    question_id: str, answers: Iterable[tuple[str, str]], declined: Mapping[str, str] | None = None
) -> Approval:
    for answered_id, answered_at in answers:
        if answered_id == question_id:
            return {parking_lot_fields.QUESTION: question_id, parking_lot_fields.ANSWERED_AT: answered_at}
    if declined and question_id in declined:
        raise DeclarationError(ANSWER_DECLINES.format(question_id, declined[question_id]))
    raise DeclarationError(NO_ANSWER.format(question_id))


def slug(text: str) -> str:
    return ID_JOIN.join(word.replace(plain_words.APOSTROPHE, "") for word in words(text)[:SLUG_WORDS]) or ITEM_SLUG


def passable(stem: str) -> str:
    for name in claude_temp.SHELL_UNTOUCHED_FOLDERS:
        stem = re.sub(re.escape(name), name.replace(ID_JOIN, ""), stem, flags=re.IGNORECASE)
    return stem


def new_id(doc: Doc, repo: str, text: str) -> str:
    stem = passable(repo.lower() + ID_JOIN + slug(text))
    number = FIRST_NUMBER
    while (
        stem + ID_JOIN + str(number) in doc[declaration_fields.ITEMS]
        or stem + ID_JOIN + str(number) in doc[declaration_fields.DROPPED]
        or accepted(doc, stem + ID_JOIN + str(number)) is not None
    ):
        number += NUMBER_STEP
    return stem + ID_JOIN + str(number)


def refuse_unnameable_id(item_id: str) -> None:
    if any(pattern.search(item_id) for pattern, _ in shell_command_rules.INTENT_RULES):
        raise DeclarationError(UNNAMEABLE_ID.format(item_id))


def item(doc: Doc, item_id: str) -> dict[str, Any]:
    found = doc[declaration_fields.ITEMS].get(item_id)
    if not isinstance(found, dict):
        raise DeclarationError(NO_SUCH_ITEM_ERROR.format(item_id))
    return found


def file_list(files: Iterable[str] | None, new_files: Iterable[str] | None) -> list[str]:
    return sorted(set(files or []) | set(new_files or []))


def refuse_gate_word(text: str) -> None:
    if RE_GATE_WORD.search(plain_words.normalised_words(text)):
        raise DeclarationError(GATE_WORD_ITEM.format(text.strip()))


def add(
    doc: Doc,
    repo: str,
    text: str,
    files: Iterable[str] | None,
    approval: Approval | None = None,
    peer: str | None = None,
    new_files: Iterable[str] | None = None,
    baseline: bool = False,
) -> str:
    if not text or not text.strip():
        raise DeclarationError(NO_TEXT)
    refuse_gate_word(text)
    listed = file_list(files, new_files)
    if peer is not None and listed:
        raise DeclarationError(STANDING_NAMES_FILES)
    if approval is None and not baseline:
        raise DeclarationError(NEEDS_WORDS)
    item_id = new_id(doc, repo, text)
    refuse_unnameable_id(item_id)
    doc[declaration_fields.ITEMS][item_id] = {
        declaration_fields.REPO: repo,
        declaration_fields.TEXT: text.strip(),
        FILES_KEY: listed,
        NEWFILES: sorted(set(new_files or [])),
        declaration_fields.DONE: False,
        declaration_fields.APPROVAL: approval,
        declaration_fields.PEER: peer,
    }
    if approval is None:
        doc[declaration_fields.ITEMS][item_id][declaration_fields.BASELINE] = True
    return item_id


def reword(doc: Doc, item_id: str, text: str, approval: Approval | None) -> None:
    if not text or not text.strip():
        raise DeclarationError(NO_TEXT)
    refuse_gate_word(text)
    found = item(doc, item_id)
    lost = collections.Counter(words(str(found[declaration_fields.TEXT]))) - collections.Counter(words(text))
    if lost:
        raise DeclarationError(REWORD_LOSES_WORDS.format(LIST_JOIN.join(sorted(lost))))
    found[declaration_fields.TEXT] = text.strip()
    if approval is not None:
        found[declaration_fields.APPROVAL] = approval


def add_ask(doc: Doc, text: str, approval: Approval | None, baseline: bool = False) -> str:
    if not text or not text.strip():
        raise DeclarationError(ASK_NO_TEXT)
    refuse_gate_word(text)
    if approval is None and not baseline:
        raise DeclarationError(ASK_NEEDS_WORDS)
    item_id = new_id(doc, ASK_REPO, text)
    doc[declaration_fields.ITEMS][item_id] = {
        declaration_fields.REPO: ASK_REPO,
        declaration_fields.TEXT: text.strip(),
        FILES_KEY: [],
        NEWFILES: [],
        declaration_fields.DONE: False,
        declaration_fields.APPROVAL: approval,
        declaration_fields.PEER: None,
    }
    if approval is None:
        doc[declaration_fields.ITEMS][item_id][declaration_fields.BASELINE] = True
    return item_id


def attach(doc: Doc, item_id: str, repo: str, files: Iterable[str]) -> str:
    found = item(doc, item_id)
    if found.get(declaration_fields.REPO) != ASK_REPO:
        raise DeclarationError(NOT_AN_ASK.format(item_id))
    named = [repo + ASK_FILE_SEPARATOR + name for name in files if name and name.strip()]
    if not repo or not named:
        raise DeclarationError(ATTACH_NAMES_NOTHING)
    found[FILES_KEY] = sorted(set(found.get(FILES_KEY, [])) | set(named))
    return item_id


def ask_files(found: dict[str, Any]) -> dict[str, list[str]]:
    by_repo: dict[str, list[str]] = {}
    for name in found.get(FILES_KEY, []):
        repo, _, path = name.partition(ASK_FILE_SEPARATOR)
        by_repo.setdefault(repo, []).append(path)
    return by_repo


def set_files(
    doc: Doc,
    item_id: str,
    files: Iterable[str] | None,
    new_files: Iterable[str] | None = None,
    dropped: Iterable[str] | None = None,
) -> None:
    found = item(doc, item_id)
    added = file_list(files, new_files)
    removed = {name.strip() for name in dropped or [] if name and name.strip()}
    if found.get(declaration_fields.PEER) is not None and added:
        raise DeclarationError(STANDING_EDITS_NO_FILE)
    if not added and not removed:
        raise DeclarationError(FILES_NAME_NOTHING)
    unknown = sorted(removed - set(found.get(FILES_KEY, [])))
    if unknown:
        raise DeclarationError(NO_FILE_TO_DROP.format(item_id, LIST_JOIN.join(unknown)))
    listed = sorted((set(found.get(FILES_KEY, [])) | set(added)) - removed)
    marked = (set(found.get(NEWFILES, [])) | set(new_files or [])) - removed
    found[FILES_KEY], found[NEWFILES] = listed, sorted(marked)


def set_done(doc: Doc, item_id: str, done: bool = True) -> None:
    item(doc, item_id)[declaration_fields.DONE] = bool(done)


def set_pending(doc: Doc, item_id: str, question: str | None) -> None:
    found = item(doc, item_id)
    if question is None:
        found.pop(declaration_fields.PENDING, None)
        return
    if not RE_PARKED_ID.match(question):
        raise DeclarationError(NOT_A_PARKED_ID.format(question))
    found[declaration_fields.PENDING] = question


def set_link(
    doc: Doc,
    item_id: str,
    fields: dict[str, str | None],
    waits_on: dict[str, Any] | None = None,
    clear_wait: bool = False,
) -> None:
    found = item(doc, item_id)
    if clear_wait:
        found.pop(declaration_fields.WAITS_ON, None)
    for name, value in fields.items():
        if name not in LINK_FIELDS:
            raise DeclarationError(NOT_A_LINK_FIELD_ERROR.format(name))
        if value is None:
            found.pop(name, None)
        else:
            found[name] = value
    if waits_on is not None:
        if not waits_on.get(declaration_fields.PEER) or not (
            waits_on.get(FILES_KEY) or waits_on.get(declaration_fields.HANDOFF)
        ):
            raise DeclarationError(WAIT_INCOMPLETE)
        if waits_on.get(FILES_KEY) and waits_on.get(declaration_fields.HANDOFF):
            raise DeclarationError(WAIT_BOTH)
        found[declaration_fields.WAITS_ON] = waits_on


def accept(doc: Doc, check: str, command: Iterable[str], expect: str, approval: Approval | None) -> str:
    if (
        approval is None
        or len(words(approval.get(declaration_fields.WORDS))) < declaration_fields.ACCEPTANCE_APPROVAL_MIN_WORDS
    ):
        raise DeclarationError(ACCEPTANCE_FEW_WORDS.format(declaration_fields.ACCEPTANCE_APPROVAL_MIN_WORDS))
    argv = list(command)
    if not check or not check.strip() or not argv or not expect or not expect.strip():
        raise DeclarationError(ACCEPTANCE_INCOMPLETE)
    try:
        re.compile(expect)
    except re.error as error:
        raise DeclarationError(ACCEPTANCE_BAD_PATTERN.format(error)) from error
    if accepted(doc, check) is not None:
        raise DeclarationError(ACCEPTANCE_EXISTS.format(check.strip()))
    if check.strip() in doc[declaration_fields.ITEMS]:
        raise DeclarationError(ACCEPTANCE_NAMES_ITEM.format(check.strip()))
    doc.setdefault(declaration_fields.ACCEPTANCE, []).append(
        {
            declaration_fields.CHECK: check.strip(),
            declaration_fields.EVENT_COMMAND: argv,
            declaration_fields.EXPECT: expect,
            declaration_fields.APPROVAL: approval,
        }
    )
    return check.strip()


def accepted(doc: Doc, check: str) -> dict[str, Any] | None:
    checks: list[dict[str, Any]] = doc.get(declaration_fields.ACCEPTANCE, [])
    return next((entry for entry in checks if entry[declaration_fields.CHECK] == check.strip()), None)


def drop(doc: Doc, item_id: str, approval: Approval | None) -> None:
    if approval is None:
        raise DeclarationError(DROP_NEEDS_WORDS)
    check = accepted(doc, item_id)
    if check is not None:
        doc[declaration_fields.ACCEPTANCE].remove(check)
        doc.setdefault(DROPPED_ACCEPTANCE, []).append({**check, DROP_APPROVAL: approval})
        return
    found = item(doc, item_id)
    del doc[declaration_fields.ITEMS][item_id]
    doc[declaration_fields.DROPPED][item_id] = {**found, DROP_APPROVAL: approval}


def defer(doc: Doc, key: str, reason: str) -> str:
    if not key or not key.strip() or not reason or not reason.strip():
        raise DeclarationError(DEFER_INCOMPLETE)
    kept = [entry for entry in doc.get(DEFERRED, []) if entry.get(KEY) != key.strip()]
    doc[DEFERRED] = [*kept, {KEY: key.strip(), REASON: reason.strip()}]
    return key.strip()


def undefer(doc: Doc, key: str | None) -> str:
    wanted = key.strip() if key else None
    deferred = doc.get(DEFERRED, [])
    kept = [entry for entry in deferred if entry.get(KEY) != wanted]
    if not wanted or len(kept) == len(deferred):
        raise DeclarationError(NO_DEFERRAL.format(wanted))
    doc[DEFERRED] = kept
    return wanted


def write_whole(path: str, doc: Doc, store: Store) -> None:
    atomic_write.write(path, json.dumps(doc, indent=JSON_INDENT).encode(), store.files)


def git_output(git: GitCalls, checkout: str, *arguments: str) -> str | None:
    result = git.git(checkout, *arguments)
    return result.stdout if result.returncode == exit_codes.SUCCEEDED else None


def checkout_landed(main: str, files: DeclarationFiles, git: GitCalls) -> bool:
    if not files.is_dir(os.path.join(main, session_home.DOT_GIT)):
        return False
    listed = git_output(git, main, WORKTREE, LIST, git_args.PORCELAIN)
    lines = listed.splitlines() if listed else []
    paths = [line[len(WORKTREE_LINE) :] for line in lines if line.startswith(WORKTREE_LINE)]
    if not paths:
        return False
    for path in paths:
        status = git_output(git, path, git_args.STATUS, git_args.PORCELAIN)
        ahead = git_output(git, path, git_args.REV_LIST, COUNT, AHEAD_RANGE)
        if status is None or status.strip() or ahead is None or ahead.strip() != LEVEL:
            return False
    return True


def landed_judge(root: str, files: DeclarationFiles, git: GitCalls) -> Callable[[str], bool]:
    measured: dict[str, bool] = {}

    def landed(repo: str) -> bool:
        if repo not in measured:
            measured[repo] = checkout_landed(os.path.join(root, repo), files, git)
        return measured[repo]

    return landed


def archive_landed(path: str, doc: Doc, landed: Callable[[str], bool], store: Store | Adapters) -> list[str]:
    store = built(store, process_store)
    moved = [
        item_id
        for item_id, found in doc[declaration_fields.ITEMS].items()
        if found.get(declaration_fields.DONE)
        and found.get(declaration_fields.PEER) is None
        and found[declaration_fields.REPO] != ASK_REPO
        and landed(found[declaration_fields.REPO])
    ]
    if not moved:
        return []
    archive_path = path + ARCHIVE_SUFFIX
    archived = load(archive_path, store) or empty()
    for item_id in moved:
        archived[declaration_fields.ITEMS][item_id] = doc[declaration_fields.ITEMS].pop(item_id)
    write_whole(archive_path, archived, store)
    return moved


def save(path: str, doc: Doc, event: dict[str, Any], store: Store | Adapters) -> None:
    store = built(store, process_store)
    write_whole(path, doc, store)
    stamped = {**event, declaration_fields.EVENT_AT: store.clock().isoformat()}
    store.files.append_text(path + claude_temp.EVENTS_SUFFIX, json.dumps(stamped) + text_lines.LINE_END)


def events(path: str, store: Store | Adapters) -> list[dict[str, Any]]:
    store = built(store, process_store)
    log = path + claude_temp.EVENTS_SUFFIX
    stamp = store.files.stamp(log)
    if stamp is None:
        return []
    found: list[dict[str, Any]] = parsed_once(store, log, stamp, lambda: parse_events(log, store.files))
    return found


def parse_events(log: str, files: DeclarationFiles) -> list[dict[str, Any]]:
    return [json.loads(line) for line in files.read_lines(log) if line.strip()]


def pending_marks(path: str, store: Store | Adapters) -> dict[str, list[datetime | None]]:
    store = built(store, process_store)
    doc, logged = load(path, store), events(path, store)
    marks: dict[str, list[datetime | None]] = {}
    for item_id, found in ({} if doc is None else doc[declaration_fields.ITEMS]).items():
        question = found.get(declaration_fields.PENDING)
        if question:
            marks.setdefault(question.lower(), []).append(marked_at(item_id, logged))
    return marks


def marked_at(item_id: str, logged: Iterable[dict[str, Any]]) -> datetime | None:
    marks = [
        parse_at(event.get(declaration_fields.EVENT_AT))
        for event in logged
        if event.get(declaration_fields.EVENT_COMMAND) == DECLARE
        or (event.get(declaration_fields.EVENT_COMMAND), event.get(declaration_fields.ID))
        == (declaration_fields.PENDING, item_id)
    ]
    return next(reversed(marks), None)


def declared_at(path: str, store: Store | Adapters) -> str | None:
    return next(
        (
            str(event[declaration_fields.EVENT_AT])
            for event in events(path, store)
            if event.get(declaration_fields.EVENT_COMMAND) == DECLARE
        ),
        None,
    )


def in_baseline(path: str, records: Iterable[OperatorRecord], store: Store | Adapters) -> bool:
    started = declared_at(path, store)
    return started is not None and not any(after(at, started) for _, at, _ in records)


def baseline_records(options: argparse.Namespace, cli: Cli, store: Store | Adapters) -> list[OperatorRecord]:
    started = parse_at(declared_at(options.path, store))
    return [] if started is None or not options.transcript else cli.records_since(options.transcript, started)


def approval_fields(approval: object) -> dict[str, Any]:
    if not isinstance(approval, dict):
        return {}
    if approval.get(parking_lot_fields.QUESTION):
        return {declaration_fields.APPROVED_BY: approval[parking_lot_fields.QUESTION]}
    return (
        {declaration_fields.APPROVAL: approval[declaration_fields.WORDS]}
        if approval.get(declaration_fields.WORDS)
        else {}
    )


def named_text(found: dict[str, Any]) -> str:
    named = set(found.get(FILES_KEY, []))
    if not found.get(ASK_SCOPED):
        named |= set(work_product_items.item_paths(found.get(declaration_fields.TEXT)))
    return plain_words.SPACE.join(BACKTICK + name + BACKTICK for name in sorted(named))


def view_entry(item_id: str, found: dict[str, Any]) -> dict[str, Any]:
    entry: dict[str, Any] = {
        declaration_fields.ID: item_id,
        declaration_fields.ITEM: found[declaration_fields.TEXT],
        declaration_fields.NAMED: named_text(found),
        declaration_fields.DONE: bool(found.get(declaration_fields.DONE)),
        FILES_KEY: list(found.get(FILES_KEY, [])),
        NEWFILES: list(found.get(NEWFILES, [])),
    }
    entry.update(approval_fields(found.get(declaration_fields.APPROVAL)))
    entry.update({name: found[name] for name in VIEW_FIELDS if name in found})
    if found.get(declaration_fields.PEER) is not None:
        entry[declaration_fields.PEER] = found[declaration_fields.PEER]
    return entry


def view(doc: Doc) -> dict[str, Any]:
    repos: dict[str, list[dict[str, Any]]] = {}
    standing: list[dict[str, Any]] = []
    dropped: dict[str, list[dict[str, Any]]] = {}
    asks: list[dict[str, Any]] = []
    for item_id, found in doc[declaration_fields.ITEMS].items():
        if found.get(declaration_fields.PEER) is not None:
            standing.append(view_entry(item_id, found))
        elif found[declaration_fields.REPO] == ASK_REPO:
            asks.append(
                {
                    declaration_fields.ID: item_id,
                    declaration_fields.ITEM: found[declaration_fields.TEXT],
                    declaration_fields.DONE: bool(found.get(declaration_fields.DONE)),
                }
            )
            for repo, paths in ask_files(found).items():
                scoped = {**found, declaration_fields.REPO: repo, FILES_KEY: paths, ASK_SCOPED: True}
                repos.setdefault(repo, []).append(view_entry(item_id, scoped))
        else:
            repos.setdefault(found[declaration_fields.REPO], []).append(view_entry(item_id, found))
    for item_id, found in doc.get(declaration_fields.DROPPED, {}).items():
        approval = approval_fields(found.get(DROP_APPROVAL))
        dropped.setdefault(found[declaration_fields.REPO], []).append(
            {
                declaration_fields.ID: item_id,
                declaration_fields.ITEM: found[declaration_fields.TEXT],
                declaration_fields.APPROVAL: approval.get(declaration_fields.APPROVAL)
                or approval.get(declaration_fields.APPROVED_BY),
            }
        )
    shown: dict[str, Any] = {
        declaration_fields.REPOS: repos,
        declaration_fields.STANDING: standing,
        declaration_fields.DROPPED: dropped,
        declaration_fields.ASKS: asks,
    }
    if doc.get(DEFERRED):
        shown[DEFERRED] = [dict(entry) for entry in doc[DEFERRED]]
    if doc.get(declaration_fields.ACCEPTANCE):
        shown[declaration_fields.ACCEPTANCE] = [
            {**entry, declaration_fields.APPROVAL: entry[declaration_fields.APPROVAL][declaration_fields.WORDS]}
            for entry in doc[declaration_fields.ACCEPTANCE]
        ]
    return shown


def read_view(path: str, store: Store | Adapters) -> dict[str, Any] | None:
    store = built(store, process_store)
    stamp = store.files.stamp(path)
    if stamp is None:
        return None
    held = store.views.get(path)
    if held is None or held[HELD_STAMP] != stamp:
        doc = load(path, store)
        if doc is None:
            return None
        held = (stamp, view(doc))
        store.views[path] = held
    _, value = held
    return copy.deepcopy(value)


TYPED_KINDS = frozenset({session.Said.TYPED, session.Said.REJECTED, session.Said.RIDER})
ANSWERED_KINDS = frozenset({session.Said.ANSWERED})


class Spoken(NamedTuple):
    saying: operator_words.Saying
    since: operator_words.Since


def process_spoken(adapters: Adapters) -> Spoken:
    words = operator_words.process_words(adapters)
    return Spoken(words.saying, words.since)


def moment_of(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).isoformat()


def said_record(message: session.OperatorMessage) -> OperatorRecord:
    return message.uuid, None if message.at is None else utc_marks.record_stamp(message.at), message.text


def says_quoted(text: str, approval: str) -> bool:
    return quoted(approval, text) or quoted(approval, without_goal(text))


def records_of(messages: list[session.OperatorMessage], answers: Iterable[Answer]) -> list[OperatorRecord]:
    records: list[OperatorRecord] = [
        (uuid, at, kept)
        for uuid, at, text in (said_record(message) for message in messages if message.said in TYPED_KINDS)
        for kept in [without_goal(text)]
        if kept is not None
    ]
    records += [said_record(message) for message in messages if message.said in ANSWERED_KINDS]
    said = operator_words.timed(messages, operator_words.SAID_KINDS)
    timed = {text for at, text in said if at is not None}
    carried = {text for _, _, text in records} | {message.text for message in messages if message.said in TYPED_KINDS}
    records += [
        (QUEUED_MESSAGE_ID, moment_of(at), kept)
        for at, text in said
        if at is not None and text not in carried
        for kept in [without_goal(text)]
        if kept is not None
    ]
    records += [
        (claude_code_protocol.LAST_PROMPT, None, kept)
        for at, text in said
        if at is None and text not in timed | carried
        for kept in [without_goal(text)]
        if kept is not None
    ]
    records += [
        (answer[declaration_fields.ID], answer[parking_lot_fields.ANSWERED_AT], answer[parking_lot_fields.ANSWER])
        for answer in answers
    ]
    return records


def approval_seek(approval: str) -> str:
    wanted = words(approval)
    if len(wanted) >= operator_approval.MIN_QUOTED_WORDS:
        return approval
    return next((word for word in wanted if operator_approval.RE_QUESTION_ID_WORD.match(word)), approval)


def approval_said(
    transcript: handle.Session, approval: str, adapters: Adapters
) -> list[session.OperatorMessage] | session.Unavailable:
    def says(text: str, _seek: str) -> bool:
        return says_quoted(text, approval)

    return process_spoken(adapters).saying(transcript, says, approval_seek(approval))


def operator_records(transcript: handle.Session, approval: str, *, adapters: Adapters) -> list[OperatorRecord]:
    said = approval_said(transcript, approval, adapters)
    return records_of(session.otherwise(said, []), recorded_answers(transcript, adapters=adapters))


def chat_records(transcript: handle.Session, quote: str, *, adapters: Adapters) -> list[OperatorRecord]:
    return records_of(session.otherwise(approval_said(transcript, quote, adapters), []), ())


def records_since(transcript: handle.Session, at: datetime, *, adapters: Adapters) -> list[OperatorRecord]:
    said = process_spoken(adapters).since(transcript, at)
    return records_of(session.otherwise(said, []), recorded_answers(transcript, adapters=adapters))


def goals_of(messages: list[session.OperatorMessage]) -> list[OperatorRecord]:
    pinned = operator_words.timed(messages, operator_words.GOAL_KINDS)
    first: dict[str, float | None] = {}
    for at, condition in pinned:
        held = first.get(condition)
        if condition not in first or (at is not None and (held is None or at < held)):
            first[condition] = at
    return [(GOAL_MESSAGE_ID, None if at is None else moment_of(at), condition) for condition, at in first.items()]


def goal_records(transcript: handle.Session, approval: str, *, adapters: Adapters) -> list[OperatorRecord]:
    return goals_of(session.otherwise(approval_said(transcript, approval, adapters), []))


DIRECTING_COMMANDS = frozenset({declaration_fields.ADD, ASK, REWORD})


def approval_moment(approval: object) -> datetime | None:
    if not isinstance(approval, dict):
        return None
    return parse_at(approval.get(declaration_fields.EVENT_AT) or approval.get(parking_lot_fields.ANSWERED_AT))


def approval_source(approval: object) -> object:
    if not isinstance(approval, dict):
        return None
    return approval.get(MESSAGEID) or approval.get(parking_lot_fields.QUESTION)


def directed_at(found: dict[str, Any], item_id: str, logged: Iterable[dict[str, Any]]) -> datetime | None:
    moments = [
        approval_moment(found.get(declaration_fields.APPROVAL)),
        *(
            parse_at(event.get(declaration_fields.EVENT_AT))
            for event in logged
            if event.get(declaration_fields.ID) == item_id
            and event.get(declaration_fields.EVENT_COMMAND) in DIRECTING_COMMANDS
        ),
    ]
    return max((moment for moment in moments if moment is not None), default=None)


def same_message(approval: object, directing: object) -> bool:
    source = approval_source(approval)
    if source is None or source != approval_source(directing):
        return False
    return source != GOAL_MESSAGE_ID or approval_moment(approval) == approval_moment(directing)


def withdrawal_problem(found: dict[str, Any], approval: Approval, directed: datetime | None) -> str | None:
    if same_message(approval, found.get(declaration_fields.APPROVAL)):
        return DROP_SAME_MESSAGE.format(approval_source(approval))
    at = approval_moment(approval)
    if directed is not None and (at is None or at <= directed):
        return DROP_NOT_NEWER.format(directed.isoformat(), NO_MOMENT if at is None else at.isoformat())
    return None


def recorded_answers(transcript: handle.Session, *, adapters: Adapters) -> list[Answer]:
    from harness.hooks import recorded_questions

    return recorded_questions.answered(transcript, adapters=adapters)


def parked_question_ids(transcript: handle.Session, *, adapters: Adapters) -> set[str]:
    from harness.hooks import parked_questions

    return {doc_id for _, doc_id in parked_questions.parked_questions(transcript, parked=adapters)}


class CadenceReads(NamedTuple):
    docs_key: str | None
    workspace: Callable[[], str]
    workspace_repo: Callable[[str], bool]
    workspace_checkouts: Callable[[str], list[tuple[str, str]]]
    tracked_at_head: Callable[[str, str], bool]
    parked_question_texts: Callable[[handle.Session, str], dict[str, str]]
    directive_problem: Callable[[str, str, list[str], dict[str, str], bool], str | None]
    refuses: Callable[[str, Iterable[str]], bool]


def process_cadence_reads(adapters: Adapters) -> CadenceReads:
    from harness.hooks import gate_cadence_check

    cadence = gate_cadence_check.process_cadence(adapters)
    return CadenceReads(
        session_home.docs_folder_in(adapters.environ),
        functools.partial(session_home.workspace_root, adapters.environ),
        functools.partial(gate_cadence_check.workspace_repo, cadence=cadence),
        functools.partial(gate_cadence_check.workspace_checkouts, cadence=cadence),
        functools.partial(gate_cadence_check.tracked_at_head, cadence=cadence),
        functools.partial(gate_cadence_check.parked_question_texts, cadence=cadence),
        gate_cadence_check.directive_problem,
        gate_cadence_check.refuses,
    )


def docs_item(name: str, docs_key: str) -> bool:
    return name == workspace_names.AGENTS_MD or (
        name.startswith(docs_key + PATH_SEPARATOR) and name.endswith(workspace_names.MARKDOWN_SUFFIX)
    )


def shape_judge(cadence: CadenceReads, files: DeclarationFiles) -> ShapeProblem:
    def problem(repo: str, named: list[str], new_files: set[str]) -> str | None:
        if cadence.docs_key and repo == cadence.docs_key:
            stray = [name for name in named if not docs_item(name, cadence.docs_key)]
            if not stray:
                return None
            return DOCS_ONLY.format(
                key=cadence.docs_key,
                index=workspace_names.AGENTS_MD,
                suffix=workspace_names.MARKDOWN_SUFFIX,
                names=LIST_JOIN.join(stray),
            )
        if not cadence.workspace_repo(repo):
            return NOT_A_WORKSPACE_REPO_ERROR.format(repo)
        checkouts = [checkout for checkout, name in cadence.workspace_checkouts(cadence.workspace()) if name == repo]
        absent = [
            name
            for name in named
            if name not in new_files
            and checkouts
            and not any(
                files.exists(os.path.join(checkout, *name.split(PATH_SEPARATOR)))
                or cadence.tracked_at_head(checkout, name)
                for checkout in checkouts
            )
        ]
        return NOT_IN_CHECKOUT.format(LIST_JOIN.join(absent), repo) if absent else None

    return problem


def directive_judge(transcript: handle.Session, cadence: CadenceReads) -> DirectiveProblem:
    @functools.cache
    def questions(approval: str) -> dict[str, str]:
        return cadence.parked_question_texts(transcript, approval) if transcript else {}

    def problem(text: str, approval: str, message: str, adding: bool) -> str | None:
        parked = questions(approval) if operator_approval.question_approval(words(approval)) else {}
        found = cadence.directive_problem(text, approval, [message], parked, adding)
        return None if found is None else str(found)

    return problem


def answer_declines(cadence: CadenceReads) -> Declines:
    def declines(answer: str, options: Iterable[str]) -> bool:
        return bool(cadence.refuses(answer, options))

    return declines


def clear_wait(waiter: str, *, adapters: Adapters) -> None:
    from harness.hooks import card_owed

    card_owed.clear_wait(waiter, adapters)


def register_wait(waiter: str, peer: str, files: list[str], *, adapters: Adapters) -> None:
    from harness.hooks import card_owed

    card_owed.register_wait(waiter, peer, files, adapters)


def unheld(_path: str) -> contextlib.AbstractContextManager[None]:
    return contextlib.nullcontext()


class Cli(NamedTuple):
    store: Store
    environ: Mapping[str, str]
    home: str
    declaration_path: Callable[[str], str]
    allowed: Callable[[], Iterable[str]]
    records_for: Callable[[handle.Session, str], list[OperatorRecord]]
    records_since: Callable[[handle.Session, datetime], list[OperatorRecord]]
    answers_for: Callable[[handle.Session], list[Answer]]
    goals_for: Callable[[handle.Session, str], list[OperatorRecord]]
    parked_for: Callable[[handle.Session], set[str]]
    judge_for: Callable[[handle.Session], DirectiveProblem]
    declines_for: Callable[[], Declines]
    shape_for: Callable[[], ShapeProblem]
    landed_for: Callable[[], Callable[[str], bool]]
    clear_wait: Callable[[str], None]
    register_wait: Callable[[str, str, list[str]], None]
    exclusive: Callable[[str], contextlib.AbstractContextManager[None]] = unheld


def process_cli(adapters: Adapters) -> Cli:
    store = process_store(adapters)
    return Cli(
        store=store,
        environ=adapters.environ,
        home=claude_temp.home_in(adapters.environ),
        declaration_path=functools.partial(session_home.declaration_path, adapters=adapters),
        allowed=functools.partial(allowed_paths.roots_of, adapters),
        records_for=functools.partial(operator_records, adapters=adapters),
        records_since=functools.partial(records_since, adapters=adapters),
        answers_for=functools.partial(recorded_answers, adapters=adapters),
        goals_for=functools.partial(goal_records, adapters=adapters),
        parked_for=functools.partial(parked_question_ids, adapters=adapters),
        judge_for=lambda transcript: directive_judge(transcript, process_cadence_reads(adapters)),
        declines_for=lambda: answer_declines(process_cadence_reads(adapters)),
        shape_for=lambda: shape_judge(process_cadence_reads(adapters), store.files),
        landed_for=lambda: landed_judge(session_home.workspace_root(adapters.environ), store.files, adapters.git),
        clear_wait=functools.partial(clear_wait, adapters=adapters),
        register_wait=functools.partial(register_wait, adapters=adapters),
        exclusive=adapters.files.exclusive,
    )


def pending_check(options: argparse.Namespace, parked_for: Callable[[handle.Session], set[str]]) -> None:
    question = getattr(options, parking_lot_fields.QUESTION, None)
    if (
        options.command != declaration_fields.PENDING
        or not question
        or not RE_PARKED_ID.match(question)
        or not options.transcript
    ):
        return
    if question not in parked_for(options.transcript):
        raise DeclarationError(NOT_PARKED_HERE.format(question))


def approvals(command: argparse.ArgumentParser) -> None:
    chosen = command.add_mutually_exclusive_group()
    chosen.add_argument(APPROVAL)
    chosen.add_argument(APPROVED_BY)


def parser() -> argparse.ArgumentParser:
    import argparse

    top = argparse.ArgumentParser(prog=PROG)
    top.add_argument(PATH)
    top.add_argument(cli_paths.TRANSCRIPT_FLAG, dest=TRANSCRIPT_NAMED)
    commands = top.add_subparsers(dest=declaration_fields.EVENT_COMMAND, required=True)
    commands.add_parser(DECLARE)
    added = commands.add_parser(declaration_fields.ADD)
    added.add_argument(WORDS_ARG, nargs=ANY_NUMBER, help=WORDS_HELP)
    added.add_argument(TEXT_FILE)
    added.add_argument(FILE, action=APPEND, default=[])
    added.add_argument(NEW_FILE, action=APPEND, default=[])
    added.add_argument(PEER)
    approvals(added)
    asked = commands.add_parser(ASK)
    asked.add_argument(TEXT_ARG)
    approvals(asked)
    attached = commands.add_parser(ATTACH)
    attached.add_argument(declaration_fields.ID)
    attached.add_argument(declaration_fields.REPO)
    attached.add_argument(FILE_ARG, nargs=ONE_OR_MORE)
    reworded = commands.add_parser(REWORD)
    reworded.add_argument(declaration_fields.ID)
    reworded.add_argument(TEXT_ARG)
    approvals(reworded)
    filed = commands.add_parser(FILES)
    filed.add_argument(declaration_fields.ID)
    filed.add_argument(FILE, action=APPEND, default=[])
    filed.add_argument(NEW_FILE, action=APPEND, default=[])
    filed.add_argument(DROP_FILE, action=APPEND, default=[])
    finished = commands.add_parser(DONE_COMMAND)
    finished.add_argument(declaration_fields.ID)
    finished.add_argument(UNDO, dest=UNDO_DEST, action=STORE_TRUE)
    waiting = commands.add_parser(declaration_fields.PENDING)
    waiting.add_argument(declaration_fields.ID)
    waiting.add_argument(parking_lot_fields.QUESTION, nargs=OPTIONAL)
    linked = commands.add_parser(declaration_fields.LINK)
    linked.add_argument(declaration_fields.ID)
    for name in LINK_FIELDS:
        linked.add_argument(OPTION_PREFIX + name)
        linked.add_argument(CLEAR_OPTION + name, action=STORE_TRUE)
    linked.add_argument(WAITS_ON_PEER)
    linked.add_argument(WAITS_ON_FILE, action=APPEND, default=[])
    linked.add_argument(WAITS_ON_HANDOFF)
    linked.add_argument(CLEAR_WAITS_ON, action=STORE_TRUE)
    accepted = commands.add_parser(ACCEPT)
    accepted.add_argument(declaration_fields.CHECK)
    accepted.add_argument(COMMAND, dest=COMMAND_ARGV, action=APPEND, required=True, help=COMMAND_HELP)
    accepted.add_argument(EXPECT, required=True)
    accepted.add_argument(APPROVAL, required=True)
    dropped = commands.add_parser(declaration_fields.DROP)
    dropped.add_argument(declaration_fields.ID)
    approvals(dropped)
    deferred = commands.add_parser(DEFER)
    deferred.add_argument(KEY)
    deferred.add_argument(REASON_2, required=True)
    commands.add_parser(UNDEFER).add_argument(KEY)
    commands.add_parser(SHOW)
    commands.add_parser(OPEN)
    return top


def item_text(options: argparse.Namespace, cli: Cli) -> None:
    if options.command != declaration_fields.ADD:
        return
    given = list(options.words)
    if len(given) > MOST_ADD_WORDS:
        raise DeclarationError(ADD_SHAPE)
    if options.text_file is not None and len(given) == MOST_ADD_WORDS:
        raise DeclarationError(ADD_TEXT_ONCE)
    with_text = len(given) == MOST_ADD_WORDS or (len(given) == ONE_WORD and options.text_file is None)
    options.text = next(reversed(given)) if with_text else None
    named_repo = len(given) == MOST_ADD_WORDS or (len(given) == ONE_WORD and options.text_file is not None)
    options.repo = next(iter(given)) if named_repo else None
    if (options.text is None) == (options.text_file is None):
        raise DeclarationError(ADD_TEXT_ONCE)
    if options.text_file is None:
        return
    try:
        text_file = allowed_paths.confined_in(options.text_file, cli.allowed(), cli.store.files)
    except ValueError as refusal:
        raise DeclarationError(TEXT_FILE_REFUSED.format(refusal)) from refusal
    try:
        options.text = cli.store.files.read_text(text_file).rstrip(text_lines.LINE_END)
    except OSError as unreadable:
        raise DeclarationError(TEXT_FILE_UNREADABLE.format(options.text_file, unreadable)) from unreadable


def open_wait(found: dict[str, Any]) -> str:
    if found.get(declaration_fields.PENDING):
        return str(found[declaration_fields.PENDING])
    wait = found.get(declaration_fields.WAITS_ON)
    if isinstance(wait, dict) and wait.get(declaration_fields.PEER):
        return WAITS_ON_LINE.format(wait[declaration_fields.PEER])
    return NO_WAIT


def open_items(doc: Doc) -> str:
    unfinished = [
        (item_id, found)
        for item_id, found in doc[declaration_fields.ITEMS].items()
        if not found.get(declaration_fields.DONE)
    ]
    ordered = [(item_id, found) for item_id, found in unfinished if found.get(declaration_fields.PEER) is None] + [
        (item_id, found) for item_id, found in unfinished if found.get(declaration_fields.PEER) is not None
    ]
    lines = [
        OPEN_LINE.format(
            item_id,
            found[declaration_fields.REPO],
            open_wait(found),
            plain_words.spaced(str(found[declaration_fields.TEXT]))[:OPEN_TEXT_CHARS],
        )
        for item_id, found in ordered
    ]
    return text_lines.LINE_END.join(lines) if lines else NO_OPEN_ITEMS


def unbound_ask(options: argparse.Namespace) -> bool:
    return options.command == ASK or (
        options.command == declaration_fields.ADD and options.repo is None and options.peer is None
    )


def changed_text(options: argparse.Namespace, doc: Doc) -> str:
    named = vars(options).get(declaration_fields.ID)
    found = doc[declaration_fields.ITEMS].get(named) if named else None
    stored = found.get(declaration_fields.TEXT) if isinstance(found, dict) else None
    return str(vars(options).get(TEXT_ARG) or stored or named or options.approval)


def bound_words(options: argparse.Namespace, cli: Cli, doc: Doc) -> Approval:
    judge = cli.judge_for(options.transcript)
    changed = changed_text(options, doc)

    adding = options.command in (declaration_fields.ADD, ASK)

    def directs(message: str) -> str | None:
        return judge(changed, options.approval, message, adding)

    records = cli.records_for(options.transcript, options.approval) if options.transcript else []
    if not any(quoted(options.approval, text) for _, _, text in records):
        goals = cli.goals_for(options.transcript, options.approval) if options.transcript else []
        if any(quoted(options.approval, text) for _, _, text in goals):
            return bind_approval(options.approval, goals, goal_directive(options, cli, changed))
    return bind_approval(options.approval, records, directs)


def goal_directive(options: argparse.Namespace, cli: Cli, changed: str) -> Callable[[str], str | None]:
    approval: str = options.approval
    if options.command == declaration_fields.DROP:
        return lambda _message: None
    if options.command in (declaration_fields.ADD, ASK):
        judge = cli.judge_for(options.transcript)
        return lambda message: judge(changed, approval, message, True)
    return lambda _message: GOAL_APPROVES_NO_OTHER.format(options.command)


def bound(options: argparse.Namespace, cli: Cli, doc: Doc) -> Approval | None:
    worded = getattr(options, declaration_fields.APPROVAL, None) is not None
    answered = getattr(options, APPROVED_BY_DEST, None) is not None
    if (worded or answered) and not options.transcript:
        raise DeclarationError(NO_TRANSCRIPT.format(claude_code_protocol.SESSION_ENV))
    if worded:
        return bound_words(options, cli, doc)
    if not answered:
        return None
    answers = cli.answers_for(options.transcript)
    declines = cli.declines_for()
    refused = {
        answer[declaration_fields.ID]: answer[parking_lot_fields.ANSWER]
        for answer in answers
        if declines(answer[parking_lot_fields.ANSWER], answer.get(OPTIONS) or ())
    }
    approving = [
        (answer[declaration_fields.ID], answer[parking_lot_fields.ANSWERED_AT])
        for answer in answers
        if answer[declaration_fields.ID] not in refused
    ]
    return bind_question(options.approved_by, approving, refused)


def link_fields(options: argparse.Namespace) -> dict[str, str | None]:
    fields: dict[str, str | None] = {}
    for name in LINK_FIELDS:
        if getattr(options, CLEAR + name):
            fields[name] = None
        elif getattr(options, name) is not None:
            fields[name] = getattr(options, name)
    return fields


def waits_on(options: argparse.Namespace) -> dict[str, Any] | None:
    if options.waits_on_peer is None and not options.waits_on_file and options.waits_on_handoff is None:
        return None
    wait: dict[str, Any] = {declaration_fields.PEER: options.waits_on_peer}
    if options.waits_on_file:
        wait[FILES_KEY] = sorted(set(options.waits_on_file))
    if options.waits_on_handoff is not None:
        wait[declaration_fields.HANDOFF] = options.waits_on_handoff
    return wait


def apply(doc: Doc, options: argparse.Namespace, approval: Approval | None, cli: Cli, baseline: bool = False) -> str:
    if unbound_ask(options):
        return add_ask(doc, options.text, approval, baseline)
    if options.command == declaration_fields.ADD:
        repo = options.repo or ASK_REPO
        return add(doc, repo, options.text, options.file, approval, options.peer, options.new_file, baseline)
    changed = CHANGERS.get(options.command, apply_drop)(doc, options, approval, cli)
    return str(options.id) if changed is None else changed


def apply_done(doc: Doc, options: argparse.Namespace, approval: Approval | None, cli: Cli) -> None:
    set_done(doc, options.id, not options.undo)
    waiter = cli.environ.get(claude_code_protocol.SESSION_ENV)
    if waiter and not options.undo and declaration_fields.WAITS_ON in item(doc, options.id):
        cli.clear_wait(waiter)


def apply_link(doc: Doc, options: argparse.Namespace, approval: Approval | None, cli: Cli) -> None:
    wait = waits_on(options)
    set_link(doc, options.id, link_fields(options), wait, options.clear_waits_on)
    waiter = cli.environ.get(claude_code_protocol.SESSION_ENV)
    if not waiter:
        return
    if options.clear_waits_on:
        cli.clear_wait(waiter)
    if wait is not None:
        cli.register_wait(waiter, str(wait[declaration_fields.PEER]), list(wait.get(FILES_KEY) or []))


def apply_drop(doc: Doc, options: argparse.Namespace, approval: Approval | None, cli: Cli) -> None:
    if approval is not None:
        found = accepted(doc, options.id) or item(doc, options.id)
        directed = directed_at(found, options.id, events(options.path, cli.store))
        problem = withdrawal_problem(found, approval, directed)
        if problem is not None:
            raise DeclarationError(problem)
    drop(doc, options.id, approval)


type Changer = Callable[[Doc, argparse.Namespace, Approval | None, Cli], str | None]

CHANGERS: dict[str, Changer] = {
    ATTACH: lambda doc, options, approval, cli: attach(doc, options.id, options.repo, options.file),
    REWORD: lambda doc, options, approval, cli: reword(doc, options.id, options.text, approval),
    FILES: lambda doc, options, approval, cli: set_files(
        doc, options.id, options.file, options.new_file, options.drop_file
    ),
    DONE_COMMAND: apply_done,
    declaration_fields.PENDING: lambda doc, options, approval, cli: set_pending(doc, options.id, options.question),
    declaration_fields.LINK: apply_link,
    ACCEPT: lambda doc, options, approval, cli: accept(
        doc, options.check, options.command_argv, options.expect, approval
    ),
    DEFER: lambda doc, options, approval, cli: defer(doc, options.key, options.reason),
    UNDEFER: lambda doc, options, approval, cli: undefer(doc, options.key),
}


def shape_check(doc: Doc, options: argparse.Namespace, shape_for: Callable[[], ShapeProblem]) -> None:
    if options.command not in (declaration_fields.ADD, FILES):
        return
    found = item(doc, options.id) if options.command == FILES else None
    if (found or {}).get(declaration_fields.PEER) is not None or (
        options.command == declaration_fields.ADD and options.peer is not None
    ):
        return
    if options.command == declaration_fields.ADD and options.repo is None:
        return
    if options.command == FILES and not options.file and not options.new_file:
        return
    repo = found[declaration_fields.REPO] if found else options.repo
    problem = shape_for()(repo, sorted(set(options.file) | set(options.new_file)), set(options.new_file))
    if problem:
        raise DeclarationError(problem)


def self_peer_check(options: argparse.Namespace) -> None:
    given = getattr(options, declaration_fields.PEER, None)
    peer = given.strip().lower() if isinstance(given, str) else None
    if options.command != declaration_fields.ADD or not peer:
        return
    own = plain_words.before(os.path.basename(str(options.path)), os.extsep).lower()
    if own and (own.startswith(peer) or peer.startswith(own)):
        raise DeclarationError(OWN_PEER.format(peer))


def session_defaults(options: argparse.Namespace, cli: Cli) -> None:
    session_id = cli.environ.get(claude_code_protocol.SESSION_ENV)
    if options.path is None:
        if not session_id:
            raise DeclarationError(NO_PATH.format(claude_code_protocol.SESSION_ENV))
        options.path = cli.declaration_path(session_id)
    options.transcript = session.transcript_for(
        options.transcript_named, session_id, cli.environ, files=cli.store.files, home=cli.home
    )


def run(arguments: list[str], cli: Cli | Adapters) -> tuple[int, str]:
    cli = built(cli, process_cli)
    options = parser().parse_args(arguments)
    try:
        session_defaults(options, cli)
    except DeclarationError as refusal:
        return exit_codes.FAILED, REFUSED.format(refusal)
    with cli.exclusive(options.path):
        return run_held(options, cli)


def run_held(options: argparse.Namespace, cli: Cli) -> tuple[int, str]:
    store = cli.store
    try:
        doc = load(options.path, store)
        if options.command == DECLARE:
            if doc is not None:
                raise DeclarationError(ALREADY_DECLARED.format(options.path))
            save(options.path, empty(), {declaration_fields.EVENT_COMMAND: DECLARE}, store)
            return exit_codes.SUCCEEDED, COMMAND_LINE.format(DECLARE, options.path)
        if doc is None:
            raise DeclarationError(NOT_DECLARED.format(options.path))
        if options.command == SHOW:
            return exit_codes.SUCCEEDED, json.dumps(doc, indent=JSON_INDENT)
        if options.command == OPEN:
            return exit_codes.SUCCEEDED, open_items(doc)
        item_text(options, cli)
        self_peer_check(options)
        pending_check(options, cli.parked_for)
        shape_check(doc, options, cli.shape_for)
        approval = bound(options, cli, doc)
        baseline = (
            options.command in (declaration_fields.ADD, ASK)
            and approval is None
            and in_baseline(options.path, baseline_records(options, cli, store), store)
        )
        item_id = apply(doc, options, approval, cli, baseline)
    except DeclarationError as refusal:
        return exit_codes.FAILED, REFUSED.format(refusal)
    archived = archive_landed(options.path, doc, cli.landed_for(), store)
    event = {
        declaration_fields.EVENT_COMMAND: options.command,
        declaration_fields.ID: item_id,
        **({ARCHIVED: archived} if archived else {}),
    }
    save(options.path, doc, event, store)
    return exit_codes.SUCCEEDED, COMMAND_LINE.format(options.command, item_id)
