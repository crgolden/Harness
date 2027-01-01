import json
from datetime import UTC, datetime, timedelta

import pytest

from harness.hooks import audit_report, parking_lot_fields, recorded_questions
from harness.shared import claude_temp
from harness.testing import generated
from harness.transcripts import handle, session
from tests.fakes import FakeFiles, fake_adapters
from tests.transcripts import transcript_fixtures
from tests.words import line, phrase, word


def moment() -> datetime:
    return datetime.fromtimestamp(generated.number(), UTC)


def later(than: datetime) -> datetime:
    return than + timedelta(seconds=generated.number())


def reported(goal_set_at: datetime | None, *produced: datetime) -> bool:
    reports = audit_report.Reports(lambda transcript: goal_set_at, lambda transcript: list(produced))
    return audit_report.reported_since_goal(handle.EMPTY, reports=reports)


@pytest.mark.parametrize("audit_stem", audit_report.AUDIT_STEMS)
def test_must_read_a_goal_naming_an_audit_as_an_audit_goal(audit_stem: str) -> None:
    goal = line(word(), audit_stem.upper() + word(), word())
    assert audit_report.audit_goal(goal) is True


def test_control_a_goal_naming_no_audit_is_none() -> None:
    assert audit_report.audit_goal(phrase()) is False


def test_control_no_goal_is_no_audit_goal() -> None:
    assert audit_report.audit_goal(None) is False


def test_must_count_a_report_produced_after_the_goal_was_set() -> None:
    goal_set = moment()
    assert reported(goal_set, later(goal_set)) is True


def test_must_count_a_report_produced_as_the_goal_was_set() -> None:
    goal_set = moment()
    assert reported(goal_set, goal_set) is True


def test_must_count_one_new_report_beside_an_old_one() -> None:
    old = moment()
    goal_set = later(old)
    assert reported(goal_set, old, later(goal_set)) is True


def test_control_a_report_produced_before_the_goal_was_set_counts_nothing() -> None:
    produced = moment()
    assert reported(later(produced), produced) is False


def test_control_no_report_counts_nothing() -> None:
    assert reported(moment()) is False


def test_control_a_report_with_no_goal_set_counts_nothing() -> None:
    assert reported(None, moment()) is False


def test_must_read_each_report_time_from_the_session_record() -> None:
    files, produced = FakeFiles(), moment()
    adapters = fake_adapters(files)
    transcript = transcript_fixtures.placed(files.temp)
    folder = recorded_questions.records_folder(claude_temp.account_root_of(adapters))
    row = {parking_lot_fields.ROW_ID: word(), recorded_questions.PRODUCED_AT: produced.isoformat()}
    record_path = recorded_questions.record_path(folder, session.session_id(transcript))
    files.write_text(record_path, json.dumps({recorded_questions.REPORTS: [row]}))
    assert audit_report.process_reports(adapters).produced(transcript) == [produced]
