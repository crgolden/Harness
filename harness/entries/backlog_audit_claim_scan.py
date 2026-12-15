import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import exit_codes, python_args, text_lines
from harness.skills.backlog_audit import claim_scan


def main(arguments: list[str]) -> int:
    command = claim_scan.parser()
    options = command.parse_args(arguments)
    options.doc = live_paths.argument(command, options.doc)
    options.out = live_paths.argument(command, options.out)
    console_io.write_out(text_lines.printed(claim_scan.run(options, file_io)))
    return exit_codes.SUCCEEDED


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
