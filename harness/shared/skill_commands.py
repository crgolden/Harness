import json
import os
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Protocol

from harness.shared import env_names, plain_words, session_home, workspace_names

NOT_CONFIGURED = (
    "no implementation is configured for the {skill} skill's {action} action: set {variable} to a JSON file mapping "
    "skills to actions to command lines (skills/skill-commands.sample.json shows the shape)"
)
UNREADABLE = "{path}, named by {variable}, cannot be read: {error}"
NOT_A_COMMAND = "{path} maps the {skill} skill's {action} action to {value}, which is no list of command-line words"
NO_WORKSPACE = "the workspace is unknown, so {variable}'s relative path cannot be resolved: {error}"
REFUSED_EXIT = 2
BOOTSTRAP = "run.py"
WORD_JOIN = " "
QUOTE = '"'


class CommandFiles(Protocol):
    def read_text(self, path: str) -> str: ...


@dataclass(frozen=True)
class Runnable:
    command: list[str]
    workspace: str


@dataclass(frozen=True)
class Refused:
    refusal: str


Resolved = Runnable | Refused


def refused(reason: str) -> Refused:
    return Refused(reason)


def map_path(environ: Mapping[str, str], workspace: str) -> str | None:
    named = environ.get(env_names.HARNESS_SKILL_COMMANDS)
    return os.path.join(workspace, named) if named else None


def command_of(document: object, skill: str, action: str) -> object:
    actions = document.get(skill) if isinstance(document, dict) else None
    return actions.get(action) if isinstance(actions, dict) else None


def command_words(value: object) -> list[str] | None:
    if not isinstance(value, list) or not value:
        return None
    words = [word for word in value if isinstance(word, str) and word.strip()]
    return words if len(words) == len(value) else None


def resolve(
    skill: str, action: str, arguments: Sequence[str], environ: Mapping[str, str], files: CommandFiles
) -> Resolved:
    try:
        workspace = session_home.workspace_root(environ)
    except session_home.WorkspaceUnknown as error:
        return refused(NO_WORKSPACE.format(variable=env_names.HARNESS_SKILL_COMMANDS, error=error))
    path = map_path(environ, workspace)
    if path is None:
        return refused(NOT_CONFIGURED.format(skill=skill, action=action, variable=env_names.HARNESS_SKILL_COMMANDS))
    try:
        document = json.loads(files.read_text(path).removeprefix(plain_words.BYTE_ORDER_MARK))
    except (OSError, ValueError) as error:
        return refused(UNREADABLE.format(path=path, variable=env_names.HARNESS_SKILL_COMMANDS, error=error))
    value = command_of(document, skill, action)
    if value is None:
        return refused(NOT_CONFIGURED.format(skill=skill, action=action, variable=env_names.HARNESS_SKILL_COMMANDS))
    words = command_words(value)
    if words is None:
        return refused(NOT_A_COMMAND.format(path=path, skill=skill, action=action, value=json.dumps(value)))
    return Runnable([*words, *arguments], workspace)


def bootstrap_skill(path: str) -> str | None:
    scripts = os.path.dirname(path)
    skill = os.path.dirname(scripts)
    if os.path.basename(path).lower() != BOOTSTRAP:
        return None
    if os.path.basename(scripts).lower() != workspace_names.SCRIPTS_FOLDER:
        return None
    if os.path.basename(os.path.dirname(skill)).lower() != workspace_names.SKILLS_FOLDER:
        return None
    return os.path.basename(skill) or None


def anchored(word: str, workspace: str) -> str:
    if word.lower().endswith(workspace_names.SCRIPT_SUFFIXES) and not os.path.isabs(word):
        return os.path.join(workspace, word)
    return word


def quoted(word: str) -> str:
    return QUOTE + word + QUOTE if any(character.isspace() for character in word) else word


def mapped_command(path: str, arguments: Sequence[str], environ: Mapping[str, str], files: CommandFiles) -> str | None:
    skill = bootstrap_skill(path)
    if skill is None or not arguments:
        return None
    action, *rest = arguments
    resolved = resolve(skill, action, rest, environ, files)
    if not isinstance(resolved, Runnable):
        return None
    return WORD_JOIN.join(quoted(anchored(word, resolved.workspace)) for word in resolved.command)
