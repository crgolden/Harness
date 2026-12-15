import os
import sys

from harness.adapters import console_io, file_io
from harness.shared import exit_codes, python_args, session_home

COMMAND_INDEX = 0
DOC_NAME_INDEX = 1

USAGE = "usage: session_home_cli.py workspace | doc <a workspace doc>\n"
USAGE_EXIT = 2
DOC_ARGUMENTS = 2


def main(arguments: list[str]) -> int:
    if arguments == [session_home.WORKSPACE]:
        console_io.write_out(session_home.workspace_root(os.environ))
        return exit_codes.SUCCEEDED
    if len(arguments) == DOC_ARGUMENTS and arguments[COMMAND_INDEX] == session_home.DOC:
        found = session_home.workspace_doc(
            arguments[DOC_NAME_INDEX],
            session_home.workspace_root(os.environ),
            files=file_io,
            docs_folder=session_home.docs_folder_in(os.environ),
        )
        if found:
            console_io.write_out(found)
        return exit_codes.SUCCEEDED if found else exit_codes.FAILED
    console_io.write_error(USAGE)
    return USAGE_EXIT


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
