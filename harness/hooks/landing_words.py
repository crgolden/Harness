import re

from harness.shared import deferred_pattern, plain_words

GROUP_OPEN = "(?:"
OPTIONAL_CLOSE = ")?"
ALTERNATION = "|"
LAST_LETTER = -1

COMMIT = "commit"
PUSH = "push"
CHECK = "check"
IN = "in"
CHECK_IN = CHECK + plain_words.SPACE + IN
MERGE = "merge"
LAND = "land"
LANDING_VERBS = (COMMIT, PUSH, CHECK_IN, MERGE, LAND)
COMPOUND_MARK = "-"
NOT_LANDING_NOUNS = ("notification", "page")
NOT_A_LANDING = (
    r"(?![\s"
    + re.escape(COMPOUND_MARK)
    + r"]*(?:"
    + "|".join(re.escape(noun) for noun in NOT_LANDING_NOUNS)
    + r")s?\b)"
)
PHRASAL_OBJECTS = ("it", "them", "this", "that", "these", "those", "everything")
PHRASAL_OBJECT = r"(?:\s+(?:" + "|".join(PHRASAL_OBJECTS) + r")\s+|[- ]?)"
SILENT_E = "e"
PRESENT = "s"
PRESENT_E = "es"
PAST = "ed"
PROGRESSIVE = "ing"
ENDINGS = (PRESENT, PRESENT_E, PAST, PROGRESSIVE)
SILENT_E_ENDINGS = (SILENT_E, PRESENT_E, PAST, PROGRESSIVE)


def phrase(head: str, rest: list[str]) -> str:
    if not rest:
        return head
    return head + PHRASAL_OBJECT + PHRASAL_OBJECT.join(re.escape(word) for word in rest)


def base(verb: str) -> str:
    head, *rest = verb.split(plain_words.SPACE)
    return phrase(re.escape(head), rest)


def inflected(verb: str) -> str:
    head, *rest = verb.split(plain_words.SPACE)
    if head.endswith(SILENT_E):
        head = re.escape(head.removesuffix(SILENT_E)) + "(?:" + "|".join(SILENT_E_ENDINGS) + ")"
    else:
        head = (
            re.escape(head)
            + GROUP_OPEN
            + re.escape(head[LAST_LETTER])
            + OPTIONAL_CLOSE
            + GROUP_OPEN
            + ALTERNATION.join(ENDINGS)
            + OPTIONAL_CLOSE
        )
    return phrase(head, rest)


LANDING_ALTERNATION = "|".join(base(verb) for verb in LANDING_VERBS)
RE_LANDING_VERB = deferred_pattern.deferred(
    lambda: re.compile(
        r"\b(?:" + LANDING_ALTERNATION + r")\b(?!" + re.escape(COMPOUND_MARK) + ")" + NOT_A_LANDING, re.IGNORECASE
    )
)
RE_LANDING_WORD = deferred_pattern.deferred(
    lambda: re.compile(
        r"\b(?:" + "|".join(inflected(verb) for verb in LANDING_VERBS) + r")\b" + NOT_A_LANDING, re.IGNORECASE
    )
)
