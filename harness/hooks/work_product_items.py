import re
from collections.abc import Collection, Iterable

from harness.shared import deferred_pattern, plain_words

QUOTED_GROUP = 1

SLASH = "/"
BACKSLASH = "\\"
DOT = "."
HERE = DOT + SLASH
BACKTICK = "`"
RE_TOKEN = deferred_pattern.deferred(lambda: re.compile(r"[^\s`'\"(),;:<>\[\]{}|*]+"))
RE_QUOTED = deferred_pattern.deferred(lambda: re.compile(BACKTICK + r"([^`\r\n]+)" + BACKTICK))
RE_FILE_NAME = deferred_pattern.deferred(
    lambda: re.compile(
        r"^(?:[\w {}\[\]-]+(?:\.[\w {}\[\]-]+)*\.(?=[A-Za-z0-9-]*[A-Za-z])[A-Za-z0-9](?:[A-Za-z0-9-]{0,18}[A-Za-z0-9])?"
        r"|\.[A-Za-z][\w.-]*)$"
    )
)


def path_token(token: str) -> str | None:
    token = token.replace(BACKSLASH, SLASH).rstrip(DOT)
    if token.startswith(HERE):
        token = token[len(HERE) :]
    return token if RE_FILE_NAME.match(plain_words.after_last(token, SLASH)) else None


def quoted_paths(item: str) -> list[str]:
    return [path for path in (path_token(span.strip()) for span in RE_QUOTED.findall(item)) if path]


def unquoted(item: str) -> str:
    return RE_QUOTED.sub(
        lambda match: plain_words.SPACE if path_token(match.group(QUOTED_GROUP).strip()) else match.group(), item
    )


def item_paths(item: str | None) -> list[str]:
    if not item:
        return []
    tokens = [path for path in (path_token(token) for token in RE_TOKEN.findall(unquoted(item))) if path]
    return quoted_paths(item) + [path for path in tokens if plain_words.SPACE not in path]


def path_in(token: str, paths: Iterable[str]) -> bool:
    return any(path == token or path.endswith(SLASH + token) for path in paths)


def names_path(item: str | None, paths: Collection[str]) -> bool:
    return any(path_in(token, paths) for token in item_paths(item))
