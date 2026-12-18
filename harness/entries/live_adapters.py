import os
from datetime import UTC, datetime

from harness.adapters import file_io, module_io, package_io, process_io
from harness.shared import claude_temp, hook_errors
from harness.shared.adapter_set import Adapters


def record(error: BaseException) -> str:
    occasion = hook_errors.Occasion(datetime.now(UTC), os.getpid(), hook_errors.caught_at(error))
    try:
        root = hook_errors.log_root_in(os.environ, claude_temp.account_root_in(os.environ, file_io))
    except OSError:
        return hook_errors.summary(error)
    return hook_errors.record_with(error, file_io, root, occasion)


def live() -> Adapters:
    return Adapters(
        files=file_io,
        git=process_io,
        run=process_io.run,
        process_status=process_io.process_status,
        load=module_io.load,
        record=record,
        environ=os.environ,
        resolve=process_io.resolve_host,
        pid=os.getpid(),
        module_digest=package_io.module_digest,
    )
