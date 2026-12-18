import functools
import json
import os
import re
from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol, cast

from harness.hooks import (
    artifact_call_log,
    declaration_fields,
    hook_timings,
    landing_words,
    master_session,
    parking_lot_fields,
    question_authority,
)
from harness.ports import ErrorRecorder
from harness.shared import (
    artifact_db_calls,
    claude_code_protocol,
    json_fields,
    messages,
    plain_words,
    text_lines,
    utc_marks,
)
from harness.shared.adapter_set import Adapters, built
from harness.shared.plain_words import alternation

ARTIFACT_ID_GROUP = 1
ONE_SPLIT = 1
INCLUSIVE_END = 1
SEGMENT_KINDS = 2
TEXT_SEGMENT = 0

AN_OPTION = messages.Message("artifact_check.AN_OPTION", "an option")
REPLIEDAT = "repliedAt"
REPLY = "reply"
SOURCE = "source"
CHAT_SOURCE = "chat"
READ_AT = "readAt"
LOG_AT = "at"
SET_AT = "setAt"
GOAL_DOC = "goal"
SESSION_COLLECTION = "session"
ASKS = "asks"
LOG = "log"
SESSION = "{{SESSION}}"
SESSION_ID = "{{SESSION_ID}}"
EVIDENCE = "evidence"
SUMMARY = "summary"
ASKEDAT = "askedAt"
ASKEDBY = "askedBy"
OPTIONS = "options"
RECOMMENDATION = "recommendation"
FILE_TOOLS = (claude_code_protocol.EDIT, claude_code_protocol.WRITE)
TIMING_HOOK = "artifact"
TOOL_FIELD = "tool"
STATE_FILE_SPAN = "state_file"
PUBLISH_SPAN = "publish"
MASTER_TURN_SPAN = "master_turn"
REFUSED_RESEND_SPAN = "refused_resend"
FOREIGN_PAGE_SPAN = "foreign_page"
LANDED_WRITES_SPAN = "landed_writes"
ANSWERED_SPAN = "answered"
MADE_WORK_SPAN = "made_work"
ENTRIES_SPAN = "entries"

ASSETS_FOLDER = "assets"
TEMPLATE_PARTS = (ASSETS_FOLDER, parking_lot_fields.PAGE_FILE)
SKILL_PATH = "skills/parking-lot"
RENDER_SCRIPT = SKILL_PATH + "/scripts/parking_lot.py"
TEMPLATE_NAME = SKILL_PATH + "/" + ASSETS_FOLDER + "/" + parking_lot_fields.PAGE_FILE

DENY = "deny"
DEFER = "defer"

QUESTION_STATUSES = (parking_lot_fields.OPEN, parking_lot_fields.ANSWERED, parking_lot_fields.WITHDRAWN)
ANSWER_FIELDS = (parking_lot_fields.ANSWER, parking_lot_fields.ANSWERED_AT)
QUESTION_TEXT_FIELDS = (parking_lot_fields.QUESTION, parking_lot_fields.CONTEXT, RECOMMENDATION, ASKEDBY)
QUESTION_ASK_FIELDS = (parking_lot_fields.QUESTION, RECOMMENDATION, OPTIONS)
VERB_SEPARATOR = ", "
COMMIT_QUESTION_PROBLEM = messages.Message(
    "artifact_check.COMMIT_QUESTION_PROBLEM",
    'a parking-lot question never asks about putting a change on origin, and found "{verb}" in "{word}" in '
    "{where}: none of the words landing_words.py lists ({verbs}) may appear there, since those acts are the "
    "operator's, and a repo gated green owes its message in commits (parking_lot.py commit), never a question",
)
LANDING_VERB_FORMS = tuple(
    (verb, re.compile(r"\A" + landing_words.inflected(verb) + r"\Z", re.IGNORECASE))
    for verb in landing_words.LANDING_VERBS
)
RE_SPACE = re.compile(r"\s")
GATE_ASK_VERBS = (
    "run",
    "runs",
    "running",
    "rerun",
    "re-run",
    "start",
    "launch",
    "kick off",
    "hold",
    "holding",
    "pause",
    "wait to run",
)
STOP_VERB = "stop"
STOP_DETERMINERS = ("every", "each", "the", "a", "this", "that", "any")
STOP_NOUNS = ("gate", "hook")
HOOK_NOUN = "hook"
GATE_OBJECTS = ("gate.ps1", "gates", "gate", "probes", "probe")
GATE_ASK_SPAN = 50


RE_GATE_RUN_ASK = re.compile(
    r"\b(?:"
    + alternation(GATE_ASK_VERBS)
    + "|"
    + "".join(r"(?<!\b" + re.escape(word) + r"\s)" for word in STOP_DETERMINERS)
    + re.escape(STOP_VERB)
    + r"(?!\s+(?:"
    + alternation(STOP_NOUNS)
    + r")))\b[^.?!\n]{0,"
    + str(GATE_ASK_SPAN)
    + r"}?\b(?:"
    + alternation(GATE_OBJECTS)
    + r")\b(?!-)(?!\s+"
    + re.escape(HOOK_NOUN)
    + ")",
    re.IGNORECASE,
)
GATE_QUESTION_PROBLEM = messages.Message(
    "artifact_check.GATE_QUESTION_PROBLEM",
    "a parking-lot question never asks leave to run, rerun, start, hold or stop the session's own gate or probe: "
    "running its gate is the session's own work, never the operator's decision, so do it, or end on WAITING: or "
    "QUEUED: while one runs",
)
MADE_WORK_QUESTION_PROBLEM = messages.Message(
    "artifact_check.MADE_WORK_QUESTION_PROBLEM",
    "this question asks about a declared item whose every named file this session edited after declaring it "
    "({item}): an approval of work that exists blocks nothing, so parking it only gives the session a place to "
    "stop. Declare the item with the operator's words that directed the work (one directive approves every item "
    "written in reply to it), or revert the edit, and keep working either way",
)
MADE_WORK_WORDS = 6
MADE_WORK_ITEM_WIDTH = 120
MEANING_SEPARATOR = "; "
NO_AUTHORITY_PROBLEM = messages.Message(
    "artifact_check.NO_AUTHORITY_PROBLEM",
    "a parked question names the authority only the operator holds, in its authority field, one of: {meanings}. "
    "Found {found!r}. A defect inside the work product is never a question: declare it, fix it at its cause and "
    "report what the fix cost",
)
DEFECT_WORDING_PROBLEM = messages.Message(
    "artifact_check.DEFECT_WORDING_PROBLEM",
    'a parked question never offers to defer, accept or work around a defect, and found "{phrase}" in {where}: a '
    "misread or a misclick on such an option records the operator's approval of damage the session already knew "
    "about. Fix the defect at its cause and report its cost; reaching for a synonym to get past this rule is the "
    "violation, not a way around it (question_authority.py)",
)
LOG_TEXT_FIELDS = (SUMMARY, EVIDENCE)
SESSION_TEXT_FIELDS = (GOAL_DOC, SESSION_COLLECTION, parking_lot_fields.STATUS)
PAGE_COLLECTIONS = (parking_lot_fields.QUESTIONS, ASKS, LOG, parking_lot_fields.COMMITS, SESSION_COLLECTION)
ASK_REPLY_FIELDS = (REPLY, REPLIEDAT, parking_lot_fields.STATUS)
CHAT_ASK_LETTER = "c"
LOG_ID_DIGITS = 2
ID_SEPARATOR = "-"
SLUG = r"[a-z0-9]+(?:-[a-z0-9]+)*"
RE_QUESTION_ID = re.compile("^" + parking_lot_fields.QUESTION_LETTER + r"\d+" + ID_SEPARATOR + SLUG + "$")
RE_CHAT_ASK_ID = re.compile("^" + CHAT_ASK_LETTER + r"\d+" + ID_SEPARATOR + SLUG + "$")
RE_LOG_ID = re.compile(r"^\d{" + str(LOG_ID_DIGITS) + ",}" + ID_SEPARATOR + SLUG + "$")
RE_INSTANT = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?(?:" + alternation((utc_marks.ZULU, utc_marks.UTC_OFFSET)) + ")$"
)
CODE_SEGMENT = "code/"
ARTIFACT_PREFIX = (
    re.escape(claude_code_protocol.ARTIFACT_HOST)
    + "(?:"
    + re.escape(CODE_SEGMENT)
    + ")?"
    + re.escape(claude_code_protocol.ARTIFACT_SEGMENT)
)
RE_ARTIFACT_URL = re.compile(ARTIFACT_PREFIX + "[A-Za-z0-9-]+")
RE_ARTIFACT_ID = re.compile(ARTIFACT_PREFIX + "([A-Z0-9-]+)", re.IGNORECASE)
WRITE_ACTIONS = (
    claude_code_protocol.ARTIFACT_SET,
    claude_code_protocol.ARTIFACT_UPDATE,
    claude_code_protocol.STR_REPLACE,
    claude_code_protocol.ARTIFACT_DELETE,
    claude_code_protocol.ARTIFACT_BATCH,
)
READ_ACTIONS = (
    claude_code_protocol.ARTIFACT_GET,
    claude_code_protocol.ARTIFACT_LIST,
    claude_code_protocol.ARTIFACT_QUERY,
)
QUOTE = '"'


def needle(word: str) -> bytes:
    return (QUOTE + word + QUOTE).encode()


ARTIFACT_DATA_NEEDLE = needle(claude_code_protocol.ARTIFACT_DATA)
ARTIFACT_NEEDLES = (
    needle(claude_code_protocol.ARTIFACT),
    ARTIFACT_DATA_NEEDLE,
    claude_code_protocol.ARTIFACTS_SERVER_NEEDLE,
)
WRITE_RESULT_NEEDLES = (
    ARTIFACT_DATA_NEEDLE,
    claude_code_protocol.ARTIFACTS_SERVER_NEEDLE,
    needle(claude_code_protocol.TOOL_RESULT),
)
ANSWERED_NEEDLES = (*ARTIFACT_NEEDLES, needle(claude_code_protocol.TOOL_USE_ID))
REASON = messages.Message(
    "artifact_check.REASON",
    "Blocked: {problem}. The artifact-usage skill holds the rules for a parking-lot page.",
)
RENDER_ACTION = messages.Message(
    "artifact_check.RENDER_ACTION",
    'run python "<the parking-lot skill>/scripts/parking_lot.py" ({script}) render <session id> and publish the page '
    "path it prints, unchanged",
)
FIELD_PHRASE = messages.Message("artifact_check.FIELD_PHRASE", "the {field} field")
KEY_SEPARATOR = "\0"
CRLF = "\r\n"
FILLS = {SESSION: r"[A-Za-z0-9][A-Za-z0-9 ._-]{0,63}", SESSION_ID: r"[0-9a-f-]{36}"}
RE_PLACEHOLDER = re.compile("(" + alternation((SESSION_ID, SESSION)) + ")")
OR_JOIN = " or "
LIST_JOIN = ", "

DELETED_QUESTION = messages.Message(
    "artifact_check.DELETED_QUESTION",
    'a question is the operator\'s record and is never deleted; withdraw it instead (update status "withdrawn" '
    "with a withdrawnReason)",
)
UNREADABLE_QUESTION = messages.Message(
    "artifact_check.UNREADABLE_QUESTION",
    "the question's data could not be read, so it cannot be checked; send data as an inline JSON object",
)
ANSWER_WRITTEN = messages.Message(
    "artifact_check.ANSWER_WRITTEN",
    "only the operator answers a question, on the page; an agent never writes {fields}",
)
EDITED_IN_PLACE = messages.Message(
    "artifact_check.EDITED_IN_PLACE",
    "a question's {field} is never edited in place: an answer is the operator's alone, and a question is withdrawn "
    'with an update whose data is {{"status": "withdrawn", "withdrawnReason": "<why>"}}',
)
BAD_QUESTION_ID = messages.Message(
    "artifact_check.BAD_QUESTION_ID",
    "a question's id is qN-slug (such as q12-dispatcher-wiring), not {id}",
)
MISSING_QUESTION_FIELDS = messages.Message(
    "artifact_check.MISSING_QUESTION_FIELDS",
    "a parked question carries its {fields}",
)
UNMEASURED_ASKED_AT = messages.Message(
    "artifact_check.UNMEASURED_ASKED_AT",
    "askedAt is a measured UTC time (Get-Date -AsUTC -Format o), not {value!r}",
)
NEW_STATUS = messages.Message("artifact_check.NEW_STATUS", 'a new question\'s status is "open", not {status!r}')
NOT_SETTLED = messages.Fixed("artifact_check.NOT_SETTLED", "Not settled by")
ALREADY_ANSWERED = messages.Message(
    "artifact_check.ALREADY_ANSWERED",
    'the operator already answered this as {doc_id}: "{answer}". Act on that answer instead of asking again. If it '
    'truly does not decide this question, say why in its context, opening a sentence with "{not_settled} {short}:"',
)
AGENT_STATUS = messages.Message(
    "artifact_check.AGENT_STATUS",
    "an agent sets a question's status only to \"withdrawn\" (the page's statuses are {statuses}), not {status!r}",
)
NO_WITHDRAWN_REASON = messages.Message(
    "artifact_check.NO_WITHDRAWN_REASON",
    "a withdrawn question carries its withdrawnReason",
)
NO_REPLY = messages.Message("artifact_check.NO_REPLY", "a reply carries its reply text")
UNMEASURED_REPLIED_AT = messages.Message(
    "artifact_check.UNMEASURED_REPLIED_AT",
    "repliedAt is a measured UTC time (Get-Date -AsUTC -Format o), not {value!r}",
)
REPLY_STATUS = messages.Message("artifact_check.REPLY_STATUS", 'a reply sets status "replied", not {status!r}')
DELETED_ASK = messages.Message("artifact_check.DELETED_ASK", "an ask is the operator's record and is never deleted")
ASK_FIELD_EDIT = messages.Message(
    "artifact_check.ASK_FIELD_EDIT",
    "an agent edits only an ask's reply in place, never its {field}",
)
UNREADABLE_ASK = messages.Message(
    "artifact_check.UNREADABLE_ASK",
    "the ask's data could not be read, so it cannot be checked; send data as an inline JSON object",
)
ASK_FIELDS_TOUCHED = messages.Message(
    "artifact_check.ASK_FIELDS_TOUCHED",
    "an agent updates only an ask's reply, repliedAt and status, never its {fields}",
)
BAD_CHAT_ASK_ID = messages.Message(
    "artifact_check.BAD_CHAT_ASK_ID",
    "an agent creates only a chat ask, id cN-slug (such as c3-why-worktree), not {id}: an ask written on the page "
    "is the operator's, and the reply to it is an update",
)
CHAT_ASK_SHAPE = messages.Message(
    "artifact_check.CHAT_ASK_SHAPE",
    'a chat ask carries source "chat" and the operator\'s question, quoted verbatim',
)
CHAT_ASK_TIME = messages.Message(
    "artifact_check.CHAT_ASK_TIME",
    "a chat ask's askedAt is the operator message's own UTC timestamp, not {value!r}",
)
READ_AT_WRITTEN = messages.Message(
    "artifact_check.READ_AT_WRITTEN",
    "only the operator marks a reply read; an agent never writes readAt",
)
DELETED_LOG = messages.Message(
    "artifact_check.DELETED_LOG",
    "the ledger is the session's audit trail; an entry is never deleted. Correct it with a new entry whose summary "
    "names the entry it corrects and what was wrong",
)
UNREADABLE_LOG = messages.Message(
    "artifact_check.UNREADABLE_LOG",
    "the ledger entry's data could not be read, so it cannot be checked; send data as an inline JSON object",
)
BAD_LOG_ID = messages.Message(
    "artifact_check.BAD_LOG_ID",
    "a ledger entry's id is NN-slug (such as 40-goal-command-pin), not {id}",
)
MISSING_LOG_FIELDS = messages.Message("artifact_check.MISSING_LOG_FIELDS", "a ledger entry carries its {fields}")
UNMEASURED_LOG_AT = messages.Message(
    "artifact_check.UNMEASURED_LOG_AT",
    "a ledger entry's at is a measured UTC time, not {value!r}: run Get-Date -AsUTC -Format o and send what it prints",
)
NOT_WRITTEN_MESSAGE = messages.Message(
    "artifact_check.NOT_WRITTEN_MESSAGE",
    "a commit message is the object parking_lot.py commit wrote for {key}, sent inline as data, unchanged",
)
MISSING_GOAL_FIELDS = messages.Message("artifact_check.MISSING_GOAL_FIELDS", "session/goal carries its {fields}")
UNMEASURED_SET_AT = messages.Message(
    "artifact_check.UNMEASURED_SET_AT",
    "session/goal's setAt is the goal record's own UTC timestamp, not {value!r}: copy the timestamp field of the "
    "transcript record that set the goal (its goal_status attachment, or the operator message opening GOAL:)",
)
FILE_PATH_WRITE = messages.Message(
    "artifact_check.FILE_PATH_WRITE",
    "a write to a parking-lot page sends its data inline, never as file_path: Claude Code asks the operator to "
    "approve every write that reads a local file, while inline data needs no approval",
)
UNREAD_COLLECTION = messages.Message(
    "artifact_check.UNREAD_COLLECTION",
    "a parking-lot page reads only {collections}; {collection!r} is not one of them",
)
DELETED_PAGE = messages.Message(
    "artifact_check.DELETED_PAGE",
    "a parking-lot page is the operator's record of the session and is never deleted by an agent",
)
PAGE_ASSETS = messages.Message("artifact_check.PAGE_ASSETS", "a parking-lot page carries no assets or extra files")
NO_PAGE_FILE = messages.Message(
    "artifact_check.NO_PAGE_FILE",
    "a parking-lot page is published only from the file parking_lot.py render wrote; {render}",
)
UNREADABLE_PAGE = messages.Message(
    "artifact_check.UNREADABLE_PAGE",
    "the page file {path} could not be read, so it cannot be checked; {render}",
)
CHANGED_PAGE = messages.Message(
    "artifact_check.CHANGED_PAGE",
    "a parking-lot page is the rendered template, unchanged (parking_lot.py render); this file differs from "
    "{template}; {render}",
)
FOREIGN_PAGE = messages.Message(
    "artifact_check.FOREIGN_PAGE",
    "{url} is another session's parking-lot page; this session's own page is {mine}. A session writes only its own "
    "page (parking_lot.py show prints it) and only reads a peer's",
)
NO_OWN_PAGE = messages.Message(
    "artifact_check.NO_OWN_PAGE",
    "not recorded yet (parking_lot.py render, publish, then record-url)",
)
STATE_FILE_EDIT = messages.Message(
    "artifact_check.STATE_FILE_EDIT",
    "a page's state.json is written only by parking_lot.py: record-url <url> records the page's URL, and render "
    "<session id> sets its label",
)
UNCHANGED_WRITE_PROBLEM = messages.Message(
    "artifact_check.UNCHANGED_WRITE_PROBLEM",
    "this {action} of {collection}/{doc_id} writes exactly what this session's last successful write of that "
    "document wrote, so the page already holds it and the write changes nothing. Skip it",
)
MASTER_TURN_PROBLEM = messages.Message(
    "artifact_check.MASTER_TURN_PROBLEM",
    "the operator typed nothing in this turn (a peer message, the wake, a background-task notification or a "
    "compaction's continuation of one opened it), and in such a turn Claude Code asks about the master's page and "
    "board writes, which don't-ask mode refuses. Hold the write for the next turn the operator types in, and say "
    "in this turn's reply which write waits",
)
DONT_ASK_MARKER = "running in don't ask mode"
REFUSED_RESEND_PROBLEM = messages.Message(
    "artifact_check.REFUSED_RESEND_PROBLEM",
    "Claude Code refused this session's last write of {document} in don't-ask mode, and nothing has been read from "
    "that collection since. Sending it again asks again and is refused again. Read the document back with "
    "db_get, then write once from what the read shows",
)
DOCUMENT_NAME = "{}/{}"

WRITE_KEY_ACTIONS = (claude_code_protocol.ARTIFACT_SET, claude_code_protocol.ARTIFACT_UPDATE)
WRITE_KIND = "write"
READ_KIND = "read"
PENDING = "pending"
LANDED = "landed"
REFUSED_STATE = "refused"
CALLS = "calls"
WRITTEN = "written"
OWN_PAGES = "ownPages"
ROWS = "rows"
LANDED_KIND = "landed artifact writes"
REFUSED_KIND = "refused artifact writes"
ANSWERED_ROWS_KIND = "answered rows"
WITHDRAWN_ROWS_KIND = "withdrawn rows"
PARKED = "parked"
REASONS = "reasons"
CALL_FIELDS = (
    claude_code_protocol.FILE_PATH,
    claude_code_protocol.ACTION,
    claude_code_protocol.COLLECTION,
    claude_code_protocol.DOC_ID,
    claude_code_protocol.ARTIFACT_URL,
)
REPEAT_RUN_WORDS = 8
RE_PLAIN_WORD = re.compile(r"[a-z0-9]+")
SPACE = " "

type Record = dict[str, Any]
type AnsweredRows = Iterable[tuple[str, dict[str, Any]]]
type Step = Callable[[Any, Record], Any]
type LineStep = Callable[[Any, bytes, int], Any]
type Fold = Callable[[str, str, Sequence[bytes], Callable[[], Any], Step], Any]
type LineFold = Callable[[str, str, Sequence[bytes], Callable[[], Any], LineStep], Any]


class PageFiles(Protocol):
    def is_file(self, path: str) -> bool: ...

    def read_text(self, path: str, *, errors: str) -> str: ...

    def read_bytes(self, path: str) -> bytes: ...


class CadenceReads(Protocol):
    def work_product_path(self, transcript_path: str) -> str: ...

    def declaration_view(self, path: str) -> dict[str, Any]: ...

    def session_file_edit_times(self, transcript_path: str) -> dict[str, float]: ...

    def declaration_changes(self, path: str) -> list[Any]: ...

    def item_first_seen(self, repo: str, item: str, changes: Any) -> float | None: ...


@dataclass(frozen=True)
class Page:
    files: PageFiles
    parking_dirs: Callable[[], list[str]]
    session_dir: Callable[[str], str]
    parking_root: str
    template: str
    written_messages: Callable[[str], list[str]]
    cadence: Callable[[], CadenceReads]
    made_work_item: Callable[[Any, Mapping[str, float | None], float | None], bool]
    environ: Mapping[str, str]
    holds_writes: Callable[[str | None], bool]
    fold: Fold
    line_fold: LineFold
    log_complete: Callable[[str | None], bool]
    logged_calls: Callable[[str], list[Record]]
    session_of: Callable[[str | None], str | None]
    record: ErrorRecorder
    timings: Callable[[str, hook_timings.Clock, Iterable[tuple[str, object]]], object]


def url_of(tool_input: Mapping[str, Any]) -> str | None:
    url = json_fields.text(tool_input, claude_code_protocol.ARTIFACT_URL)
    return url.rstrip(artifact_db_calls.URL_SLASH) if url else None


def page_key(url: object) -> str | None:
    if not isinstance(url, str) or not url.strip():
        return None
    stripped = url.strip().rstrip(artifact_db_calls.URL_SLASH)
    match = RE_ARTIFACT_ID.match(stripped)
    return artifact_db_calls.short_id(match.group(ARTIFACT_ID_GROUP)) if match else stripped


def read_json_file(path: str, files: PageFiles) -> Any:
    try:
        return json.loads(files.read_text(path, errors=text_lines.STRICT))
    except OSError, ValueError:
        return None


def recorded_url(directory: str, files: PageFiles) -> str | None:
    state = read_json_file(os.path.join(directory, parking_lot_fields.STATE_FILE), files)
    url = state.get(parking_lot_fields.STATE_URL) if isinstance(state, dict) else None
    return url if isinstance(url, str) and url else None


def parking_pages(page: Page) -> set[str]:
    urls = (recorded_url(folder, page.files) for folder in page.parking_dirs())
    return {key for key in (page_key(url) for url in urls) if key is not None}


def own_page(session_id: str | None, page: Page | Adapters) -> str | None:
    if not session_id:
        return None
    page = built(page, process_page)
    url = recorded_url(page.session_dir(session_id), page.files)
    return url.rstrip(artifact_db_calls.URL_SLASH) if url else None


def foreign_page_problem(url: str, session_id: str | None, page: Page) -> messages.Text | None:
    mine = own_page(session_id, page)
    if mine and page_key(mine) == page_key(url):
        return None
    return messages.text(FOREIGN_PAGE, url=url, mine=mine or messages.text(NO_OWN_PAGE))


def text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def matches(pattern: re.Pattern[str], value: object) -> bool:
    return isinstance(value, str) and bool(pattern.match(value))


def document(entry: dict[str, Any]) -> dict[str, Any] | None:
    data = entry.get(claude_code_protocol.DOCUMENT_DATA)
    return data if isinstance(data, dict) else None


def landing_word_in(value: object) -> tuple[str, str] | None:
    if not isinstance(value, str):
        return None
    found = landing_words.RE_LANDING_WORD.search(value)
    if found is None:
        return None
    before = next(reversed(RE_SPACE.split(value[: found.start()])))
    after = next(iter(RE_SPACE.split(value[found.end() :], maxsplit=ONE_SPLIT)))
    word = before + found.group() + after
    verb = next((verb for verb, form in LANDING_VERB_FORMS if form.match(found.group())), found.group())
    return verb, word


def where(field: str) -> messages.Text:
    return messages.text(AN_OPTION) if field == OPTIONS else messages.text(FIELD_PHRASE, field=field)


def committing_problem(verb: str, word: str, field: str) -> messages.Text:
    return messages.text(
        COMMIT_QUESTION_PROBLEM,
        verb=verb,
        word=word,
        where=where(field),
        verbs=VERB_SEPARATOR.join(landing_words.LANDING_VERBS),
    )


def defect_wording_problem(phrase: str, field: str) -> messages.Text:
    return messages.text(DEFECT_WORDING_PROBLEM, phrase=phrase, where=where(field))


def asked_parts(data: dict[str, Any]) -> Iterator[tuple[str, object]]:
    for name in QUESTION_ASK_FIELDS:
        value = data.get(name)
        for part in value if isinstance(value, list) else [value]:
            yield name, part


def offers_a_defect(data: dict[str, Any]) -> messages.Text | None:
    for name, part in asked_parts(data):
        phrase = question_authority.defect_wording(part)
        if phrase is not None:
            return defect_wording_problem(phrase, name)
    return None


def authority_problem(data: dict[str, Any]) -> messages.Text | None:
    found = data.get(parking_lot_fields.AUTHORITY)
    if found in question_authority.AUTHORITIES:
        return None
    return messages.text(
        NO_AUTHORITY_PROBLEM, meanings=MEANING_SEPARATOR.join(question_authority.AUTHORITY_MEANINGS), found=found
    )


def asks_about_committing(data: dict[str, Any]) -> messages.Text | None:
    for name, part in asked_parts(data):
        found = landing_word_in(part)
        if found is not None:
            return committing_problem(*found, name)
    return None


def asks_to_run_a_gate(data: dict[str, Any]) -> bool:
    return any(isinstance(part, str) and RE_GATE_RUN_ASK.search(part) for _, part in asked_parts(data))


def lowered_words(value: object) -> list[str]:
    return RE_PLAIN_WORD.findall(value.lower()) if isinstance(value, str) else []


def padded(words: Iterable[str]) -> str:
    return SPACE + SPACE.join(words) + SPACE


def shares_run(first: object, second: object, length: int = REPEAT_RUN_WORDS) -> bool:
    words = lowered_words(first)
    haystack = padded(lowered_words(second))
    return any(
        padded(words[start : start + length]) in haystack for start in range(len(words) - length + INCLUSIVE_END)
    )


def short_id(doc_id: str) -> str:
    return plain_words.before(doc_id, ID_SEPARATOR)


def answered_repeat(data: dict[str, Any], answered: AnsweredRows | None) -> tuple[str, Any] | None:
    for doc_id, row in answered or []:
        settled = SPACE.join(
            held
            for name in (parking_lot_fields.QUESTION, parking_lot_fields.CONTEXT, parking_lot_fields.ANSWER)
            if (held := json_fields.text(row, name))
        )
        if not shares_run(data.get(parking_lot_fields.QUESTION), settled):
            continue
        escape = r"\b" + re.escape(NOT_SETTLED + SPACE + short_id(doc_id)) + r"\b:"
        context = json_fields.text(data, parking_lot_fields.CONTEXT)
        if context and re.search(escape, context, re.IGNORECASE):
            continue
        return doc_id, row.get(parking_lot_fields.ANSWER)
    return None


def made_work_items(transcript_path: str | None, page: Page) -> list[str]:
    if not transcript_path:
        return []
    try:
        cadence = page.cadence()
        path = cadence.work_product_path(transcript_path)
        repos = cadence.declaration_view(path).get(declaration_fields.REPOS) or {}
        if not repos:
            return []
        edit_times = cadence.session_file_edit_times(transcript_path)
        changes = cadence.declaration_changes(path)
        return [
            entry[declaration_fields.ITEM].strip()
            for repo, entries in repos.items()
            for entry in entries
            if page.made_work_item(
                entry.get(declaration_fields.NAMED),
                edit_times,
                cadence.item_first_seen(repo, entry[declaration_fields.ITEM].strip(), changes),
            )
        ]
    except Exception as hook_error:
        page.record(hook_error)
        return []


def quoted_item(data: dict[str, Any], items: Iterable[str]) -> str | None:
    question = json_fields.text(data, parking_lot_fields.QUESTION)
    asked = padded(question.lower().split() if question else [])
    for item in items:
        words = item.lower().split()
        size = min(MADE_WORK_WORDS, len(words))
        if any(padded(words[at : at + size]) in asked for at in range(len(words) - size + INCLUSIVE_END)):
            return item
    return None


def question_problem(
    op: str,
    doc_id: str | None,
    data: dict[str, Any] | None,
    field: str | None,
    new_str: str | None = None,
    answered: AnsweredRows | None = None,
    made_work: Iterable[str] = (),
) -> messages.Text | None:
    if op == claude_code_protocol.ARTIFACT_DELETE:
        return messages.text(DELETED_QUESTION)
    if op == claude_code_protocol.STR_REPLACE:
        return question_edit_problem(field, new_str)
    if data is None:
        return messages.text(UNREADABLE_QUESTION)
    touched = [name for name in ANSWER_FIELDS if name in data]
    if touched:
        return messages.text(ANSWER_WRITTEN, fields=OR_JOIN.join(touched))
    committing = asks_about_committing(data)
    if committing is not None:
        return committing
    if asks_to_run_a_gate(data):
        return messages.text(GATE_QUESTION_PROBLEM)
    offered = offers_a_defect(data)
    if offered is not None:
        return offered
    if op == claude_code_protocol.ARTIFACT_SET:
        return new_question_problem(doc_id, data, answered, made_work)
    return question_status_problem(data)


def question_edit_problem(field: str | None, new_str: object) -> messages.Text | None:
    if field in (*ANSWER_FIELDS, parking_lot_fields.STATUS):
        return messages.text(EDITED_IN_PLACE, field=field)
    if field not in QUESTION_ASK_FIELDS or not isinstance(new_str, str):
        return None
    found = landing_word_in(new_str)
    if found is not None:
        return committing_problem(*found, str(field))
    phrase = question_authority.defect_wording(new_str)
    if phrase is not None:
        return defect_wording_problem(phrase, str(field))
    return messages.text(GATE_QUESTION_PROBLEM) if RE_GATE_RUN_ASK.search(new_str) else None


def new_question_problem(
    doc_id: str | None, data: dict[str, Any], answered: AnsweredRows | None, made_work: Iterable[str]
) -> messages.Text | None:
    if not matches(RE_QUESTION_ID, doc_id):
        return messages.text(BAD_QUESTION_ID, id=doc_id)
    missing = [name for name in QUESTION_TEXT_FIELDS if not text(data.get(name))]
    options = data.get(OPTIONS)
    if not isinstance(options, list) or not options or not all(text(option) for option in options):
        missing.append(OPTIONS)
    if missing:
        return messages.text(MISSING_QUESTION_FIELDS, fields=LIST_JOIN.join(missing))
    no_authority = authority_problem(data)
    if no_authority is not None:
        return no_authority
    if not matches(RE_INSTANT, data.get(ASKEDAT)):
        return messages.text(UNMEASURED_ASKED_AT, value=data.get(ASKEDAT))
    if data.get(parking_lot_fields.STATUS) != parking_lot_fields.OPEN:
        return messages.text(NEW_STATUS, status=data.get(parking_lot_fields.STATUS))
    repeat = answered_repeat(data, answered)
    if repeat:
        doc_id, answer = repeat
        return messages.text(
            ALREADY_ANSWERED,
            doc_id=doc_id,
            answer=answer,
            not_settled=messages.text(NOT_SETTLED),
            short=short_id(doc_id),
        )
    made = quoted_item(data, made_work)
    return messages.text(MADE_WORK_QUESTION_PROBLEM, item=made[:MADE_WORK_ITEM_WIDTH]) if made else None


def question_status_problem(data: dict[str, Any]) -> messages.Text | None:
    status = data.get(parking_lot_fields.STATUS)
    if status is not None and status != parking_lot_fields.WITHDRAWN:
        return messages.text(AGENT_STATUS, statuses=LIST_JOIN.join(QUESTION_STATUSES), status=status)
    if status == parking_lot_fields.WITHDRAWN and not text(data.get(parking_lot_fields.WITHDRAWN_REASON)):
        return messages.text(NO_WITHDRAWN_REASON)
    return None


def reply_problem(data: dict[str, Any]) -> messages.Text | None:
    if not text(data.get(REPLY)):
        return messages.text(NO_REPLY)
    if not matches(RE_INSTANT, data.get(REPLIEDAT)):
        return messages.text(UNMEASURED_REPLIED_AT, value=data.get(REPLIEDAT))
    if data.get(parking_lot_fields.STATUS) != parking_lot_fields.REPLIED:
        return messages.text(REPLY_STATUS, status=data.get(parking_lot_fields.STATUS))
    return None


def ask_problem(op: str, doc_id: str | None, data: dict[str, Any] | None, field: str | None) -> messages.Text | None:
    if op == claude_code_protocol.ARTIFACT_DELETE:
        return messages.text(DELETED_ASK)
    if op == claude_code_protocol.STR_REPLACE:
        return None if field == REPLY else messages.text(ASK_FIELD_EDIT, field=field)
    if data is None:
        return messages.text(UNREADABLE_ASK)
    if op == claude_code_protocol.ARTIFACT_SET:
        return chat_ask_problem(doc_id, data)
    touched = [name for name in data if name not in ASK_REPLY_FIELDS]
    if touched:
        return messages.text(ASK_FIELDS_TOUCHED, fields=LIST_JOIN.join(touched))
    return reply_problem(data)


def chat_ask_problem(doc_id: str | None, data: dict[str, Any]) -> messages.Text | None:
    if not matches(RE_CHAT_ASK_ID, doc_id):
        return messages.text(BAD_CHAT_ASK_ID, id=doc_id)
    if data.get(SOURCE) != CHAT_SOURCE or not text(data.get(parking_lot_fields.QUESTION)):
        return messages.text(CHAT_ASK_SHAPE)
    if not matches(RE_INSTANT, data.get(ASKEDAT)):
        return messages.text(CHAT_ASK_TIME, value=data.get(ASKEDAT))
    if READ_AT in data:
        return messages.text(READ_AT_WRITTEN)
    return reply_problem(data)


def log_problem(op: object, doc_id: str | None, data: dict[str, Any] | None) -> messages.Text | None:
    if op == claude_code_protocol.ARTIFACT_DELETE:
        return messages.text(DELETED_LOG)
    if op != claude_code_protocol.ARTIFACT_SET:
        return None
    if data is None:
        return messages.text(UNREADABLE_LOG)
    if not matches(RE_LOG_ID, doc_id):
        return messages.text(BAD_LOG_ID, id=doc_id)
    missing = [name for name in LOG_TEXT_FIELDS if not text(data.get(name))]
    if missing:
        return messages.text(MISSING_LOG_FIELDS, fields=LIST_JOIN.join(missing))
    if not matches(RE_INSTANT, data.get(LOG_AT)):
        return messages.text(UNMEASURED_LOG_AT, value=data.get(LOG_AT))
    return None


def commit_problem(op: object, doc_id: object, entry: dict[str, Any], page: Page) -> messages.Text | None:
    if op == claude_code_protocol.ARTIFACT_DELETE:
        return None
    data = entry.get(claude_code_protocol.DOCUMENT_DATA)
    written = [read_json_file(path, page.files) for path in page.written_messages(str(doc_id))]
    if not isinstance(data, dict) or data not in written:
        return messages.text(NOT_WRITTEN_MESSAGE, key=doc_id)
    return None


def session_problem(op: object, doc_id: object, data: dict[str, Any] | None) -> messages.Text | None:
    if op != claude_code_protocol.ARTIFACT_SET or doc_id != GOAL_DOC:
        return None
    given = data or {}
    missing = [name for name in SESSION_TEXT_FIELDS if not text(given.get(name))]
    if missing:
        return messages.text(MISSING_GOAL_FIELDS, fields=LIST_JOIN.join(missing))
    if not matches(RE_INSTANT, given.get(SET_AT)):
        return messages.text(UNMEASURED_SET_AT, value=given.get(SET_AT))
    return None


def entry_problem(
    entry: dict[str, Any],
    page: Page,
    answered: AnsweredRows | None = None,
    made_work: Iterable[str] = (),
) -> messages.Text | None:
    op, collection, doc_id = (
        entry.get(claude_code_protocol.WRITE_OP),
        entry.get(claude_code_protocol.COLLECTION),
        entry.get(claude_code_protocol.DOC_ID),
    )
    if entry.get(claude_code_protocol.FILE_PATH):
        return messages.text(FILE_PATH_WRITE)
    if collection not in PAGE_COLLECTIONS:
        return messages.text(UNREAD_COLLECTION, collections=LIST_JOIN.join(PAGE_COLLECTIONS), collection=collection)
    edited = op in (claude_code_protocol.ARTIFACT_DELETE, claude_code_protocol.STR_REPLACE)
    if collection == parking_lot_fields.QUESTIONS:
        data = None if edited else document(entry)
        return question_problem(
            str(op),
            doc_id,
            data,
            entry.get(claude_code_protocol.ARTIFACT_FIELD),
            entry.get(claude_code_protocol.NEW_STR),
            answered,
            made_work,
        )
    if collection == ASKS:
        return ask_problem(
            str(op), doc_id, None if edited else document(entry), entry.get(claude_code_protocol.ARTIFACT_FIELD)
        )
    if collection == LOG:
        return log_problem(op, doc_id, None if op == claude_code_protocol.ARTIFACT_DELETE else document(entry))
    if collection == parking_lot_fields.COMMITS:
        return commit_problem(op, doc_id, entry, page)
    return session_problem(op, doc_id, None if op == claude_code_protocol.ARTIFACT_DELETE else document(entry))


def write_entries(tool_input: dict[str, Any]) -> list[dict[str, Any]]:
    action = tool_input.get(claude_code_protocol.ACTION)
    if action == claude_code_protocol.ARTIFACT_BATCH:
        writes = tool_input.get(claude_code_protocol.WRITES)
        return [write for write in writes if isinstance(write, dict)] if isinstance(writes, list) else []
    entry = {
        claude_code_protocol.WRITE_OP: action,
        **{
            name: tool_input.get(name)
            for name in (
                claude_code_protocol.COLLECTION,
                claude_code_protocol.DOC_ID,
                claude_code_protocol.DOCUMENT_DATA,
                claude_code_protocol.FILE_PATH,
                claude_code_protocol.ARTIFACT_FIELD,
                claude_code_protocol.NEW_STR,
            )
        },
    }
    return [entry]


def rendered_template(content: str, template: str) -> bool:
    pattern = "".join(
        re.escape(part) if index % SEGMENT_KINDS == TEXT_SEGMENT else FILLS[part]
        for index, part in enumerate(RE_PLACEHOLDER.split(template.replace(CRLF, text_lines.LINE_END)))
    )
    return re.fullmatch(pattern, content.replace(CRLF, text_lines.LINE_END)) is not None


def read_page_text(path: str, files: PageFiles) -> str:
    return files.read_bytes(path).decode(text_lines.UTF8)


def publish_problem(tool_input: dict[str, Any], pages: set[str], page: Page) -> messages.Text | None:
    action = tool_input.get(claude_code_protocol.ACTION) or claude_code_protocol.PUBLISH_ACTION
    path = tool_input.get(claude_code_protocol.FILE_PATH)
    is_page_file = isinstance(path, str) and os.path.basename(path) == parking_lot_fields.PAGE_FILE
    if page_key(url_of(tool_input)) not in pages and not is_page_file:
        return None
    if action == claude_code_protocol.ARTIFACT_DELETE:
        return messages.text(DELETED_PAGE)
    if action != claude_code_protocol.PUBLISH_ACTION:
        return None
    if tool_input.get(claude_code_protocol.ARTIFACT_ASSET):
        return messages.text(PAGE_ASSETS)
    render = messages.text(RENDER_ACTION, script=RENDER_SCRIPT)
    changed = messages.text(CHANGED_PAGE, template=TEMPLATE_NAME, render=render)
    if not isinstance(path, str):
        return messages.text(NO_PAGE_FILE, render=render)
    try:
        content = read_page_text(path, page.files)
    except OSError, ValueError:
        return messages.text(UNREADABLE_PAGE, path=path, render=render)
    try:
        template = read_page_text(page.template, page.files)
    except OSError, ValueError:
        return changed
    return None if rendered_template(content, template) else changed


def state_file_problem(tool_input: dict[str, Any], parking_root: str) -> messages.Text | None:
    named = json_fields.text(tool_input, claude_code_protocol.FILE_PATH)
    if not named:
        return None
    path = os.path.normcase(named)
    lots = os.path.normcase(parking_root)
    if os.path.basename(path) == parking_lot_fields.STATE_FILE and path.startswith(lots + os.sep):
        return messages.text(STATE_FILE_EDIT)
    return None


def evaluate(
    tool_name: object,
    tool_input: object,
    session_id: str | None = None,
    transcript_path: str | None = None,
    *,
    page: Page | Adapters,
) -> tuple[str, messages.Text | None]:
    form = artifact_db_calls.artifact_form(tool_name, tool_input)
    if form is not None:
        tool_name, tool_input = form
    if not isinstance(tool_input, dict):
        return DEFER, None
    page = built(page, process_page)
    clock = hook_timings.Clock()
    try:
        problem = first_problem(tool_name, tool_input, session_id, transcript_path, page, clock)
    finally:
        page.timings(TIMING_HOOK, clock, [(TOOL_FIELD, tool_name)])
    return (DENY, messages.text(REASON, problem=problem)) if problem else (DEFER, None)


def first_problem(
    tool_name: object,
    tool_input: dict[str, Any],
    session_id: str | None,
    transcript_path: str | None,
    page: Page,
    clock: hook_timings.Clock,
) -> messages.Text | None:
    if tool_name in FILE_TOOLS:
        with clock.span(STATE_FILE_SPAN):
            return state_file_problem(tool_input, page.parking_root)
    if tool_name == claude_code_protocol.ARTIFACT:
        with clock.span(PUBLISH_SPAN):
            return publish_problem(tool_input, parking_pages(page), page)
    if (
        tool_name != claude_code_protocol.ARTIFACT_DATA
        or tool_input.get(claude_code_protocol.ACTION) not in WRITE_ACTIONS
    ):
        return None
    with clock.span(MASTER_TURN_SPAN):
        problem = master_turn_problem(tool_input, transcript_path, page)
    if problem:
        return problem
    with clock.span(REFUSED_RESEND_SPAN):
        problem = refused_resend_problem(tool_input, transcript_path, page)
    return problem or page_write_problem(tool_input, session_id, transcript_path, page, clock)


def write_key(tool_input: dict[str, Any]) -> str | None:
    if tool_input.get(claude_code_protocol.ACTION) not in WRITE_KEY_ACTIONS or not tool_input.get(
        claude_code_protocol.DOC_ID
    ):
        return None
    return KEY_SEPARATOR.join(
        str(tool_input.get(name))
        for name in (claude_code_protocol.ARTIFACT_URL, claude_code_protocol.COLLECTION, claude_code_protocol.DOC_ID)
    )


def write_fingerprint(tool_input: dict[str, Any]) -> str:
    return (
        str(tool_input.get(claude_code_protocol.ACTION))
        + KEY_SEPARATOR
        + json.dumps(tool_input.get(claude_code_protocol.DOCUMENT_DATA), sort_keys=True)
    )


def artifact_data_call(part: dict[str, Any]) -> dict[str, Any] | None:
    part = artifact_db_calls.translated_part(part)
    tool_input = part.get(claude_code_protocol.TOOL_INPUT_FIELD)
    if (
        part.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_USE
        and part.get(claude_code_protocol.TOOL_NAME_FIELD) == claude_code_protocol.ARTIFACT_DATA
        and isinstance(tool_input, dict)
    ):
        return tool_input
    return None


def fold_write_part(state: dict[str, Any], part: dict[str, Any]) -> None:
    tool_input = artifact_data_call(part)
    if tool_input is not None:
        key = write_key(tool_input)
        if key is not None and isinstance(part.get(claude_code_protocol.BLOCK_ID), str):
            state[PENDING][part[claude_code_protocol.BLOCK_ID]] = [key, write_fingerprint(tool_input)]
        return
    if (
        part.get(claude_code_protocol.TYPE) != claude_code_protocol.TOOL_RESULT
        or part.get(claude_code_protocol.TOOL_USE_ID) not in state[PENDING]
    ):
        return
    key, fingerprint = state[PENDING].pop(part[claude_code_protocol.TOOL_USE_ID])
    if not part.get(claude_code_protocol.IS_ERROR):
        state[LANDED][key] = fingerprint


def fresh_landed_state() -> dict[str, Any]:
    return {PENDING: {}, LANDED: {}}


def landed_step(state: dict[str, Any], record: Record) -> dict[str, Any]:
    for part in tool_blocks(record):
        fold_write_part(state, part)
    return state


def landed_write_fingerprints(transcript_path: str, page: Page) -> dict[str, str]:
    if not page.files.is_file(transcript_path):
        return {}
    state = page.fold(transcript_path, LANDED_KIND, WRITE_RESULT_NEEDLES, fresh_landed_state, landed_step)
    return dict(state[LANDED])


def unchanged_write_problem(tool_input: dict[str, Any], landed: Mapping[str, str]) -> messages.Text | None:
    key = write_key(tool_input)
    if key is None or landed.get(key) != write_fingerprint(tool_input):
        return None
    return messages.text(
        UNCHANGED_WRITE_PROBLEM,
        action=tool_input.get(claude_code_protocol.ACTION),
        collection=tool_input.get(claude_code_protocol.COLLECTION),
        doc_id=tool_input.get(claude_code_protocol.DOC_ID),
    )


def master_turn_problem(
    tool_input: dict[str, Any], transcript_path: str | None, page: Page | Adapters
) -> messages.Text | None:
    if tool_input.get(claude_code_protocol.ACTION) not in WRITE_ACTIONS:
        return None
    page = built(page, process_page)
    if not master_session.runs_as(master_session.MASTER_SESSION_VARIABLE, page.environ):
        return None
    return messages.text(MASTER_TURN_PROBLEM) if page.holds_writes(transcript_path) else None


def document_keys(tool_input: dict[str, Any]) -> list[str]:
    url = page_key(tool_input.get(claude_code_protocol.ARTIFACT_URL))
    if url is None:
        return []
    return [
        KEY_SEPARATOR.join(
            (url, str(entry.get(claude_code_protocol.COLLECTION)), str(entry.get(claude_code_protocol.DOC_ID)))
        )
        for entry in write_entries(tool_input)
        if entry.get(claude_code_protocol.COLLECTION) and entry.get(claude_code_protocol.DOC_ID)
    ]


def collection_keys(tool_input: dict[str, Any]) -> list[str]:
    url = page_key(tool_input.get(claude_code_protocol.ARTIFACT_URL))
    if url is None:
        return []
    return [KEY_SEPARATOR.join((url, str(tool_input.get(claude_code_protocol.COLLECTION))))]


def pending_artifact_call(tool_input: dict[str, Any]) -> list[Any] | None:
    action = tool_input.get(claude_code_protocol.ACTION)
    if action in WRITE_ACTIONS:
        return [WRITE_KIND, document_keys(tool_input)]
    if action in READ_ACTIONS and tool_input.get(claude_code_protocol.COLLECTION):
        return [READ_KIND, collection_keys(tool_input)]
    return None


def cleared_documents(refused: list[str], kind: str, keys: list[str]) -> set[str]:
    if kind == WRITE_KIND:
        return set(keys)
    return {key for key in refused if plain_words.before_last(key, KEY_SEPARATOR) in keys}


def fold_refusal_part(state: dict[str, Any], part: dict[str, Any]) -> None:
    tool_input = artifact_data_call(part)
    if tool_input is not None:
        pending = pending_artifact_call(tool_input)
        if pending is not None and isinstance(part.get(claude_code_protocol.BLOCK_ID), str):
            state[PENDING][part[claude_code_protocol.BLOCK_ID]] = pending
        return
    if (
        part.get(claude_code_protocol.TYPE) != claude_code_protocol.TOOL_RESULT
        or part.get(claude_code_protocol.TOOL_USE_ID) not in state[PENDING]
    ):
        return
    kind, keys = state[PENDING].pop(part[claude_code_protocol.TOOL_USE_ID])
    said = result_text(part)
    if kind == WRITE_KIND and said is not None and DONT_ASK_MARKER in said:
        state[REFUSED_STATE] = sorted(set(state[REFUSED_STATE]) | set(keys))
    elif not part.get(claude_code_protocol.IS_ERROR):
        state[REFUSED_STATE] = sorted(set(state[REFUSED_STATE]) - cleared_documents(state[REFUSED_STATE], kind, keys))


def fresh_refused_state() -> dict[str, Any]:
    return {PENDING: {}, REFUSED_STATE: []}


def refusal_step(state: dict[str, Any], record: Record) -> dict[str, Any]:
    for part in tool_blocks(record):
        fold_refusal_part(state, part)
    return state


def refused_documents(transcript_path: str, page: Page) -> set[str]:
    if not page.files.is_file(transcript_path):
        return set()
    state = page.fold(transcript_path, REFUSED_KIND, WRITE_RESULT_NEEDLES, fresh_refused_state, refusal_step)
    return set(state[REFUSED_STATE])


def refused_resend_problem(tool_input: dict[str, Any], transcript_path: str | None, page: Page) -> messages.Text | None:
    if not transcript_path:
        return None
    known = refused_documents(transcript_path, page)
    hit = next((key for key in document_keys(tool_input) if key in known), None)
    if hit is None:
        return None
    _, collection, doc_id = hit.split(KEY_SEPARATOR)
    return messages.text(REFUSED_RESEND_PROBLEM, document=DOCUMENT_NAME.format(collection, doc_id))


def page_write_problem(
    tool_input: dict[str, Any],
    session_id: str | None,
    transcript_path: str | None,
    page: Page,
    clock: hook_timings.Clock,
) -> messages.Text | None:
    url = url_of(tool_input)
    if url is None or page_key(url) not in parking_pages(page):
        return None
    with clock.span(FOREIGN_PAGE_SPAN):
        problem = foreign_page_problem(url, session_id, page) if session_id else None
    if problem:
        return problem
    if transcript_path:
        with clock.span(LANDED_WRITES_SPAN):
            problem = unchanged_write_problem(tool_input, landed_write_fingerprints(transcript_path, page))
        if problem:
            return problem
    entries = write_entries(tool_input)
    asks = any(
        entry.get(claude_code_protocol.COLLECTION) == parking_lot_fields.QUESTIONS
        and entry.get(claude_code_protocol.WRITE_OP) == claude_code_protocol.ARTIFACT_SET
        for entry in entries
    )
    with clock.span(ANSWERED_SPAN):
        answered = (
            answered_rows(transcript_path, page) + withdrawn_rows(transcript_path, page)
            if asks and transcript_path
            else []
        )
    with clock.span(MADE_WORK_SPAN):
        made_work = made_work_items(transcript_path, page) if asks else []
    with clock.span(ENTRIES_SPAN):
        return next(
            (found for found in (entry_problem(entry, page, answered, made_work) for entry in entries) if found), None
        )


def tool_blocks(record: object) -> list[dict[str, Any]]:
    message = json_fields.mapping(record, claude_code_protocol.MESSAGE)
    content = message.get(claude_code_protocol.CONTENT)
    return [block for block in content if isinstance(block, dict)] if isinstance(content, list) else []


def result_text(block: dict[str, Any]) -> str | None:
    content = block.get(claude_code_protocol.CONTENT)
    if isinstance(content, list):
        return text_lines.LINE_END.join(
            text for part in content if (text := json_fields.text(part, claude_code_protocol.TEXT)) is not None
        )
    return content if isinstance(content, str) else None


def page_answers(transcript_path: str | None, page: Page | Adapters) -> list[tuple[str, Any]]:
    answers = []
    for _, data in answered_rows(transcript_path, page):
        entry = (data[parking_lot_fields.ANSWERED_AT], data[parking_lot_fields.ANSWER])
        if entry not in answers:
            answers.append(entry)
    return answers


def page_questions(transcript_path: str | None, page: Page | Adapters) -> list[dict[str, Any]]:
    questions = {}
    for doc_id, data in answered_rows(transcript_path, page):
        questions[doc_id] = {
            parking_lot_fields.ROW_ID: doc_id,
            parking_lot_fields.QUESTION: json_fields.text(data, parking_lot_fields.QUESTION),
            parking_lot_fields.ANSWERED_AT: data[parking_lot_fields.ANSWERED_AT],
            parking_lot_fields.ANSWER: data[parking_lot_fields.ANSWER],
            OPTIONS: [option for option in data.get(OPTIONS) or [] if isinstance(option, str)],
        }
    return list(questions.values())


def logged_answered_state(session: str, page: Page) -> dict[str, Any]:
    state = fresh_answered_state()
    for record in page.logged_calls(session):
        given = record.get(claude_code_protocol.TOOL_INPUT_FIELD)
        tool_input: dict[str, Any] = given if isinstance(given, dict) else {}
        state[WRITTEN] += sorted(
            str(doc_id)
            for doc_id in answers_written(state, record.get(claude_code_protocol.TOOL_NAME_FIELD), tool_input)
        )
        if not record.get(artifact_call_log.IS_ERROR):
            fields = {name: tool_input.get(name) for name in CALL_FIELDS}
            body = artifact_db_calls.result_text(record.get(artifact_call_log.RESPONSE))
            fold_answered_result(state, record.get(claude_code_protocol.TOOL_NAME_FIELD), fields, body)
    return state


def answered_rows(transcript_path: str | None, page: Page | Adapters) -> list[tuple[str, dict[str, Any]]]:
    if not transcript_path:
        return []
    page = built(page, process_page)
    session = page.session_of(transcript_path)
    if session and page.log_complete(session):
        state = logged_answered_state(session, page)
    else:
        state = page.line_fold(
            transcript_path, ANSWERED_ROWS_KIND, ANSWERED_NEEDLES, fresh_answered_state, fold_answered_line
        )
    written, own = set(state[WRITTEN]), set(state[OWN_PAGES])
    recorded = page_key(own_page(session, page))
    if recorded is not None:
        own.add(recorded)
    return [(doc_id, data) for key, doc_id, data in state[ROWS] if key in own and doc_id not in written]


def fresh_answered_state() -> dict[str, Any]:
    return {CALLS: {}, WRITTEN: [], OWN_PAGES: [], ROWS: []}


def fold_answered_line(state: dict[str, Any], line: bytes, _offset: int) -> dict[str, Any]:
    calls = state[CALLS]
    if not any(found in line for found in ARTIFACT_NEEDLES) and not any(key.encode() in line for key in calls):
        return state
    try:
        record = json.loads(line)
    except ValueError:
        return state
    for block in map(artifact_db_calls.translated_part, tool_blocks(record)):
        if block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_USE and block.get(
            claude_code_protocol.TOOL_NAME_FIELD
        ) in (claude_code_protocol.ARTIFACT, claude_code_protocol.ARTIFACT_DATA):
            tool_input = json_fields.mapping(block, claude_code_protocol.TOOL_INPUT_FIELD)
            state[WRITTEN] += sorted(
                str(doc_id)
                for doc_id in answers_written(state, block.get(claude_code_protocol.TOOL_NAME_FIELD), tool_input)
            )
            calls[str(block.get(claude_code_protocol.BLOCK_ID))] = [
                block.get(claude_code_protocol.TOOL_NAME_FIELD),
                {name: tool_input.get(name) for name in CALL_FIELDS},
            ]
        elif (
            block.get(claude_code_protocol.TYPE) == claude_code_protocol.TOOL_RESULT
            and str(block.get(claude_code_protocol.TOOL_USE_ID)) in calls
        ):
            name, tool_input = calls.pop(str(block.get(claude_code_protocol.TOOL_USE_ID)))
            if not block.get(claude_code_protocol.IS_ERROR):
                fold_answered_result(state, name, tool_input, result_text(block))
    return state


def fold_answered_result(state: dict[str, Any], name: object, tool_input: dict[str, Any], body: str | None) -> None:
    if body is None:
        return
    path = json_fields.text(tool_input, claude_code_protocol.FILE_PATH)
    if (
        name == claude_code_protocol.ARTIFACT
        and path is not None
        and os.path.basename(path) == parking_lot_fields.PAGE_FILE
    ):
        urls = [*RE_ARTIFACT_URL.findall(body), tool_input.get(claude_code_protocol.ARTIFACT_URL)]
        found = {key for key in (page_key(url) for url in urls) if key is not None}
        state[OWN_PAGES] = sorted(set(state[OWN_PAGES]) | found)
        return
    if (
        name != claude_code_protocol.ARTIFACT_DATA
        or tool_input.get(claude_code_protocol.ACTION) not in READ_ACTIONS
        or tool_input.get(claude_code_protocol.COLLECTION) != parking_lot_fields.QUESTIONS
    ):
        return
    key = page_key(tool_input.get(claude_code_protocol.ARTIFACT_URL))
    if key is None:
        return
    held = {answer_version(*row) for row in state[ROWS]}
    for doc_id, data in answered_store_rows(body, tool_input.get(claude_code_protocol.DOC_ID)):
        if answer_version(key, doc_id, data) not in held:
            held.add(answer_version(key, doc_id, data))
            state[ROWS].append([key, doc_id, data])


def answer_version(key: str, doc_id: str, data: dict[str, Any]) -> tuple[str, str, object, str]:
    return (
        key,
        doc_id,
        data.get(parking_lot_fields.ANSWERED_AT),
        json.dumps(data.get(parking_lot_fields.ANSWER), sort_keys=True),
    )


def withdrawn_rows(transcript_path: str | None, page: Page) -> list[tuple[str, dict[str, Any]]]:
    if not transcript_path:
        return []
    state = page.fold(transcript_path, WITHDRAWN_ROWS_KIND, ARTIFACT_NEEDLES, fresh_withdrawn_state, withdrawn_step)
    parked: dict[str, dict[str, Any]] = state[PARKED]
    reasons: dict[str, str] = state[REASONS]
    return [
        (doc_id, {**parked[doc_id], parking_lot_fields.ANSWER: reason})
        for doc_id, reason in reasons.items()
        if doc_id in parked
    ]


def fresh_withdrawn_state() -> dict[str, Any]:
    return {PARKED: {}, REASONS: {}}


def withdrawn_step(state: dict[str, Any], record: Record) -> dict[str, Any]:
    for doc_id, data, op in question_writes(record):
        if op == claude_code_protocol.ARTIFACT_SET and text(data.get(parking_lot_fields.QUESTION)):
            state[PARKED][doc_id] = data
        if data.get(parking_lot_fields.STATUS) == parking_lot_fields.WITHDRAWN and text(
            data.get(parking_lot_fields.WITHDRAWN_REASON)
        ):
            state[REASONS][doc_id] = str(data[parking_lot_fields.WITHDRAWN_REASON])
    return state


def question_writes(record: dict[str, Any]) -> Iterator[tuple[str, dict[str, Any], object]]:
    for block in tool_blocks(record):
        tool_input = artifact_data_call(block)
        if tool_input is None:
            continue
        for entry in write_entries(tool_input):
            data = entry.get(claude_code_protocol.DOCUMENT_DATA)
            doc_id = json_fields.text(entry, claude_code_protocol.DOC_ID)
            if (
                entry.get(claude_code_protocol.COLLECTION) == parking_lot_fields.QUESTIONS
                and isinstance(data, dict)
                and doc_id
            ):
                yield doc_id, data, entry.get(claude_code_protocol.WRITE_OP)


def answered_by_write(name: object, tool_input: dict[str, Any]) -> set[Any]:
    if name != claude_code_protocol.ARTIFACT_DATA or tool_input.get(claude_code_protocol.ACTION) not in WRITE_ACTIONS:
        return set()
    answered = set()
    for entry in write_entries(tool_input):
        if entry.get(claude_code_protocol.COLLECTION) != parking_lot_fields.QUESTIONS:
            continue
        data = entry.get(claude_code_protocol.DOCUMENT_DATA)
        if entry.get(claude_code_protocol.WRITE_OP) == claude_code_protocol.STR_REPLACE:
            answering = entry.get(claude_code_protocol.ARTIFACT_FIELD) in (*ANSWER_FIELDS, parking_lot_fields.STATUS)
        else:
            answering = bool(
                entry.get(claude_code_protocol.FILE_PATH)
                or not isinstance(data, dict)
                or any(field in data for field in ANSWER_FIELDS)
            )
        if answering:
            answered.add(entry.get(claude_code_protocol.DOC_ID))
    return answered


def answers_written(state: dict[str, Any], name: object, tool_input: dict[str, Any]) -> set[Any]:
    return answered_by_write(name, tool_input) - restated_answers(state[ROWS], name, tool_input)


def restated_answers(rows: list[list[Any]], name: object, tool_input: dict[str, Any]) -> set[Any]:
    if name != claude_code_protocol.ARTIFACT_DATA:
        return set()
    page = page_key(tool_input.get(claude_code_protocol.ARTIFACT_URL))
    read = {
        (str(doc_id), json.dumps(data.get(parking_lot_fields.ANSWER), sort_keys=True))
        for key, doc_id, data in rows
        if key == page
    }
    restated = set()
    for entry in write_entries(tool_input):
        data = entry.get(claude_code_protocol.DOCUMENT_DATA)
        if (
            entry.get(claude_code_protocol.COLLECTION) == parking_lot_fields.QUESTIONS
            and entry.get(claude_code_protocol.WRITE_OP) != claude_code_protocol.STR_REPLACE
            and not entry.get(claude_code_protocol.FILE_PATH)
            and isinstance(data, dict)
            and parking_lot_fields.ANSWER in data
            and (
                str(entry.get(claude_code_protocol.DOC_ID)),
                json.dumps(data.get(parking_lot_fields.ANSWER), sort_keys=True),
            )
            in read
        ):
            restated.add(entry.get(claude_code_protocol.DOC_ID))
    return restated


def answered_store_rows(body: str, doc_id: object) -> list[tuple[str, dict[str, Any]]]:
    return [
        (found, data)
        for found, data in artifact_db_calls.documents(body, doc_id).items()
        if data.get(parking_lot_fields.STATUS) == parking_lot_fields.ANSWERED
        and text(data.get(parking_lot_fields.ANSWER))
        and text(data.get(parking_lot_fields.ANSWERED_AT))
    ]


def process_page(adapters: Adapters) -> Page:
    from harness.hooks import transcript_fold, transcript_index, turn_origin
    from harness.shared import claude_temp, harness_root, session_home

    def fold(path: str, kind: str, needles: Sequence[bytes], initial: Callable[[], Any], step: Step) -> Any:
        return transcript_fold.fold(path, kind, tuple(needles), initial, step, folds=adapters)

    def line_fold(path: str, kind: str, needles: Sequence[bytes], initial: Callable[[], Any], step: LineStep) -> Any:
        groups = transcript_index.as_groups(tuple(needles))
        return transcript_fold.fold_lines(path, kind, initial, step, folds=adapters, groups=groups)

    def written_messages(key: str) -> list[str]:
        from harness.hooks import parking_lot_commits

        return parking_lot_commits.written_messages(key, commits=adapters)

    def cadence() -> CadenceReads:
        from harness.hooks import gate_cadence_check

        return cast(CadenceReads, gate_cadence_check.bound_view(gate_cadence_check, adapters))

    def made_work_item(item: Any, edit_times: Mapping[str, float | None], since: float | None) -> bool:
        from harness.hooks import work_product_closure

        return work_product_closure.made_work_item(item, edit_times, since)

    def session_dir(session_id: str) -> str:
        return next(iter(session_home.parking_dirs(session_id, adapters=adapters)))

    return Page(
        files=adapters.files,
        parking_dirs=functools.partial(session_home.all_parking_dirs, adapters=adapters),
        session_dir=session_dir,
        parking_root=session_home.parking_root(claude_temp.account_root_of(adapters)),
        template=os.path.join(harness_root.skill_folder(session_home.PARKING_LOT_NAME), *TEMPLATE_PARTS),
        written_messages=written_messages,
        cadence=cadence,
        made_work_item=made_work_item,
        environ=adapters.environ,
        holds_writes=functools.partial(turn_origin.holds_writes, turns=adapters),
        fold=fold,
        line_fold=line_fold,
        log_complete=functools.partial(artifact_call_log.is_complete, log=adapters),
        logged_calls=functools.partial(artifact_call_log.calls, log=adapters),
        session_of=artifact_call_log.session_of,
        record=adapters.record,
        timings=lambda hook, clock, fields: hook_timings.write(
            hook,
            clock,
            fields,
            root=claude_temp.account_root_of(adapters),
            files=adapters.files,
            record=adapters.record,
        ),
    )
