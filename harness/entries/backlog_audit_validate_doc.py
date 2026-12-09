import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import text_lines
from harness.skills.backlog_audit import validate_doc


def main(arguments: list[str]) -> int:
    command = validate_doc.parser()
    options = command.parse_args(arguments)
    options.doc = live_paths.argument(command, options.doc)
    options.assertions = live_paths.argument(command, options.assertions)
    code, paragraphs = validate_doc.run(options, file_io)
    console_io.write_out(text_lines.printed(paragraphs))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
