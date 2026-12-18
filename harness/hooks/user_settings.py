import fnmatch
import json
import os
import re
from collections.abc import Mapping, Sequence

from harness.ports import TextFiles
from harness.shared import claude_code_protocol, claude_temp, env_names, os_names

FIRST_PART = 0
DRIVE_LETTER_LENGTH = 1
INCLUSIVE_END = 1

SETTINGS_JSON = "settings.json"
SETTINGS_LOCAL_JSON = "settings.local.json"
PROJECT_SETTINGS_FILES = (SETTINGS_JSON, SETTINGS_LOCAL_JSON)
PERMISSIONS = "permissions"
ALLOW = "allow"
HOME_ANCHOR = "~/"
ROOT_ANCHOR = "//"
ANY_DEPTH = "**"
RULE_SEPARATOR = "/"
BACKSLASH = "\\"
DRIVE_MARK = ":"
RULE_OPEN = "("
RULE_CLOSE = ")"
TOOL_GROUP = "tool"
BODY_GROUP = "body"
RE_TOOL_RULE = re.compile(
    r"\A(?P<"
    + TOOL_GROUP
    + r">[A-Za-z]+)"
    + re.escape(RULE_OPEN)
    + r"(?P<"
    + BODY_GROUP
    + r">.*)"
    + re.escape(RULE_CLOSE)
    + r"\Z"
)


def user_settings_path(environ: Mapping[str, str]) -> str:
    folder = environ.get(claude_code_protocol.CONFIG_DIR_ENV) or os.path.join(
        claude_temp.home_in(environ), claude_temp.CLAUDE_FOLDER
    )
    return os.path.join(folder, SETTINGS_JSON)


def settings_paths(environ: Mapping[str, str]) -> tuple[str, ...]:
    project = environ.get(env_names.CLAUDE_PROJECT_DIR)
    if not project or not project.strip():
        return (user_settings_path(environ),)
    folder = os.path.join(project, claude_temp.CLAUDE_FOLDER)
    return (user_settings_path(environ), *(os.path.join(folder, name) for name in PROJECT_SETTINGS_FILES))


def read_settings(path: str, files: TextFiles) -> object:
    try:
        return json.loads(files.read_text(path))
    except OSError, ValueError:
        return {}


def merged_allow(paths: Sequence[str], files: TextFiles) -> dict[str, object]:
    rules = [rule for path in paths for rule in allow_list(read_settings(path, files))]
    return {PERMISSIONS: {ALLOW: rules}}


def allow_list(settings: object) -> list[object]:
    permissions = settings.get(PERMISSIONS) if isinstance(settings, dict) else None
    rules = permissions.get(ALLOW) if isinstance(permissions, dict) else None
    return rules if isinstance(rules, list) else []


def allows_whole_tool(settings: object, tool: str) -> bool:
    return tool in allow_list(settings)


def allow_rules(settings: object, tool: str) -> tuple[str, ...]:
    bodies = []
    for rule in allow_list(settings):
        found = RE_TOOL_RULE.match(rule) if isinstance(rule, str) else None
        if found and found[TOOL_GROUP] == tool:
            bodies.append(found[BODY_GROUP])
    return tuple(bodies)


def rule_segments(body: str, home: str) -> list[str] | None:
    if body.startswith(HOME_ANCHOR):
        return path_segments(home) + [part for part in body[len(HOME_ANCHOR) :].split(RULE_SEPARATOR) if part]
    if body.startswith(ROOT_ANCHOR):
        parts = [part for part in body[len(ROOT_ANCHOR) :].split(RULE_SEPARATOR) if part]
        if (
            os.name == os_names.WINDOWS
            and parts
            and len(parts[FIRST_PART]) == DRIVE_LETTER_LENGTH
            and parts[FIRST_PART].isalpha()
        ):
            parts[FIRST_PART] = parts[FIRST_PART] + DRIVE_MARK
        return parts
    return None


def path_segments(path: str) -> list[str]:
    normal = os.path.normcase(os.path.abspath(path)).replace(BACKSLASH, RULE_SEPARATOR)
    return [part for part in normal.split(RULE_SEPARATOR) if part]


def segments_match(pattern: Sequence[str], path: Sequence[str]) -> bool:
    if not pattern:
        return not path
    head, *rest = pattern
    if head == ANY_DEPTH:
        return any(segments_match(rest, path[skip:]) for skip in range(len(path) + INCLUSIVE_END))
    if not path:
        return False
    first, *remaining = path
    return fnmatch.fnmatchcase(first, os.path.normcase(head)) and segments_match(rest, remaining)


def rule_reaches(body: str, path: str, home: str) -> bool:
    pattern = rule_segments(body, home)
    if pattern is None:
        return False
    target = path_segments(path)
    if segments_match(pattern, target):
        return True
    if not pattern:
        return False
    *leading, last = pattern
    return last == ANY_DEPTH and segments_match(leading, target)
