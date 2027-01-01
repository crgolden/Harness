import json
from typing import Any

from harness.hooks import audit_findings, parking_lot_fields, recorded_questions
from harness.hooks import stop_check as check
from harness.shared import claude_temp
from harness.testing import generated
from harness.transcripts import handle, session
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks import parked_bench
from tests.transcripts import transcript_fixtures
from tests.words import word

Record = dict[str, Any]


class Handed:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.adapters = fake_adapters(self.files)
        self.transcript = transcript_fixtures.placed(self.files.temp, generated.session_id())
        self.session = session.session_id(self.transcript)
        self.folder = recorded_questions.records_folder(claude_temp.account_root_of(self.adapters))

    def give(self, row_id: str) -> Record:
        row = {parking_lot_fields.ROW_ID: row_id, recorded_questions.TO_SESSION_ID: generated.session_id()}
        self.keep(recorded_questions.record_path(self.folder, self.session), [row])
        return row

    def taken(self, row_id: str, giver: str) -> str:
        at = parked_bench.stamp(parked_bench.moment())
        row = {
            parking_lot_fields.ROW_ID: row_id,
            recorded_questions.SESSION_ID: giver,
            recorded_questions.TAKEN_AT: at,
        }
        self.keep(recorded_questions.operator_path(self.folder, self.session), [row])
        return at

    def keep(self, path: str, rows: list[Record]) -> None:
        self.files.write_text(path, json.dumps({recorded_questions.HANDOFFS: rows}))

    def rows(self) -> dict[str, Record]:
        return check.handoff_rows_read(self.transcript, adapters=self.adapters)

    def holds(self, row_id: str) -> bool:
        return check.deferral_holder_check(self.rows(), {})(audit_findings.HANDOFF_PREFIX + row_id)


def short_question() -> str:
    return parking_lot_fields.QUESTION_LETTER + str(generated.number())


def held_by(status: str) -> bool:
    short = short_question()
    return check.deferral_holder_check({}, {short + parking_lot_fields.ID_JOIN + word(): status})(short)


def test_must_read_the_hand_offs_the_session_record_holds() -> None:
    handed, row_id = Handed(), word()
    row = handed.give(row_id)
    assert handed.rows() == {row_id: {**row, recorded_questions.TAKEN_AT: None}}


def test_must_key_a_hand_off_by_its_id_in_lowercase() -> None:
    handed, row_id = Handed(), word()
    handed.give(row_id.upper())
    assert handed.rows().keys() == {row_id}


def test_must_read_when_the_other_session_took_a_hand_off() -> None:
    handed, row_id = Handed(), word()
    handed.give(row_id)
    at = handed.taken(row_id, handed.session)
    assert handed.rows()[row_id][recorded_questions.TAKEN_AT] == at


def test_control_another_sessions_hand_off_of_the_same_id_is_not_this_one_taken() -> None:
    handed, row_id = Handed(), word()
    handed.give(row_id)
    handed.taken(row_id, generated.session_id())
    assert handed.rows()[row_id][recorded_questions.TAKEN_AT] is None


def test_control_a_session_with_no_record_handed_nothing_off() -> None:
    assert Handed().rows() == {}


def test_control_no_transcript_handed_nothing_off() -> None:
    assert check.handoff_rows_read(handle.EMPTY, adapters=Handed().adapters) == {}


def test_must_read_no_hand_off_from_a_record_that_is_no_json() -> None:
    handed = Handed()
    handed.files.write_text(recorded_questions.record_path(handed.folder, handed.session), word())
    assert handed.rows() == {}


def test_must_hold_a_deferral_on_a_hand_off_nobody_took() -> None:
    handed, row_id = Handed(), word()
    handed.give(row_id)
    assert handed.holds(row_id) is True


def test_control_a_taken_hand_off_holds_no_deferral() -> None:
    handed, row_id = Handed(), word()
    handed.give(row_id)
    handed.taken(row_id, handed.session)
    assert handed.holds(row_id) is False


def test_control_a_hand_off_the_record_does_not_hold_holds_no_deferral() -> None:
    assert Handed().holds(word()) is False


def test_must_hold_a_deferral_on_an_open_question() -> None:
    assert held_by(parking_lot_fields.OPEN) is True


def test_control_an_answered_question_holds_no_deferral() -> None:
    assert held_by(parking_lot_fields.ANSWERED) is False


def test_control_a_withdrawn_question_holds_no_deferral() -> None:
    assert held_by(parking_lot_fields.WITHDRAWN) is False


def test_control_a_question_never_parked_holds_no_deferral() -> None:
    assert check.deferral_holder_check({}, {})(short_question()) is False
