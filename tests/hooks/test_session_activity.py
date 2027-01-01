import json
import os
from typing import Any

from harness.hooks import invoke_session_activity as activity
from harness.hooks import parking_lot_fields, recorded_questions, session_record
from harness.shared import claude_code_protocol, claude_temp
from harness.testing import generated
from tests import operator_signer
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.parked_bench import doc_id, recorded_answer, recorded_question
from tests.hooks.test_session_record import answered_line, turn_line, turn_of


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

    def woken(self) -> str | None:
        return activity.after_change({claude_code_protocol.SESSION_ID: self.session}, self.adapters, {})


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


def test_must_tell_a_session_the_operator_never_wrote_to_that_its_turn_came() -> None:
    desk = started()
    turn = turn_of(desk.session)
    desk.files.write_text(recorded_questions.turn_path(desk.folder), json.dumps(turn))
    assert (desk.told(), desk.told()) == (activity.NOTICE.format(lines=turn_line(turn)), None)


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


def test_must_wake_an_idle_session_with_an_answer_once() -> None:
    desk, row = started(), answer()
    desk.answered(row)
    assert (desk.woken(), desk.woken()) == (notice(row), None)


def test_control_a_change_a_tool_result_announced_wakes_nothing() -> None:
    desk = started()
    desk.answered(answer())
    desk.told()
    assert desk.woken() is None


def test_control_another_sessions_turn_wakes_nothing() -> None:
    desk = started()
    turn = turn_of(generated.session_id())
    desk.files.write_text(recorded_questions.turn_path(desk.folder), json.dumps(turn))
    assert desk.woken() is None


def test_control_a_change_naming_no_session_wakes_nothing() -> None:
    desk = started()
    desk.answered(answer())
    assert activity.after_change({}, desk.adapters, {}) is None


def test_must_watch_both_files_in_folders_that_exist() -> None:
    desk = Desk()
    paths = activity.watched(desk.session, desk.adapters)
    held = [desk.files.is_dir(os.path.dirname(path)) for path in paths]
    assert (paths, held) == ([*activity.watched_paths(desk.folder, desk.session)], [True, True])


def test_control_what_is_no_session_id_watches_nothing() -> None:
    assert activity.watched(generated.lowercase_token(), Desk().adapters) == []


def test_control_a_payload_naming_no_session_is_told_nothing() -> None:
    desk = started()
    desk.answered(answer())
    assert activity.after_tool({}, adapters=desk.adapters) is None
