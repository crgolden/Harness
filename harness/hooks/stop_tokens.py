import re

from harness.shared import text_lines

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
RE_TRAILING_QUESTION = re.compile(re.escape(QUESTION_MARK) + r"[\"')\]]*\s*$")
GOAL_TOKEN = "GOAL"
RE_GOAL_LINE = token_line(GOAL_TOKEN)
HANDOFF_TOKENS = (QUEUED, WAITING, NEEDED)
REASON_SUFFIX = "_REASON"


def is_question_line(line: str) -> bool:
    return bool(RE_TRAILING_QUESTION.search(line)) and not RE_GOAL_LINE.match(line)


def closing_question(text: str | None) -> str | None:
    lines = [ln for ln in text.split(text_lines.LINE_END) if ln.strip()] if text else []
    return next((line for line in reversed(lines[-CLOSING_WINDOW:]) if is_question_line(line)), None)
