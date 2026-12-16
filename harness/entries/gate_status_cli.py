import os
import sys

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"
ARGUMENTS_START = 1


def main(argv: list[str]) -> int:
    sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from harness.adapters import console_io
    from harness.entries import live_adapters
    from harness.shared import gate_status

    code, lines = gate_status.run(argv, gate_status.process_statuses(live_adapters.live()))
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == RUN_NAME:
    sys.exit(main(sys.argv[ARGUMENTS_START:]))
