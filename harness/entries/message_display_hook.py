import json
import os
import sys

FIRST_SEARCH_PATH = 0
RUN_NAME = "__main__"


def main() -> None:
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    sys.path.insert(FIRST_SEARCH_PATH, root)
    from harness.adapters import started_version_io

    started_version_io.hold(root)
    from harness.adapters import console_io
    from harness.entries import live_adapters, live_paths
    from harness.hooks import hook_timings, message_display_check
    from harness.shared import messages

    try:
        clock = hook_timings.Clock()
        adapters = clock.timed_adapters(live_adapters.live)
        event = json.load(sys.stdin)
        given = event if isinstance(event, dict) else {}
        with clock.span(hook_timings.RESPOND_SPAN):
            output = message_display_check.respond(
                given, live_paths.confined_transcript(given), adapters, messages.process_catalog(adapters)
            )
        hook_timings.finish(
            message_display_check.TIMINGS_HOOK,
            clock,
            message_display_check.timing_fields(given),
            output,
            adapters=adapters,
            show=console_io.write_out,
        )
    except Exception as hook_error:
        live_adapters.record(hook_error)


if __name__ == RUN_NAME:
    main()
