import os
import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import python_args, session_home, text_lines
from harness.skills.memory_audit import doc_refs


def main(arguments: list[str]) -> int:
    command = doc_refs.parser()
    options = command.parse_args(arguments)
    docs_dir = live_paths.argument(command, getattr(options, doc_refs.DOCS_ARGUMENT))
    extra = [live_paths.argument(command, path) for path in getattr(options, doc_refs.EXTRA_ARGUMENT)]
    code, lines = doc_refs.run(docs_dir, extra, file_io, session_home.guide_folder_in(os.environ))
    console_io.write_out(text_lines.printed(lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
