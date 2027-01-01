import functools
import os
import sys
import time

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"
SECONDS_BETWEEN_READS = 1


def main() -> None:
    sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from harness.adapters import console_io
    from harness.entries import live_adapters
    from harness.hooks import session_record
    from harness.shared import python_args

    console_io.use_utf8_output()
    records = session_record.process_records(live_adapters.live())
    pause = functools.partial(time.sleep, SECONDS_BETWEEN_READS)
    code = session_record.run(
        sys.argv[python_args.ARGUMENTS_START :], records, pause, lambda text: console_io.write_out_now(text + "\n")
    )
    sys.exit(code)


if __name__ == RUN_NAME:
    main()
