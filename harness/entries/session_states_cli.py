import os
import sys

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"


def main() -> None:
    sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from harness.adapters import console_io
    from harness.entries import live_adapters
    from harness.hooks import session_states

    console_io.use_utf8_output()
    console_io.write_out(session_states.report(live_adapters.live()) + "\n")


if __name__ == RUN_NAME:
    main()
