import re
import shlex
from collections.abc import Iterable

WORD_GROUP = r"\b(?:"
WORD_EDGE = r"\b"
WHITESPACE_RUN = r"\s+"
CURLY_APOSTROPHES = (chr(0x2019), chr(0x2018))
APOSTROPHE = "'"
DOUBLE_QUOTE = '"'
CURLY_OPEN = chr(0x201C)
CURLY_CLOSE = chr(0x201D)
BYTE_ORDER_MARK = chr(0xFEFF)
FENCE = "```"
TILDE_FENCE = "~~~"
FENCE_MARKS = (FENCE, TILDE_FENCE)
FENCE_ALTERNATION = "(?:" + "|".join(re.escape(mark) for mark in FENCE_MARKS) + ")"
OPTIONAL = "?"
FULL_STOP = "."
WORD = re.compile(r"[a-z0-9']+")
SPACE = " "
TOKEN_QUOTES = DOUBLE_QUOTE + APOSTROPHE


def command_words(command: str) -> list[str]:
    try:
        return [token.strip(TOKEN_QUOTES) for token in shlex.split(command, posix=False)]
    except ValueError:
        return [token.strip(TOKEN_QUOTES) for token in command.split()]


def alternation(words: Iterable[str]) -> str:
    return "|".join(re.escape(word) for word in words)


def either(words: Iterable[str]) -> str:
    return "(?:" + alternation(words) + ")"


def phrase_alternation(phrases: tuple[str, ...]) -> str:
    pieces = (re.escape(phrase).replace(APOSTROPHE, APOSTROPHE + OPTIONAL) for phrase in phrases)
    return r"\b(?:" + "|".join(pieces) + r")\b"


def folded_words(text: str | None) -> list[str]:
    if text is None:
        return []
    folded = text.lower()
    for curly in CURLY_APOSTROPHES:
        folded = folded.replace(curly, APOSTROPHE)
    return WORD.findall(folded)


def normalised_words(text: str | None) -> str:
    return SPACE.join(folded_words(text))


def before(text: str, separator: str) -> str:
    head, _, _ = text.partition(separator)
    return head


def after(text: str, separator: str) -> str:
    _, _, tail = text.partition(separator)
    return tail


def before_last(text: str, separator: str) -> str:
    head, found, _ = text.rpartition(separator)
    return head if found else text


def after_last(text: str, separator: str) -> str:
    _, _, tail = text.rpartition(separator)
    return tail
