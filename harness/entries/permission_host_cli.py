import argparse
import os
import sys
import threading

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"
PATIENCE = "patience"
AT_ONCE = 0
PATIENCE_HELP = "the seconds a call is left to whoever may answer it elsewhere before it is denied"


def main() -> None:
    sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from harness.adapters import console_io
    from harness.shared import permission_host

    parser = argparse.ArgumentParser()
    parser.add_argument(PATIENCE, nargs=argparse.OPTIONAL, type=int, default=AT_ONCE, help=PATIENCE_HELP)
    patience = parser.parse_args().patience
    console_io.use_utf8_output()
    for line in sys.stdin.buffer:
        answer = permission_host.answer(line)
        if answer is None:
            continue
        if patience and permission_host.operator_may_answer(line):
            late = threading.Timer(patience, console_io.write_out_now, [answer + "\n"])
            late.daemon = True
            late.start()
        else:
            console_io.write_out_now(answer + "\n")


if __name__ == RUN_NAME:
    main()
