import functools
import json
import os
import sys
import time

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"
SECONDS_BETWEEN_READS = 1
RUN_ENTRY = "caretaker_run_cli.py"
RUN = "run"


def main() -> int:
    sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from harness.adapters import console_io, process_io
    from harness.entries import live_adapters
    from harness.hooks import session_command
    from harness.shared import exit_codes, harness_root

    console_io.use_utf8_output()
    run = [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), RUN_ENTRY), RUN]
    desk = session_command.Desk(
        adapters=live_adapters.live(),
        start=lambda event: process_io.start_detached(run, cwd=harness_root.ROOT, input_text=event),
        end=process_io.end_tree,
        pause=functools.partial(time.sleep, SECONDS_BETWEEN_READS),
    )
    console_io.write_out(json.dumps(session_command.carried_out(json.load(sys.stdin.buffer), desk)) + "\n")
    return exit_codes.SUCCEEDED


if __name__ == RUN_NAME:
    sys.exit(main())
