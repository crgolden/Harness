import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import python_args, text_lines
from harness.skills.backlog_audit import reconcile


def main(arguments: list[str]) -> int:
    command = reconcile.parser()
    options = command.parse_args(arguments)
    options.doc = live_paths.argument(command, options.doc)
    options.dump = live_paths.argument(command, options.dump)
    options.out = live_paths.argument(command, options.out)
    code, paragraphs = reconcile.run(options, file_io)
    console_io.write_out(text_lines.printed(paragraphs))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
