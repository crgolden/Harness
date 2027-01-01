import itertools
import math
import re

from harness.shared import deferred_pattern, plain_words, utc_marks

BROWSER_CLI = "playwright-cli"
PACKAGE_RUNNER = "npx"
SCRIPT_OPTION = "--filename"
PATH_QUOTE = '"'
PATH_GROUP = "path"
AMOUNT_GROUP = "amount"
SETTLE_PAUSE_SECONDS = 5
LONGEST_PAGE_WAIT_SECONDS = 60
NO_LIMIT = 0

CLOCK_READS = ("Date.now", "performance.now", "new Date")
LOOP_WORDS = ("while", "for")
ENDLESS_CONDITIONS = ("true", "1")
PAGE_WAIT = "waitFor"
FIXED_PAUSE = "waitForTimeout"
TIMER = "setTimeout"
TIMEOUT_FIELD = "timeout"
MULTIPLY = "*"
DIGIT_GROUP_MARK = "_"

WHOLE_NUMBER = r"\d[\d_]*"
DURATION = r"(?P<" + AMOUNT_GROUP + r">" + WHOLE_NUMBER + r"(?:\s*\*\s*" + WHOLE_NUMBER + r")*)"
RE_BROWSER_SCRIPT = deferred_pattern.deferred(
    r"^\s*(?:"
    + PACKAGE_RUNNER
    + r"\s+)?"
    + re.escape(BROWSER_CLI)
    + r"\b[^\r\n]*?\s"
    + re.escape(SCRIPT_OPTION)
    + r"(?:=|\s+)(?P<"
    + PATH_GROUP
    + r">\"[^\"]+\"|[^\s\"]+)",
    re.IGNORECASE,
)
RE_COMMENT = deferred_pattern.deferred(r"^\s*(?://[^\n]*|/\*.*?\*/)", re.MULTILINE | re.DOTALL)
RE_CLOCK_LOOP = deferred_pattern.deferred(
    r"\b" + plain_words.either(LOOP_WORDS) + r"\s*\([^{\n]*?\b" + plain_words.either(CLOCK_READS) + r"\b"
)
RE_ENDLESS_LOOP = deferred_pattern.deferred(
    r"\bwhile\s*\(\s*" + plain_words.either(ENDLESS_CONDITIONS) + r"\s*\)|\bfor\s*\([^;)\n]*;\s*;"
)
RE_ANY_LOOP = deferred_pattern.deferred(r"\b" + plain_words.either(LOOP_WORDS) + r"\s*(?:await\s*)?\(")
RE_ANY_WAIT = deferred_pattern.deferred(r"\b(?:" + PAGE_WAIT + r"\w*|" + TIMER + r")\s*\(")
RE_FIXED_PAUSE = deferred_pattern.deferred(r"\b" + FIXED_PAUSE + r"\s*\((?:\s*" + DURATION + r"\s*\))?")
RE_TIMER = deferred_pattern.deferred(r"\b" + TIMER + r"\s*\((?:[^\n]*?,\s*" + DURATION + r"\s*\))?")
RE_PAGE_TIMEOUT = deferred_pattern.deferred(r"\b" + TIMEOUT_FIELD + r"\s*:\s*" + DURATION)


def script_path(command: str) -> str | None:
    found = RE_BROWSER_SCRIPT.match(command)
    return found.group(PATH_GROUP).strip(PATH_QUOTE) if found else None


def seconds(amount: str) -> float:
    factors = amount.replace(DIGIT_GROUP_MARK, "").split(MULTIPLY)
    return math.prod(map(int, factors)) / utc_marks.MILLISECONDS_PER_SECOND


def is_long_pause(pause: re.Match[str]) -> bool:
    amount = pause.group(AMOUNT_GROUP)
    return amount is None or seconds(amount) > SETTLE_PAUSE_SECONDS


def is_long_page_wait(wait: re.Match[str]) -> bool:
    limit = seconds(wait.group(AMOUNT_GROUP))
    return limit == NO_LIMIT or limit > LONGEST_PAGE_WAIT_SECONDS


def wait_loop(code: str) -> re.Match[str] | None:
    clock = RE_CLOCK_LOOP.search(code)
    if clock:
        return clock
    return RE_ENDLESS_LOOP.search(code) if RE_ANY_WAIT.search(code) else None


def wait_call(text: str) -> str | None:
    code = RE_COMMENT.sub("", text)
    loop = wait_loop(code)
    if loop:
        return loop.group().strip()
    repeats = RE_ANY_LOOP.search(code) is not None
    written = itertools.chain(RE_FIXED_PAUSE.finditer(code), RE_TIMER.finditer(code))
    pauses = (pause for pause in written if repeats or is_long_pause(pause))
    page_waits = (wait for wait in RE_PAGE_TIMEOUT.finditer(code) if is_long_page_wait(wait))
    found = next(pauses, None) or next(page_waits, None)
    return found.group().strip() if found else None
