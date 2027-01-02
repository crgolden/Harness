import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import harness_root, python_args
from harness.skills.docs_audit import report


def main(arguments: list[str]) -> int:
    command = report.parser()
    options = command.parse_args(arguments)
    options.run = live_paths.argument(command, options.run)
    options.out = live_paths.argument(command, options.out)
    options.docs_root = live_paths.argument(command, options.docs_root)
    code, lines = report.run(options, live_paths.roots(), file_io, file_io.read_text(harness_root.REPORT_HEAD))
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
