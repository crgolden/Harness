import os
import sys

FIRST_SEARCH_PATH = 0
sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from harness.adapters import console_io
from harness.entries import live_adapters
from harness.hooks import triage_stop_check
from harness.shared import python_args


def main() -> None:
    out, err = triage_stop_check.respond(sys.stdin.buffer.read(), live_adapters.live())
    if out is not None:
        console_io.write_out(out)
    if err is not None:
        console_io.write_error(err)


if __name__ == python_args.SCRIPT_RUN_NAME:
    console_io.use_utf8_output()
    main()
