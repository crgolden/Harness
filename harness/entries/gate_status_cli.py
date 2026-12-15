import os
import sys

FIRST_SEARCH_PATH = 0
sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from harness.adapters import console_io
from harness.entries import live_adapters
from harness.shared import gate_status, python_args


def main(argv: list[str]) -> int:
    code, lines = gate_status.run(argv, gate_status.process_statuses(live_adapters.live()))
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
