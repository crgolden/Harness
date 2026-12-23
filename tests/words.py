import os
import string

from harness.shared import git_args, plain_words
from harness.testing import generated

QUOTE = '"'
DRIVE_MARK = ":"


def drive() -> str:
    return drive_of(generated.letter())


def drive_of(letter: str) -> str:
    return letter.upper() + DRIVE_MARK + os.sep


def other_drive(taken: str) -> str:
    return generated.RANDOM.choice(
        [candidate for candidate in map(drive_of, string.ascii_lowercase) if candidate != taken]
    )


def folder(*parts: str) -> str:
    return os.path.join(drive(), *parts)


def word() -> str:
    return generated.lowercase_token()


def line(*words: str) -> str:
    return plain_words.SPACE.join(words)


def phrase(count: int = generated.PHRASE_WORDS) -> str:
    return line(*(word() for _ in range(count)))


def quoted(text: str) -> str:
    return QUOTE + text + QUOTE


def status_code() -> str:
    return generated.uppercase_token(git_args.STATUS_PATH_START)
