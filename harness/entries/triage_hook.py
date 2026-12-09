import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from harness.adapters import console_io
from harness.entries import live_adapters
from harness.hooks import triage_check


def main() -> int:
    raw = sys.stdin.buffer.read().decode("utf-8", errors="replace")
    console_io.write_out(triage_check.respond(raw, sys.argv, live_adapters.live()))
    return 0


if __name__ == "__main__":
    console_io.use_utf8_output()
    sys.exit(main())
