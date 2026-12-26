import datetime
import re
from collections.abc import Mapping
from typing import Any

from harness.hooks import parking_lot_fields
from harness.shared import (
    artifact_db_calls,
    claude_code_protocol,
    deferred_pattern,
    json_fields,
    plain_words,
    stop_tokens,
)
from harness.shared.plain_words import phrase_alternation

FIRST_WORD = 0
INCLUSIVE_END = 1
WHERE_CLAUSES = 2
CLAUSE_PARTS = 3

FULL_AT = "full_at"
STATUSES = "statuses"
CALLS = "calls"
COVERS_ALL = "covers_all"
FULL_PAGE_LIMIT = 1000
RE_FENCE = deferred_pattern.deferred(
    lambda: re.compile(
        r"^\s*" + re.escape(plain_words.FENCE) + r".*?^\s*" + re.escape(plain_words.FENCE),
        re.MULTILINE | re.DOTALL | re.IGNORECASE,
    )
)
SHORT_ID = parking_lot_fields.QUESTION_LETTER + r"\d+"
RE_PARKED_SHORT_ID = deferred_pattern.deferred(lambda: re.compile("^" + SHORT_ID + "$"))
RE_SHORT_ID_MENTION = deferred_pattern.deferred(lambda: re.compile(r"\b(" + SHORT_ID + r")\b"))
RE_URL = deferred_pattern.deferred(lambda: re.compile(r"https?://\S+"))
QUOTED_SPAN_MIN = 6


def quoted_span(open_mark: str, close_mark: str) -> str:
    return (
        re.escape(open_mark)
        + "([^"
        + re.escape(close_mark)
        + r"\n]{"
        + str(QUOTED_SPAN_MIN)
        + ",})"
        + re.escape(close_mark)
    )


RE_QUOTED_SPAN = deferred_pattern.deferred(
    lambda: re.compile(
        quoted_span(plain_words.DOUBLE_QUOTE, plain_words.DOUBLE_QUOTE)
        + "|"
        + quoted_span(plain_words.CURLY_OPEN, plain_words.CURLY_CLOSE)
    )
)
STRAIGHT_QUOTED_GROUP = 1
CURLY_QUOTED_GROUP = 2
RE_WITHDRAWING = deferred_pattern.deferred(lambda: re.compile(r"\bwithdr(?:aw|awing|ew|awn)\b", re.IGNORECASE))
RE_TABLE_ROW = deferred_pattern.deferred(lambda: re.compile(r"^\s*\|"))
YOU = "you"
YOUR = "your"
OPERATOR_PRONOUNS = (YOU, YOUR)
ANSWER = "answer"
ASKED_DECISIONS = (ANSWER, "decision", "call")
OPERATOR_DECISIONS = (*ASKED_DECISIONS, "approval")
NEED_WORDS = ("need", "needs")
WAIT_WORDS = ("wait", "waits", "waiting")
WAIT_LINKS = ("on", "for")
HELD_ON = "held on"
PLEASE = "please"
PLEASE_ACTIONS = (ANSWER, "decide", "approve")
UNANSWERED = "unanswered"
STILL_OPEN = "still open"
REPORT_VERBS = ("was", "is")
WAS = "was"
APPROVED = "approved"
SETTLED_WORDS = (parking_lot_fields.ANSWERED, APPROVED)
APPROVED_IT = "approved it"
ANSWER_PLACES = ("there", "to it", "on it")
ASKED = "asked"
LINE_END_SPACE = r"\s*$"


def word_group(words: tuple[str, ...]) -> str:
    return "(?:" + plain_words.alternation(words) + ")"


def bounded(*parts: str) -> str:
    return r"\b" + plain_words.SPACE.join(parts) + r"\b"


def optional_places(places: tuple[str, ...]) -> str:
    return "(?:" + "|".join(plain_words.SPACE + re.escape(place) for place in places) + ")" + plain_words.OPTIONAL


RE_OPERATOR_WAIT_CUE = deferred_pattern.deferred(
    lambda: re.compile(
        "|".join(
            [
                bounded(re.escape(YOUR), word_group(OPERATOR_DECISIONS)),
                bounded(word_group(NEED_WORDS), word_group(OPERATOR_PRONOUNS)),
                bounded(word_group(WAIT_WORDS), word_group(WAIT_LINKS), word_group(OPERATOR_PRONOUNS)),
                bounded(re.escape(HELD_ON), word_group(OPERATOR_PRONOUNS)),
                bounded(re.escape(PLEASE), word_group(PLEASE_ACTIONS)),
                bounded(re.escape(UNANSWERED)),
            ]
        ),
        re.IGNORECASE,
    )
)
RE_PROSE_REPORT = deferred_pattern.deferred(
    lambda: re.compile(
        "|".join(
            [
                bounded(word_group(REPORT_VERBS), word_group(SETTLED_WORDS)),
                bounded(re.escape(YOU), word_group(SETTLED_WORDS)),
                bounded(re.escape(APPROVED_IT)),
                bounded(re.escape(parking_lot_fields.WITHDRAWN)),
                bounded(re.escape(YOUR), re.escape(ANSWER) + optional_places(ANSWER_PLACES), re.escape(WAS)),
                bounded(SHORT_ID, re.escape(ASKED)),
            ]
        ),
        re.IGNORECASE,
    )
)
RE_PROSE_ASK_CUE = deferred_pattern.deferred(
    lambda: re.compile(
        "|".join(
            [
                re.escape(stop_tokens.QUESTION_MARK) + LINE_END_SPACE,
                bounded(re.escape(YOUR), word_group(ASKED_DECISIONS)),
                bounded(word_group(NEED_WORDS), word_group(OPERATOR_PRONOUNS)),
                bounded(word_group(WAIT_WORDS), word_group(WAIT_LINKS), re.escape(YOU)),
                bounded(re.escape(ANSWER), SHORT_ID),
                bounded(re.escape(PLEASE), word_group(PLEASE_ACTIONS)),
                bounded(re.escape(UNANSWERED)),
                bounded(re.escape(STILL_OPEN)),
            ]
        ),
        re.IGNORECASE,
    )
)
STOP_LINES = tuple(stop_tokens.token_line(token) for token in stop_tokens.HANDOFF_TOKENS)
OPEN_CLAIM_PHRASES = (
    "open",
    "unanswered",
    "not answered",
    "not yet answered",
    "no answer",
    "await",
    "awaits",
    "awaiting",
    "wait on",
    "wait for",
    "waits on",
    "waits for",
    "waiting on",
    "waiting for",
    "until you answer",
    "your answer to",
    "need your answer",
    "needs your answer",
    "still open",
    "still waiting",
    "pending",
    "blocked on",
    "blocked by",
    "blocked until",
    "stuck on",
    "stuck behind",
    "held on",
    "held by",
    "held up on",
    "held up by",
    "gated on",
    "hinges on",
    "hangs on",
)
CLEARED_PHRASES = (
    "not open",
    "not still open",
    "no longer open",
    "no longer waiting",
    "no longer pending",
    "withdrawn",
)
UNSETTLING_LEADS = ("not ", "not yet ", "whether you've ", "whether you have ", "if you've ", "if you have ")
RE_OPEN_CLAIM_WORDS = deferred_pattern.deferred(
    lambda: re.compile(phrase_alternation(OPEN_CLAIM_PHRASES), re.IGNORECASE)
)
RE_CLAIM_CLEARED = deferred_pattern.deferred(
    lambda: re.compile(
        phrase_alternation(CLEARED_PHRASES)
        + "|"
        + "".join("(?<!" + re.escape(lead) + ")" for lead in UNSETTLING_LEADS)
        + phrase_alternation((parking_lot_fields.ANSWERED,)),
        re.IGNORECASE,
    )
)

ASK = "ask"
STATUS_CLAIM = "status claim"
REPORT = "report"

type QuestionRead = tuple[bool, dict[str, str | None], datetime.datetime | None]


NEWEST_ANSWER_PHRASES = ("no answer newer than", "no answer later than", "no answer more recent than")
CALLING_WORDS = ("call", "calls", "called", "calling")
PARKED_QUESTION = "parked question"
RE_OPEN_REPORTED = deferred_pattern.deferred(
    lambda: re.compile(
        phrase_alternation(NEWEST_ANSWER_PHRASES)
        + "|"
        + phrase_alternation(CALLING_WORDS)
        + " (?:"
        + re.escape(PARKED_QUESTION)
        + " )?"
        + SHORT_ID
        + " "
        + re.escape(parking_lot_fields.OPEN)
        + r"\b",
        re.IGNORECASE,
    )
)


def claims_open(text: str | None) -> bool:
    if not text:
        return False
    return (
        bool(RE_OPEN_CLAIM_WORDS.search(text))
        and not RE_CLAIM_CLEARED.search(text)
        and not RE_OPEN_REPORTED.search(text)
    )


CLAIM_WINDOW_WORDS = 8
CLAUSE_BREAKS = (":", ";")
RE_CLAUSE_BREAK = deferred_pattern.deferred(
    lambda: re.compile("[" + "".join(re.escape(mark) for mark in CLAUSE_BREAKS) + "]")
)
RE_WORD = deferred_pattern.deferred(lambda: re.compile(r"\w"))


def claim_window(text: str, short: str) -> str:
    pattern = re.compile(rf"\b{re.escape(short)}\b", re.IGNORECASE)
    windows = []
    for clause in RE_CLAUSE_BREAK.split(text):
        words = [token for token in clause.split() if RE_WORD.search(token)]
        for index, word in enumerate(words):
            if pattern.search(word):
                windows.append(
                    " ".join(
                        words[max(FIRST_WORD, index - CLAIM_WINDOW_WORDS) : index + CLAIM_WINDOW_WORDS + INCLUSIVE_END]
                    )
                )
    return " ".join(windows)


def mention_kind(line: str | None, short: str | None = None) -> str:
    if not line:
        return REPORT
    text = line
    if any(pattern.match(text) for pattern in STOP_LINES):
        return ASK
    if (RE_PROSE_ASK_CUE.search(text) or RE_OPERATOR_WAIT_CUE.search(text)) and not RE_PROSE_REPORT.search(text):
        return ASK
    shorts = [short] if short else sorted(set(RE_SHORT_ID_MENTION.findall(text.lower())))
    judged = " ".join(claim_window(text, found) for found in shorts) if shorts else text
    if claims_open(judged):
        return STATUS_CLAIM
    return REPORT


def page_documents(content: Any, doc_id: object = None) -> dict[str, str | None]:
    return {
        found.lower(): json_fields.text(data, parking_lot_fields.STATUS)
        for found, data in artifact_db_calls.documents(content, doc_id).items()
    }


INCREMENTAL_SKEW_SECONDS = 120
ANSWERED_FILTER = [parking_lot_fields.STATUS, artifact_db_calls.EQUALS, parking_lot_fields.ANSWERED]


def parse_time(value: object) -> datetime.datetime | None:
    from datetime import datetime

    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def incremental_boundary(action: object, query: dict[str, Any]) -> datetime.datetime | None:
    where = query.get(claude_code_protocol.ARTIFACT_WHERE)
    if (
        action != claude_code_protocol.ARTIFACT_QUERY
        or not isinstance(where, list)
        or len(where) != WHERE_CLAUSES
        or query.get(claude_code_protocol.ARTIFACT_ORDER_BY)
    ):
        return None
    if ANSWERED_FILTER not in where:
        return None
    since = next(clause for clause in where if clause != ANSWERED_FILTER)
    limit = query.get(claude_code_protocol.ARTIFACT_LIMIT)
    if not (limit is None or (isinstance(limit, int) and limit >= FULL_PAGE_LIMIT)):
        return None
    if not isinstance(since, list) or len(since) != CLAUSE_PARTS:
        return None
    field, comparison, value = since
    if field != parking_lot_fields.ANSWERED_AT or comparison not in (
        artifact_db_calls.AFTER,
        artifact_db_calls.AT_OR_AFTER,
    ):
        return None
    return parse_time(value)


def reads_every_question(action: object, query: dict[str, Any]) -> bool:
    if action == claude_code_protocol.ARTIFACT_LIST:
        return True
    if (
        action != claude_code_protocol.ARTIFACT_QUERY
        or query.get(claude_code_protocol.ARTIFACT_WHERE) != [ANSWERED_FILTER]
        or query.get(claude_code_protocol.ARTIFACT_ORDER_BY)
    ):
        return False
    limit = query.get(claude_code_protocol.ARTIFACT_LIMIT)
    return limit is None or (isinstance(limit, int) and limit >= FULL_PAGE_LIMIT)


def on_page(call: Mapping[str, Any], page_url: str | None) -> bool:
    return not page_url or call.get(claude_code_protocol.ARTIFACT_URL) == page_url


def full_read(call: Mapping[str, Any], content: object) -> bool:
    query = json_fields.mapping(call, claude_code_protocol.ARTIFACT_QUERY)
    return reads_every_question(call.get(claude_code_protocol.ACTION), dict(query)) and (
        content is None or artifact_db_calls.complete(content)
    )


def question_write(call: Mapping[str, Any]) -> tuple[str, str] | None:
    if (
        call.get(claude_code_protocol.ACTION)
        not in (claude_code_protocol.ARTIFACT_SET, claude_code_protocol.ARTIFACT_UPDATE)
        or call.get(claude_code_protocol.COLLECTION) != parking_lot_fields.QUESTIONS
    ):
        return None
    doc_id, data = call.get(claude_code_protocol.DOC_ID), call.get(claude_code_protocol.DOCUMENT_DATA)
    if (
        not isinstance(doc_id, str)
        or not isinstance(data, dict)
        or not isinstance(data.get(parking_lot_fields.STATUS), str)
    ):
        return None
    return doc_id, str(data[parking_lot_fields.STATUS])


def question_read(call: Mapping[str, Any], content: object) -> QuestionRead | None:
    if (
        call.get(claude_code_protocol.ACTION)
        not in (
            claude_code_protocol.ARTIFACT_GET,
            claude_code_protocol.ARTIFACT_QUERY,
            claude_code_protocol.ARTIFACT_LIST,
        )
        or call.get(claude_code_protocol.COLLECTION) != parking_lot_fields.QUESTIONS
    ):
        return None
    query = dict(json_fields.mapping(call, claude_code_protocol.ARTIFACT_QUERY))
    whole = artifact_db_calls.complete(content)
    every = reads_every_question(call.get(claude_code_protocol.ACTION), query) and whole
    since = incremental_boundary(call.get(claude_code_protocol.ACTION), query) if whole else None
    return every, page_documents(content, call.get(claude_code_protocol.DOC_ID)), since


class ReadHistory:
    def __init__(self, state: dict[str, Any] | None = None) -> None:
        self.state: dict[str, Any] = state if state is not None else {FULL_AT: None, STATUSES: {}}

    @property
    def statuses(self) -> dict[str, str | None]:
        statuses: dict[str, str | None] = self.state[STATUSES]
        return statuses

    @property
    def full_at(self) -> datetime.datetime | None:
        stamp = self.state[FULL_AT]
        return stamp if isinstance(stamp, datetime.datetime) else None

    def record(self, read: QuestionRead, at: datetime.datetime | None) -> None:
        every, statuses, _ = read
        self.statuses.update(statuses)
        newest = self.full_at
        if every and at is not None and (newest is None or at > newest):
            self.state[FULL_AT] = at

    def covers_since(self, since: datetime.datetime) -> bool:
        from datetime import timedelta

        newest = self.full_at
        if newest is None or since.tzinfo is None:
            return False
        return since <= newest - timedelta(seconds=INCREMENTAL_SKEW_SECONDS)


class PageReads:
    def __init__(
        self, page_url: str | None, history: ReadHistory | None = None, state: dict[str, Any] | None = None
    ) -> None:
        self.page_url = page_url
        self.state: dict[str, Any] = state if state is not None else fresh_reads_state()
        self.history = history

    @property
    def covers_all(self) -> bool:
        return bool(self.state[COVERS_ALL])

    @property
    def statuses(self) -> dict[str, str | None]:
        statuses: dict[str, str | None] = self.state[STATUSES]
        return statuses

    def take(self, call: Mapping[str, Any], content: object, at: datetime.datetime | None = None) -> None:
        if not on_page(call, self.page_url):
            return
        written = question_write(call)
        if written is not None:
            question_id, status = written
            self.statuses[question_id] = status
            if self.history is not None and status in SETTLED_STATUSES:
                self.history.statuses[question_id.lower()] = status
            return
        read = question_read(call, content)
        if read is None:
            return
        every, statuses, since = read
        if since is not None and self.history is not None and self.history.covers_since(since):
            self.statuses.update(self.history.statuses)
            every = True
        self.state[COVERS_ALL] = self.covers_all or every
        self.statuses.update(statuses)
        if self.history is not None:
            self.history.record(read, at)


SETTLED_STATUSES = frozenset({parking_lot_fields.ANSWERED, parking_lot_fields.WITHDRAWN})


def fresh_reads_state() -> dict[str, Any]:
    return {COVERS_ALL: False, STATUSES: {}}
