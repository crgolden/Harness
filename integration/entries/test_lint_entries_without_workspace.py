import os
import sys

from harness.adapters import process_io
from harness.entries import hook_status_data_lint, messages_cli, messages_commands
from harness.shared import env_names, exit_codes, harness_root, python_args, session_home

WORKSPACE_VARIABLES = (session_home.WORKSPACE_VARIABLE, env_names.CLAUDE_PROJECT_DIR)


def without_workspace() -> dict[str, str]:
    return {name: value for name, value in os.environ.items() if name not in WORKSPACE_VARIABLES}


def run_entry(*arguments: str) -> process_io.ProcessRun:
    return process_io.run(
        [sys.executable, python_args.MODULE_OPTION, *arguments], cwd=harness_root.ROOT, env=without_workspace()
    )


def error_lines(done: process_io.ProcessRun) -> list[str] | None:
    return None if done.stderr is None else done.stderr.splitlines()


def test_must_judge_the_hook_status_data_with_no_workspace_set() -> None:
    done = run_entry(hook_status_data_lint.__name__)
    assert (done.returncode, error_lines(done)) == (exit_codes.SUCCEEDED, [])


def test_must_judge_the_shipped_messages_export_with_no_workspace_set() -> None:
    done = run_entry(messages_cli.__name__, messages_commands.CURRENT, harness_root.MESSAGES_DEFAULTS)
    assert (done.returncode, error_lines(done)) == (exit_codes.SUCCEEDED, [])
