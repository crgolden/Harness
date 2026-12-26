import re

from harness.shared import deferred_pattern

AUTHORITIES = (
    "credential",
    "production-tradeoff",
    "scope",
    "outward-action",
    "operator-fact",
    "design-choice",
)
AUTHORITY_MEANINGS = (
    "credential: a credential or access the session cannot get",
    "production-tradeoff: a production or security tradeoff",
    "scope: work the operator did not direct",
    "outward-action: an action seen outside this machine",
    "operator-fact: a fact only the operator has",
    "design-choice: a choice between complete designs, none of which leaves a defect",
)
PLAIN_DEFECT_WORDS = ("retention",)
DEFECT_WORDING = (
    *(r"\b" + word + r"\b" for word in PLAIN_DEFECT_WORDS),
    r"\bleave\s+(?:it|them|this|that|the\s+\w+)\b",
    r"\bleave\s+it\s+to\b",
    r"\bas\s+(?:it|they)\s+(?:is|are)\b",
    r"\bkeep\s+(?:both|it|them|the\s+\w+)\s+as\b",
    r"\b(?:change|do)\s+nothing\b",
    r"\bwait\s+(?:for|until|on)\b",
    r"\bdefer(?:s|red|ring)?\b",
    r"\bpostpone(?:s|d)?\b",
    r"\b(?:fix|do|handle|address)\s+(?:it|them|this|that)?\s*later\b",
    r"\blater\s+work\b",
    r"\bseparate\s+work\b",
    r"\bafter\s+(?:this|the\s+current)\s+(?:goal|work\s+product)\b",
    r"\bonce\s+the\s+current\s+goal\b",
    r"\binstead\b[^.?!\n]{0,40}\b(?:doc|docs|\w+\.md)\b",
    r"\b(?:doc|docs|\w+\.md)\b[^.?!\n]{0,40}\binstead\b",
    r"\baccept(?:s|ed|ing)?\s+(?:the|this|that|it|a)\b",
    r"\blive\s+with\b",
    r"\bwork\s*-?\s*around\b",
    r"\bhand-?(?:write|written|edit|edited)\b",
    r"\bby\s+hand\b",
)
RE_DEFECT_WORDING = deferred_pattern.deferred(lambda: re.compile("|".join(DEFECT_WORDING), re.IGNORECASE))


def defect_wording(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    found = RE_DEFECT_WORDING.search(value)
    return found.group() if found else None
