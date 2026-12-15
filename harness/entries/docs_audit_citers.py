import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import python_args
from harness.skills.docs_audit import citers


def main(arguments: list[str]) -> int:
    command = citers.parser()
    options = command.parse_args(arguments)
    options.doc = live_paths.argument(command, options.doc)
    options.docs_root = live_paths.argument(command, options.docs_root)
    options.workspace = live_paths.argument(command, options.workspace)
    options.record = live_paths.argument(command, options.record)
    code, lines = citers.run(options, file_io)
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
