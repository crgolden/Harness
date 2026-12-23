from collections.abc import Iterable, Sequence

LINE_END = "\n"
PARAGRAPH_BREAK = LINE_END + LINE_END
FIRST_LINE = 1
ONE_LINE = 1
NO_LINES = 0
FILE_START = 0
UTF8 = "utf-8"
UTF8_SIG = "utf-8-sig"
STRICT = "strict"
REPLACE = "replace"
SURROGATE_ESCAPE = "surrogateescape"


def paragraphs(*blocks: Sequence[str]) -> list[str]:
    return [LINE_END.join(block) for block in blocks if block]


def printed(found: Iterable[str]) -> str:
    return PARAGRAPH_BREAK.join(found) + LINE_END
