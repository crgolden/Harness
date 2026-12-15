import os
import sys

from harness.adapters import console_io, process_io
from harness.entries import live_paths, repos_audit_context
from harness.shared import python_args, session_home
from harness.skills.repos_audit import inventory

GITLEAKS = "gitleaks"


def main(arguments: list[str]) -> int:
    parser = inventory.parser()
    options = parser.parse_args(arguments)
    options.run = live_paths.argument(parser, options.run)
    options.private_terms = live_paths.argument(parser, options.private_terms)
    options.gitleaks = options.gitleaks or process_io.program_on_path(GITLEAKS)
    options.private_docs = inventory.private_docs_of(
        session_home.docs_folder_in(os.environ), session_home.guide_folder_in(os.environ)
    )
    code, lines = inventory.run(options, repos_audit_context.audit())
    write = console_io.write_error if code else console_io.write_out
    write("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
