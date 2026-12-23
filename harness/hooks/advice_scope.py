from collections.abc import Iterable
from datetime import datetime

from harness.shared import plain_words
from harness.transcripts import session


def since_operator(call: session.AdvisorCall | None, newest_operator: datetime | None) -> bool:
    if call is None:
        return False
    return call.at is None or newest_operator is None or newest_operator <= call.at


def unquoted(call: session.AdvisorCall, open_texts: Iterable[str]) -> list[str]:
    said = plain_words.spaced(call.preceding)
    return [text for text in open_texts if plain_words.spaced(text) not in said]
