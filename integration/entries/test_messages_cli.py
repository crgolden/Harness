import os
import sys

from harness.adapters import process_io
from harness.entries import messages_cli, messages_commands
from harness.shared import env_names, exit_codes, harness_root, python_args, session_home

OVERRIDE_VARIABLES = (env_names.HARNESS_MESSAGES, env_names.PLUGIN_MESSAGES)


def environment() -> dict[str, str]:
    kept = {name: value for name, value in os.environ.items() if name not in OVERRIDE_VARIABLES}
    return {**kept, session_home.WORKSPACE_VARIABLE: harness_root.ROOT}


def run_entry(*arguments: str) -> process_io.ProcessRun:
    return process_io.run(
        [sys.executable, python_args.MODULE_OPTION, messages_cli.__name__, *arguments],
        cwd=harness_root.ROOT,
        env=environment(),
    )


def error_lines(done: process_io.ProcessRun) -> list[str] | None:
    return None if done.stderr is None else done.stderr.splitlines()


def test_must_load_every_hook_module_and_find_every_message_keyed_by_its_module() -> None:
    done = run_entry(messages_commands.CHECK)
    expected = messages_commands.VERDICT.format(messages_commands.PASSED)
    assert (done.returncode, done.stdout, error_lines(done)) == (exit_codes.SUCCEEDED, expected, [])
