import argparse
import contextlib
import copy
import functools
import json
import os
import re
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Protocol

from harness.hooks import declaration_fields, parking_lot_fields, work_product_items
from harness.hooks.stop_tokens import RE_GOAL_LINE
from harness.ports import GitCalls
from harness.shared import (
    allowed_paths,
    atomic_write,
    claude_code_protocol,
    claude_temp,
    exit_codes,
    git_args,
    plain_words,
    session_home,
    text_lines,
    utc_marks,
    workspace_names,
)
from harness.shared.adapter_set import Adapters, built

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
TRANSCRIPT = "--transcript"
TEXT_FILE = "--text-file"
FILE = "--file"
NEW_FILE = "--new-file"
DROP_FILE = "--drop-file"
PEER = "--peer"
APPROVAL = "--approval"
APPROVED_BY = "--approved-by"
APPROVED_BY_DEST = "approved_by"
UNDO = "--undo"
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
type DirectiveProblem = Callable[[str, str, str], str | None]
type Declines = Callable[[str, Iterable[str]], bool]
type Stamp = tuple[int, int]
type Timed = list[tuple[float | None, str]]
type Record = dict[str, Any]

EVENTS_SUFFIX = ".events.jsonl"
ARCHIVE_SUFFIX = ".archive.json"
JSON_INDENT = 1
MIN_QUOTED_WORDS = 3
SLUG_WORDS = 4
MOST_ADD_WORDS = 2
CURLY_APOSTROPHES = (chr(0x2019), chr(0x2018))
RE_WORD = re.compile(r"[a-z0-9']+")
RE_GOAL_COMMAND = re.compile(r"^\s*" + re.escape(claude_code_protocol.GOAL_COMMAND) + r"\b")
RE_QUESTION_ID = re.compile("^" + parking_lot_fields.QUESTION_LETTER + r"\d+$")
RE_PARKED_ID = re.compile("^" + parking_lot_fields.QUESTION_LETTER + r"\d+(-[a-z0-9-]+)?$")
RE_SPACES = re.compile(r"\s+")
APPROVE_WORDS = frozenset({"approve", "approved"})
NEGATION_WORDS = frozenset({"not", "no", "never", "don't", "dont", "didn't", "didnt"})
REMOVAL_WORDS = frozenset({"forget", "drop", "skip", "abandon", "cancel", "scrap", "stop"})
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
SPACE = " "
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
WORKTREE_LINE = WORKTREE + SPACE
LEVEL = "0"

NO_TEXT = "an item needs text"
ASK_NO_TEXT = "an ask needs text"
STANDING_NAMES_FILES = "a standing item edits no file; name the files on a repo item instead"
GATE_WORD_FORMS = ("gate", "gates", "gated", "gating")
RE_GATE_WORD = re.compile(plain_words.phrase_alternation(GATE_WORD_FORMS))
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
WAIT_INCOMPLETE = "a wait names its peer and either its files or its handoff row"
WAIT_BOTH = "a wait names its files or its handoff row, never both"
ACCEPTANCE_FEW_WORDS = "an acceptance check quotes at least {} of the operator's words"
ACCEPTANCE_INCOMPLETE = "an acceptance check needs its name, its command and its expected output"
ACCEPTANCE_BAD_PATTERN = "expect is not a valid pattern ({})"
ACCEPTANCE_EXISTS = "an acceptance check named '{}' exists"
DROP_NEEDS_WORDS = "dropping an item needs the operator's words"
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
ANSWER_DECLINES = (
    "the answer to {} was read back from this session's page and declines its proposal: '{}'; it approves no change"
)
NO_ANSWER = "no answer to {} was read back from this session's page"
GOAL_DROP_REFUSAL = (
    "the operator's words are only in a pinned /goal, which approves a drop only when the quoted words direct the "
    "removal (one of: {}) with no negation"
)
GOAL_APPROVES_NO_OTHER = (
    "the operator's words are only in a pinned /goal, which approves an added item its sentence directs or a drop, "
    "never a {}"
)
NOT_PARKED_HERE = (
    "'{}' is not a question this session parked on its page (no questions write of it came back without an error):"
    " park it and read it back first"
)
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

    def real_path(self, path: str) -> str: ...

    def read_text(self, path: str) -> str: ...

    def read_lines(self, path: str) -> list[str]: ...

    def make_dirs(self, path: str) -> None: ...

    def write_temp_bytes(self, folder: str, suffix: str, data: bytes) -> str: ...

    def replace(self, source: str, target: str) -> None: ...

    def replace_existing(self, source: str, target: str) -> None: ...

    def remove(self, path: str) -> None: ...

    def append_text(self, path: str, text: str) -> None: ...


@dataclass(frozen=True)
class Store:
    files: DeclarationFiles
    clock: Callable[[], datetime]
    parsed: dict[str, tuple[Stamp, Any]] = field(default_factory=dict)
    views: dict[str, tuple[Stamp, dict[str, Any]]] = field(default_factory=dict)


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
    if len(wanted) < MIN_QUOTED_WORDS:
        return question_approval(wanted) and question_approval(said) and set(wanted) <= set(said)
    return runs_in(wanted, said)


def question_approval(tokens: Iterable[str]) -> bool:
    unique = set(tokens)
    return (
        any(RE_QUESTION_ID.match(token) for token in unique)
        and bool(unique & APPROVE_WORDS)
        and not unique & NEGATION_WORDS
    )


def after(at: str | None, since: str | None) -> bool:
    if since is None:
        return True
    moment, floor = parse_at(at), parse_at(since)
    return moment is not None and floor is not None and moment > floor


def quoted(approval: str | None, message: str | None) -> bool:
    wanted, said = words(approval), words(message)
    if len(wanted) >= MIN_QUOTED_WORDS:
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
    ):
        number += NUMBER_STEP
    return stem + ID_JOIN + str(number)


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
    checks = doc.setdefault(declaration_fields.ACCEPTANCE, [])
    if any(entry[declaration_fields.CHECK] == check.strip() for entry in checks):
        raise DeclarationError(ACCEPTANCE_EXISTS.format(check.strip()))
    checks.append(
        {
            declaration_fields.CHECK: check.strip(),
            declaration_fields.EVENT_COMMAND: argv,
            declaration_fields.EXPECT: expect,
            declaration_fields.APPROVAL: approval,
        }
    )
    return check.strip()


def drop(doc: Doc, item_id: str, approval: Approval | None) -> None:
    if approval is None:
        raise DeclarationError(DROP_NEEDS_WORDS)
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
    store.files.append_text(path + EVENTS_SUFFIX, json.dumps(stamped) + text_lines.LINE_END)


def events(path: str, store: Store | Adapters) -> list[dict[str, Any]]:
    store = built(store, process_store)
    log = path + EVENTS_SUFFIX
    stamp = store.files.stamp(log)
    if stamp is None:
        return []
    found: list[dict[str, Any]] = parsed_once(store, log, stamp, lambda: parse_events(log, store.files))
    return found


def parse_events(log: str, files: DeclarationFiles) -> list[dict[str, Any]]:
    return [json.loads(line) for line in files.read_lines(log) if line.strip()]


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
    return SPACE.join(BACKTICK + name + BACKTICK for name in sorted(named))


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


@dataclass(frozen=True)
class Spoken:
    records: Callable[[str, tuple[bytes, ...]], list[Record]]
    operator_needles: tuple[bytes, ...]
    rejection_needles: tuple[bytes, ...]
    answer_needles: tuple[bytes, ...]
    human_text: Callable[[Record], str | None]
    rejection_text: Callable[[Record], str | None]
    answer_texts: Callable[[Record], list[str]]
    timed: Callable[[str], tuple[Timed, Timed, Timed]]


def process_spoken(adapters: Adapters) -> Spoken:
    from harness.hooks import operator_words

    return Spoken(
        functools.partial(operator_words.transcript_records, words=adapters),
        operator_words.OPERATOR_NEEDLES,
        operator_words.REJECTION_NEEDLES,
        operator_words.ANSWER_NEEDLES,
        operator_words.human_text,
        operator_words.rejection_text,
        operator_words.answer_texts,
        functools.partial(operator_words.timed_operator_texts, words=adapters),
    )


def moment_of(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).isoformat()


def records_of(transcript_path: str, spoken: Spoken, answers: Iterable[Answer]) -> list[OperatorRecord]:
    records: list[OperatorRecord] = []
    for needles, read in (
        (spoken.operator_needles, spoken.human_text),
        (spoken.rejection_needles, spoken.rejection_text),
    ):
        for record in spoken.records(transcript_path, needles):
            text = without_goal(read(record))
            if text is not None:
                records.append(
                    (record.get(claude_code_protocol.UUID), record.get(claude_code_protocol.TIMESTAMP), text)
                )
    for record in spoken.records(transcript_path, spoken.answer_needles):
        records += [
            (record.get(claude_code_protocol.UUID), record.get(claude_code_protocol.TIMESTAMP), text)
            for text in spoken.answer_texts(record)
        ]
    said, _, _ = spoken.timed(transcript_path)
    timed = {text for at, text in said if at is not None}
    carried = {text for _, _, text in records}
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
        if at is None and text not in timed
        for kept in [without_goal(text)]
        if kept is not None
    ]
    records += [
        (answer[declaration_fields.ID], answer[parking_lot_fields.ANSWERED_AT], answer[parking_lot_fields.ANSWER])
        for answer in answers
    ]
    return records


def operator_records(transcript_path: str, *, adapters: Adapters) -> list[OperatorRecord]:
    return records_of(transcript_path, process_spoken(adapters), page_answers(transcript_path, adapters=adapters))


def goals_of(transcript_path: str, spoken: Spoken) -> list[OperatorRecord]:
    _, pinned, _ = spoken.timed(transcript_path)
    first: dict[str, float | None] = {}
    for at, condition in pinned:
        held = first.get(condition)
        if condition not in first or (at is not None and (held is None or at < held)):
            first[condition] = at
    return [(GOAL_MESSAGE_ID, None if at is None else moment_of(at), condition) for condition, at in first.items()]


def goal_records(transcript_path: str, *, adapters: Adapters) -> list[OperatorRecord]:
    return goals_of(transcript_path, process_spoken(adapters))


def removal_refusal(approval: str) -> str | None:
    quoted_words = set(words(approval))
    if quoted_words & REMOVAL_WORDS and not quoted_words & NEGATION_WORDS:
        return None
    return GOAL_DROP_REFUSAL.format(LIST_JOIN.join(sorted(REMOVAL_WORDS)))


def page_answers(transcript_path: str, *, adapters: Adapters) -> list[Answer]:
    from harness.hooks import artifact_check

    return list(artifact_check.page_questions(transcript_path, adapters))


def parked_question_ids(transcript_path: str, *, adapters: Adapters) -> set[str]:
    from harness.hooks import parked_questions

    return {doc_id for _, doc_id in parked_questions.parked_questions(transcript_path, parked=adapters)}


@dataclass(frozen=True)
class CadenceGate:
    docs_key: str | None
    workspace: Callable[[], str]
    workspace_repo: Callable[[str], bool]
    workspace_checkouts: Callable[[str], list[tuple[str, str]]]
    tracked_at_head: Callable[[str, str], bool]
    parked_question_texts: Callable[[str], dict[str, str]]
    directive_problem: Callable[[str, str, list[str], dict[str, str]], str | None]
    refuses: Callable[[str, Iterable[str]], bool]


def process_gate(adapters: Adapters) -> CadenceGate:
    from harness.hooks import gate_cadence_check

    cadence = gate_cadence_check.process_cadence(adapters)
    return CadenceGate(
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


def shape_judge(gate: CadenceGate, files: DeclarationFiles) -> ShapeProblem:
    def problem(repo: str, named: list[str], new_files: set[str]) -> str | None:
        if gate.docs_key and repo == gate.docs_key:
            stray = [name for name in named if not docs_item(name, gate.docs_key)]
            if not stray:
                return None
            return DOCS_ONLY.format(
                key=gate.docs_key,
                index=workspace_names.AGENTS_MD,
                suffix=workspace_names.MARKDOWN_SUFFIX,
                names=LIST_JOIN.join(stray),
            )
        if not gate.workspace_repo(repo):
            return NOT_A_WORKSPACE_REPO_ERROR.format(repo)
        checkouts = [checkout for checkout, name in gate.workspace_checkouts(gate.workspace()) if name == repo]
        absent = [
            name
            for name in named
            if name not in new_files
            and checkouts
            and not any(
                files.exists(os.path.join(checkout, *name.split(PATH_SEPARATOR)))
                or gate.tracked_at_head(checkout, name)
                for checkout in checkouts
            )
        ]
        return NOT_IN_CHECKOUT.format(LIST_JOIN.join(absent), repo) if absent else None

    return problem


def directive_judge(transcript_path: str | None, gate: CadenceGate) -> DirectiveProblem:
    questions = gate.parked_question_texts(transcript_path) if transcript_path else {}

    def problem(text: str, approval: str, message: str) -> str | None:
        found = gate.directive_problem(text, approval, [message], questions)
        return None if found is None else str(found)

    return problem


def answer_declines(gate: CadenceGate) -> Declines:
    def declines(answer: str, options: Iterable[str]) -> bool:
        return bool(gate.refuses(answer, options))

    return declines


def clear_wait(waiter: str, *, adapters: Adapters) -> None:
    from harness.hooks import card_owed

    card_owed.clear_wait(waiter, adapters)


def register_wait(waiter: str, peer: str, files: list[str], *, adapters: Adapters) -> None:
    from harness.hooks import card_owed

    card_owed.register_wait(waiter, peer, files, adapters)


def unheld(_path: str) -> contextlib.AbstractContextManager[None]:
    return contextlib.nullcontext()


@dataclass(frozen=True)
class Cli:
    store: Store
    environ: Mapping[str, str]
    home: str
    declaration_path: Callable[[str], str]
    allowed: Callable[[], Iterable[str]]
    records_for: Callable[[str], list[OperatorRecord]]
    answers_for: Callable[[str], list[Answer]]
    goals_for: Callable[[str], list[OperatorRecord]]
    parked_for: Callable[[str], set[str]]
    judge_for: Callable[[str | None], DirectiveProblem]
    declines_for: Callable[[], Declines]
    shape_for: Callable[[], ShapeProblem]
    landed_for: Callable[[], Callable[[str], bool]]
    clear_wait: Callable[[str], None]
    register_wait: Callable[[str, str, list[str]], None]
    exclusive: Callable[[str], contextlib.AbstractContextManager[None]] = field(default=unheld)


def process_cli(adapters: Adapters) -> Cli:
    store = process_store(adapters)
    return Cli(
        store=store,
        environ=adapters.environ,
        home=claude_temp.home_in(adapters.environ),
        declaration_path=functools.partial(session_home.declaration_path, adapters=adapters),
        allowed=functools.partial(allowed_paths.roots_of, adapters),
        records_for=functools.partial(operator_records, adapters=adapters),
        answers_for=functools.partial(page_answers, adapters=adapters),
        goals_for=functools.partial(goal_records, adapters=adapters),
        parked_for=functools.partial(parked_question_ids, adapters=adapters),
        judge_for=lambda transcript: directive_judge(transcript, process_gate(adapters)),
        declines_for=lambda: answer_declines(process_gate(adapters)),
        shape_for=lambda: shape_judge(process_gate(adapters), store.files),
        landed_for=lambda: landed_judge(session_home.workspace_root(adapters.environ), store.files, adapters.git),
        clear_wait=functools.partial(clear_wait, adapters=adapters),
        register_wait=functools.partial(register_wait, adapters=adapters),
        exclusive=adapters.files.exclusive,
    )


def pending_check(options: argparse.Namespace, parked_for: Callable[[str], set[str]]) -> None:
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
    top = argparse.ArgumentParser(prog=PROG)
    top.add_argument(PATH)
    top.add_argument(TRANSCRIPT)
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
    finished.add_argument(UNDO, action=STORE_TRUE)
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
            RE_SPACES.sub(SPACE, str(found[declaration_fields.TEXT])).strip()[:OPEN_TEXT_CHARS],
        )
        for item_id, found in ordered
    ]
    return text_lines.LINE_END.join(lines) if lines else NO_OPEN_ITEMS


def unbound_ask(options: argparse.Namespace) -> bool:
    return options.command == ASK or (
        options.command == declaration_fields.ADD and options.repo is None and options.peer is None
    )


def bound_words(options: argparse.Namespace, cli: Cli) -> Approval:
    directs: Callable[[str], str | None] | None = None
    if unbound_ask(options):
        judge = cli.judge_for(options.transcript)

        def ask_directs(message: str) -> str | None:
            return judge(options.text, options.approval, message)

        directs = ask_directs
    records = cli.records_for(options.transcript) if options.transcript else []
    if not any(quoted(options.approval, text) for _, _, text in records):
        goals = cli.goals_for(options.transcript) if options.transcript else []
        if any(quoted(options.approval, text) for _, _, text in goals):
            return bind_approval(options.approval, goals, goal_directive(options, cli))
    return bind_approval(options.approval, records, directs)


def goal_directive(options: argparse.Namespace, cli: Cli) -> Callable[[str], str | None]:
    approval: str = options.approval
    if options.command == declaration_fields.DROP:
        return lambda _message: removal_refusal(approval)
    if options.command in (declaration_fields.ADD, ASK):
        judge = cli.judge_for(options.transcript)
        return lambda message: judge(options.text, approval, message)
    return lambda _message: GOAL_APPROVES_NO_OTHER.format(options.command)


def bound(options: argparse.Namespace, cli: Cli) -> Approval | None:
    worded = getattr(options, declaration_fields.APPROVAL, None) is not None
    answered = getattr(options, APPROVED_BY_DEST, None) is not None
    if (worded or answered) and not options.transcript:
        raise DeclarationError(NO_TRANSCRIPT.format(claude_code_protocol.SESSION_ENV))
    if worded:
        return bound_words(options, cli)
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


def project_folders(projects: str, files: DeclarationFiles) -> Iterator[str]:
    if files.is_dir(projects):
        yield from sorted(files.list_dir(projects))


def session_transcript(
    session_id: str, environ: Mapping[str, str], files: DeclarationFiles, home: str | None = None
) -> str | None:
    config = environ.get(claude_code_protocol.CONFIG_DIR_ENV) or os.path.join(
        home or claude_temp.home_in(environ), allowed_paths.CLAUDE_HOME
    )
    projects = os.path.join(config, claude_code_protocol.PROJECTS_FOLDER)
    for folder in project_folders(projects, files):
        candidate = os.path.join(projects, folder, session_id + claude_code_protocol.TRANSCRIPT_SUFFIX)
        if files.is_file(candidate):
            return candidate
    return None


def self_peer_check(options: argparse.Namespace) -> None:
    given = getattr(options, declaration_fields.PEER, None)
    peer = given.strip().lower() if isinstance(given, str) else None
    if options.command != declaration_fields.ADD or not peer:
        return
    own = plain_words.before(os.path.basename(str(options.path)), os.extsep).lower()
    if own and (own.startswith(peer) or peer.startswith(own)):
        raise DeclarationError(OWN_PEER.format(peer))


def session_defaults(options: argparse.Namespace, cli: Cli) -> None:
    session = cli.environ.get(claude_code_protocol.SESSION_ENV)
    if options.path is None:
        if not session:
            raise DeclarationError(NO_PATH.format(claude_code_protocol.SESSION_ENV))
        options.path = cli.declaration_path(session)
    if options.transcript is None and session:
        options.transcript = session_transcript(session, cli.environ, cli.store.files, cli.home)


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
        approval = bound(options, cli)
        baseline = (
            options.command in (declaration_fields.ADD, ASK)
            and approval is None
            and in_baseline(options.path, cli.records_for(options.transcript) if options.transcript else [], store)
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
