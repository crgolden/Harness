import os
import sys

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"


def main() -> None:
    sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from harness.adapters import console_io, pipe_io
    from harness.shared import python_args, run_queue

    console_io.use_utf8_output()
    service = run_queue.Service(os.environ, pipe_io.wait_for, pipe_io.open_pipe, pipe_io.owned_by_this_account)
    code, text = run_queue.run(sys.argv[python_args.ARGUMENTS_START :], service)
    console_io.write_out(text + "\n")
    sys.exit(code)


if __name__ == RUN_NAME:
    main()
