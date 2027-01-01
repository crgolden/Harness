import functools
import json
import os
import sys
import time

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"
SECONDS_BETWEEN_READS = 1


def main() -> None:
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.path.insert(FIRST_SEARCH_PATH, root)
    from harness.adapters import started_version_io

    started_version_io.hold(root)
    from harness.adapters import console_io
    from harness.entries import live_adapters
    from harness.hooks import hook_timings, permission_requests
    from harness.shared import messages

    try:
        clock = hook_timings.Clock()
        adapters = clock.timed_adapters(live_adapters.live)
        event = json.load(sys.stdin)
        given = event if isinstance(event, dict) else {}
        pause = functools.partial(time.sleep, SECONDS_BETWEEN_READS)
        output = permission_requests.respond(given, adapters, pause, messages.process_catalog(adapters), clock)
        hook_timings.finish(
            permission_requests.TIMINGS_HOOK,
            clock,
            permission_requests.timing_fields(given),
            output,
            adapters=adapters,
            show=console_io.write_out,
        )
    except Exception as hook_error:
        live_adapters.record(hook_error)


if __name__ == RUN_NAME:
    main()
