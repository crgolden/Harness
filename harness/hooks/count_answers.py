import re

from harness.shared import deferred_pattern, plain_words

COUNT_QUESTION = ("how", "many")
COUNTED_WORDS = 3
SHORTEST_COUNTED = 3
NUMBER_WORDS = (
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
    "twenty",
)
RANGE_JOINERS = ("to", "-", chr(0x2013), chr(0x2014))
WORD_JOINERS = ("or", "to")
ESTIMATE_WORDS = (
    "about",
    "around",
    "roughly",
    "approximately",
    "nearly",
    "almost",
    "at least",
    "at most",
    "up to",
    "more than",
    "fewer than",
    "less than",
)
BETWEEN = "between"
AND = "and"
TILDE = "~"
LINE_WORDS = ("line", "lines")
CODE_MARK = "`"
QUOTE_PAIRS = (
    (plain_words.DOUBLE_QUOTE, plain_words.DOUBLE_QUOTE),
    (plain_words.CURLY_OPEN, plain_words.CURLY_CLOSE),
)
COUNTED_GROUP = "counted"
LINE_MARK = ":"
NUMBER_MARKS = "#%"
NUMBER_JOINS = LINE_MARK + "./-"
NUMBER_EDGES = re.escape(NUMBER_JOINS + NUMBER_MARKS)
NUMBER = r"\d+"
WORD_NUMBER = plain_words.either(NUMBER_WORDS)
ANY_NUMBER = "(?:" + NUMBER + "|" + WORD_NUMBER + ")"
RE_COUNT_QUESTION = deferred_pattern.deferred(
    lambda: re.compile(
        r"\b" + r"\s+".join(COUNT_QUESTION) + r"\s+(?P<" + COUNTED_GROUP + r">[^.?!\r\n]*)",
        re.IGNORECASE,
    )
)
RE_FENCED = deferred_pattern.deferred(
    lambda: re.compile(plain_words.FENCE_ALTERNATION + r".*?" + plain_words.FENCE_ALTERNATION, re.DOTALL)
)
RE_CODE_SPAN = deferred_pattern.deferred(
    lambda: re.compile(re.escape(CODE_MARK) + "[^" + re.escape(CODE_MARK) + r"\r\n]*" + re.escape(CODE_MARK))
)
RE_QUOTED = deferred_pattern.deferred(
    lambda: re.compile(
        "|".join(
            re.escape(opening) + "[^" + re.escape(closing) + r"\r\n]*" + re.escape(closing)
            for opening, closing in QUOTE_PAIRS
        )
    )
)
RE_LINE_RANGE = deferred_pattern.deferred(
    lambda: re.compile(
        r"\b"
        + plain_words.either(LINE_WORDS)
        + r"\s+"
        + NUMBER
        + r"(?:\s*"
        + plain_words.either(RANGE_JOINERS)
        + r"\s*"
        + NUMBER
        + ")?",
        re.IGNORECASE,
    )
)
RE_DIGIT_RANGE = deferred_pattern.deferred(
    lambda: re.compile(
        r"(?<![\w"
        + NUMBER_EDGES
        + "])"
        + NUMBER
        + r"\s*"
        + plain_words.either(RANGE_JOINERS)
        + r"\s*"
        + NUMBER
        + r"(?![\w"
        + re.escape(NUMBER_MARKS)
        + "]|["
        + re.escape(NUMBER_JOINS)
        + r"]\d)",
        re.IGNORECASE,
    )
)
RE_WORD_RANGE = deferred_pattern.deferred(
    lambda: re.compile(
        r"\b" + WORD_NUMBER + r"\s+" + plain_words.either(WORD_JOINERS) + r"\s+" + WORD_NUMBER + r"\b", re.IGNORECASE
    )
)
RE_BETWEEN = deferred_pattern.deferred(
    lambda: re.compile(
        r"\b" + BETWEEN + r"\s+" + ANY_NUMBER + r"\s+" + AND + r"\s+" + ANY_NUMBER + r"\b", re.IGNORECASE
    )
)
RE_ESTIMATE = deferred_pattern.deferred(
    lambda: re.compile(
        r"(?:\b" + plain_words.either(ESTIMATE_WORDS) + r"\s+|" + re.escape(TILDE) + r"\s*)" + ANY_NUMBER + r"\b",
        re.IGNORECASE,
    )
)
RANGE_PATTERNS = (RE_DIGIT_RANGE, RE_WORD_RANGE, RE_BETWEEN, RE_ESTIMATE)
RE_SENTENCE_BREAK = deferred_pattern.deferred(lambda: re.compile(r"(?<=[.!?])\s+|\n+"))
FIRST_SENTENCE = 0
LAST_FROM_END = 1


def counted_words(question: str | None) -> set[str] | None:
    found = RE_COUNT_QUESTION.search(question) if question else None
    if found is None:
        return None
    words = plain_words.folded_words(found.group(COUNTED_GROUP))[:COUNTED_WORDS]
    return {word for word in words if len(word) >= SHORTEST_COUNTED}


def prose(text: str) -> str:
    for pattern in (RE_FENCED, RE_CODE_SPAN, RE_QUOTED, RE_LINE_RANGE):
        text = pattern.sub(plain_words.SPACE, text)
    return text


def ranged(sentence: str) -> str | None:
    for pattern in RANGE_PATTERNS:
        found = pattern.search(sentence)
        if found:
            return found.group()
    return None


def ranged_count(question: str | None, text: str | None) -> str | None:
    counted = counted_words(question)
    if counted is None or not text:
        return None
    sentences = [sentence for sentence in RE_SENTENCE_BREAK.split(prose(text)) if sentence.strip()]
    for index, sentence in enumerate(sentences):
        framing = index in (FIRST_SENTENCE, len(sentences) - LAST_FROM_END)
        if framing or counted & set(plain_words.folded_words(sentence)):
            found = ranged(sentence)
            if found:
                return found
    return None
