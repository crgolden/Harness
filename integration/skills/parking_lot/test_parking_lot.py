import dataclasses
import json
import os
import shutil
import sys
from pathlib import Path

from harness.adapters import process_io
from harness.hooks import parking_lot_fields
from harness.shared import claude_code_protocol, env_names, exit_codes, harness_root, text_lines
from harness.skills.parking_lot import parking_lot
from integration import checked_in
from integration.entry_runs import skill_script


@dataclasses.dataclass(frozen=True)
class Layout:
    temp: str
    session: str
    state: str


LAYOUT = Layout(**checked_in.module_data(__file__))
TEMP = os.path.join(harness_root.INTEGRATION_DATA, LAYOUT.temp)
SCRIPT = skill_script(parking_lot)


def read_json(path: Path) -> dict[str, str]:
    with open(path, encoding=text_lines.UTF8) as handle:
        read: dict[str, str] = json.load(handle)
    return read


def copied_temp(tmp_path: Path) -> Path:
    return Path(shutil.copytree(TEMP, tmp_path / LAYOUT.temp))


def lot(temp: Path, *arguments: str) -> process_io.ProcessRun:
    environ = {
        **os.environ,
        env_names.CLAUDE_CODE_TMPDIR: str(temp),
        claude_code_protocol.SESSION_ENV: LAYOUT.session,
    }
    return process_io.run([sys.executable, SCRIPT, *arguments], env=environ)


def lines_of(text: str | None) -> list[str] | None:
    return None if text is None else text.splitlines()


def test_must_show_the_page_and_url_the_sessions_state_records(tmp_path: Path) -> None:
    temp = copied_temp(tmp_path)
    state = read_json(temp / LAYOUT.state)
    lines = [
        parking_lot.PAGE_LINE.format(page=state[parking_lot_fields.STATE_PAGE]),
        parking_lot.URL_LINE.format(url=state[parking_lot_fields.STATE_URL]),
    ]
    done = lot(temp, parking_lot.SHOW)
    assert (done.returncode, lines_of(done.stdout)) == (exit_codes.SUCCEEDED, lines)
