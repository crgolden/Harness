import re
from collections.abc import Iterable

from harness.hooks import parking_lot_fields
from harness.shared import deferred_pattern

APPROVE = "approve"
APPROVED = "approved"
APPROVE_WORDS = frozenset({APPROVE, APPROVED})
NOT = "not"
NEGATION_WORDS = frozenset({NOT, "no", "never", "don't", "dont", "didn't", "didnt"})
MIN_QUOTED_WORDS = 3
RE_QUESTION_ID_WORD = deferred_pattern.deferred(lambda: re.compile("^" + parking_lot_fields.QUESTION_LETTER + r"\d+$"))


def question_approval(tokens: Iterable[str]) -> bool:
    unique = set(tokens)
    return (
        any(RE_QUESTION_ID_WORD.match(token) for token in unique)
        and bool(unique & APPROVE_WORDS)
        and not unique & NEGATION_WORDS
    )
