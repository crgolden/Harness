import json
import os
from typing import Protocol

from harness.shared import claude_code_protocol, env_names, harness_root, text_lines

PLUGIN_ROOT = "${CLAUDE_PLUGIN_ROOT}"
USER_CONFIG = "userConfig"
MISSING_LAUNCHER = "{path} is named by the launchers table but the clone holds no such file"
NO_MESSAGES_OPTION = "{path} offers no {option} option in userConfig, which the hooks read"
UNREADABLE_MANIFEST = "{path} is no JSON object"
PYTHON = "python"
COMMAND_TYPE = "command"
ARGS = "args"
EVERY_TOOL = "*"
PATH_JOIN = "/"
PACKAGE_FOLDER = os.path.basename(harness_root.PACKAGE)
STALE = "{path} is not what the launchers table writes: run python harness/entries/plugin_hooks_cli.py --write"
CURRENT = "{path} matches the launchers table"
ENTRIES_FOLDER = "entries"
INDENT = 2
DISPATCHER = (PACKAGE_FOLDER, "launch_dispatcher.py")
type Launcher = tuple[str, tuple[str, ...], bool, str | None]

LAUNCHERS: tuple[Launcher, ...] = (
    (claude_code_protocol.PRE_TOOL_USE, DISPATCHER, True, None),
    (claude_code_protocol.POST_TOOL_USE, DISPATCHER, True, None),
    (claude_code_protocol.POST_TOOL_BATCH, DISPATCHER, False, claude_code_protocol.HANDLER_ASYNC),
    (claude_code_protocol.SESSION_START, (PACKAGE_FOLDER, "launch_session_start.py"), False, None),
    (claude_code_protocol.STOP_EVENT, (PACKAGE_FOLDER, "launch_stop.py"), False, None),
    (claude_code_protocol.USER_PROMPT_SUBMIT, (PACKAGE_FOLDER, "launch_prompt.py"), False, None),
    (claude_code_protocol.MESSAGE_DISPLAY, (PACKAGE_FOLDER, ENTRIES_FOLDER, "message_display_hook.py"), False, None),
    (
        claude_code_protocol.PERMISSION_REQUEST,
        (PACKAGE_FOLDER, ENTRIES_FOLDER, "permission_request_hook.py"),
        True,
        None,
    ),
    (
        claude_code_protocol.FILE_CHANGED,
        (PACKAGE_FOLDER, ENTRIES_FOLDER, "file_changed_hook.py"),
        False,
        claude_code_protocol.HANDLER_ASYNC_REWAKE,
    ),
)
WAITS_FOR_THE_OPERATOR = (claude_code_protocol.PERMISSION_REQUEST,)


def launcher_path(parts: tuple[str, ...]) -> str:
    return PATH_JOIN.join((PLUGIN_ROOT, *parts))


def handler(parts: tuple[str, ...], background: str | None) -> dict[str, object]:
    ran: dict[str, object] = {} if background is None else {background: True}
    return {
        claude_code_protocol.TYPE: COMMAND_TYPE,
        claude_code_protocol.COMMAND: PYTHON,
        ARGS: [launcher_path(parts)],
        **ran,
    }


def entry(parts: tuple[str, ...], every_tool: bool, background: str | None) -> dict[str, object]:
    matched: dict[str, object] = {claude_code_protocol.MATCHER: EVERY_TOOL} if every_tool else {}
    return {**matched, claude_code_protocol.HOOKS: [handler(parts, background)]}


def document() -> dict[str, dict[str, list[dict[str, object]]]]:
    return {
        claude_code_protocol.HOOKS: {
            event: [entry(parts, every_tool, background)] for event, parts, every_tool, background in LAUNCHERS
        }
    }


def text() -> str:
    return json.dumps(document(), indent=INDENT) + text_lines.LINE_END


class PluginFiles(Protocol):
    def is_file(self, path: str) -> bool: ...
    def read_text(self, path: str) -> str: ...


def hooks_problems(path: str, files: PluginFiles) -> list[str]:
    current = files.is_file(path) and files.read_text(path) == text()
    return [] if current else [STALE.format(path=path)]


def launcher_problems(root: str, files: PluginFiles) -> list[str]:
    paths = [os.path.join(root, *parts) for _, parts, _, _ in LAUNCHERS]
    return [MISSING_LAUNCHER.format(path=path) for path in dict.fromkeys(paths) if not files.is_file(path)]


def manifest_problems(path: str, files: PluginFiles) -> list[str]:
    try:
        manifest = json.loads(files.read_text(path)) if files.is_file(path) else None
    except ValueError:
        manifest = None
    if not isinstance(manifest, dict):
        return [UNREADABLE_MANIFEST.format(path=path)]
    options = manifest.get(USER_CONFIG)
    if isinstance(options, dict) and env_names.PLUGIN_MESSAGES_OPTION in options:
        return []
    return [NO_MESSAGES_OPTION.format(path=path, option=env_names.PLUGIN_MESSAGES_OPTION)]


def problems(root: str, hooks_path: str, manifest_path: str, files: PluginFiles) -> list[str]:
    return hooks_problems(hooks_path, files) + launcher_problems(root, files) + manifest_problems(manifest_path, files)
