import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

import harness
from harness import (
    adapters,
    failed_launches,
    launch_dispatcher,
    launch_prompt,
    launch_session_start,
    launch_stop,
    shared,
)
from harness.adapters import appending_io, launch_failure_io
from harness.shared import claude_code_protocol as protocol
from harness.shared import exit_codes, harness_root, os_names, text_lines
from harness.testing import generated
from integration.entry_runs import entry_environment

LAUNCHERS = [
    (launch_dispatcher, protocol.PRE_TOOL_USE),
    (launch_prompt, protocol.USER_PROMPT_SUBMIT),
    (launch_session_start, protocol.SESSION_START),
    (launch_stop, protocol.STOP_EVENT),
]


def copied(module: ModuleType, clone: Path) -> str:
    source = str(module.__file__)
    target = clone / os.path.relpath(source, harness_root.ROOT)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(source, target)
    return str(target)


def launched(launcher: str, event: str, state: Path) -> subprocess.CompletedProcess[bytes]:
    sent = {
        protocol.HOOK_EVENT_NAME: event,
        protocol.SESSION_ID: generated.session_id(),
        protocol.TOOL_NAME: generated.uppercase_token(),
        protocol.PROMPT: launch_prompt.GOAL_LINE + generated.text(),
    }
    return subprocess.run(
        [sys.executable, launcher],
        input=json.dumps(sent).encode(text_lines.UTF8),
        capture_output=True,
        env=entry_environment(str(state)),
    )


def logged_stages(state: Path) -> list[bool]:
    logs = [log for folder in state.rglob(failed_launches.FOLDER) for log in folder.iterdir()]
    lines = [line for log in logs for line in log.read_text(text_lines.UTF8).splitlines()]
    return [failed_launches.LOAD_FAILED in line for line in lines]


@pytest.mark.parametrize(("launcher", "event"), LAUNCHERS)
def test_must_log_a_hook_that_could_not_load_with_the_standard_library_alone(
    launcher: ModuleType, event: str, tmp_path: Path
) -> None:
    clone, state = tmp_path / generated.lowercase_token(), tmp_path / generated.uppercase_token()
    copied(harness, clone)
    copied(adapters, clone)
    copied(failed_launches, clone)
    copied(launch_failure_io, clone)
    copied(appending_io, clone)
    copied(shared, clone)
    copied(os_names, clone)
    done = launched(copied(launcher, clone), event, state)
    assert (done.returncode, bool(done.stdout), logged_stages(state)) == (exit_codes.SUCCEEDED, True, [True])


@pytest.mark.parametrize(("launcher", "event"), LAUNCHERS)
def test_control_a_failure_it_cannot_log_is_still_answered(launcher: ModuleType, event: str, tmp_path: Path) -> None:
    copied(harness, tmp_path)
    done = launched(copied(launcher, tmp_path), event, tmp_path)
    assert (done.returncode, bool(done.stdout), logged_stages(tmp_path)) == (exit_codes.SUCCEEDED, True, [])
