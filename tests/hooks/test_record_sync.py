import json
import os
from datetime import UTC, datetime, timedelta

from harness.hooks import record_sync
from harness.shared import messages, session_home, utc_marks
from harness.testing import generated
from tests.fakes import FakeFiles


class Desk:
    def __init__(self) -> None:
        self.folder = generated.lowercase_token()
        self.files = FakeFiles()
        self.checked = datetime.fromtimestamp(generated.number(), UTC)

    @property
    def checked_at(self) -> str:
        return utc_marks.record_stamp(self.checked)

    def synced(self, failure: str | None = None, problems: str | None = None) -> None:
        status = {
            record_sync.CHECKED_AT: self.checked_at,
            record_sync.FAILURE: failure,
            record_sync.PROBLEMS: problems,
        }
        self.files.write_text(record_sync.status_path(self.folder), json.dumps(status))

    def warned(self, after: timedelta) -> messages.Text | None:
        return record_sync.warning(self.folder, self.files, self.checked + after)


def test_control_a_sync_within_its_time_warns_nothing() -> None:
    desk = Desk()
    desk.synced()
    assert desk.warned(record_sync.EXPECTED_WITHIN) is None


def test_must_warn_a_sync_past_its_time_with_when_it_last_ran() -> None:
    desk = Desk()
    desk.synced()
    late = record_sync.EXPECTED_WITHIN + timedelta.resolution
    assert desk.warned(late) == record_sync.STOPPED.format(at=desk.checked_at)


def test_must_warn_a_failing_sync_with_its_failure() -> None:
    desk, failure = Desk(), generated.lowercase_token()
    desk.synced(failure)
    assert desk.warned(timedelta.resolution) == record_sync.FAILING.format(failure=failure)


def test_must_warn_what_a_running_sync_could_not_carry() -> None:
    desk, problems = Desk(), generated.lowercase_token()
    desk.synced(problems=problems)
    assert desk.warned(timedelta.resolution) == record_sync.PARTLY_FAILING.format(problems=problems)


def test_control_a_sync_that_carries_all_but_some_items_still_takes_a_new_record() -> None:
    desk = Desk()
    desk.synced(problems=generated.lowercase_token())
    assert record_sync.problem(desk.folder, desk.files, desk.checked + timedelta.resolution) is None


def test_must_warn_records_no_sync_ever_read() -> None:
    desk = Desk()
    record = os.path.join(desk.folder, generated.session_id() + session_home.JSON_SUFFIX)
    desk.files.write_text(record, json.dumps({}))
    assert desk.warned(timedelta.resolution) == record_sync.NEVER_RAN.format()


def test_control_a_machine_with_no_record_warns_nothing() -> None:
    assert Desk().warned(timedelta.resolution) is None
