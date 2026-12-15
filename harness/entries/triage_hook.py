import os
import sys

FIRST_SEARCH_PATH = 0
sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from harness.adapters import console_io
from harness.entries import live_adapters
from harness.hooks import triage_check
from harness.shared import exit_codes, python_args, text_lines


def main() -> int:
    raw = sys.stdin.buffer.read().decode(text_lines.UTF8, errors=text_lines.REPLACE)
    console_io.write_out(triage_check.respond(raw, sys.argv, live_adapters.live()))
    return exit_codes.SUCCEEDED


if __name__ == python_args.SCRIPT_RUN_NAME:
    console_io.use_utf8_output()
    sys.exit(main())
