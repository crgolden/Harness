import json
import os
import sys

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"


def main() -> None:
    sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from harness.adapters import console_io
    from harness.entries import live_adapters
    from harness.hooks import caretaker_hooks
    from harness.shared import messages

    console_io.use_utf8_output()
    adapters = live_adapters.live()
    _, name = sys.argv
    found = caretaker_hooks.respond(name, json.load(sys.stdin.buffer), adapters, messages.process_catalog(adapters))
    if found is not None:
        console_io.write_out(json.dumps(found))


if __name__ == RUN_NAME:
    main()
