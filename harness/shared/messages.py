import functools
import json
import os
import string
from collections.abc import Callable, Iterable, Mapping
from types import ModuleType
from typing import Any, Protocol

from harness.shared import env_names, json_fields, plain_words, text_lines, workspace_names
from harness.shared.adapter_set import Adapters

KEY_JOIN = "."
FIELD_BREAKS = (".", "[")
UNKNOWN_KEY = "{key}: no message has this key"
FIXED_KEY = "{key}: a hook reads this message back, so it takes no override"
NOT_EXPORTED = "{key}: no message an override may change has this key"
NOT_TEXT = "{key}: the override is not text"
UNPARSABLE = "{key}: the override is no valid template ({error})"
PLACEHOLDERS_DIFFER = "{key}: the override's placeholders {found} differ from the default's {expected}"
NOT_A_MAPPING = "the override file is not an object of message keys"
WRONG_KEY = "{module}.{name}: its key is {key}, not {expected}"
PLACEHOLDER_JOIN = ", "
HOOKS_PACKAGE = "harness.hooks"
EXPORT_INDENT = 2
SCHEMA_FILE = "messages.schema.json"
STALE_EXPORT = "{path} is not the current export of the hook messages; run messages_cli.py export {path}"


class Message(str):
    key: str

    def __new__(cls, key: str, text: str) -> Message:
        made = super().__new__(cls, text)
        made.key = key
        return made


class Fixed(Message):
    pass


class Text(str):
    message: Message | None
    values: dict[str, object]
    parts: tuple[Text, ...]
    separator: str | None

    def __new__(
        cls,
        default: str,
        *,
        message: Message | None = None,
        values: Mapping[str, object] | None = None,
        parts: Iterable[Text] = (),
        separator: str | None = None,
    ) -> Text:
        made = super().__new__(cls, default)
        made.message, made.values, made.parts, made.separator = message, dict(values or {}), tuple(parts), separator
        return made


def text(message: Message, /, **values: object) -> Text:
    return Text(message.format(**values), message=message, values=values)


def join_parts(separator: str | None, parts: Iterable[str]) -> str:
    return "".join(parts) if separator is None else separator.join(parts)


def joined(separator: str, parts: Iterable[Text]) -> Text:
    listed = tuple(parts)
    return Text(join_parts(separator, listed), parts=listed, separator=separator)


def concatenated(first: Text, *rest: Text | None) -> Text:
    listed = (first, *(part for part in rest if part is not None))
    return Text(join_parts(None, listed), parts=listed)


def holds(value: Text, message: Message) -> bool:
    if value.message is not None and value.message.key == message.key:
        return True
    nested = (*value.parts, *(item for item in value.values.values() if isinstance(item, Text)))
    return any(holds(part, message) for part in nested)


DATA_KEY = "key"
DATA_VALUES = "values"
DATA_PARTS = "parts"
DATA_SEPARATOR = "separator"
DATA_DEFAULT = "default"


def value_data(value: object) -> object:
    return as_data(value) if isinstance(value, Text) else {DATA_DEFAULT: value}


def as_data(value: Text) -> dict[str, object]:
    if value.message is not None:
        return {
            DATA_KEY: value.message.key,
            DATA_VALUES: {name: value_data(item) for name, item in value.values.items()},
        }
    if value.parts:
        return {DATA_PARTS: [as_data(part) for part in value.parts], DATA_SEPARATOR: value.separator}
    return {DATA_DEFAULT: str.__str__(value)}


def is_plain_data(data: object) -> bool:
    return isinstance(data, dict) and set(data) == {DATA_DEFAULT}


def from_data(data: object, registry: Mapping[str, Message]) -> Text | None:
    if not isinstance(data, dict):
        return None
    if DATA_KEY in data:
        return message_from_data(data, registry)
    if DATA_PARTS in data:
        return parts_from_data(data, registry)
    default = data.get(DATA_DEFAULT)
    return Text(default) if isinstance(default, str) else None


def message_from_data(data: dict[Any, Any], registry: Mapping[str, Message]) -> Text | None:
    message, values = registry.get(str(data[DATA_KEY])), data.get(DATA_VALUES)
    if message is None or not isinstance(values, dict) or not placeholders(message) <= set(values):
        return None
    plain = {str(name): item[DATA_DEFAULT] for name, item in values.items() if is_plain_data(item)}
    nested = {str(name): from_data(item, registry) for name, item in values.items() if not is_plain_data(item)}
    if any(item is None for item in nested.values()):
        return None
    return text(message, **plain, **nested)


def parts_from_data(data: dict[Any, Any], registry: Mapping[str, Message]) -> Text | None:
    parts = data.get(DATA_PARTS)
    separator = data.get(DATA_SEPARATOR)
    rebuilt_parts = [from_data(part, registry) for part in parts] if isinstance(parts, list) else [None]
    rebuilt = [part for part in rebuilt_parts if part is not None]
    if len(rebuilt) != len(rebuilt_parts) or not rebuilt:
        return None
    if separator is None:
        return concatenated(*rebuilt)
    return joined(separator, rebuilt) if isinstance(separator, str) else None


def rendered_value(value: object, catalog: Mapping[str, object]) -> object:
    return render(value, catalog) if isinstance(value, Text) else value


def render(value: Text, catalog: Mapping[str, object]) -> str:
    if value.message is not None:
        values = {name: rendered_value(item, catalog) for name, item in value.values.items()}
        return template_text(value.message, catalog).format(**values)
    if value.parts:
        return join_parts(value.separator, [render(part, catalog) for part in value.parts])
    return str.__str__(value)


class CatalogFiles(Protocol):
    def read_text(self, path: str) -> str: ...


def field_root(field: str) -> str:
    cut = min((field.index(mark) for mark in FIELD_BREAKS if mark in field), default=len(field))
    return field[:cut]


def placeholders(text: str) -> frozenset[str]:
    return frozenset(field_root(field) for _, field, _, _ in string.Formatter().parse(text) if field is not None)


def module_key(module: str, name: str) -> str:
    return plain_words.after_last(module, KEY_JOIN) + KEY_JOIN + name


def registered(modules: Iterable[ModuleType]) -> dict[str, Message]:
    found: dict[str, Message] = {}
    for module in modules:
        for value in vars(module).values():
            if isinstance(value, Message):
                found[value.key] = value
    return found


def key_problems(modules: Iterable[ModuleType]) -> list[str]:
    found: list[str] = []
    for module in modules:
        for name, value in vars(module).items():
            expected = module_key(module.__name__, name)
            if isinstance(value, Message) and value.key != expected:
                found.append(WRONG_KEY.format(module=module.__name__, name=name, key=value.key, expected=expected))
    return found


def template_problem(key: str, text: object, default: Message) -> str | None:
    if not isinstance(text, str):
        return NOT_TEXT.format(key=key)
    try:
        found = placeholders(text)
    except ValueError as error:
        return UNPARSABLE.format(key=key, error=error)
    expected = placeholders(default)
    if found != expected:
        return PLACEHOLDERS_DIFFER.format(
            key=key, found=PLACEHOLDER_JOIN.join(sorted(found)), expected=PLACEHOLDER_JOIN.join(sorted(expected))
        )
    return None


def problems(overrides: Mapping[str, object], registry: Mapping[str, Message]) -> list[str]:
    found: list[str] = []
    for key, text in overrides.items():
        default = registry.get(key)
        if default is None:
            found.append(UNKNOWN_KEY.format(key=key))
            continue
        if isinstance(default, Fixed):
            found.append(FIXED_KEY.format(key=key))
            continue
        problem = template_problem(key, text, default)
        if problem is not None:
            found.append(problem)
    return found


def module_names(package: str, file_names: Iterable[str]) -> list[str]:
    return [
        package + KEY_JOIN + name.removesuffix(workspace_names.PYTHON_SUFFIX)
        for name in sorted(file_names)
        if name.endswith(workspace_names.PYTHON_SUFFIX)
    ]


def template(registry: Mapping[str, Message], schema: str | None = None) -> str:
    named = {json_fields.SCHEMA_KEY: schema} if schema is not None else {}
    defaults = {key: str(registry[key]) for key in sorted(registry) if not isinstance(registry[key], Fixed)}
    return json.dumps({**named, **defaults}, indent=EXPORT_INDENT, ensure_ascii=False) + text_lines.LINE_END


def export_problems(shipped: str | None, expected: str, path: str) -> list[str]:
    return [] if shipped == expected else [STALE_EXPORT.format(path=path)]


def check(text: str | None, modules: Iterable[ModuleType]) -> list[str]:
    loaded = list(modules)
    found = key_problems(loaded)
    if text is None:
        return found
    try:
        overrides = parse_override(text)
    except ValueError as error:
        return [*found, str(error)]
    return found + problems(overrides, registered(loaded))


def exported_problem(key: str, value: object, default: object) -> str | None:
    if not isinstance(default, str):
        return NOT_EXPORTED.format(key=key)
    return template_problem(key, value, Message(key, default))


def problems_against_export(text: str, exported: str) -> list[str]:
    try:
        overrides, defaults = parse_override(text), parse_override(exported)
    except ValueError as error:
        return [str(error)]
    judged = (exported_problem(key, value, defaults.get(key)) for key, value in overrides.items())
    return [problem for problem in judged if problem is not None]


def template_text(message: Message, catalog: Mapping[str, object]) -> str:
    text = catalog.get(message.key)
    if (
        not isinstance(message, Fixed)
        and isinstance(text, str)
        and template_problem(message.key, text, message) is None
    ):
        return text
    return str.__str__(message)


def override_path(environ: Mapping[str, str], workspace: Callable[[], str]) -> str | None:
    for name in (env_names.HARNESS_MESSAGES, env_names.PLUGIN_MESSAGES):
        value = environ.get(name)
        named = value.strip() if value is not None else None
        if named:
            return named if os.path.isabs(named) else os.path.join(workspace(), named)
    return None


def parse_override(text: str) -> dict[str, object]:
    loaded = json.loads(text.removeprefix(plain_words.BYTE_ORDER_MARK))
    if not isinstance(loaded, dict):
        raise ValueError(NOT_A_MAPPING)
    return {key: value for key, value in loaded.items() if key != json_fields.SCHEMA_KEY}


def load_catalog(environ: Mapping[str, str], workspace: Callable[[], str], files: CatalogFiles) -> dict[str, object]:
    path = override_path(environ, workspace)
    if path is None:
        return {}
    return parse_override(files.read_text(path))


def process_catalog(adapters: Adapters) -> dict[str, object]:
    from harness.shared import session_home

    try:
        return load_catalog(
            adapters.environ, functools.partial(session_home.workspace_root, adapters.environ), adapters.files
        )
    except OSError, ValueError, session_home.WorkspaceUnknown:
        return {}
