import functools
import os
import sys
from datetime import UTC, datetime
from typing import Any

from harness.adapters import console_io, file_io, process_io
from harness.entries import live_adapters
from harness.hooks import declaration
from harness.shared import claude_temp, harness_root, python_args, session_home
from harness.shared.adapter_set import Adapters
from harness.skills.session_audit import session_audit

SWEEP_PREFIX = "session-audit-sweep-"


def utc_now() -> datetime:
    return datetime.now(UTC)


def known_workspace(adapters: Adapters) -> str | None:
    try:
        return session_home.workspace_root(adapters.environ)
    except session_home.WorkspaceUnknown:
        return None


def declared_view(path: str, *, adapters: Adapters) -> dict[str, Any] | None:
    try:
        return declaration.read_view(path, adapters)
    except OSError, ValueError:
        return None


def sweep_folder(adapters: Adapters) -> str:
    return file_io.make_temp_dir(SWEEP_PREFIX, claude_temp.scratch_dir_of(adapters))


def main(arguments: list[str]) -> int:
    adapters = live_adapters.live()
    options = session_audit.parser().parse_args(arguments)
    if getattr(options, "out", None):
        options.out = os.path.abspath(options.out)
    audit = session_audit.Audit(
        files=file_io,
        git=process_io,
        environ=os.environ,
        home=os.path.expanduser("~"),
        cache_root=os.path.join(claude_temp.audits_root_of(adapters), session_audit.SKILL),
        workspace=known_workspace(adapters),
        work_products=session_home.work_products_dir(claude_temp.account_root_of(adapters)),
        read_view=functools.partial(declared_view, adapters=adapters),
        clock=utc_now,
        scratch=functools.partial(sweep_folder, adapters),
        report_head=functools.partial(file_io.read_text, harness_root.REPORT_HEAD),
    )
    outcome = session_audit.run(options, audit)
    console_io.write_out("".join(line + "\n" for line in outcome.lines))
    if outcome.refusal is not None:
        console_io.write_error(outcome.refusal + "\n")
    return outcome.code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
