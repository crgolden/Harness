import os
import sys

from harness.adapters import console_io, file_io
from harness.hooks import count_stop_questions
from harness.shared import session_home


def main(arguments: list[str]) -> int:
    default_root = count_stop_questions.project_transcripts(
        os.path.expanduser("~"), session_home.workspace_root(os.environ)
    )
    code, report = count_stop_questions.run(arguments, default_root, file_io)
    console_io.write_out(report + "\n")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
