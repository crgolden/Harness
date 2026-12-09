import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

from harness.adapters import console_io
from harness.entries import live_adapters
from harness.shared import gate_status


def main(argv: list[str]) -> int:
    code, lines = gate_status.run(argv, gate_status.process_statuses(live_adapters.live()))
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
