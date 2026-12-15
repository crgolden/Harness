import argparse
import os
import sys
from collections.abc import Sequence

from harness.adapters import console_io, file_io, process_io
from harness.shared import python_args, skill_commands, text_lines

SKILL_ARGUMENT = "skill"
ACTION_ARGUMENT = "action"
REST_ARGUMENT = "arguments"


def parser() -> argparse.ArgumentParser:
    found = argparse.ArgumentParser()
    found.add_argument(SKILL_ARGUMENT)
    found.add_argument(ACTION_ARGUMENT)
    found.add_argument(REST_ARGUMENT, nargs=argparse.REMAINDER)
    return found


def main(argv: Sequence[str]) -> int:
    options = parser().parse_args(argv)
    resolved = skill_commands.resolve(options.skill, options.action, options.arguments, os.environ, file_io)
    if isinstance(resolved, skill_commands.Refused):
        console_io.write_error(resolved.refusal + text_lines.LINE_END)
        return skill_commands.REFUSED_EXIT
    return process_io.run_attached(resolved.command, cwd=resolved.workspace)


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
