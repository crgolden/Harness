import sys
import time

from harness.adapters import console_io, file_io
from harness.entries import live_adapters
from harness.hooks import hook_latency_report
from harness.shared import claude_temp, python_args, text_lines
from harness.transcripts import session


def main(arguments: list[str]) -> int:
    adapters = live_adapters.live()
    roots = (claude_temp.account_root_of(adapters), claude_temp.stop_hook_state_root_of(adapters))
    projects = session.projects_folder(adapters.environ)
    code, paragraphs = hook_latency_report.run(
        arguments, projects, roots, hook_latency_report.BUDGETS_FILE, file_io, time.time()
    )
    console_io.write_out(text_lines.printed(paragraphs))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
