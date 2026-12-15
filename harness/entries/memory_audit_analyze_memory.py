import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import exit_codes, python_args
from harness.skills.memory_audit import analyze_memory


def main(arguments: list[str]) -> int:
    command = analyze_memory.parser()
    options = command.parse_args(arguments)
    dirs = [live_paths.argument(command, folder) for folder in getattr(options, analyze_memory.DIRS_ARGUMENT)]
    console_io.write_out("".join(line + "\n" for line in analyze_memory.report(dirs, file_io)))
    return exit_codes.SUCCEEDED


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
