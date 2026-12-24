import functools
import json
import os
import sys

from harness.adapters import console_io, file_io, module_io
from harness.entries import live_adapters
from harness.hooks import hook_timings
from harness.hooks import invoke_hook_dispatcher as dispatcher
from harness.shared import claude_temp, exit_codes, harness_root, json_fields, messages, python_args, session_home
from harness.shared.adapter_set import Adapters
from harness.transcripts import session

TIMINGS_HOOK = "dispatcher"


def live_dispatch(clock: hook_timings.Clock, adapters: Adapters) -> dispatcher.Dispatch:
    return dispatcher.Dispatch(
        importer=module_io.imported,
        record=adapters.record,
        environ=os.environ,
        clock=clock,
        root=harness_root.ROOT,
        checkout=session_home.main_checkout_with(harness_root.ROOT, file_io),
        files=file_io,
        adapters=adapters,
        catalog=functools.cache(functools.partial(messages.process_catalog, adapters)),
        reading=session.one_read,
    )


def main() -> int:
    clock = hook_timings.Clock()
    adapters = clock.timed_adapters(live_adapters.live)
    with clock.span(hook_timings.SETUP_SPAN):
        dispatch = live_dispatch(clock, adapters)
    with clock.span(hook_timings.INPUT_SPAN):
        raw = sys.stdin.buffer.read()
    payload = dispatcher.parse_payload(raw)
    output = dispatcher.unreadable_output(dispatch) if payload is None else dispatcher.respond(payload, dispatch)
    output = dispatcher.with_budget(payload or {}, output, dispatch)
    if output is not None:
        console_io.write_out(json.dumps(output, separators=json_fields.COMPACT_SEPARATORS))
    hook_timings.write(
        TIMINGS_HOOK,
        clock,
        dispatcher.timing_fields(payload or {}, output),
        root=claude_temp.account_root_of(adapters),
        files=file_io,
        record=adapters.record,
    )
    return exit_codes.SUCCEEDED


if __name__ == python_args.SCRIPT_RUN_NAME:
    console_io.use_utf8_output()
    sys.exit(main())
