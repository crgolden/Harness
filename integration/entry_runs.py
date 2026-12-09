import dataclasses
import json
import os
import subprocess
import sys
from types import ModuleType
from typing import Any

from harness.shared import (
    claude_code_protocol,
    claude_temp,
    env_names,
    harness_root,
    python_args,
    session_home,
    text_lines,
    workspace_names,
)
from harness.testing import generated
from integration import checked_in

LEGACY_ENCODING = str(0)
MODULE_WORD_JOIN = "_"
SKILL_WORD_JOIN = "-"
REDIRECTED = (
    env_names.LOCALAPPDATA,
    env_names.USERPROFILE,
    env_names.TEMP,
    env_names.CLAUDE_CODE_TMPDIR,
    claude_temp.GATE_STATE_ROOT,
    claude_code_protocol.CONFIG_DIR_ENV,
    env_names.CLAUDE_PROJECT_DIR,
    session_home.WORKSPACE_VARIABLE,
)
DROPPED = (env_names.PYTHONIOENCODING, claude_code_protocol.SESSION_ENV, *env_names.HARNESS_SETTINGS)
BOARD = generated.host()


@dataclasses.dataclass(frozen=True)
class Launchers:
    root: str


ROOT = Launchers(**checked_in.module_data(__file__)).root


def skill_script(module: ModuleType) -> str:
    folder, script = os.path.split(str(module.__file__))
    skill = os.path.basename(folder).replace(MODULE_WORD_JOIN, SKILL_WORD_JOIN)
    return os.path.join(harness_root.SKILLS, skill, workspace_names.SCRIPTS_FOLDER, script)


def entry_environment(state: str, root: str = harness_root.ROOT) -> dict[str, str]:
    kept = {key: value for key, value in os.environ.items() if key not in DROPPED}
    handed = {env_names.HARNESS_ROOT: root, env_names.HARNESS_BOARD_URL: BOARD}
    return {**kept, **dict.fromkeys(REDIRECTED, state), **handed}


def unboarded(environment: dict[str, str]) -> dict[str, str]:
    return {key: value for key, value in environment.items() if key != env_names.HARNESS_BOARD_URL}


def legacy_encoding(environment: dict[str, str]) -> dict[str, str]:
    return {**environment, env_names.PYTHONUTF8: LEGACY_ENCODING}


def module_run(module: str, arguments: list[str], environment: dict[str, str]) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, python_args.MODULE_OPTION, module, *arguments],
        capture_output=True,
        text=True,
        encoding=text_lines.UTF8,
        cwd=harness_root.ROOT,
        env={**environment, env_names.PYTHONIOENCODING: text_lines.UTF8},
    )


def entry_run(launcher: str, sent: dict[str, Any], environment: dict[str, str]) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(
        [sys.executable, python_args.INLINE_OPTION, launcher],
        input=json.dumps(sent, ensure_ascii=False).encode(text_lines.UTF8),
        capture_output=True,
        env=environment,
    )
