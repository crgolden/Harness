import os
import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.hooks import apply_instruction_proposals
from harness.shared import python_args


def main(arguments: list[str]) -> int:
    code, report, usage = apply_instruction_proposals.run(arguments, file_io, live_paths.roots(), os.environ)
    console_io.write_lines(report)
    if usage is not None:
        console_io.write_error(usage)
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
