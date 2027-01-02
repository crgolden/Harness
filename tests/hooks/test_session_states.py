import json
import os
from datetime import datetime
from typing import Any

import pytest

from harness.hooks import caretaker_state, permission_requests, redaction, session_states, user_settings
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, utc_marks
from harness.testing import generated
from tests import picks
from tests.hooks.record_post import Post, credential_name, last_seen, long_ago, started
from tests.skills.hook_status.hook_status_bench import (
    after,
    assistant_text,
    before,
    moment,
    operator,
    peer,
    queued,
    rejected,
    tool_result,
    tool_use,
)
from tests.words import line, word


def reported(post: Post) -> list[dict[str, Any]]:
    return list(json.loads(session_states.report(post.adapters)))


def only(post: Post) -> dict[str, Any]:
    (found,) = reported(post)
    return dict(found)


def texts(post: Post) -> list[str]:
    return [entry[session_states.TEXT] for entry in only(post)[session_states.TIMELINE]]


def entry(at: datetime, kind: str, text: str) -> dict[str, str]:
    return {session_states.AT: utc_marks.record_stamp(at), session_states.KIND: kind, session_states.TEXT: text}


def run_by(post: Post) -> dict[str, Any]:
    pid = post.adapters.pid
    return {caretaker_state.PID: pid, caretaker_state.CREATED: post.adapters.process_status(pid).created}


def test_must_report_a_running_sessions_steps_newest_first() -> None:
    post, at, tool = started(), moment(), word()
    asked, answered, sent, failure = word(), word(), word(), word()
    post.run_here()
    post.said(
        operator(at, asked),
        assistant_text(at, answered),
        tool_use(at, word(), tool),
        tool_result(at, word(), failure, error=True),
        queued(at, protocol.HUMAN, sent),
    )
    assert reported(post) == [
        {
            session_states.SESSION_ID: post.session,
            session_states.STOPPED_AT: None,
            session_states.TIMELINE: [
                entry(at, session_states.OPERATOR, sent),
                entry(at, session_states.FAILURE, failure),
                entry(at, session_states.TOOL, tool),
                entry(at, session_states.AGENT, answered),
                entry(at, session_states.OPERATOR, asked),
            ],
        }
    ]


def test_must_date_a_stopped_session_by_its_newest_step() -> None:
    post, at = started(), moment()
    latest = after(at, generated.number())
    post.said(assistant_text(at, word()), assistant_text(latest, word()))
    assert only(post)[session_states.STOPPED_AT] == utc_marks.record_stamp(latest)


def test_must_date_a_stopped_session_with_no_transcript_by_its_record() -> None:
    post = started()
    assert only(post)[session_states.STOPPED_AT] == last_seen(post)


def test_must_report_a_session_running_while_the_program_that_started_it_lives() -> None:
    post = started()
    caretaker_state.change(post.session, post.adapters, lambda doc: {**doc, **run_by(post)})
    assert only(post)[session_states.STOPPED_AT] is None


def test_control_a_session_whose_starting_program_ended_is_not_running() -> None:
    post = started()
    caretaker_state.change(post.session, post.adapters, lambda doc: {**doc, **run_by(post)})
    post.processes.clear()
    assert only(post)[session_states.STOPPED_AT] == last_seen(post)


def test_control_another_machines_registry_entry_does_not_make_a_session_running() -> None:
    post = started()
    post.register(post.adapters.pid, post.machine + word())
    assert only(post)[session_states.STOPPED_AT] == last_seen(post)


def test_control_a_registry_entry_whose_process_ended_does_not_make_a_session_running() -> None:
    post = started()
    post.run_here()
    post.processes.clear()
    assert only(post)[session_states.STOPPED_AT] == last_seen(post)


def test_must_leave_out_a_stopped_session_unseen_for_longer_than_the_window() -> None:
    post = Post()
    post.start(long_ago(session_states.RECENT))
    assert reported(post) == []


def test_control_a_running_session_unseen_for_longer_than_the_window_is_reported() -> None:
    post = Post()
    post.start(long_ago(session_states.RECENT))
    post.run_here()
    assert only(post)[session_states.STOPPED_AT] is None


def test_control_a_machine_with_no_records_reports_nothing() -> None:
    assert reported(Post()) == []


def test_control_a_result_that_did_not_fail_and_a_peers_message_are_no_steps() -> None:
    post, at = started(), moment()
    post.said(tool_result(at, word(), word()), peer(at, word(), word()))
    assert texts(post) == []


def test_must_remove_a_credential_before_cutting_the_text_it_straddles() -> None:
    post = started()
    lead = generated.lowercase_token(session_states.LONGEST_TEXT - len(redaction.REDACTED))
    post.said(assistant_text(moment(), lead + post.credential + word()))
    assert texts(post) == [lead + redaction.REDACTED + session_states.ELLIPSIS]


def test_must_keep_only_the_newest_steps() -> None:
    post, at = started(), moment()
    said = [line(word(), str(number)) for number in range(session_states.ENTRIES_KEPT + generated.count())]
    post.said(*(assistant_text(at, text) for text in said))
    assert texts(post) == list(reversed(said))[: session_states.ENTRIES_KEPT]


def test_must_close_a_request_nobody_waits_on() -> None:
    post = started()
    permission_requests.opened(permission_requests.Desk(post.session, post.folder, post.adapters), word(), word())
    post.processes.clear()
    reported(post)
    assert post.request()[permission_requests.CLOSED_AT] is not None


def asked_at(post: Post, tool: str, given: dict[str, Any]) -> datetime:
    desk = permission_requests.Desk(post.session, post.folder, post.adapters)
    row = permission_requests.opened(desk, tool, redaction.input_text(given))
    return datetime.fromisoformat(row[permission_requests.REQUESTED_AT])


def test_must_close_a_request_the_terminal_denied() -> None:
    post, call, tool, given = started(), word(), word(), {protocol.COMMAND: word()}
    at = asked_at(post, tool, given)
    post.said(tool_use(at, call, tool, given), rejected(after(at, generated.number()), call))
    reported(post)
    assert post.request()[permission_requests.CLOSED_AT] is not None


def test_control_a_request_whose_call_has_not_ended_stays_open() -> None:
    post, tool, given = started(), word(), {protocol.COMMAND: word()}
    at = asked_at(post, tool, given)
    post.said(tool_use(at, word(), tool, given))
    reported(post)
    assert post.request()[permission_requests.CLOSED_AT] is None


def test_control_the_same_call_denied_before_the_request_leaves_it_open() -> None:
    post, call, tool, given = started(), word(), word(), {protocol.COMMAND: word()}
    earlier = before(asked_at(post, tool, given), generated.number())
    post.said(tool_use(earlier, call, tool, given), rejected(earlier, call))
    reported(post)
    assert post.request()[permission_requests.CLOSED_AT] is None


def test_control_another_call_denied_leaves_the_request_open() -> None:
    post, call, tool = started(), word(), word()
    at = asked_at(post, tool, {protocol.COMMAND: word()})
    post.said(tool_use(at, call, tool, {protocol.COMMAND: word()}), rejected(at, call))
    reported(post)
    assert post.request()[permission_requests.CLOSED_AT] is None


@pytest.mark.parametrize("name", user_settings.PROJECT_SETTINGS_FILES)
def test_must_refuse_to_report_when_a_settings_file_cannot_be_parsed(name: str) -> None:
    post = started()
    post.files.write_text(os.path.join(post.workspace, claude_temp.CLAUDE_FOLDER, name), word())
    with pytest.raises(json.JSONDecodeError):
        reported(post)


def test_must_remove_a_credential_only_the_workspace_settings_hold() -> None:
    post, held = started(), word()
    settings = {protocol.ENV: {credential_name(): held}}
    path = os.path.join(post.workspace, claude_temp.CLAUDE_FOLDER, picks.last(user_settings.PROJECT_SETTINGS_FILES))
    post.files.write_text(path, json.dumps(settings))
    post.said(assistant_text(moment(), held))
    assert texts(post) == [redaction.REDACTED]
