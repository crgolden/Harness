import re
from collections.abc import Collection, Iterable

SLASH = "/"
BACKSLASH = "\\"
DOT = "."
HERE = DOT + SLASH
SPACE = " "
BACKTICK = "`"
RE_TOKEN = re.compile(r"[^\s`'\"(),;:<>\[\]{}|*]+")
RE_QUOTED = re.compile(BACKTICK + r"([^`\r\n]+)" + BACKTICK)
RE_FILE_NAME = re.compile(
    r"^(?:[\w {}\[\]-]+(?:\.[\w {}\[\]-]+)*\.(?=[A-Za-z0-9-]*[A-Za-z])[A-Za-z0-9](?:[A-Za-z0-9-]{0,18}[A-Za-z0-9])?"
    r"|\.[A-Za-z][\w.-]*)$"
)


def path_token(token: str) -> str | None:
    token = token.replace(BACKSLASH, SLASH).rstrip(DOT)
    if token.startswith(HERE):
        token = token[len(HERE) :]
    return token if RE_FILE_NAME.match(token.rsplit(SLASH, 1)[-1]) else None


def quoted_paths(item: str) -> list[str]:
    return [path for path in (path_token(span.strip()) for span in RE_QUOTED.findall(item)) if path]


def unquoted(item: str) -> str:
    return RE_QUOTED.sub(lambda match: SPACE if path_token(match.group(1).strip()) else match.group(0), item)


def item_paths(item: str | None) -> list[str]:
    if not item:
        return []
    tokens = [path for path in (path_token(token) for token in RE_TOKEN.findall(unquoted(item))) if path]
    return quoted_paths(item) + [path for path in tokens if SPACE not in path]


def path_in(token: str, paths: Iterable[str]) -> bool:
    return any(path == token or path.endswith(SLASH + token) for path in paths)


def names_path(item: str | None, paths: Collection[str]) -> bool:
    return any(path_in(token, paths) for token in item_paths(item))
