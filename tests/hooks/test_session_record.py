import json
import os
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from harness.hooks import (
    artifact_check,
    card_owed,
    declaration,
    declaration_fields,
    parking_lot_commits,
    parking_lot_fields,
    question_authority,
    recorded_questions,
    session_record,
    signed_words,
)
from harness.shared import (
    allowed_paths,
    claude_code_protocol,
    claude_temp,
    env_names,
    exit_codes,
    session_home,
    utc_marks,
)
from harness.skills.parking_lot import parking_lot
from harness.testing import generated
from tests import operator_signer, picks
from tests.fakes import FakeFiles, fake_adapters, generated_environ

COLON = ":"


def unexpected_pause() -> None:
    raise AssertionError


def question_id() -> str:
    return (
        parking_lot_fields.QUESTION_LETTER
        + str(generated.number())
        + parking_lot_fields.ID_JOIN
        + generated.lowercase_token()
    )


def question() -> dict[str, Any]:
    return {
        parking_lot_fields.QUESTION: generated.text(),
        parking_lot_fields.CONTEXT: generated.text(),
        parking_lot_fields.RECOMMENDATION: generated.text(),
        parking_lot_fields.OPTIONS: [generated.text()],
        parking_lot_fields.AUTHORITY: picks.first(question_authority.AUTHORITIES),
    }


def card() -> dict[str, Any]:
    return {
        parking_lot.REPO: generated.repo_name(),
        parking_lot.MESSAGE: generated.text(),
        parking_lot.READY: True,
        parking_lot.WRITTEN_AT: utc_marks.record_stamp(datetime.fromtimestamp(generated.number(), UTC)),
        parking_lot.GATE_STATE: generated.lowercase_token(),
    }


class Desk:
    def __init__(self) -> None:
        self.root = os.path.join(generated.upper_letter() + COLON + os.sep, generated.lowercase_token())
        self.files = FakeFiles()
        self.moment = datetime.fromtimestamp(generated.number(), UTC)
        self.goal: str | None = generated.text()
        self.cards: list[tuple[str, dict[str, Any]]] = []
        self.shown: list[tuple[str, str]] = []
        self.declarations = declaration.Store(self.files, lambda: self.moment, {}, {})
        self.records = session_record.Records(
            session_id=generated.session_id(),
            folder=os.path.join(self.root, generated.lowercase_token()),
            files=self.files,
            clock=lambda: self.moment,
            goal=lambda: self.goal,
            declaration_path=os.path.join(self.root, generated.file_name(session_home.JSON_SUFFIX)),
            declarations=self.declarations,
            cards=lambda: self.cards,
            shown=lambda key, written_at: self.shown.append((key, written_at)),
            allowed=lambda: [self.root],
            operator_key=operator_signer.operator().modulus,
            sync_problem=lambda: self.sync_problem,
        )
        self.sync_problem: str | None = None
        self.stored: dict[str, Any] | None = None
        self.doc = declaration.empty()

    def run(self, *arguments: str) -> tuple[int, str]:
        return session_record.run(list(arguments), self.records, self.synced)

    def synced(self) -> None:
        if self.stored is not None:
            self.files.write_text(session_record.record_path(self.records), json.dumps(self.stored))
        self.files.remove(session_record.restore_path(self.records))

    def done(self, *arguments: str) -> str:
        code, text = self.run(*arguments)
        assert code == exit_codes.SUCCEEDED, text
        return text

    def refused(self, *arguments: str) -> str:
        code, text = self.run(*arguments)
        assert code == exit_codes.FAILED, text
        return text

    def record(self) -> Any:
        return json.loads(self.files.read_text(session_record.record_path(self.records)))

    def declare(self) -> str:
        item_id = declaration.add(self.doc, generated.repo_name(), generated.text(), [], baseline=True)
        self.write_declaration()
        return item_id

    def write_declaration(self) -> None:
        self.files.write_text(self.records.declaration_path, json.dumps(self.doc))

    def held_item(self, item_id: str) -> dict[str, Any]:
        return declaration.item(json.loads(self.files.read_text(self.records.declaration_path)), item_id)

    def question_file(self, content: object) -> str:
        path = os.path.join(self.root, generated.file_name(session_home.JSON_SUFFIX))
        self.files.write_text(path, json.dumps(content))
        return path

    def park(self, item_id: str, asked: dict[str, Any] | None = None) -> str:
        parked = question_id()
        self.done(session_record.PARK, parked, self.question_file(asked or question()), session_record.BLOCKS, item_id)
        return parked

    def later(self) -> str:
        self.moment += timedelta(seconds=generated.number())
        return session_record.stamp(self.records)

    def operator_wrote(self, name: str, *rows: dict[str, Any]) -> None:
        self.files.write_text(session_record.operator_path(self.records), json.dumps({name: rows}))

    def answer(self, parked: str) -> dict[str, Any]:
        row = {
            parking_lot_fields.ROW_ID: parked,
            parking_lot_fields.QUESTION: generated.text(),
            parking_lot_fields.CONTEXT: generated.text(),
            parking_lot_fields.RECOMMENDATION: generated.text(),
            parking_lot_fields.OPTIONS: [generated.text()],
            parking_lot_fields.ANSWER: generated.text(),
            parking_lot_fields.ANSWERED_AT: session_record.stamp(self.records),
        }
        self.operator_wrote(parking_lot_fields.ANSWERED, operator_signer.answered(self.records.session_id, row))
        return row

    def ask(self) -> dict[str, Any]:
        row = {
            parking_lot_fields.ROW_ID: str(uuid.uuid4()),
            parking_lot_fields.QUESTION: generated.text(),
            artifact_check.ASKEDAT: session_record.stamp(self.records),
            artifact_check.REPLY: None,
        }
        self.operator_wrote(session_record.ASKED, operator_signer.asked(self.records.session_id, row))
        return row

    def land(self, key: str, written_at: str) -> str:
        at = session_record.stamp(self.records)
        row = {parking_lot_fields.ROW_ID: key, parking_lot.WRITTEN_AT: written_at, parking_lot.LANDED_AT: at}
        self.operator_wrote(session_record.COMMITTED, row)
        return at


def started() -> Desk:
    desk = Desk()
    desk.done(session_record.START)
    return desk


def answered_line(row: dict[str, Any]) -> str:
    return session_record.ANSWERED_LINE.format(
        id=row[parking_lot_fields.ROW_ID],
        question=row[parking_lot_fields.QUESTION],
        answer=row[parking_lot_fields.ANSWER],
    )


def asked_line(row: dict[str, Any]) -> str:
    return session_record.ASKED_LINE.format(
        id=row[parking_lot_fields.ROW_ID], question=row[parking_lot_fields.QUESTION]
    )


def test_must_start_a_record_with_the_goal_and_the_time() -> None:
    desk = started()
    at = session_record.stamp(desk.records)
    assert desk.record() == {**session_record.new_record(at), artifact_check.GOAL_DOC: desk.goal}


def test_must_refuse_a_second_start() -> None:
    desk = started()
    assert desk.refused(session_record.START) == session_record.REFUSED.format(session_record.ALREADY_STARTED)


def test_must_start_from_the_record_the_store_holds() -> None:
    desk = Desk()
    at = session_record.stamp(desk.records)
    logged = {parking_lot_fields.ROW_ID: generated.lowercase_token()}
    desk.stored = {**session_record.new_record(at), artifact_check.LOG: [logged], session_record.ENDED_AT: at}
    desk.later()
    desk.done(session_record.START)
    record = desk.record()
    found = (record[session_record.STARTED_AT], record[session_record.ENDED_AT], record[artifact_check.LOG])
    assert found == (at, None, [logged])


def test_must_refuse_a_start_with_no_operator_key() -> None:
    desk = Desk()
    desk.records = desk.records._replace(operator_key=None)
    reason = session_record.NO_KEY.format(env_names.HARNESS_OPERATOR_PUBLIC_KEY)
    assert desk.refused(session_record.START) == session_record.REFUSED.format(reason)


def test_must_refuse_a_start_where_nothing_syncs_and_ask_for_no_record() -> None:
    desk = Desk()
    desk.sync_problem = generated.text()
    refusal = desk.refused(session_record.START)
    asked = desk.files.is_file(session_record.restore_path(desk.records))
    assert (refusal, asked) == (session_record.REFUSED.format(desk.sync_problem), False)


def test_must_end_a_start_whose_sync_stops_before_it_answers() -> None:
    desk, problem = Desk(), generated.text()
    outcome = session_record.run([session_record.START], desk.records, lambda: setattr(desk, "sync_problem", problem))
    assert outcome == (exit_codes.FAILED, session_record.REFUSED.format(problem))


def test_must_refuse_a_verb_before_the_record_is_started() -> None:
    desk = Desk()
    refusal = desk.refused(artifact_check.LOG, generated.text(), generated.text())
    assert refusal == session_record.REFUSED.format(session_record.NOT_STARTED)


def test_must_refuse_every_verb_without_a_session() -> None:
    assert session_record.run([declaration.SHOW], None, unexpected_pause) == (
        exit_codes.FAILED,
        session_record.REFUSED.format(session_record.NO_SESSION.format(claude_code_protocol.SESSION_ENV)),
    )


def test_must_keep_the_last_goal_once_none_is_pinned() -> None:
    desk = started()
    held = desk.goal
    desk.goal = None
    session_record.refresh(desk.records)
    assert desk.record()[artifact_check.GOAL_DOC] == held


def test_must_move_the_last_seen_time_and_keep_the_start_time_on_a_refresh() -> None:
    desk = started()
    first = session_record.stamp(desk.records)
    second = desk.later()
    session_record.refresh(desk.records)
    record = desk.record()
    assert (record[session_record.STARTED_AT], record[session_record.LAST_SEEN_AT]) == (first, second)


def test_control_a_refresh_starts_no_record() -> None:
    desk = Desk()
    session_record.refresh(desk.records)
    assert not desk.files.is_file(session_record.record_path(desk.records))


def test_must_carry_an_open_item_with_its_declaration_as_detail() -> None:
    desk = started()
    item_id = desk.declare()
    session_record.refresh(desk.records)
    found = desk.doc[declaration_fields.ITEMS][item_id]
    assert desk.record()[declaration_fields.ITEMS] == [
        {
            parking_lot_fields.ROW_ID: item_id,
            session_record.REPOSITORY: found[declaration_fields.REPO],
            artifact_check.SUMMARY: found[declaration_fields.TEXT],
            session_record.STATE: parking_lot_fields.OPEN,
            session_record.QUESTION_ID: None,
            session_record.DETAIL: found,
            session_record.UPDATED_AT: session_record.stamp(desk.records),
        }
    ]


def test_must_carry_an_ask_with_no_repository() -> None:
    desk = started()
    declaration.add_ask(desk.doc, generated.text(), None, baseline=True)
    desk.write_declaration()
    session_record.refresh(desk.records)
    assert picks.first(desk.record()[declaration_fields.ITEMS])[session_record.REPOSITORY] is None


def test_must_carry_a_finished_item_as_done_with_the_time_it_changed() -> None:
    desk = started()
    item_id = desk.declare()
    session_record.refresh(desk.records)
    declaration.set_done(desk.doc, item_id)
    desk.write_declaration()
    at = desk.later()
    session_record.refresh(desk.records)
    row = picks.first(desk.record()[declaration_fields.ITEMS])
    assert (row[session_record.STATE], row[session_record.UPDATED_AT]) == (declaration_fields.DONE, at)


def test_control_an_unchanged_item_keeps_its_time() -> None:
    desk = started()
    desk.declare()
    session_record.refresh(desk.records)
    at = session_record.stamp(desk.records)
    desk.later()
    session_record.refresh(desk.records)
    assert picks.first(desk.record()[declaration_fields.ITEMS])[session_record.UPDATED_AT] == at


def test_must_carry_a_dropped_item_as_dropped() -> None:
    desk = started()
    item_id = desk.declare()
    declaration.drop(desk.doc, item_id, {declaration_fields.WORDS: generated.text()})
    desk.write_declaration()
    session_record.refresh(desk.records)
    row = picks.first(desk.record()[declaration_fields.ITEMS])
    assert row[session_record.STATE] == declaration_fields.DROPPED


def test_must_carry_an_archived_item_as_done() -> None:
    desk = started()
    desk.declare()
    desk.files.write_text(desk.records.declaration_path + declaration.ARCHIVE_SUFFIX, json.dumps(desk.doc))
    desk.files.remove(desk.records.declaration_path)
    session_record.refresh(desk.records)
    row = picks.first(desk.record()[declaration_fields.ITEMS])
    assert row[session_record.STATE] == declaration_fields.DONE


def test_must_rebuild_a_lost_declaration_from_the_record() -> None:
    desk = started()
    desk.declare()
    declaration.drop(desk.doc, desk.declare(), {declaration_fields.WORDS: generated.text()})
    desk.write_declaration()
    session_record.refresh(desk.records)
    held = desk.record()[declaration_fields.ITEMS]
    desk.files.remove(desk.records.declaration_path)
    session_record.refresh(desk.records)
    rebuilt = json.loads(desk.files.read_text(desk.records.declaration_path))
    assert (rebuilt, desk.record()[declaration_fields.ITEMS]) == (desk.doc, held)


def test_control_a_record_with_no_item_rebuilds_no_declaration() -> None:
    desk = started()
    session_record.refresh(desk.records)
    assert not desk.files.is_file(desk.records.declaration_path)


def test_must_carry_one_row_for_an_item_both_archived_and_declared() -> None:
    desk = started()
    item_id = desk.declare()
    desk.files.write_text(desk.records.declaration_path + declaration.ARCHIVE_SUFFIX, json.dumps(desk.doc))
    session_record.refresh(desk.records)
    rows = desk.record()[declaration_fields.ITEMS]
    assert [(row[parking_lot_fields.ROW_ID], row[session_record.STATE]) for row in rows] == [
        (item_id, parking_lot_fields.OPEN)
    ]


def test_must_carry_a_commit_card_with_its_other_fields_as_detail() -> None:
    desk = started()
    key, held = generated.repo_name(), card()
    desk.cards = [(key, held)]
    session_record.refresh(desk.records)
    assert desk.record()[session_record.COMMIT_MESSAGES] == [
        {
            parking_lot_fields.ROW_ID: key,
            session_record.REPOSITORY: held[parking_lot.REPO],
            parking_lot.MESSAGE: held[parking_lot.MESSAGE],
            parking_lot.READY: held[parking_lot.READY],
            session_record.DETAIL: {
                parking_lot.REPO: held[parking_lot.REPO],
                parking_lot.GATE_STATE: held[parking_lot.GATE_STATE],
            },
            parking_lot.WRITTEN_AT: held[parking_lot.WRITTEN_AT],
            parking_lot.LANDED_AT: None,
        }
    ]


def test_must_count_a_card_as_shown_at_the_time_it_was_written() -> None:
    desk = started()
    key, held = generated.repo_name(), card()
    desk.cards = [(key, held)]
    session_record.refresh(desk.records)
    assert desk.shown == [(key, held[parking_lot.WRITTEN_AT])]


def test_control_a_landed_card_is_not_counted_as_shown() -> None:
    desk = started()
    desk.cards = [(generated.repo_name(), {**card(), parking_lot.LANDED_AT: generated.text()})]
    session_record.refresh(desk.records)
    assert desk.shown == []


def test_must_keep_a_commit_message_whose_card_is_gone() -> None:
    desk = started()
    desk.cards = [(generated.repo_name(), card())]
    session_record.refresh(desk.records)
    held = desk.record()[session_record.COMMIT_MESSAGES]
    desk.cards = []
    session_record.refresh(desk.records)
    assert desk.record()[session_record.COMMIT_MESSAGES] == held


def test_must_mark_a_commit_message_landed_once_its_commit_is_on_origin() -> None:
    desk, key, held = started(), generated.repo_name(), card()
    desk.cards = [(key, held)]
    session_record.refresh(desk.records)
    written = datetime.fromisoformat(held[parking_lot.WRITTEN_AT])
    at = desk.land(key, written.isoformat())
    line = session_record.LANDED_LINE.format(id=key, repo=held[parking_lot.REPO])
    printed = (desk.done(session_record.ANSWERS), desk.done(session_record.ANSWERS))
    assert printed == (line, session_record.NOTHING_NEW)
    assert picks.first(desk.record()[session_record.COMMIT_MESSAGES])[parking_lot.LANDED_AT] == at


def test_control_an_earlier_message_landing_leaves_the_card_written_after_it_open() -> None:
    desk, key, held = started(), generated.repo_name(), card()
    desk.cards = [(key, held)]
    session_record.refresh(desk.records)
    desk.land(key, desk.later())
    assert desk.done(session_record.ANSWERS) == session_record.NOTHING_NEW


def test_control_a_landing_the_session_already_recorded_is_not_new() -> None:
    desk, key, held = started(), generated.repo_name(), card()
    desk.cards = [(key, {**held, parking_lot.LANDED_AT: generated.text()})]
    session_record.refresh(desk.records)
    desk.land(key, held[parking_lot.WRITTEN_AT])
    assert desk.done(session_record.ANSWERS) == session_record.NOTHING_NEW


def test_control_an_unreadable_card_is_left_out() -> None:
    desk = started()
    desk.cards = [(generated.repo_name(), {})]
    session_record.refresh(desk.records)
    assert desk.record()[session_record.COMMIT_MESSAGES] == []


def test_must_read_a_landed_card_before_the_card_written_after_it() -> None:
    files, folder, key = FakeFiles(), generated.lowercase_token(), generated.repo_name()
    landed, current = card(), card()
    files.write_text(os.path.join(folder, key + parking_lot_commits.LANDED_SUFFIX), json.dumps(landed))
    files.write_text(os.path.join(folder, key + session_home.JSON_SUFFIX), json.dumps(current))
    assert session_record.written_cards(folder, files) == [(key, landed), (key, current)]


def test_control_a_session_with_no_card_folder_has_no_card() -> None:
    assert session_record.written_cards(generated.lowercase_token(), FakeFiles()) == []


def test_must_park_a_question_and_mark_the_item_it_blocks() -> None:
    desk = started()
    item_id, asked = desk.declare(), question()
    parked = desk.park(item_id, asked)
    record = desk.record()
    assert record[parking_lot_fields.QUESTIONS] == [
        {
            parking_lot_fields.ROW_ID: parked,
            **asked,
            artifact_check.ASKEDAT: session_record.stamp(desk.records),
            recorded_questions.WITHDRAWN_AT: None,
            parking_lot_fields.WITHDRAWN_REASON: None,
        }
    ]
    assert picks.first(record[declaration_fields.ITEMS])[session_record.QUESTION_ID] == parked
    assert desk.held_item(item_id)[declaration_fields.PENDING] == parked


def test_must_carry_no_question_id_for_a_question_the_record_does_not_hold() -> None:
    desk = started()
    declaration.set_pending(desk.doc, desk.declare(), question_id())
    desk.write_declaration()
    session_record.refresh(desk.records)
    assert picks.first(desk.record()[declaration_fields.ITEMS])[session_record.QUESTION_ID] is None


def test_must_refuse_a_question_parked_twice() -> None:
    desk = started()
    item_id = desk.declare()
    parked = desk.park(item_id)
    refusal = desk.refused(session_record.PARK, parked, desk.question_file(question()), session_record.BLOCKS, item_id)
    assert refusal == session_record.REFUSED.format(session_record.ALREADY_PARKED.format(parked))


@pytest.mark.parametrize("missing", session_record.QUESTION_FILE_FIELDS)
def test_must_refuse_a_question_missing_a_field_and_mark_no_item(missing: str) -> None:
    desk = started()
    item_id, asked = desk.declare(), question()
    del asked[missing]
    desk.refused(session_record.PARK, question_id(), desk.question_file(asked), session_record.BLOCKS, item_id)
    assert declaration_fields.PENDING not in desk.held_item(item_id)


def test_must_refuse_a_question_file_carrying_an_answer() -> None:
    desk = started()
    path = desk.question_file({**question(), parking_lot_fields.ANSWER: generated.text()})
    refusal = desk.refused(session_record.PARK, question_id(), path, session_record.BLOCKS, desk.declare())
    assert refusal == session_record.REFUSED.format(
        session_record.UNKNOWN_FIELDS.format(
            allowed=session_record.LIST_JOIN.join(session_record.QUESTION_FILE_FIELDS),
            found=parking_lot_fields.ANSWER,
        )
    )


def test_must_refuse_a_question_file_that_holds_no_object() -> None:
    desk = started()
    path = desk.question_file([])
    refusal = desk.refused(session_record.PARK, question_id(), path, session_record.BLOCKS, desk.declare())
    assert refusal == session_record.REFUSED.format(session_record.NOT_A_QUESTION_FILE.format(path))


def test_must_refuse_a_question_file_outside_every_allowed_folder() -> None:
    desk = started()
    outside = os.path.join(generated.lowercase_token(), generated.file_name(session_home.JSON_SUFFIX))
    refusal = desk.refused(session_record.PARK, question_id(), outside, session_record.BLOCKS, desk.declare())
    assert refusal == session_record.REFUSED.format(allowed_paths.OUTSIDE.format(path=outside))


def test_must_refuse_a_question_that_blocks_a_finished_item() -> None:
    desk = started()
    item_id = desk.declare()
    declaration.set_done(desk.doc, item_id)
    desk.write_declaration()
    refusal = desk.refused(
        session_record.PARK, question_id(), desk.question_file(question()), session_record.BLOCKS, item_id
    )
    assert refusal == session_record.REFUSED.format(session_record.FINISHED_ITEM.format(item_id))


def test_must_refuse_a_question_when_the_session_declared_nothing() -> None:
    desk = started()
    refusal = desk.refused(
        session_record.PARK,
        question_id(),
        desk.question_file(question()),
        session_record.BLOCKS,
        generated.lowercase_token(),
    )
    assert refusal == session_record.REFUSED.format(session_record.NO_DECLARATION)


def test_must_withdraw_a_question_with_its_reason_and_free_its_item() -> None:
    desk = started()
    item_id, reason = desk.declare(), generated.text()
    parked = desk.park(item_id)
    at = desk.later()
    desk.done(session_record.WITHDRAW, parked, reason)
    row = picks.first(desk.record()[parking_lot_fields.QUESTIONS])
    assert (row[recorded_questions.WITHDRAWN_AT], row[parking_lot_fields.WITHDRAWN_REASON]) == (at, reason)
    assert declaration_fields.PENDING not in desk.held_item(item_id)


def test_must_refuse_to_withdraw_with_a_blank_reason() -> None:
    desk = started()
    parked = desk.park(desk.declare())
    refusal = desk.refused(session_record.WITHDRAW, parked, generated.blank())
    assert refusal == session_record.REFUSED.format(session_record.NO_REASON)


def test_must_refuse_to_withdraw_an_answered_question() -> None:
    desk = started()
    parked = desk.park(desk.declare())
    desk.answer(parked)
    refusal = desk.refused(session_record.WITHDRAW, parked, generated.text())
    assert refusal == session_record.REFUSED.format(session_record.NOT_PARKED.format(parked))


def test_must_log_an_entry_with_its_evidence_under_a_numbered_id() -> None:
    desk = started()
    summary, evidence = generated.text(), generated.text()
    desk.done(artifact_check.LOG, summary, evidence)
    assert desk.record()[artifact_check.LOG] == [
        {
            parking_lot_fields.ROW_ID: session_record.LOG_ID.format(
                number=session_record.FIRST_ENTRY, slug=declaration.slug(summary)
            ),
            session_record.LOGGED_AT: session_record.stamp(desk.records),
            artifact_check.SUMMARY: summary,
            artifact_check.EVIDENCE: evidence,
        }
    ]


def test_must_refuse_a_log_entry_without_evidence() -> None:
    desk = started()
    desk.refused(artifact_check.LOG, generated.text(), generated.blank())
    assert desk.record()[artifact_check.LOG] == []


def test_must_print_a_new_answer_once_and_free_the_item_it_blocked() -> None:
    desk = started()
    item_id = desk.declare()
    row = desk.answer(desk.park(item_id))
    printed = desk.done(session_record.ANSWERS)
    assert (printed, desk.done(session_record.ANSWERS)) == (answered_line(row), session_record.NOTHING_NEW)
    assert declaration_fields.PENDING not in desk.held_item(item_id)


def test_must_print_an_operator_question_and_carry_its_reply() -> None:
    desk = started()
    row, text = desk.ask(), generated.text()
    assert desk.done(session_record.ANSWERS) == asked_line(row)
    desk.done(artifact_check.REPLY, row[parking_lot_fields.ROW_ID], text)
    assert desk.record()[session_record.REPLIES] == [
        {
            parking_lot_fields.ROW_ID: row[parking_lot_fields.ROW_ID],
            artifact_check.REPLY: text,
            artifact_check.REPLIEDAT: session_record.stamp(desk.records),
        }
    ]


def test_control_an_operator_question_with_its_reply_is_not_new() -> None:
    desk = started()
    desk.done(artifact_check.REPLY, desk.ask()[parking_lot_fields.ROW_ID], generated.text())
    assert desk.done(session_record.ANSWERS) == session_record.NOTHING_NEW


def test_must_refuse_a_second_reply() -> None:
    desk = started()
    ask_id = desk.ask()[parking_lot_fields.ROW_ID]
    desk.done(artifact_check.REPLY, ask_id, generated.text())
    refusal = desk.refused(artifact_check.REPLY, ask_id, generated.text())
    assert refusal == session_record.REFUSED.format(session_record.ALREADY_REPLIED.format(ask_id))


def test_must_refuse_a_reply_to_what_the_operator_never_asked() -> None:
    desk = started()
    ask_id = generated.lowercase_token()
    refusal = desk.refused(artifact_check.REPLY, ask_id, generated.text())
    assert refusal == session_record.REFUSED.format(session_record.NOT_ASKED.format(ask_id))


def test_must_wait_until_the_operator_answers_and_leave_the_answer_unread() -> None:
    desk = started()
    parked = desk.park(desk.declare())
    rows: list[dict[str, Any]] = []
    outcome = session_record.run([session_record.WAIT], desk.records, lambda: rows.append(desk.answer(parked)))
    line = answered_line(picks.first(rows))
    assert outcome == (exit_codes.SUCCEEDED, line)
    assert desk.done(session_record.ANSWERS) == line


def test_must_wait_for_an_operator_question_with_none_of_its_own_open() -> None:
    desk, rows = started(), list[dict[str, Any]]()
    outcome = session_record.run([session_record.WAIT], desk.records, lambda: rows.append(desk.ask()))
    assert outcome == (exit_codes.SUCCEEDED, asked_line(picks.first(rows)))


def test_control_an_unsigned_answer_and_question_are_not_the_operators() -> None:
    desk = started()
    answer, ask = desk.answer(desk.park(desk.declare())), desk.ask()
    path = session_record.operator_path(desk.records)
    desk.files.write_text(path, json.dumps({parking_lot_fields.ANSWERED: [answer], session_record.ASKED: [ask]}))
    assert desk.done(session_record.ANSWERS) == session_record.NOTHING_NEW


def test_control_words_signed_for_another_session_are_not_this_ones() -> None:
    desk = started()
    row = desk.ask()
    desk.operator_wrote(session_record.ASKED, operator_signer.asked(generated.session_id(), row))
    assert desk.done(session_record.ANSWERS) == session_record.NOTHING_NEW


def test_control_a_signed_question_is_no_answer() -> None:
    desk = started()
    row = desk.answer(desk.park(desk.declare()))
    signature = operator_signer.operator().signed(
        {**operator_signer.answer_words(desk.records.session_id, row), signed_words.KIND: signed_words.ASK_KIND}
    )
    desk.operator_wrote(parking_lot_fields.ANSWERED, {**row, signed_words.SIGNATURE: signature})
    assert desk.done(session_record.ANSWERS) == session_record.NOTHING_NEW


def test_must_show_the_record_as_it_is_stored() -> None:
    desk = started()
    assert json.loads(desk.done(declaration.SHOW)) == desk.record()


def test_must_keep_records_under_the_account_root() -> None:
    files, session_id = FakeFiles(), generated.session_id()
    adapters = fake_adapters(files, environ=generated_environ(files))
    records = session_record.records_of(session_id, adapters)
    assert records is not None
    assert records.folder == os.path.join(claude_temp.account_root_of(adapters), recorded_questions.RECORDS_FOLDER)


def test_must_mark_a_card_as_shown_once_the_record_holds_it() -> None:
    files, session_id, key, held = FakeFiles(), generated.session_id(), generated.repo_name(), card()
    adapters = fake_adapters(files, environ=generated_environ(files))
    path = os.path.join(parking_lot_commits.commits_dir(session_id, commits=adapters), key)
    files.write_text(path + session_home.JSON_SUFFIX, json.dumps(held))
    records = session_record.records_of(session_id, adapters)
    assert records is not None
    session_record.save(records, session_record.new_record(session_record.stamp(records)))
    assert files.read_text(path + card_owed.PUBLISHED_SUFFIX) == held[parking_lot.WRITTEN_AT]


def test_control_a_run_outside_a_session_has_no_records() -> None:
    assert session_record.process_records(fake_adapters()) is None


def test_must_record_a_refresh_that_fails_and_raise_nothing() -> None:
    files, errors = FakeFiles(), list[BaseException]()
    session_id = generated.session_id()
    environ = {**generated_environ(files), claude_code_protocol.SESSION_ENV: session_id}
    adapters = fake_adapters(files, errors, environ)
    folder = recorded_questions.records_folder(claude_temp.account_root_of(adapters))
    files.write_text(os.path.join(folder, session_id + session_home.JSON_SUFFIX), generated.text())
    session_record.refresh_live(adapters)
    assert [type(error) for error in errors] == [json.JSONDecodeError]
