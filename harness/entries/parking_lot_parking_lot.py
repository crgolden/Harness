import functools
import os
import sys
from datetime import UTC, datetime

from harness.adapters import console_io, file_io
from harness.entries import live_adapters, live_paths
from harness.hooks import parking_lot_commits, recorded_questions, session_record
from harness.shared import gate_status, harness_root, python_args, session_home
from harness.skills.parking_lot import parking_lot

TEMPLATE = os.path.join(harness_root.skill_folder(parking_lot.SKILL), *parking_lot.TEMPLATE_PARTS)


def utc_now() -> datetime:
    return datetime.now(UTC)


def live_lot(session: str) -> parking_lot.Lot:
    adapters = live_adapters.live()
    return parking_lot.Lot(
        session=session,
        workspace=session_home.workspace_root(adapters.environ),
        folder=parking_lot.session_folder(session_home.parking_dirs(session, adapters=adapters), file_io),
        template=TEMPLATE,
        files=file_io,
        rule=parking_lot_commits.process_rule(adapters),
        fingerprinted=functools.partial(gate_status.fingerprinted, statuses=adapters),
        allowed=live_paths.roots(),
        now=utc_now,
        recorded=recorded_questions.recorded_place(session, adapters=adapters) is not None,
    )


def main(arguments: list[str]) -> int:
    options = parking_lot.parser().parse_args(arguments)
    outcome = parking_lot.run_in(options, os.environ, live_lot)
    session_record.refresh_live(live_adapters.live())
    console_io.write_out("".join(line + "\n" for line in outcome.lines))
    if outcome.refusal is not None:
        console_io.write_error(outcome.refusal + "\n")
    return outcome.code


if __name__ == python_args.SCRIPT_RUN_NAME:
    sys.exit(main(sys.argv[python_args.ARGUMENTS_START :]))
