from collections.abc import Iterable, Sequence

LINE_END = "\n"
PARAGRAPH_BREAK = LINE_END + LINE_END
UTF8 = "utf-8"
STRICT = "strict"
REPLACE = "replace"
SURROGATE_ESCAPE = "surrogateescape"


def paragraphs(*blocks: Sequence[str]) -> list[str]:
    return [LINE_END.join(block) for block in blocks if block]


def printed(found: Iterable[str]) -> str:
    return PARAGRAPH_BREAK.join(found) + LINE_END
