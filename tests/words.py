import os

from harness.shared import git_args
from harness.testing import generated

QUOTE = '"'
SPACE = " "
DRIVE_MARK = ":"


def drive() -> str:
    return generated.uppercase_token(1) + DRIVE_MARK + os.sep


def folder(*parts: str) -> str:
    return os.path.join(drive(), *parts)


def word() -> str:
    return generated.lowercase_token()


def line(*words: str) -> str:
    return SPACE.join(words)


def phrase(count: int = generated.PHRASE_WORDS) -> str:
    return line(*(word() for _ in range(count)))


def quoted(text: str) -> str:
    return QUOTE + text + QUOTE


def status_code() -> str:
    return generated.uppercase_token(git_args.STATUS_PATH_START)
