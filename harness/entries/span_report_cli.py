import sys

from harness.adapters import console_io, file_io, process_io
from harness.entries import live_adapters
from harness.hooks import span_report
from harness.shared import claude_temp, harness_root, python_args


def main(arguments: list[str]) -> int:
    adapters = live_adapters.live()
    roots = (claude_temp.account_root_of(adapters), claude_temp.stop_hook_state_root_of(adapters))
    code, lines = span_report.run(arguments, harness_root.ROOT, roots, file_io, process_io.git)
    console_io.write_out("".join(line + "\n" for line in lines))
    return code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
