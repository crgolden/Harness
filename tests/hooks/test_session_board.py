import json
import os
from typing import Any

import pytest

from harness.hooks import (
    audit_findings,
    declaration_fields,
    parking_lot_fields,
    record_rules,
    recorded_questions,
    redaction,
    session_board,
    session_record,
    signed_words,
)
from harness.shared import session_home
from harness.testing import generated
from tests import picks
from tests.fakes import RefusedReplacements
from tests.hooks.test_session_record import Desk, started


def refusal(reason: str) -> str:
    return session_record.REFUSED.format(reason)


def folder_path() -> str:
    return session_home.SLASH.join((generated.lowercase_token(), generated.lowercase_token()))


def peer_claim(desk: Desk, repo: str, path: str, **changed: Any) -> tuple[str, dict[str, Any]]:
    session_id = generated.session_id()
    row = {
        parking_lot_fields.ROW_ID: generated.lowercase_token(),
        session_board.REPOSITORY: repo,
        session_board.PATHS: [path],
        session_board.CLAIMED_AT: generated.text(),
        session_board.RELEASED_AT: None,
    }
    record = {
        session_board.ENDED_AT: None,
        session_board.LAST_SEEN_AT: generated.text(),
        session_board.CLAIMS: [{**row, **changed}],
    }
    desk.files.write_text(recorded_questions.record_path(desk.records.folder, session_id), json.dumps(record))
    return session_id, record


def claim_row(desk: Desk) -> Any:
    return picks.first(desk.record()[session_board.CLAIMS])


def offer(desk: Desk, **changed: Any) -> dict[str, Any]:
    row = {
        recorded_questions.SESSION_ID: generated.session_id(),
        parking_lot_fields.ROW_ID: generated.lowercase_token(),
        recorded_questions.TO_SESSION_ID: desk.records.session_id,
        record_rules.SUMMARY: generated.text(),
        session_board.DETAIL: generated.text(),
        recorded_questions.HANDED_AT: generated.text(),
        session_board.OUTCOME: None,
        recorded_questions.TAKEN_AT: None,
        **changed,
    }
    desk.operator_wrote(recorded_questions.HANDOFFS, row)
    return row


def offered_line(row: dict[str, Any]) -> str:
    return session_board.OFFERED_LINE.format(
        id=row[parking_lot_fields.ROW_ID],
        session=row[recorded_questions.SESSION_ID],
        summary=row[record_rules.SUMMARY],
        detail=row[session_board.DETAIL],
    )


def take(desk: Desk, row: dict[str, Any], outcome: str) -> tuple[int, str]:
    return desk.run(session_record.TAKEN, row[recorded_questions.SESSION_ID], row[parking_lot_fields.ROW_ID], outcome)


def page_file(desk: Desk, content: str) -> str:
    path = os.path.join(desk.root, generated.file_name(session_board.REPORT_SUFFIX))
    desk.files.write_text(path, content)
    return path


def report_arguments(desk: Desk, content: str) -> list[str]:
    return [
        session_record.REPORT,
        generated.lowercase_token(),
        generated.text(),
        generated.text(),
        page_file(desk, content),
    ]


def test_control_a_new_record_holds_no_list_a_store_might_not_know() -> None:
    lists = {session_board.CLAIMS, recorded_questions.HANDOFFS, session_board.TAKEN, recorded_questions.REPORTS}
    assert not lists & set(started().record())


def test_must_claim_files_of_a_repository() -> None:
    desk = started()
    repo, path = generated.repo_name(), folder_path()
    desk.done(session_record.CLAIM, repo, path.replace(session_home.SLASH, session_home.BACKSLASH))
    row = claim_row(desk)
    held = (row[session_board.REPOSITORY], row[session_board.PATHS], row[session_board.CLAIMED_AT])
    assert (held, row[session_board.RELEASED_AT]) == ((repo, [path], session_record.stamp(desk.records)), None)


@pytest.mark.parametrize("path", [os.pardir, os.curdir])
def test_must_refuse_a_claim_on_a_path_outside_the_repository(path: str) -> None:
    refused = started().refused(session_record.CLAIM, generated.repo_name(), path)
    assert refused == refusal(session_board.NOT_A_PATH.format(path))


def test_must_refuse_a_claim_on_an_absolute_path() -> None:
    desk = started()
    refused = desk.refused(session_record.CLAIM, generated.repo_name(), desk.root)
    assert refused == refusal(session_board.NOT_A_PATH.format(desk.root))


def test_must_name_the_session_that_already_claims_a_folder_the_path_is_in() -> None:
    desk, repo, path = started(), generated.repo_name(), folder_path()
    parent = picks.first(session_home.relative_parts(path))
    session_id, record = peer_claim(desk, repo.upper(), parent)
    printed = desk.done(session_record.CLAIM, repo, path)
    assert printed.splitlines()[session_board.FIRST_ROW :] == [
        session_board.CONFLICT_LINE.format(
            session=session_id,
            paths=parent,
            repo=repo,
            since=picks.first(record[session_board.CLAIMS])[session_board.CLAIMED_AT],
            seen=record[session_board.LAST_SEEN_AT],
        )
    ]


def test_control_a_released_claim_another_file_and_another_repository_do_not_conflict() -> None:
    desk, repo, path = started(), generated.repo_name(), folder_path()
    peer_claim(desk, repo, path, **{session_board.RELEASED_AT: generated.text()})
    peer_claim(desk, repo, folder_path())
    peer_claim(desk, generated.repo_name(), path)
    printed = desk.done(session_record.CLAIM, repo, path)
    assert printed == session_board.CLAIMED_LINE.format(claim_row(desk)[parking_lot_fields.ROW_ID])


def test_control_an_ended_sessions_claim_does_not_conflict() -> None:
    desk, repo, path = started(), generated.repo_name(), folder_path()
    session_id, record = peer_claim(desk, repo, path)
    ended = {**record, session_board.ENDED_AT: generated.text()}
    desk.files.write_text(recorded_questions.record_path(desk.records.folder, session_id), json.dumps(ended))
    printed = desk.done(session_record.CLAIM, repo, path)
    assert printed == session_board.CLAIMED_LINE.format(claim_row(desk)[parking_lot_fields.ROW_ID])


def test_must_release_a_claim_once() -> None:
    desk = started()
    desk.done(session_record.CLAIM, generated.repo_name(), folder_path())
    claim_id, at = claim_row(desk)[parking_lot_fields.ROW_ID], desk.later()
    desk.done(session_record.RELEASE, claim_id)
    assert claim_row(desk)[session_board.RELEASED_AT] == at
    assert desk.refused(session_record.RELEASE, claim_id) == refusal(session_board.NOT_CLAIMED.format(claim_id))


def test_must_hand_work_to_another_session() -> None:
    desk = started()
    receiver, summary, detail = generated.session_id(), generated.text(), generated.text()
    desk.done(declaration_fields.HANDOFF, receiver, summary, detail)
    row = picks.first(desk.record()[recorded_questions.HANDOFFS])
    held = (row[recorded_questions.TO_SESSION_ID], row[record_rules.SUMMARY], row[session_board.DETAIL])
    assert held == (receiver, summary, detail)


def test_must_refuse_a_hand_off_to_what_is_no_session_id() -> None:
    receiver = generated.lowercase_token()
    refused = started().refused(declaration_fields.HANDOFF, receiver, generated.text(), generated.text())
    assert refused == refusal(session_board.NOT_A_SESSION.format(receiver))


def test_must_refuse_a_hand_off_to_itself() -> None:
    desk = started()
    refused = desk.refused(declaration_fields.HANDOFF, desk.records.session_id, generated.text(), generated.text())
    assert refused == refusal(session_board.OWN_SESSION)


def test_must_refuse_a_hand_off_with_nothing_to_do() -> None:
    refused = started().refused(declaration_fields.HANDOFF, generated.session_id(), generated.text(), generated.blank())
    assert refused == refusal(session_board.BLANK.format(session_board.DETAIL))


def test_must_print_a_hand_off_once() -> None:
    desk = started()
    line = offered_line(offer(desk))
    printed = (desk.done(session_record.ANSWERS), desk.done(session_record.ANSWERS))
    assert printed == (line, session_record.NOTHING_NEW)


def test_must_take_a_hand_off_with_its_outcome() -> None:
    desk, outcome = started(), generated.text()
    row = offer(desk)
    take(desk, row, outcome)
    assert desk.record()[session_board.TAKEN] == [
        {
            session_board.FROM_SESSION_ID: row[recorded_questions.SESSION_ID],
            parking_lot_fields.ROW_ID: row[parking_lot_fields.ROW_ID],
            session_board.OUTCOME: outcome,
            recorded_questions.TAKEN_AT: session_record.stamp(desk.records),
        }
    ]
    assert desk.done(session_record.ANSWERS) == session_record.NOTHING_NEW


def test_must_refuse_to_take_a_hand_off_twice() -> None:
    desk = started()
    row = offer(desk)
    take(desk, row, generated.text())
    _, refused = take(desk, row, generated.text())
    assert refused == refusal(
        session_board.NOT_OFFERED.format(session=row[recorded_questions.SESSION_ID], id=row[parking_lot_fields.ROW_ID])
    )


def test_control_a_hand_off_to_another_session_is_neither_told_nor_taken() -> None:
    desk = started()
    row = offer(desk, **{recorded_questions.TO_SESSION_ID: generated.session_id()})
    _, refused = take(desk, row, generated.text())
    expected = session_board.NOT_OFFERED.format(
        session=row[recorded_questions.SESSION_ID], id=row[parking_lot_fields.ROW_ID]
    )
    assert (refused, desk.done(session_record.ANSWERS)) == (refusal(expected), session_record.NOTHING_NEW)


def test_must_tell_the_giver_the_outcome() -> None:
    desk, receiver = started(), generated.session_id()
    row = offer(
        desk,
        **{
            recorded_questions.SESSION_ID: desk.records.session_id,
            recorded_questions.TO_SESSION_ID: receiver,
            session_board.OUTCOME: generated.text(),
            recorded_questions.TAKEN_AT: generated.text(),
        },
    )
    assert desk.done(session_record.ANSWERS) == session_board.OUTCOME_LINE.format(
        id=row[parking_lot_fields.ROW_ID], session=receiver, outcome=row[session_board.OUTCOME]
    )


def test_must_report_a_page_with_its_findings() -> None:
    desk, content = started(), generated.text()
    finding = {audit_findings.KEY: generated.lowercase_token(), audit_findings.DETAIL: None}
    listed = desk.question_file({audit_findings.ROWS: [{audit_findings.KEY: finding[audit_findings.KEY]}]})
    arguments = report_arguments(desk, content)
    _, kind, title, summary, _ = arguments
    desk.done(*arguments, session_record.FINDINGS_FLAG, listed)
    assert desk.record()[recorded_questions.REPORTS] == [
        {
            parking_lot_fields.ROW_ID: kind,
            signed_words.KIND: kind,
            session_board.TITLE: title,
            record_rules.SUMMARY: summary,
            recorded_questions.PRODUCED_AT: session_record.stamp(desk.records),
            session_board.FINDINGS: [finding],
        }
    ]
    stored = session_board.report_path(desk.records.folder, desk.records.session_id, kind)
    assert desk.files.read_text(stored) == content


def test_must_replace_an_earlier_report_of_the_same_kind() -> None:
    desk, newest = started(), generated.text()
    first = report_arguments(desk, generated.text())
    _, kind, title, summary, _ = first
    desk.done(*first)
    desk.done(session_record.REPORT, kind, title, summary, page_file(desk, newest))
    stored = session_board.report_path(desk.records.folder, desk.records.session_id, kind)
    assert (len(desk.record()[recorded_questions.REPORTS]), desk.files.read_text(stored)) == (
        session_board.FIRST_ROW,
        newest,
    )


def test_must_keep_a_known_credential_out_of_a_reports_page() -> None:
    desk = started()
    arguments = report_arguments(desk, desk.credential)
    _, kind, *_ = arguments
    desk.done(*arguments)
    stored = session_board.report_path(desk.records.folder, desk.records.session_id, kind)
    assert desk.files.read_text(stored) == redaction.REDACTED


def test_must_leave_the_record_unchanged_when_the_reports_page_cannot_be_written() -> None:
    files = RefusedReplacements()
    desk = started(files)
    arguments = report_arguments(desk, generated.text())
    _, kind, *_ = arguments
    stored = session_board.report_path(desk.records.folder, desk.records.session_id, kind)
    files.refused.add(stored)
    before = desk.record()
    assert (desk.refused(*arguments), desk.record()) == (refusal(stored), before)


def test_must_refuse_a_report_kind_that_is_no_file_name() -> None:
    desk, kind = started(), os.pardir
    refused = desk.refused(
        session_record.REPORT, kind, generated.text(), generated.text(), page_file(desk, generated.text())
    )
    assert refused == refusal(session_board.NOT_A_KIND.format(kind))


def test_must_refuse_a_page_the_store_cannot_keep() -> None:
    desk = started()
    arguments = report_arguments(desk, generated.text() + session_board.NUL)
    assert desk.refused(*arguments) == refusal(session_board.HOLDS_NUL.format(picks.last(arguments)))


def test_must_refuse_a_findings_file_that_holds_none() -> None:
    desk = started()
    path = desk.question_file({})
    refused = desk.refused(*report_arguments(desk, generated.text()), session_record.FINDINGS_FLAG, path)
    expected = session_board.NOT_FINDINGS.format(path=path, rows=audit_findings.ROWS, key=audit_findings.KEY)
    assert refused == refusal(expected)
