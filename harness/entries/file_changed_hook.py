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
    from harness.entries import live_adapters
    from harness.hooks import hook_timings, invoke_session_activity
    from harness.shared import claude_code_protocol, messages

    news = None
    try:
        clock = hook_timings.Clock()
        adapters = clock.timed_adapters(live_adapters.live)
        event = json.load(sys.stdin)
        given = event if isinstance(event, dict) else {}
        with clock.span(hook_timings.RESPOND_SPAN):
            news = invoke_session_activity.after_change(given, adapters, messages.process_catalog(adapters))
        hook_timings.finish(
            invoke_session_activity.TIMINGS_HOOK,
            clock,
            invoke_session_activity.timing_fields(given),
            None,
            adapters=adapters,
            show=console_io.write_out,
        )
    except Exception as hook_error:
        live_adapters.record(hook_error)
    if news is not None:
        console_io.write_error(news)
        sys.exit(claude_code_protocol.WAKES_THE_SESSION)


if __name__ == RUN_NAME:
    main()
