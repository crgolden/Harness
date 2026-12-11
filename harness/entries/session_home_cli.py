import os
import sys

from harness.adapters import console_io, file_io
from harness.shared import exit_codes, session_home

USAGE = "usage: session_home_cli.py workspace | doc <a workspace doc>\n"
USAGE_EXIT = 2
DOC_ARGUMENTS = 2


def main(arguments: list[str]) -> int:
    if arguments == [session_home.WORKSPACE]:
        console_io.write_out(session_home.workspace_root(os.environ))
        return exit_codes.SUCCEEDED
    if len(arguments) == DOC_ARGUMENTS and arguments[0] == session_home.DOC:
        found = session_home.workspace_doc(
            arguments[1],
            session_home.workspace_root(os.environ),
            files=file_io,
            docs_folder=session_home.docs_folder_in(os.environ),
        )
        if found:
            console_io.write_out(found)
        return 0 if found else 1
    console_io.write_error(USAGE)
    return USAGE_EXIT


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
