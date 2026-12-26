import re
from collections.abc import Iterable

from harness.hooks import declaration_fields, parking_lot_fields
from harness.shared import deferred_pattern

ADDRESSED = "addressed"
SUPERSEDED = "superseded"
NO_ACTION = "no-action"
STALE_EVIDENCE = "stale-evidence"
NEEDS_OPERATOR = "needs-operator"
OUTSTANDING = "outstanding"

DECLARED_OPEN = frozenset({OUTSTANDING, NEEDS_OPERATOR})
RECORDED_STATUSES = frozenset(
    {ADDRESSED, parking_lot_fields.ANSWERED, SUPERSEDED, NO_ACTION, OUTSTANDING, NEEDS_OPERATOR, STALE_EVIDENCE}
)
DECLARED_ITEM_WORDS = 4
LAST_WINDOW_START = 1
ITEM_WORD_PUNCTUATION = "\"'`.,;:!?()[]{}<>"
ITEM_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "into",
        "is",
        "it",
        "its",
        "of",
        "on",
        "or",
        "so",
        "that",
        "the",
        "their",
        "this",
        "to",
        "with",
    }
)
RE_PARKED_QUESTION = deferred_pattern.deferred(
    lambda: re.compile(r"(?<![\w-])" + parking_lot_fields.QUESTION_LETTER + r"\d+(?![\w])", re.IGNORECASE)
)


def open_items(data: object) -> list[str]:
    if not isinstance(data, dict):
        return []
    repos = data.get(declaration_fields.REPOS)
    lists = [*(repos.values() if isinstance(repos, dict) else ())]
    lists += [data.get(declaration_fields.STANDING), data.get(declaration_fields.ASKS)]
    entries = [entry for items in lists if isinstance(items, list) for entry in items]
    texts = [
        entry[declaration_fields.ITEM]
        for entry in entries
        if isinstance(entry, dict)
        and entry.get(declaration_fields.DONE) is not True
        and isinstance(entry.get(declaration_fields.ITEM), str)
    ]
    return list(dict.fromkeys(texts))


def waits_on_question(status: object, evidence: str | None) -> bool:
    return status == NEEDS_OPERATOR and evidence is not None and bool(RE_PARKED_QUESTION.search(evidence))


def item_words(text: str | None) -> list[str]:
    tokens = text.lower().split() if text else []
    return [word for word in (token.strip(ITEM_WORD_PUNCTUATION) for token in tokens) if word]


def names_declared_item(evidence: str | None, items: Iterable[str]) -> bool:
    spoken = " {} ".format(" ".join(item_words(evidence)))
    for item in items:
        tokens = item_words(item)
        size = min(DECLARED_ITEM_WORDS, len(tokens))
        for i in range(len(tokens) - size + LAST_WINDOW_START):
            window = tokens[i : i + size]
            if any(word not in ITEM_STOPWORDS for word in window) and " {} ".format(" ".join(window)) in spoken:
                return True
    return False
