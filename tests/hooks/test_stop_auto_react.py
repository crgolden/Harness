import json
import os
import types
from datetime import UTC, datetime

from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import session_home
from harness.testing import generated
from harness.transcripts import handle
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.test_session_quarantine import Bench
from tests.transcript_records import Record, assistant, compact_lines, tool_use
from tests.transcripts import transcript_fixtures
from tests.words import folder, phrase, word


def notice(body: str) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.TASK_NOTIFICATION},
        protocol.MESSAGE: {protocol.CONTENT: protocol.NOTIFICATION_OPEN + body + protocol.NOTIFICATION_CLOSE},
    }


def auto_react_notice() -> Record:
    return notice(check.AUTO_REACT_MARKER + phrase())


def completion_notice() -> Record:
    return notice(protocol.NOTIFICATION_TASK_ID.format(word()) + protocol.NOTIFICATION_COMPLETED)


def folded(*records: Record) -> bool:
    files = FakeFiles()
    path = transcript_fixtures.placed(files.temp)
    transcript_fixtures.write_bytes(files, path, compact_lines(*records))
    return check.bare_auto_react_turn(path, opening=fake_adapters(files))


def test_must_read_a_turn_an_auto_react_notice_opened_with_no_tool_call_as_bare() -> None:
    assert folded(auto_react_notice(), assistant(phrase()))


def test_control_a_tool_call_in_the_auto_react_turn_makes_it_no_longer_bare() -> None:
    assert not folded(auto_react_notice(), tool_use(), assistant(phrase()))


def test_control_a_completion_notice_opens_no_bare_turn() -> None:
    assert not folded(completion_notice(), assistant(phrase()))


def test_control_a_notice_without_the_marker_opens_no_bare_turn() -> None:
    assert not folded(notice(phrase()), assistant(phrase()))


def test_must_judge_only_the_newest_turn() -> None:
    assert folded(auto_react_notice(), tool_use(), assistant(phrase()), auto_react_notice(), assistant(phrase()))


def test_control_a_missing_transcript_is_not_bare() -> None:
    assert not check.bare_auto_react_turn(handle.named(folder(word())), opening=fake_adapters(FakeFiles()))


def test_control_no_transcript_is_not_bare() -> None:
    assert not check.bare_auto_react_turn(handle.EMPTY, opening=fake_adapters(FakeFiles()))


def verdict(bare: bool, streak: int, achieved: bool = False) -> tuple[check.Verdict | None, list[BaseException]]:
    held = Bench()
    root, safe_id = folder(word()), word()
    held.files.write_text(os.path.join(root, safe_id + session_home.JSON_SUFFIX), json.dumps({check.STREAK: streak}))
    moment = datetime.fromtimestamp(generated.number(), UTC)
    refused = check.Refused(files=held.files, clock=lambda: moment, record=held.errors.append, deferred={})
    decision = check.Decision(
        files=held.files,
        refused=refused,
        quarantine=held.place(),
        achieved=lambda transcript: achieved,
        auto_react=lambda transcript: bare,
    )
    v = types.SimpleNamespace(
        session_id=held.session,
        quarantine_root=held.root,
        transcript=held.opened,
        state_root=root,
        safe_id=safe_id,
        facts={},
        decision=decision,
        adapters=fake_adapters(held.files),
    )
    found = check.early_verdict(v)
    return found, held.errors


def test_must_allow_a_bare_auto_react_turn_after_an_earned_stop() -> None:
    assert verdict(bare=True, streak=check.NO_COUNT) == ((check.AUTO_REACT_SIGNAL, None), [])


def test_control_an_auto_react_turn_that_is_not_bare_is_judged() -> None:
    assert verdict(bare=False, streak=check.NO_COUNT) == (None, [])


def test_control_a_bare_auto_react_turn_after_a_refused_stop_is_judged() -> None:
    assert verdict(bare=True, streak=generated.number()) == (None, [])


def test_must_allow_a_stop_once_the_goal_is_achieved() -> None:
    assert verdict(bare=False, streak=generated.number(), achieved=True) == ((check.GOAL_ACHIEVED_SIGNAL, None), [])
