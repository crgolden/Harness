import json
from typing import Any

from harness.hooks import invoke_session_activity as activity
from harness.hooks import parking_lot_fields, recorded_questions, session_record
from harness.shared import claude_code_protocol, claude_temp
from harness.testing import generated
from tests import operator_signer
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.parked_bench import doc_id, recorded_answer, recorded_question
from tests.hooks.test_session_record import answered_line


class Desk:
    def __init__(self) -> None:
        self.files = FakeFiles()
        self.adapters = fake_adapters(self.files)
        self.session = generated.session_id()
        self.folder = recorded_questions.records_folder(claude_temp.account_root_of(self.adapters))

    def start(self) -> None:
        path = recorded_questions.record_path(self.folder, self.session)
        self.files.write_text(path, json.dumps(session_record.new_record(generated.text())))

    def answered(self, *rows: dict[str, Any]) -> None:
        signed = [operator_signer.answered(self.session, row) for row in rows]
        path = recorded_questions.operator_path(self.folder, self.session)
        self.files.write_text(path, json.dumps({parking_lot_fields.ANSWERED: signed}))

    def told(self, **more: str) -> str | None:
        payload = {claude_code_protocol.SESSION_ID: self.session, **more}
        return activity.after_tool(payload, adapters=self.adapters)


def answer() -> dict[str, Any]:
    document = doc_id()
    return {**recorded_question(document), **recorded_answer(document)}


def started() -> Desk:
    desk = Desk()
    desk.start()
    return desk


def notice(row: dict[str, Any]) -> str:
    return activity.NOTICE.format(lines=answered_line(row))


def test_must_tell_a_working_session_of_an_answer_once() -> None:
    desk, row = started(), answer()
    desk.answered(row)
    assert (desk.told(), desk.told()) == (notice(row), None)


def test_must_tell_only_what_arrived_since() -> None:
    desk, first, second = started(), answer(), answer()
    desk.answered(first)
    desk.told()
    desk.answered(first, second)
    assert desk.told() == notice(second)


def test_control_a_subagent_is_told_nothing_and_leaves_it_for_the_session() -> None:
    desk, row = started(), answer()
    desk.answered(row)
    asked = desk.told(**{claude_code_protocol.AGENT_ID: generated.lowercase_token()})
    assert (asked, desk.told()) == (None, notice(row))


def test_control_a_session_with_no_record_is_told_nothing() -> None:
    desk = Desk()
    desk.answered(answer())
    assert desk.told() is None


def test_control_a_session_the_operator_wrote_nothing_to_is_told_nothing() -> None:
    assert started().told() is None


def test_control_an_answer_a_script_wrote_is_not_told() -> None:
    desk = started()
    path = recorded_questions.operator_path(desk.folder, desk.session)
    desk.files.write_text(path, json.dumps({parking_lot_fields.ANSWERED: [answer()]}))
    assert desk.told() is None


def test_control_a_payload_naming_no_session_is_told_nothing() -> None:
    desk = started()
    desk.answered(answer())
    assert activity.after_tool({}, adapters=desk.adapters) is None
