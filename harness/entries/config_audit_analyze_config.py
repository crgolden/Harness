import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import python_args, text_lines
from harness.skills.config_audit import analyze_config


def main(arguments: list[str]) -> int:
    command = analyze_config.parser()
    options = command.parse_args(arguments)
    options.dump_dir = live_paths.argument(command, options.dump_dir)
    options.readers = live_paths.argument(command, options.readers)
    options.out = live_paths.argument(command, options.out)
    options.reference_file = [live_paths.argument(command, path) for path in options.reference_file]
    code, paragraphs = analyze_config.run(options, file_io)
    write = console_io.write_error if code else console_io.write_out
    write(text_lines.printed(paragraphs))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
