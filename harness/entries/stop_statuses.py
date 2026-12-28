import os

from harness.adapters import file_io, process_io
from harness.shared import checkout_status, claude_temp, git_files, read_checkouts


def start(raw: bytes) -> None:
    root = claude_temp.stop_hook_state_under(claude_temp.account_root_in(os.environ, file_io))
    checkout_status.start_early(
        read_checkouts.of_stop(raw, root, file_io),
        lambda checkout: process_io.git(checkout, *checkout_status.ARGUMENTS),
        lambda checkout: git_files.checkout_stamp(checkout, file_io),
    )
