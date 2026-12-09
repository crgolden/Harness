import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from harness.adapters import console_io
from harness.entries import live_adapters
from harness.hooks import triage_stop_check


def main() -> None:
    out, err = triage_stop_check.respond(sys.stdin.buffer.read(), live_adapters.live())
    if out is not None:
        console_io.write_out(out)
    if err is not None:
        console_io.write_error(err)


if __name__ == "__main__":
    console_io.use_utf8_output()
    main()
