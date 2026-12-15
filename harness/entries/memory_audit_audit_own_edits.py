import os
import sys

from harness.adapters import console_io, file_io, process_io
from harness.entries import live_paths
from harness.shared import cli_paths, python_args
from harness.skills.memory_audit import audit_own_edits

REFUSED = "audit_own_edits refused: {refusal}\n"


def main(arguments: list[str]) -> int:
    command = audit_own_edits.parser()
    options = command.parse_args(arguments)
    repo = live_paths.argument(command, getattr(options, audit_own_edits.REPO_ARGUMENT))
    try:
        paths = [
            live_paths.confined(os.path.join(repo, path), [repo])
            for path in getattr(options, audit_own_edits.PATHS_ARGUMENT)
        ]
    except ValueError as refusal:
        console_io.write_error(REFUSED.format(refusal=refusal))
        return cli_paths.USAGE_EXIT
    code, lines = audit_own_edits.run(audit_own_edits.Options(repo, paths, options.staged), file_io, process_io)
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
