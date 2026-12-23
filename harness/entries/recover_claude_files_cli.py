import os
import sys
from datetime import datetime

from harness.adapters import console_io, file_io
from harness.entries import live_paths
from harness.shared import claude_temp, env_names, python_args, session_home, text_lines
from harness.shared import recover_claude_files as recovery
from harness.transcripts import session


def main(arguments: list[str]) -> int:
    profile = os.environ.get(env_names.USERPROFILE) or os.path.expanduser("~")
    places = recovery.Places(
        claude_temp.config_folder(os.environ, profile),
        session.projects_folder(os.environ, home=profile),
        session_home.workspace_root(os.environ),
        live_paths.roots(),
    )
    code, paragraphs = recovery.run(arguments, places, file_io, datetime.now().astimezone())
    console_io.write_out(recovery.PARAGRAPH_BREAK.join(paragraphs) + text_lines.LINE_END)
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
