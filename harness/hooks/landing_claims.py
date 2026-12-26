import re
from collections.abc import Callable, Iterable
from typing import Any

from harness.hooks import landing_words
from harness.hooks.commit_blocks import has_commit_block
from harness.hooks.question_mentions import RE_FENCE, RE_QUOTED_SPAN
from harness.ports import ErrorRecorder
from harness.shared import (
    claude_code_protocol,
    deferred_pattern,
    git_args,
    json_fields,
    plain_words,
    safe_names,
    stop_tokens,
)
from harness.shared.plain_words import alternation
from harness.shared.stop_tokens import closing_question, token_line
from harness.transcripts import handle, session

TEXT_START = 0
REST_GROUP = "rest"
ID_BEFORE = r"(?<![\w-])"
ID_AFTER = r"(?![\w])"

NEEDED = stop_tokens.NEEDED + stop_tokens.TOKEN_COLON
QUEUED = stop_tokens.QUEUED + stop_tokens.TOKEN_COLON

RE_NEEDED_LINE = token_line(stop_tokens.NEEDED)
RE_REFUSING_LINE = token_line(stop_tokens.REFUSING)
RE_QUEUED_LINE = token_line(stop_tokens.QUEUED)
RE_WAITING_LINE = token_line(stop_tokens.WAITING)


VERB_LEADS = ("have", "let", "get", "make")
NOUN_DETERMINERS = (
    "the",
    "a",
    "an",
    "this",
    "that",
    "its",
    "each",
    "every",
    "which",
    "whose",
    "my",
    "your",
    "our",
    "their",
)
NOT_MODIFIERS = (
    "to",
    "and",
    "or",
    "then",
    "please",
    "should",
    "can",
    "could",
    "will",
    "would",
    "must",
    "may",
    "might",
    "shall",
    "you",
    "we",
    "i",
    "me",
    "us",
    "they",
    "operator",
    "user",
    "git",
)
MODIFIER_WORDS = 2
FOLLOWING_NOUNS = (
    "message",
    "messages",
    "block",
    "blocks",
    "hash",
    "hashes",
    "id",
    "ids",
    "sha",
    "shas",
    "log",
    "history",
)
LANDING_CONDITIONS = ("until", "once", "after", "when")
LANDING_REACH = 80

RE_COMMIT_NOUN_BEFORE = deferred_pattern.deferred(
    lambda: re.compile(
        "".join(r"(?<!\b" + re.escape(lead) + r"\s)" for lead in VERB_LEADS)
        + plain_words.WORD_GROUP
        + alternation(NOUN_DETERMINERS)
        + r")\s+(?:(?!(?:"
        + alternation(NOT_MODIFIERS)
        + r")\b)[a-z'-]+\s+){0,"
        + str(MODIFIER_WORDS)
        + r"}\Z",
        re.IGNORECASE,
    )
)
RE_COMMIT_NOUN_AFTER = deferred_pattern.deferred(
    lambda: re.compile(r"\s+(?:" + alternation(FOLLOWING_NOUNS) + r")\b", re.IGNORECASE)
)
RE_LANDING_CONDITION = deferred_pattern.deferred(
    lambda: re.compile(
        plain_words.WORD_GROUP + alternation(LANDING_CONDITIONS) + r")\b(?P<rest>[^.\n]{0," + str(LANDING_REACH) + "})",
        re.IGNORECASE,
    )
)
RE_AFTER_SENTENCE_MARK = deferred_pattern.deferred(lambda: re.compile(r"(?<=[.!?])"))

POINTER_NOUN = "commit message"
POINTER_PLURAL = "s"
POINTER_REACH = 80
POINTER_OWNERS = ("my", "the")
POINTER_TIMES = ("previous", "last", "earlier")
POINTER_PLACES = ("message", "reply", "turn")
POINTER_VERBS = ("given", "drafted", "provided", "listed", "posted")
POINTER_WHERE = ("in", "above", "earlier", "previously")
POINTER_FILE = "COMMIT-MESSAGES"
POINTER_OTHERS = ("in the scratchpad", "see " + POINTER_FILE, POINTER_FILE + ".md", "from my previous")
POINTER_PHRASES = (
    tuple(
        plain_words.SPACE.join(("in", owner, time, place))
        for owner in POINTER_OWNERS
        for time in POINTER_TIMES
        for place in POINTER_PLACES
    )
    + tuple(plain_words.SPACE.join((verb, where)) for verb in POINTER_VERBS for where in POINTER_WHERE)
    + POINTER_OTHERS
)
RE_COMMIT_POINTER = deferred_pattern.deferred(
    lambda: re.compile(
        re.escape(POINTER_NOUN)
        + re.escape(POINTER_PLURAL)
        + r"?\b[^.\n]{0,"
        + str(POINTER_REACH)
        + r"}?\b("
        + alternation(POINTER_PHRASES)
        + ")",
        re.IGNORECASE,
    )
)
RE_ANY_FENCE = deferred_pattern.deferred(lambda: re.compile(r"^\s*" + re.escape(plain_words.FENCE), re.MULTILINE))

NEGATIONS = ("not", "never", "isn't", "is not", "hasn't", "has not", "haven't", "have not")
NEGATED_WORDS = 3
UNLANDED_STATES = ("on origin", "landed", "pushed", "merged", "reached origin")
UNLANDED_WORDS = ("unlanded", "unpushed", "unmerged")
ORIGIN = "origin"
ORIGIN_LACKS = ("lacks", "is missing", "still lacks")
ORIGIN_PLACES = ("awaiting", "ahead of", "behind")
RE_UNLANDED_CLAIM = deferred_pattern.deferred(
    lambda: re.compile(
        plain_words.WORD_GROUP
        + alternation(NEGATIONS)
        + r")\b(?:\s+[\w']+){0,"
        + str(NEGATED_WORDS)
        + r"}?\s+(?:"
        + alternation(UNLANDED_STATES)
        + r")\b|"
        + "|".join(r"\b" + re.escape(word) + r"\b" for word in UNLANDED_WORDS)
        + r"|\b"
        + re.escape(ORIGIN)
        + " (?:"
        + alternation(ORIGIN_LACKS)
        + r")\b|\b(?:"
        + alternation(ORIGIN_PLACES)
        + ") "
        + re.escape(ORIGIN)
        + r"\b",
        re.IGNORECASE,
    )
)
FETCH_VERBS = ("fetch", "pull")
RE_FETCH_COMMAND = deferred_pattern.deferred(
    lambda: re.compile(
        r"\b" + re.escape(git_args.GIT) + r"\b[^\n]*?\b(?:" + alternation(FETCH_VERBS) + r")\b", re.IGNORECASE
    )
)

type Sessions = Callable[[], Iterable[dict[str, Any]]]


def question_sentences(text: str) -> list[str]:
    return [piece for piece in RE_AFTER_SENTENCE_MARK.split(text) if piece.endswith(stop_tokens.QUESTION_MARK)]


def closing_asks(text: str) -> list[str]:
    question = closing_question(text)
    return question_sentences(question) if question else []


def asks_to_land(text: str) -> bool:
    for match in landing_words.RE_LANDING_VERB.finditer(text):
        if RE_COMMIT_NOUN_BEFORE.search(text, TEXT_START, match.start()) or RE_COMMIT_NOUN_AFTER.match(
            text, match.end()
        ):
            continue
        return True
    return False


def withholds_a_commit_block(text: str | None) -> bool:
    if not text:
        return True
    if not RE_ANY_FENCE.search(text):
        return True
    prose = RE_QUOTED_SPAN.sub(plain_words.SPACE, RE_FENCE.sub("", text))
    return bool(RE_COMMIT_POINTER.search(prose))


def landing_asked(text: str | None) -> bool:
    if not text:
        return False
    stripped = RE_FENCE.sub("", text)
    asks = RE_NEEDED_LINE.findall(stripped) + closing_asks(stripped)
    conditions = (
        RE_REFUSING_LINE.findall(stripped) + RE_QUEUED_LINE.findall(stripped) + RE_WAITING_LINE.findall(stripped)
    )
    return any(asks_to_land(ask) for ask in asks) or any(
        asks_to_land(found.group(REST_GROUP)) for line in conditions for found in RE_LANDING_CONDITION.finditer(line)
    )


def commit_ask_without_message(text: str | None) -> bool:
    if text is None or not landing_asked(text):
        return False
    return not has_commit_block(text) or withholds_a_commit_block(text)


def landing_asks(text: str | None) -> list[str]:
    if not text:
        return []
    stripped = RE_FENCE.sub("", text)
    asks = RE_NEEDED_LINE.findall(stripped) + closing_asks(stripped)
    return [ask for ask in asks if asks_to_land(ask)]


def names_session_id(text: str, session_id: str | None) -> bool:
    if not session_id:
        return False
    lowered = session_id.lower()
    forms = (lowered, lowered[: safe_names.SHORT_ID_LENGTH])
    return any(re.search(ID_BEFORE + re.escape(form) + ID_AFTER, text.lower()) for form in forms)


def peer_landing_asked(
    text: str | None,
    transcript: handle.Session,
    sessions: Sessions,
    record: ErrorRecorder,
    name_pattern: Callable[[], re.Pattern[str]],
) -> str | None:
    asks = landing_asks(text)
    if not asks:
        return None
    others, own_names = split_registry(sessions, session.known_session_id(transcript), record)
    pattern = name_pattern()
    return next((peer for peer in (peer_named(ask, others, own_names, pattern) for ask in asks) if peer), None)


def split_registry(sessions: Sessions, own_id: str | None, record: ErrorRecorder) -> tuple[list[str], set[str]]:
    others: list[str] = []
    own_names: set[str] = set()
    try:
        for entry in sessions():
            session_id = json_fields.text(entry, claude_code_protocol.REGISTRY_SESSION_ID)
            name = json_fields.text(entry, claude_code_protocol.REGISTRY_NAME)
            if not session_id:
                continue
            if session_id != own_id:
                others.append(session_id)
            elif name:
                own_names.add(name.lower())
    except Exception as hook_error:
        record(hook_error)
    return others, own_names


def peer_named(ask: str, others: Iterable[str], own_names: set[str], name_pattern: re.Pattern[str]) -> str | None:
    named = next((session_id for session_id in others if names_session_id(ask, session_id)), None)
    if named:
        return named
    return next((found.group() for found in name_pattern.finditer(ask) if found.group().lower() not in own_names), None)


def unlanded_claim_without_fetch(text: str | None, commands: Iterable[str] | None) -> tuple[str, str] | None:
    if any(command and RE_FETCH_COMMAND.search(command) for command in commands or ()):
        return None
    if not text:
        return None
    stripped = RE_FENCE.sub("", text)
    for token, pattern in ((QUEUED, RE_QUEUED_LINE), (NEEDED, RE_NEEDED_LINE)):
        for line in pattern.findall(stripped):
            found = RE_UNLANDED_CLAIM.search(line)
            if found:
                return token, found.group()
    return None
