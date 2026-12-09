import time

from harness.adapters import file_io, process_io
from harness.entries import live_adapters
from harness.shared import claude_temp
from harness.skills.repos_audit import common


def audit() -> common.Audit:
    scratch = claude_temp.scratch_dir_of(live_adapters.live())
    return common.Audit(file_io, process_io, process_io, time.gmtime, scratch)
