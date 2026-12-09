import os
import sys
import time

from harness.adapters import console_io, file_io
from harness.entries import live_adapters
from harness.hooks import hook_latency_report
from harness.shared import claude_temp, text_lines


def main(arguments: list[str]) -> int:
    adapters = live_adapters.live()
    roots = (claude_temp.account_root_of(adapters), claude_temp.stop_gate_state_root_of(adapters))
    code, paragraphs = hook_latency_report.run(
        arguments, os.path.expanduser("~"), roots, hook_latency_report.BUDGETS_FILE, file_io, time.time()
    )
    console_io.write_out(text_lines.printed(paragraphs))
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
