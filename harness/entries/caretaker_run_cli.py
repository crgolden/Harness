import argparse
import functools
import json
import os
import sys
import time

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"
SECONDS_BETWEEN_READS = 1
PROGRAM = "claude"
RUN = "run"
COMMAND = "command"
NAME = "name"
DUE = "due"
BODY = "body"
SECTION_OPTION = "--section"
NO_PROGRAM = "no claude is on this account's PATH\n"
RUN_HELP = "read one event as JSON on standard input, run it and print how it ended"
FOLLOW_UP_HELP = "queue work for later; a name used again replaces the earlier one"
DUE_HELP = "an ISO 8601 time with its zone"
SECTION_HELP = "the section of the caretaker's instructions the later run follows"


def options(follow_up: str) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    commands = parser.add_subparsers(dest=COMMAND, required=True)
    commands.add_parser(RUN, help=RUN_HELP)
    later = commands.add_parser(follow_up, help=FOLLOW_UP_HELP)
    later.add_argument(NAME)
    later.add_argument(DUE, help=DUE_HELP)
    later.add_argument(BODY)
    later.add_argument(SECTION_OPTION, help=SECTION_HELP)
    return parser.parse_args()


def main() -> int:
    sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from harness.adapters import console_io, process_io
    from harness.entries import live_adapters
    from harness.hooks import caretaker_run
    from harness.shared import exit_codes, harness_root, messages

    console_io.use_utf8_output()
    given, adapters = options(caretaker_run.FOLLOW_UP), live_adapters.live()
    if given.command == caretaker_run.FOLLOW_UP:
        code, text = caretaker_run.follow_up(given.name, given.due, given.body, adapters, given.section)
        console_io.write_out(text + "\n")
        return code
    program = process_io.program_on_path(PROGRAM)
    if program is None:
        console_io.write_error(NO_PROGRAM)
        return exit_codes.FAILED
    place = caretaker_run.Place(
        adapters=adapters,
        program=program,
        python=sys.executable,
        root=harness_root.ROOT,
        pause=functools.partial(time.sleep, SECONDS_BETWEEN_READS),
        catalog=messages.process_catalog(adapters),
    )
    console_io.write_out(json.dumps(caretaker_run.kept_outcome(json.load(sys.stdin.buffer), place)) + "\n")
    return exit_codes.SUCCEEDED


if __name__ == RUN_NAME:
    sys.exit(main())
