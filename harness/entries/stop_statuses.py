import os

from harness.adapters import file_io, process_io
from harness.shared import checkout_status, claude_temp, git_files, read_checkouts


def start_trees(checkouts: list[str]) -> None:
    from harness.entries import live_adapters
    from harness.shared import gate_status

    gate_status.start_trees(checkouts, statuses=live_adapters.live())


def start(raw: bytes) -> None:
    root = claude_temp.stop_hook_state_under(claude_temp.account_root_in(os.environ, file_io))
    checkouts = read_checkouts.of_stop(raw, root, file_io)
    if not checkouts:
        return
    checkout_status.start_early(
        checkouts,
        lambda checkout: process_io.git(checkout, *checkout_status.ARGUMENTS),
        lambda checkout: git_files.checkout_stamp(checkout, file_io),
    )
    start_trees(checkouts)
