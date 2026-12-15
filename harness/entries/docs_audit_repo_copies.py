import os
import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import python_args
from harness.skills.docs_audit import repo_copies


def main(arguments: list[str]) -> int:
    command = repo_copies.parser()
    options = command.parse_args(arguments)
    workspace = live_paths.argument(command, options.workspace)
    repo_dir = live_paths.argument(command, os.path.join(workspace, options.repo))
    code, lines = repo_copies.run(repo_dir, options.phrases, file_io)
    write = console_io.write_error if code else console_io.write_out
    write("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
