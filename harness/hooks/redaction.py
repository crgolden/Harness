import functools
import json
import os
import re
from collections.abc import Callable, Iterable, Mapping, Sequence
from typing import Any

from harness.hooks import user_settings
from harness.shared import claude_code_protocol, claude_temp, deferred_pattern, json_fields, plain_words, session_home
from harness.shared.adapter_set import Adapters

REDACTED = "[redacted]"
KEPT_LEAD = r"\1" + REDACTED
SHORTEST_CREDENTIAL = 6
NUL = "\0"
REPLACEMENT = "\ufffd"
SURROGATES_REPLACED = "replace"
PART_JOIN = "\n"
NAME_AND_VALUE = "{name}: {value}"

CREDENTIAL_NAMES = (
    "TOKEN",
    "PAT",
    "PASSWORD",
    "PASSWD",
    "PASSPHRASE",
    "SECRET",
    "API_KEY",
    "ACCESS_KEY",
    "ACCOUNT_KEY",
    "PRIVATE_KEY",
    "SIGNING_KEY",
    "CREDENTIAL",
    "CREDENTIALS",
    "CONNECTION_STRING",
)
VALUE_NAMES = (
    "password",
    "passwd",
    "pwd",
    "passphrase",
    "secret",
    "token",
    "api_key",
    "access_key",
    "account_key",
    "private_key",
    "signing_key",
)
AUTHORIZATION_SCHEMES = ("bearer", "basic")
GITHUB_TOKEN_LEADS = ("gho_", "ghp_", "ghr_", "ghs_", "ghu_")
WEB_TOKEN_LEAD = "eyJ"
KEY_OPEN = "-----BEGIN {}PRIVATE KEY-----"
KEY_CLOSE = "-----END {}PRIVATE KEY-----"
KEY_KINDS = "[A-Z ]*"
SHORTEST_TOKEN_BODY = 20
TOKEN_BODY_LENGTH = "{" + str(SHORTEST_TOKEN_BODY) + ",}"
WORD_JOIN = "_"
EITHER = "|"

RE_CREDENTIAL_NAME = deferred_pattern.deferred(
    r"(?:\A|_)(?:" + EITHER.join(CREDENTIAL_NAMES).replace(WORD_JOIN, "_?") + r")(?:\Z|_)", re.IGNORECASE
)
RE_PRIVATE_KEY = deferred_pattern.deferred(
    KEY_OPEN.format(KEY_KINDS) + r".*?(?:" + KEY_CLOSE.format(KEY_KINDS) + r"|\Z)", re.DOTALL
)
RE_TOKEN_SHAPE = deferred_pattern.deferred(
    r"\b(?:"
    + EITHER.join(GITHUB_TOKEN_LEADS)
    + r")[A-Za-z0-9]"
    + TOKEN_BODY_LENGTH
    + r"|\bgithub_pat_\w{20,}|\bgl(?:sa|c|pat)[_-][\w-]{20,}|\bsk-[\w-]{20,}"
    + r"|\b"
    + WEB_TOKEN_LEAD
    + r"[\w-]+\.[\w-]+\.[\w-]*"
)
RE_NAMED_VALUE = deferred_pattern.deferred(
    r"((?:" + EITHER.join(VALUE_NAMES).replace(WORD_JOIN, "[_-]?") + r")"
    r"[\"']?\s*[=:]\s*[\"']?)[^\s\"';,&]{6,}",
    re.IGNORECASE,
)
RE_AUTHORIZATION = deferred_pattern.deferred(
    r"\b((?:" + EITHER.join(AUTHORIZATION_SCHEMES) + r")\s+)[\w.~+/=-]" + TOKEN_BODY_LENGTH, re.IGNORECASE
)
RE_URL_PASSWORD = deferred_pattern.deferred(r"(://[^/\s:@]+:)[^@\s/]+(?=@)")
WHOLE_SHAPES = (RE_PRIVATE_KEY, RE_TOKEN_SHAPE)
LED_SHAPES = (RE_NAMED_VALUE, RE_AUTHORIZATION, RE_URL_PASSWORD)


def workspace_settings_paths(environ: Mapping[str, str]) -> list[str]:
    try:
        folder = os.path.join(session_home.workspace_root(environ), claude_temp.CLAUDE_FOLDER)
    except session_home.WorkspaceUnknown:
        return []
    return [os.path.join(folder, name) for name in user_settings.PROJECT_SETTINGS_FILES]


def settings_paths(environ: Mapping[str, str]) -> list[str]:
    return list(dict.fromkeys([*user_settings.settings_paths(environ), *workspace_settings_paths(environ)]))


def settings_env(path: str, files: Any) -> dict[str, Any]:
    try:
        text = files.read_text(path)
    except FileNotFoundError:
        return {}
    return json_fields.mapping(json.loads(text.removeprefix(plain_words.BYTE_ORDER_MARK)), claude_code_protocol.ENV)


def credential_values(environments: Iterable[Mapping[str, Any]]) -> list[str]:
    found = {
        value
        for environment in environments
        for name, value in environment.items()
        if isinstance(value, str) and len(value) >= SHORTEST_CREDENTIAL and RE_CREDENTIAL_NAME.search(name)
    }
    return sorted(found, key=len, reverse=True)


def known_credentials(adapters: Adapters) -> list[str]:
    environ = adapters.environ
    return credential_values([environ, *(settings_env(path, adapters.files) for path in settings_paths(environ))])


def storable(text: str) -> str:
    whole = text.encode(errors=SURROGATES_REPLACED).decode()
    return whole.replace(NUL, REPLACEMENT)


def redacted(text: str, credentials: Sequence[str]) -> str:
    shown = storable(text)
    for value in credentials:
        shown = shown.replace(value, REDACTED)
    for shape in WHOLE_SHAPES:
        shown = shape.sub(REDACTED, shown)
    for shape in LED_SHAPES:
        shown = shape.sub(KEPT_LEAD, shown)
    return shown


def cleaner(adapters: Adapters) -> Callable[[str], str]:
    credentials = functools.cache(functools.partial(known_credentials, adapters))
    return lambda text: redacted(text, credentials())


def redacted_values(value: Any, clean: Callable[[str], str]) -> Any:
    if isinstance(value, str):
        return clean(value)
    if isinstance(value, dict):
        return {name: redacted_values(held, clean) for name, held in value.items()}
    if isinstance(value, list):
        return [redacted_values(held, clean) for held in value]
    return value


def value_text(value: object) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


def input_text(given: Mapping[str, Any]) -> str:
    return PART_JOIN.join(NAME_AND_VALUE.format(name=name, value=value_text(value)) for name, value in given.items())
