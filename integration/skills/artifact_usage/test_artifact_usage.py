import dataclasses
import os
import shutil
import sys
from pathlib import Path

from harness.adapters import process_io
from harness.hooks import parking_lot_fields
from harness.shared import env_names, harness_root
from harness.skills.artifact_usage import artifact_usage
from integration import checked_in
from integration.entry_runs import skill_script


@dataclasses.dataclass(frozen=True)
class Layout:
    temp: str
    refused: str


LAYOUT = Layout(**checked_in.module_data(__file__))
TEMP = os.path.join(harness_root.INTEGRATION_DATA, LAYOUT.temp)
SCRIPT = skill_script(artifact_usage)


def check(named: str, tmp_path: Path) -> process_io.ProcessRun:
    temp = shutil.copytree(TEMP, tmp_path / LAYOUT.temp)
    return process_io.run(
        [sys.executable, SCRIPT, artifact_usage.CHECK, os.path.join(temp, named)],
        env={**os.environ, env_names.CLAUDE_CODE_TMPDIR: str(temp)},
    )


def test_must_refuse_a_status_the_page_does_not_have(tmp_path: Path) -> None:
    done = check(LAYOUT.refused, tmp_path)
    assert done.stdout is not None
    assert (done.returncode, parking_lot_fields.WITHDRAWN in done.stdout) == (artifact_usage.REFUSED_EXIT, True)
