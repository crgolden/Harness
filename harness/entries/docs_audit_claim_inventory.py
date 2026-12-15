import os
import sys

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import python_args, session_home, workspace_repos
from harness.skills.docs_audit import claim_inventory


def main(arguments: list[str]) -> int:
    command = claim_inventory.parser()
    options = command.parse_args(arguments)
    options.doc = live_paths.argument(command, options.doc)
    options.workspace = live_paths.argument(command, options.workspace or file_io.cwd())
    folder = session_home.docs_folder_in(os.environ)
    configured = (
        session_home.workspace_doc(folder, options.workspace, must_exist=False, docs_folder=folder) if folder else None
    )
    options.docs_root = live_paths.argument(command, options.docs_root or configured)
    options.guides = options.guides or session_home.guide_folder_in(os.environ)
    options.manifest = workspace_repos.manifest_path(os.environ, options.workspace)
    options.out = live_paths.argument(command, options.out)
    code, lines = claim_inventory.run(options, file_io)
    write = console_io.write_error if code else console_io.write_out
    write("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
