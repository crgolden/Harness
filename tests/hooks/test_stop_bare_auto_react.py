from collections.abc import Callable
from typing import Any

from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol
from tests import picks
from tests.fakes import FakeFiles
from tests.words import word


class Fold:
    def __init__(self, records: list[dict[str, Any]]) -> None:
        self.records = records
        self.asked: list[tuple[str, tuple[bytes, ...]]] = []

    def __call__(
        self,
        path: str,
        kind: str,
        needles: tuple[bytes, ...],
        fresh: Callable[[], dict[str, bool]],
        step: Callable[[dict[str, bool], dict[str, Any]], dict[str, bool]],
        *_: Any,
        **__: Any,
    ) -> dict[str, bool]:
        self.asked.append((kind, needles))
        state = fresh()
        for record in self.records:
            state = step(state, record)
        return state


def notice(text: str) -> dict[str, Any]:
    return {
        claude_code_protocol.TYPE: claude_code_protocol.USER,
        claude_code_protocol.ORIGIN: {claude_code_protocol.ORIGIN_KIND: claude_code_protocol.TASK_NOTIFICATION},
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: text},
    }


def tool_call() -> dict[str, Any]:
    part = {claude_code_protocol.TYPE: claude_code_protocol.TOOL_USE}
    return {
        claude_code_protocol.TYPE: claude_code_protocol.ASSISTANT,
        claude_code_protocol.MESSAGE: {claude_code_protocol.CONTENT: [part]},
    }


def judged(records: list[dict[str, Any]], present: bool = True) -> tuple[bool, Fold]:
    path, files, fold = word(), FakeFiles(), Fold(records)
    if present:
        files.write_text(path, word())
    return gate.bare_auto_react_turn(path, files=files, fold=fold), fold


def test_must_read_a_notice_turn_with_no_tool_call_as_bare() -> None:
    assert picks.first(judged([notice(word() + gate.AUTO_REACT_MARKER + word())]))


def test_control_a_tool_call_after_the_notice_is_no_bare_turn() -> None:
    assert not picks.first(judged([notice(gate.AUTO_REACT_MARKER), tool_call()]))


def test_control_a_notice_without_the_marker_is_no_bare_turn() -> None:
    assert not picks.first(judged([notice(word())]))


def test_control_a_missing_transcript_folds_nothing() -> None:
    bare, fold = judged([notice(gate.AUTO_REACT_MARKER)], present=False)
    assert (bare, fold.asked) == (False, [])


def test_must_fold_the_auto_react_kind_over_user_and_assistant_records() -> None:
    _, fold = judged([])
    assert fold.asked == [(gate.AUTO_REACT_KIND, (gate.USER_RECORD_BYTES, gate.ASSISTANT_RECORD_BYTES))]
