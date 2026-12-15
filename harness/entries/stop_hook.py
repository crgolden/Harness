import functools
import sys

from harness.adapters import console_io
from harness.entries import live_adapters
from harness.hooks import stop_check
from harness.shared import python_args
from harness.shared.adapter_set import Adapters


def process_entry(adapters: Adapters) -> stop_check.StopEntry:
    return stop_check.StopEntry(
        read_stdin=sys.stdin.buffer.read,
        judge=functools.partial(stop_check.judged_stop, stop=adapters),
        fail=functools.partial(stop_check.failed_stop, failure=adapters),
        live_root=functools.partial(stop_check.live_state_root, adapters),
        sweep=functools.partial(stop_check.sweep_cleared_goal, adapters=adapters),
    )


def main() -> int:
    code, out, err = stop_check.run(sys.argv[python_args.ARGUMENTS_START :], process_entry(live_adapters.live()))
    if out is not None:
        console_io.write_out(out)
    if err is not None:
        console_io.write_error(err)
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    console_io.use_utf8_output()
    sys.exit(main())
