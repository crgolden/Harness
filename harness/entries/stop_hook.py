import functools
import sys

from harness.adapters import console_io
from harness.entries import live_adapters
from harness.hooks import hook_timings, stop_check, stop_timings
from harness.shared import python_args
from harness.shared.adapter_set import Adapters


def process_entry(adapters: Adapters, clock: hook_timings.Clock) -> stop_check.StopEntry:
    return stop_check.StopEntry(
        read_stdin=sys.stdin.buffer.read,
        judge=functools.partial(stop_check.judged_stop, stop=adapters),
        fail=functools.partial(stop_check.failed_stop, failure=adapters),
        live_root=functools.partial(stop_check.live_state_root, adapters),
        sweep=functools.partial(stop_check.sweep_cleared_goal, adapters=adapters),
        loaded=clock.loaded_from,
    )


def main() -> int:
    clock = hook_timings.Clock()
    adapters = clock.timed_adapters(live_adapters.live)
    code, out, err = stop_check.run(sys.argv[python_args.ARGUMENTS_START :], process_entry(adapters, clock))
    stop_timings.fold(clock)
    hook_timings.finish(
        stop_timings.HOOK, clock, stop_timings.run_fields(), out, adapters=adapters, show=console_io.write_out
    )
    if err is not None:
        console_io.write_error(err)
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    console_io.use_utf8_output()
    sys.exit(main())
