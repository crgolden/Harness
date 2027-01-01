import re

from harness.hooks import parking_lot_fields
from harness.shared import deferred_pattern, plain_words, stop_tokens
from harness.shared.plain_words import phrase_alternation

FIRST_WORD = 0
INCLUSIVE_END = 1

RE_FENCE = deferred_pattern.deferred(
    r"^\s*" + re.escape(plain_words.FENCE) + r".*?^\s*" + re.escape(plain_words.FENCE),
    re.MULTILINE | re.DOTALL | re.IGNORECASE,
)
SHORT_ID = parking_lot_fields.QUESTION_LETTER + r"\d+"
RE_PARKED_SHORT_ID = deferred_pattern.deferred("^" + SHORT_ID + "$")
RE_SHORT_ID_MENTION = deferred_pattern.deferred(r"\b(" + SHORT_ID + r")\b")
RE_URL = deferred_pattern.deferred(r"https?://\S+")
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
    quoted_span(plain_words.DOUBLE_QUOTE, plain_words.DOUBLE_QUOTE)
    + "|"
    + quoted_span(plain_words.CURLY_OPEN, plain_words.CURLY_CLOSE)
)
STRAIGHT_QUOTED_GROUP = 1
CURLY_QUOTED_GROUP = 2
RE_WITHDRAWING = deferred_pattern.deferred(r"\bwithdr(?:aw|awing|ew|awn)\b", re.IGNORECASE)
RE_TABLE_ROW = deferred_pattern.deferred(r"^\s*\|")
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
RE_PROSE_REPORT = deferred_pattern.deferred(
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
RE_PROSE_ASK_CUE = deferred_pattern.deferred(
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
RE_OPEN_CLAIM_WORDS = deferred_pattern.deferred(phrase_alternation(OPEN_CLAIM_PHRASES), re.IGNORECASE)
RE_CLAIM_CLEARED = deferred_pattern.deferred(
    phrase_alternation(CLEARED_PHRASES)
    + "|"
    + "".join("(?<!" + re.escape(lead) + ")" for lead in UNSETTLING_LEADS)
    + phrase_alternation((parking_lot_fields.ANSWERED,)),
    re.IGNORECASE,
)

ASK = "ask"
STATUS_CLAIM = "status claim"
REPORT = "report"

NEWEST_ANSWER_PHRASES = ("no answer newer than", "no answer later than", "no answer more recent than")
CALLING_WORDS = ("call", "calls", "called", "calling")
PARKED_QUESTION = "parked question"
RE_OPEN_REPORTED = deferred_pattern.deferred(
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
RE_CLAUSE_BREAK = deferred_pattern.deferred("[" + "".join(re.escape(mark) for mark in CLAUSE_BREAKS) + "]")
RE_WORD = deferred_pattern.deferred(r"\w")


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
