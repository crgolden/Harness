import os
import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import python_args, session_home, workspace_repos
from harness.skills.docs_audit import prose_lint


def main(arguments: list[str]) -> int:
    command = prose_lint.parser()
    options = command.parse_args(arguments)
    options.doc = live_paths.argument(command, options.doc)
    options.record = live_paths.argument(command, options.record)
    manifest = workspace_repos.manifest_path(os.environ, session_home.workspace_root(os.environ))
    code, lines = prose_lint.run(options, manifest, file_io)
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
