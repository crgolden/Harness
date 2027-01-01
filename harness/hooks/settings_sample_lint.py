import json
from collections.abc import Collection, Mapping
from typing import Any

from harness.shared import claude_code_protocol, env_names, plain_words, plugin_hooks, python_args

ENV = "env"
BACKGROUND_FLAGS = (claude_code_protocol.HANDLER_ASYNC, claude_code_protocol.HANDLER_ASYNC_REWAKE)
UNREADABLE = "{path} is no JSON object"
LACKS_LAUNCHER = "{path} lacks a committed launcher: {entry}"
NO_ROOT = "{path} sets no {name} in env, so its launchers find no clone"
CURRENT = "{path} holds every committed launcher and sets {name}"


def parsed(text: str | None) -> dict[str, Any] | None:
    if text is None:
        return None
    try:
        value = json.loads(text.removeprefix(plain_words.BYTE_ORDER_MARK))
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def handler_key(handler: object) -> str | None:
    if not isinstance(handler, dict):
        return None
    return json.dumps(
        [
            handler.get(claude_code_protocol.TYPE),
            handler.get(claude_code_protocol.COMMAND),
            handler.get(claude_code_protocol.HANDLER_ARGS),
            handler.get(claude_code_protocol.HANDLER_URL),
            [flag for flag in BACKGROUND_FLAGS if handler.get(flag) is True],
        ],
        sort_keys=True,
    )


def hook_groups(hooks: object) -> list[dict[str, Any]]:
    events = hooks.values() if isinstance(hooks, dict) else []
    return [group for groups in events if isinstance(groups, list) for group in groups if isinstance(group, dict)]


def handlers(hooks: object) -> set[str]:
    keys = (
        handler_key(handler) for group in hook_groups(hooks) for handler in group.get(claude_code_protocol.HOOKS) or []
    )
    return {key for key in keys if key is not None}


def lacked_entries(settings: dict[str, Any], held: Collection[str]) -> list[str]:
    return sorted(key for key in handlers(settings.get(claude_code_protocol.HOOKS)) if key not in held)


type Launchers = Mapping[str, tuple[str, str | None]]


def launcher_handler(launcher: str, background: str | None) -> dict[str, Any]:
    ran: dict[str, Any] = {} if background is None else {background: True}
    return {
        claude_code_protocol.TYPE: claude_code_protocol.COMMAND,
        claude_code_protocol.COMMAND: plugin_hooks.PYTHON,
        plugin_hooks.ARGS: [python_args.INLINE_OPTION, launcher],
        **ran,
    }


def launcher_settings(launchers: Launchers) -> dict[str, Any]:
    hooks = {
        event: [{claude_code_protocol.HOOKS: [launcher_handler(launcher, background)]}]
        for event, (launcher, background) in launchers.items()
    }
    return {claude_code_protocol.HOOKS: hooks}


def problems(path: str, sample: dict[str, Any] | None, launchers: Launchers) -> list[str]:
    if sample is None:
        return [UNREADABLE.format(path=path)]
    held = handlers(sample.get(claude_code_protocol.HOOKS))
    found = [
        LACKS_LAUNCHER.format(path=path, entry=entry) for entry in lacked_entries(launcher_settings(launchers), held)
    ]
    env = sample.get(ENV)
    root = env.get(env_names.HARNESS_ROOT) if isinstance(env, dict) else None
    if not isinstance(root, str) or not root.strip():
        found.append(NO_ROOT.format(path=path, name=env_names.HARNESS_ROOT))
    return found
