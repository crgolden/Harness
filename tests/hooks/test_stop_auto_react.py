import functools
import json
import os
import types
from datetime import UTC, datetime
from typing import Any

from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol as protocol
from harness.shared import session_home
from harness.testing import generated
from tests.fakes import FakeFiles, fake_adapters
from tests.hooks.test_session_quarantine import Bench
from tests.transcript_records import Record, assistant, tool_use
from tests.words import folder, phrase, word


def notice(body: str) -> Record:
    return {
        protocol.TYPE: protocol.USER,
        protocol.ORIGIN: {protocol.ORIGIN_KIND: protocol.TASK_NOTIFICATION},
        protocol.MESSAGE: {protocol.CONTENT: protocol.NOTIFICATION_OPEN + body + protocol.NOTIFICATION_CLOSE},
    }


def auto_react_notice() -> Record:
    return notice(gate.AUTO_REACT_MARKER + phrase())


def completion_notice() -> Record:
    return notice(protocol.NOTIFICATION_TASK_ID.format(word()) + protocol.NOTIFICATION_COMPLETED)


def folded(*records: Record) -> bool:
    return functools.reduce(gate.fold_auto_react, records, gate.fresh_auto_react())[gate.BARE]


def test_must_read_a_turn_an_auto_react_notice_opened_with_no_tool_call_as_bare() -> None:
    assert folded(auto_react_notice(), assistant(phrase()))


def test_control_a_tool_call_in_the_auto_react_turn_makes_it_no_longer_bare() -> None:
    assert not folded(auto_react_notice(), tool_use(), assistant(phrase()))


def test_control_a_completion_notice_opens_no_bare_turn() -> None:
    assert not folded(completion_notice(), assistant(phrase()))


def test_control_no_turn_at_all_is_not_bare() -> None:
    assert not folded(assistant(phrase()))


class Folds:
    def __init__(self, bare: bool) -> None:
        self.bare = bare
        self.asked: list[tuple[Any, ...]] = []
        self.restarts: list[Any] = []

    def fold(self, path: str, kind: str, needles: Any, fresh: Any, step: Any, *, restart: Any) -> dict[str, bool]:
        self.asked.append((path, kind, step))
        self.restarts.append(restart)
        return {gate.BARE: self.bare}


def test_must_read_the_bare_state_the_transcript_fold_returns() -> None:
    files, path, folds = FakeFiles(), folder(word()), Folds(True)
    files.write_text(path, generated.text())
    assert gate.bare_auto_react_turn(path, files=files, fold=folds.fold)
    assert folds.asked == [(path, gate.AUTO_REACT_KIND, gate.fold_auto_react)]


def test_must_restart_a_fresh_fold_at_the_newest_turn_start() -> None:
    files, path, folds = FakeFiles(), folder(word()), Folds(True)
    files.write_text(path, generated.text())
    gate.bare_auto_react_turn(path, files=files, fold=folds.fold)
    (restart,) = folds.restarts
    assert (restart.groups, restart.starts) == (gate.TURN_START_GROUPS, gate.starts_a_turn_line)


def line_of(record: Record) -> bytes:
    return json.dumps(record).encode()


def test_must_read_a_notice_line_as_a_turn_start() -> None:
    assert gate.starts_a_turn_line(line_of(auto_react_notice()))


def test_control_an_assistant_line_starts_no_turn() -> None:
    assert not gate.starts_a_turn_line(line_of(assistant(phrase())))


def test_control_a_line_that_is_no_json_starts_no_turn() -> None:
    assert not gate.starts_a_turn_line(phrase().encode())


def test_control_a_missing_transcript_is_never_folded() -> None:
    folds = Folds(True)
    assert not gate.bare_auto_react_turn(folder(word()), files=FakeFiles(), fold=folds.fold)
    assert folds.asked == []


def test_control_no_transcript_is_not_bare() -> None:
    assert not gate.bare_auto_react_turn(None, files=FakeFiles(), fold=Folds(True).fold)


def verdict(bare: bool, streak: int, achieved: bool = False) -> tuple[gate.Verdict | None, list[BaseException]]:
    held = Bench()
    root, safe_id = folder(word()), word()
    held.files.write_text(os.path.join(root, safe_id + session_home.JSON_SUFFIX), json.dumps({gate.STREAK: streak}))
    moment = datetime.fromtimestamp(generated.number(), UTC)
    refused = gate.Refused(files=held.files, clock=lambda: moment, record=held.errors.append)
    decision = gate.Decision(
        files=held.files,
        refused=refused,
        quarantine=held.place(),
        achieved=lambda path: achieved,
        auto_react=lambda path: bare,
    )
    v = types.SimpleNamespace(
        session_id=held.session,
        quarantine_root=held.root,
        transcript_path=held.transcript_path,
        state_root=root,
        safe_id=safe_id,
        facts={},
        decision=decision,
        adapters=fake_adapters(held.files),
    )
    found = gate.early_verdict(v)
    return found, held.errors


def test_must_allow_a_bare_auto_react_turn_after_an_earned_stop() -> None:
    assert verdict(bare=True, streak=gate.NO_COUNT) == ((gate.AUTO_REACT_SIGNAL, None), [])


def test_control_an_auto_react_turn_that_is_not_bare_is_judged() -> None:
    assert verdict(bare=False, streak=gate.NO_COUNT) == (None, [])


def test_control_a_bare_auto_react_turn_after_a_refused_stop_is_judged() -> None:
    assert verdict(bare=True, streak=generated.number()) == (None, [])


def test_must_allow_a_stop_once_the_goal_is_achieved() -> None:
    assert verdict(bare=False, streak=generated.number(), achieved=True) == ((gate.GOAL_ACHIEVED_SIGNAL, None), [])
