import re

from harness.shared import deferred_pattern, plain_words, text_lines

TOKEN_LEAD = r"^[ \t]*(?:\*\*)?"
TOKEN_PAYLOAD = r"(?:\*\*)?[ \t]*(\S[^\r\n]*?)[ \t]*\r?$"

TOKEN_COLON = ":"
NEEDED = "NEEDED"
REFUSING = "REFUSING"
QUEUED = "QUEUED"
WAITING = "WAITING"
DONE = "DONE"
VERIFIED = "VERIFIED"
BUGGED = "BUGGED"
IDLE = "IDLE"
STOP_HOOK_RULES_TXT = "stop-hook-rules.txt"


def token_line(token: str) -> re.Pattern[str]:
    return re.compile(TOKEN_LEAD + token + TOKEN_COLON + TOKEN_PAYLOAD, re.MULTILINE)


QUESTION_MARK = "?"
CLOSING_WINDOW = 6
RE_TRAILING_QUESTION = deferred_pattern.deferred(re.escape(QUESTION_MARK) + r"[\"')\]]*\s*$")
GOAL_TOKEN = "GOAL"
RE_GOAL_LINE = token_line(GOAL_TOKEN)
HANDOFF_TOKENS = (QUEUED, WAITING, NEEDED)
RE_WORK_ENDING = deferred_pattern.deferred(
    TOKEN_LEAD + plain_words.either((*HANDOFF_TOKENS, DONE)) + TOKEN_COLON + TOKEN_PAYLOAD, re.MULTILINE
)
REASON_SUFFIX = "_REASON"


TEXT_START = 0
QUOTE_PAIR = 2
UNPAIRED_QUOTE = 1
GOAL_GROUP = 1
QUOTE_MARKS = (plain_words.DOUBLE_QUOTE, plain_words.CURLY_OPEN, plain_words.CURLY_CLOSE)
RE_QUOTE_MARK = deferred_pattern.deferred("[" + "".join(QUOTE_MARKS) + "]")


def goal_pin(text: str | None) -> str | None:
    if text is None:
        return None
    for match in RE_GOAL_LINE.finditer(text):
        opened = len(RE_QUOTE_MARK.findall(text, TEXT_START, match.start())) % QUOTE_PAIR == UNPAIRED_QUOTE
        if not (opened and RE_QUOTE_MARK.search(text, match.start(GOAL_GROUP))):
            return match.group(GOAL_GROUP)
    return None


def is_question_line(line: str) -> bool:
    return bool(RE_TRAILING_QUESTION.search(line)) and not RE_GOAL_LINE.match(line)


def closing_question(text: str | None) -> str | None:
    lines = [ln for ln in text.split(text_lines.LINE_END) if ln.strip()] if text else []
    return next((line for line in reversed(lines[-CLOSING_WINDOW:]) if is_question_line(line)), None)
