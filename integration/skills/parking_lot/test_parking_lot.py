import dataclasses
import json
import os
import sys

from harness.adapters import process_io
from harness.hooks import parking_lot_fields
from harness.shared import claude_code_protocol, env_names, exit_codes, harness_root, text_lines
from harness.skills.parking_lot import parking_lot
from harness.testing import generated
from integration import checked_in
from integration.entry_runs import skill_script


@dataclasses.dataclass(frozen=True)
class Layout:
    temp: str
    session: str
    state: str


LAYOUT = Layout(**checked_in.module_data(__file__))
TEMP = os.path.join(harness_root.INTEGRATION_DATA, LAYOUT.temp)
STATE = os.path.join(TEMP, LAYOUT.state)
SCRIPT = skill_script(parking_lot)


def read_json(path: str) -> dict[str, str]:
    with open(path, encoding=text_lines.UTF8) as handle:
        read: dict[str, str] = json.load(handle)
    return read


def lot(*arguments: str, session: str | None = LAYOUT.session) -> process_io.ProcessRun:
    environ = {key: value for key, value in os.environ.items() if key != claude_code_protocol.SESSION_ENV}
    environ[env_names.CLAUDE_CODE_TMPDIR] = TEMP
    if session is not None:
        environ[claude_code_protocol.SESSION_ENV] = session
    return process_io.run([sys.executable, SCRIPT, *arguments], env=environ)


def lines_of(text: str | None) -> list[str] | None:
    return None if text is None else text.splitlines()


def test_must_show_the_page_and_url_the_sessions_state_records() -> None:
    state = read_json(STATE)
    lines = [
        parking_lot.PAGE_LINE.format(page=state[parking_lot_fields.STATE_PAGE]),
        parking_lot.URL_LINE.format(url=state[parking_lot_fields.STATE_URL]),
    ]
    done = lot(parking_lot.SHOW)
    assert (done.returncode, lines_of(done.stdout)) == (exit_codes.SUCCEEDED, lines)


def test_must_refuse_a_run_with_no_session_id() -> None:
    done = lot(parking_lot.SHOW, session=None)
    assert (done.returncode, lines_of(done.stderr)) == (parking_lot.REFUSED_EXIT, [parking_lot.NO_SESSION])


def test_must_refuse_to_record_a_url_that_is_no_artifact_and_write_nothing() -> None:
    before = read_json(STATE)
    url = (
        parking_lot.ARTIFACT_HOST
        + generated.lowercase_token()
        + parking_lot.ARTIFACT_PATH
        + generated.lowercase_token()
    )
    done = lot(parking_lot.RECORD_URL, url)
    refusal = parking_lot.NOT_AN_ARTIFACT.format(url=url)
    assert (done.returncode, lines_of(done.stderr), read_json(STATE)) == (parking_lot.REFUSED_EXIT, [refusal], before)
