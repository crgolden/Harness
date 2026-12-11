import dataclasses
import os
import sys

from harness.adapters import process_io
from harness.hooks import parking_lot_fields
from harness.shared import env_names, exit_codes, harness_root
from harness.skills.artifact_usage import artifact_usage
from integration import checked_in
from integration.entry_runs import skill_script


@dataclasses.dataclass(frozen=True)
class Layout:
    temp: str
    refused: str
    accepted: str


LAYOUT = Layout(**checked_in.module_data(__file__))
TEMP = os.path.join(harness_root.INTEGRATION_DATA, LAYOUT.temp)
SCRIPT = skill_script(artifact_usage)


def check(named: str) -> process_io.ProcessRun:
    return process_io.run(
        [sys.executable, SCRIPT, artifact_usage.CHECK, os.path.join(TEMP, named)],
        env={**os.environ, env_names.CLAUDE_CODE_TMPDIR: TEMP},
    )


def test_must_refuse_a_status_the_page_does_not_have() -> None:
    done = check(LAYOUT.refused)
    assert done.stdout is not None
    assert (done.returncode, parking_lot_fields.WITHDRAWN in done.stdout) == (artifact_usage.REFUSED_EXIT, True)


def test_control_a_withdrawal_with_its_reason_is_accepted() -> None:
    done = check(LAYOUT.accepted)
    assert done.stdout is not None
    assert (done.returncode, done.stdout.splitlines()) == (exit_codes.SUCCEEDED, [artifact_usage.OK])
