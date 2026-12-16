import json
import os
import sys

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"


def main() -> None:
    sys.path.insert(FIRST_SEARCH_PATH, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
    from harness.adapters import console_io
    from harness.entries import live_adapters, live_paths
    from harness.hooks import message_display_check
    from harness.shared import claude_code_protocol as protocol
    from harness.shared import messages

    try:
        event = json.load(sys.stdin)
        path = event.get(protocol.TRANSCRIPT_PATH) if isinstance(event, dict) else None
        adapters = live_adapters.live()
        output = message_display_check.respond(
            event, live_paths.payload_path(path), adapters, messages.process_catalog(adapters)
        )
        if output is not None:
            console_io.write_out(output)
    except Exception as hook_error:
        live_adapters.record(hook_error)


if __name__ == RUN_NAME:
    main()
