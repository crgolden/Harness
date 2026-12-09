import os
import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import session_home
from harness.skills.docs_audit import prose_lint


def main(arguments: list[str]) -> int:
    command = prose_lint.parser()
    options = command.parse_args(arguments)
    options.doc = live_paths.argument(command, options.doc)
    options.record = live_paths.argument(command, options.record)
    code, lines = prose_lint.run(options, session_home.workspace_root(os.environ), file_io)
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
