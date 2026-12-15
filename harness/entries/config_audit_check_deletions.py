import sys

from harness.adapters import console_io, file_io, process_io
from harness.entries import live_paths
from harness.shared import python_args, text_lines
from harness.skills.config_audit import check_deletions


def main(arguments: list[str]) -> int:
    command = check_deletions.parser()
    options = command.parse_args(arguments)
    options.plan = live_paths.argument(command, options.plan)
    options.repo_root = live_paths.argument(command, options.repo_root)
    code, paragraphs = check_deletions.run(options, file_io, process_io)
    console_io.write_out(text_lines.printed(paragraphs))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
