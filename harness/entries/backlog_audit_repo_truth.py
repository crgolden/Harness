import sys

from harness.adapters import console_io, file_io, process_io
from harness.entries import live_paths
from harness.shared import exit_codes, python_args
from harness.skills.backlog_audit import repo_truth


def main(arguments: list[str]) -> int:
    command = repo_truth.parser()
    parsed = command.parse_args(arguments)
    parsed.root = live_paths.argument(command, parsed.root)
    parsed.out = live_paths.argument(command, parsed.out)
    lines = repo_truth.run(repo_truth.options_of(parsed), file_io, process_io)
    console_io.write_out("".join(line + "\n" for line in lines))
    return exit_codes.SUCCEEDED


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
