import functools
import os
import sys

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"


def main() -> None:
    sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from harness.adapters import console_io
    from harness.entries import live_adapters
    from harness.hooks import redaction
    from harness.shared import gate_status, run_results

    console_io.use_utf8_output()
    adapters = live_adapters.live()
    clean = functools.partial(redaction.redacted_values, clean=redaction.cleaner(adapters))
    console_io.write_out(run_results.report(gate_status.process_statuses(adapters), clean) + "\n")


if __name__ == RUN_NAME:
    main()
