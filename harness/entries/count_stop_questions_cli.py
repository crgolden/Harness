import sys

from harness.adapters import console_io, file_io
from harness.entries import live_adapters
from harness.hooks import count_stop_questions
from harness.shared import python_args, session_home
from harness.transcripts import session


def main(arguments: list[str]) -> int:
    environ = live_adapters.live().environ
    default_root = session.workspace_projects(session_home.workspace_root(environ), environ)
    code, report = count_stop_questions.run(arguments, default_root, file_io)
    console_io.write_out(report + "\n")
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
