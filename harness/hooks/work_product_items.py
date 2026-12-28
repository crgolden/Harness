import os
from collections.abc import Collection, Iterable

from harness.shared import deferred_pattern, plain_words

QUOTED_GROUP = 1

SLASH = "/"
BACKSLASH = "\\"
DOT = "."
HERE = DOT + SLASH
BACKTICK = "`"
RE_TOKEN = deferred_pattern.deferred(r"[^\s`'\"(),;:<>\[\]{}|*]+")
RE_QUOTED = deferred_pattern.deferred(BACKTICK + r"([^`\r\n]+)" + BACKTICK)
RE_FILE_NAME = deferred_pattern.deferred(
    r"^(?:[\w {}\[\]-]+(?:\.[\w {}\[\]-]+)*\.(?=[A-Za-z0-9-]*[A-Za-z])[A-Za-z0-9](?:[A-Za-z0-9-]{0,18}[A-Za-z0-9])?"
    r"|\.[A-Za-z][\w.-]*)$"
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


def path_named(path: str, named: Collection[str]) -> bool:
    parts = path.split(SLASH)
    return any(SLASH.join(parts[start:]) in named for start in range(len(parts)))


def files_named(checkout: str, files: Iterable[str], items: Iterable[str | None]) -> set[str]:
    named = {token for item in items if item for token in item_paths(os.path.normcase(item))}
    return {
        name
        for name in files
        if path_named(os.path.normcase(os.path.join(checkout, name)).replace(BACKSLASH, SLASH), named)
    }
