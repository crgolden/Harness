import dataclasses
import os
import sys

from harness.adapters import process_io
from harness.entries import messages_cli, messages_commands
from harness.shared import env_names, exit_codes, harness_root, messages, python_args, session_home, text_lines
from integration import checked_in

OVERRIDE_VARIABLES = (env_names.HARNESS_MESSAGES, env_names.PLUGIN_MESSAGES)


@dataclasses.dataclass(frozen=True)
class Layout:
    folder: str
    unknown: str
    key: str


LAYOUT = Layout(**checked_in.module_data(__file__))
NAMED = os.path.join(LAYOUT.folder, LAYOUT.unknown)
UNKNOWN = os.path.join(harness_root.INTEGRATION_DATA, NAMED)
PROBLEM = messages.UNKNOWN_KEY.format(key=LAYOUT.key) + text_lines.LINE_END


def environment() -> dict[str, str]:
    kept = {name: value for name, value in os.environ.items() if name not in OVERRIDE_VARIABLES}
    return {**kept, session_home.WORKSPACE_VARIABLE: harness_root.ROOT}


def run_entry(*arguments: str, extra: dict[str, str] | None = None) -> process_io.ProcessRun:
    return process_io.run(
        [sys.executable, python_args.MODULE_OPTION, messages_cli.__name__, *arguments],
        cwd=harness_root.ROOT,
        env={**environment(), **(extra or {})},
    )


def error_lines(done: process_io.ProcessRun) -> list[str] | None:
    return None if done.stderr is None else done.stderr.splitlines()


def test_must_read_a_relative_override_the_setting_names_against_the_workspace() -> None:
    extra = {env_names.HARNESS_MESSAGES: NAMED, session_home.WORKSPACE_VARIABLE: harness_root.INTEGRATION_DATA}
    done = run_entry(messages_commands.CHECK, extra=extra)
    assert (done.returncode, done.stdout) == (
        exit_codes.FAILED,
        PROBLEM + messages_commands.VERDICT.format(messages_commands.FAILED),
    )


def test_must_load_every_hook_module_and_find_every_message_keyed_by_its_module() -> None:
    done = run_entry(messages_commands.CHECK)
    expected = messages_commands.VERDICT.format(messages_commands.PASSED)
    assert (done.returncode, done.stdout, error_lines(done)) == (exit_codes.SUCCEEDED, expected, [])


def test_must_name_an_override_key_no_hook_message_has() -> None:
    done = run_entry(messages_commands.CHECK, UNKNOWN)
    assert (done.returncode, done.stdout) == (
        exit_codes.FAILED,
        PROBLEM + messages_commands.VERDICT.format(messages_commands.FAILED),
    )
