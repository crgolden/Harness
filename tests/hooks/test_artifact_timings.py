import dataclasses
import os
from collections.abc import Callable
from typing import Any, cast

import pytest

from harness.hooks import artifact_check as gate
from harness.hooks import parking_lot_fields
from harness.shared import claude_code_protocol, session_home
from harness.testing import generated
from tests.hooks.artifact_bench import Bench, log_data, log_id, page_url, question_data, question_id, write

PAGE_WRITE_SPANS = {
    gate.MASTER_TURN_SPAN,
    gate.REFUSED_RESEND_SPAN,
    gate.FOREIGN_PAGE_SPAN,
    gate.LANDED_WRITES_SPAN,
    gate.ANSWERED_SPAN,
    gate.MADE_WORK_SPAN,
    gate.ENTRIES_SPAN,
}


class ReadBroke(Exception):
    pass


def broken_read(*_: Any) -> Any:
    raise ReadBroke


class BrokenReads:
    def __getattr__(self, _name: str) -> Callable[..., Any]:
        return broken_read


class BrokenReadBench(Bench):
    def page(self) -> gate.Page:
        return dataclasses.replace(super().page(), reads=cast(gate.PageReads, BrokenReads()))


def judged(bench: Bench, tool: str, tool_input: object) -> None:
    gate.evaluate(tool, tool_input, bench.session, transcript=bench.transcript, page=bench.page())


@pytest.mark.parametrize("file_tool", gate.FILE_TOOLS)
def test_must_time_a_file_tool_call_under_the_artifact_hook_naming_the_tool(file_tool: str) -> None:
    bench = Bench()
    judged(
        bench,
        file_tool,
        {claude_code_protocol.FILE_PATH: os.path.join(bench.files.temp, generated.file_name(session_home.JSON_SUFFIX))},
    )
    assert [(hook, set(spans), fields) for hook, spans, fields in bench.timed] == [
        (gate.TIMING_HOOK, {gate.STATE_FILE_SPAN}, [(gate.TOOL_FIELD, file_tool)])
    ]


def test_must_time_every_check_of_a_new_question_written_to_this_sessions_page() -> None:
    bench = Bench()
    bench.write([])
    judged(
        bench,
        claude_code_protocol.ARTIFACT_DATA,
        write(bench.own(), parking_lot_fields.QUESTIONS, question_id(), question_data()),
    )
    assert [set(spans) for _, spans, _ in bench.timed] == [PAGE_WRITE_SPANS]


def test_control_a_write_to_no_recorded_page_times_no_page_check() -> None:
    bench = Bench()
    judged(bench, claude_code_protocol.ARTIFACT_DATA, write(page_url(), gate.LOG, log_id(), log_data()))
    assert [set(spans) for _, spans, _ in bench.timed] == [{gate.MASTER_TURN_SPAN, gate.REFUSED_RESEND_SPAN}]


def test_must_write_the_timing_row_when_a_check_raises() -> None:
    bench = BrokenReadBench()
    bench.write([])
    logged = write(bench.own(), gate.LOG, log_id(), log_data())
    with pytest.raises(ReadBroke):
        judged(bench, claude_code_protocol.ARTIFACT_DATA, logged)
    assert [set(spans) for _, spans, _ in bench.timed] == [{gate.MASTER_TURN_SPAN, gate.REFUSED_RESEND_SPAN}]


def test_control_an_input_that_is_no_object_writes_no_timing_row() -> None:
    bench = Bench()
    judged(bench, claude_code_protocol.ARTIFACT_DATA, generated.text())
    assert bench.timed == []
