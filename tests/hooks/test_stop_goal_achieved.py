import functools
import json
import os
import types
from collections.abc import Callable, Sequence
from typing import Any

from harness.hooks import goal_pin, stop_tokens
from harness.hooks import invoke_deferred_refusal_reminder as reminder
from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, text_lines
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from harness.transcripts import transcript_file
from tests.fakes import FakeFiles, FakeStores, RecordedFiles, dropped, fake_adapters, generated_environ, narrowed
from tests.hooks.stop_bench import written
from tests.hooks.test_session_quarantine import Bench
from tests.words import folder, phrase, word

type Record = dict[str, Any]

SENTENCE_END = ". "


def raw(record: Record) -> bytes:
    return json.dumps(record).encode()


def status(goal: str, met: bool = False, sentinel: bool = False) -> Record:
    attachment: Record = {protocol.TYPE: protocol.GOAL_STATUS, protocol.GOAL_MET: met, protocol.GOAL_CONDITION: goal}
    if sentinel:
        attachment[protocol.GOAL_SENTINEL] = True
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}


class ReplayFold:
    def __init__(self, *records: Record) -> None:
        self.records = records
        self.asked: list[tuple[Any, ...]] = []

    def __call__(
        self,
        path: str | None,
        kind: str,
        query: Any,
        needles: Any,
        initial: Callable[[], Any],
        step: Callable[..., Any],
    ) -> Any:
        self.asked.append((path, kind, query, needles))
        return functools.reduce(step, self.records, initial())


def achieved(*records: Record) -> bool:
    return gate.goal_achieved(folder(word()), fold=ReplayFold(*records), record=dropped)


def refusing_fold(path: str | None, *_: Any) -> Any:
    raise OSError(path)


def transcript_lines(files: FakeFiles, lines: Sequence[str]) -> str:
    path = folder(word(), word() + protocol.TRANSCRIPT_SUFFIX)
    files.write_text(path, text_lines.LINE_END.join(lines) + text_lines.LINE_END)
    return path


def transcript_of(files: FakeFiles, records: Sequence[Record]) -> str:
    return transcript_lines(files, [json.dumps(record) for record in records])


def live_folds(files: FakeFiles) -> Adapters:
    return fake_adapters(files=files)


def process_of(held: Adapters) -> Adapters:
    files, stores = narrowed(held.files, FakeFiles), narrowed(held.stores, FakeStores)
    return fake_adapters(files=files, stores=stores, environ=held.environ)


def test_must_read_a_goal_recorded_met_as_achieved() -> None:
    goal = phrase()
    assert achieved(status(goal, sentinel=True), status(goal, met=True)) is True


def test_control_a_goal_recorded_unmet_is_not_achieved() -> None:
    goal = phrase()
    assert achieved(status(goal, sentinel=True), status(goal)) is False


def test_control_a_goal_pinned_after_the_met_one_is_not_achieved() -> None:
    goal = phrase()
    assert achieved(status(goal, sentinel=True), status(goal, met=True), status(phrase(), sentinel=True)) is False


def test_control_a_goal_never_recorded_met_is_not_achieved() -> None:
    assert achieved(status(phrase(), sentinel=True)) is False


def test_must_ask_the_incremental_fold_for_the_goal_lines_of_the_transcript() -> None:
    fold, path = ReplayFold(), folder(word())
    gate.goal_achieved(path, fold=fold, record=dropped)
    assert fold.asked == [(path, gate.GOAL_ACHIEVED_KIND, goal_pin.GOAL_LINES, goal_pin.LINE_NEEDLES)]


def test_must_read_a_fold_that_cannot_be_read_as_unmet_and_record_why() -> None:
    errors: list[BaseException] = []
    found = gate.goal_achieved(folder(word()), fold=refusing_fold, record=errors.append)
    assert (found, [type(error) for error in errors]) == (False, [OSError])


def test_must_read_a_met_goal_through_the_live_fold_over_a_transcript() -> None:
    files, goal = FakeFiles(), phrase()
    path = transcript_of(files, [status(goal, sentinel=True), status(goal, met=True)])
    assert gate.goal_achieved(path, fold=gate.record_fold(live_folds(files)), record=dropped) is True


def test_must_take_a_met_goal_past_a_cut_line_between_the_pin_and_the_met_record() -> None:
    files, goal = FakeFiles(), phrase()
    cut = json.dumps(status(phrase(), sentinel=True)) + json.dumps(status(phrase(), sentinel=True))
    path = transcript_lines(files, [json.dumps(status(goal, sentinel=True)), cut, json.dumps(status(goal, met=True))])
    assert gate.goal_achieved(path, fold=gate.record_fold(live_folds(files)), record=dropped) is True


def test_must_read_a_goal_pinned_after_the_saved_state_through_the_live_fold() -> None:
    files, goal = FakeFiles(), phrase()
    path = transcript_of(files, [status(goal, sentinel=True), status(goal, met=True)])
    held = gate.record_fold(live_folds(files))
    gate.goal_achieved(path, fold=held, record=dropped)
    files.write_text(path, files.read_text(path) + json.dumps(status(phrase(), sentinel=True)) + text_lines.LINE_END)
    assert gate.goal_achieved(path, fold=held, record=dropped) is False


def appended(files: FakeFiles, path: str, record: Record) -> None:
    files.write_text(path, files.read_text(path) + json.dumps(record) + text_lines.LINE_END)


def test_must_keep_a_later_pin_through_the_saved_fold_state() -> None:
    files, goal = FakeFiles(), phrase()
    path = transcript_of(files, [status(goal, sentinel=True), status(goal, met=True), status(phrase(), sentinel=True)])
    first = live_folds(files)
    gate.goal_achieved(path, fold=gate.record_fold(first), record=dropped)
    appended(files, path, status(phrase()))
    assert gate.goal_achieved(path, fold=gate.record_fold(process_of(first)), record=dropped) is False


def test_must_scan_only_the_bytes_appended_since_the_last_goal_read() -> None:
    files, goal = RecordedFiles(transcript_file.CHUNK_BYTES), phrase()
    path = transcript_of(files, [status(goal, sentinel=True), status(goal, met=True)])
    first = live_folds(files)
    gate.goal_achieved(path, fold=gate.record_fold(first), record=dropped)
    record = status(goal, met=True)
    appended(files, path, record)
    files.chunks.clear()
    gate.goal_achieved(path, fold=gate.record_fold(process_of(first)), record=dropped)
    assert b"".join(files.chunks) == (json.dumps(record) + text_lines.LINE_END).encode()


def test_control_a_fold_in_another_account_reads_the_whole_transcript() -> None:
    files, goal = RecordedFiles(transcript_file.CHUNK_BYTES), phrase()
    path = transcript_of(files, [status(goal, sentinel=True), status(goal, met=True)])
    gate.goal_achieved(path, fold=gate.record_fold(live_folds(files)), record=dropped)
    appended(files, path, status(goal, met=True))
    files.chunks.clear()
    elsewhere = fake_adapters(files=files, environ=generated_environ(files))
    gate.goal_achieved(path, fold=gate.record_fold(elsewhere), record=dropped)
    assert b"".join(files.chunks) == files.read_bytes(path)


def handed(*, fold: object, record: object) -> tuple[object, object]:
    return fold, record


def test_must_build_the_live_goal_reader_on_the_incremental_fold() -> None:
    adapters = fake_adapters()
    reader = narrowed(gate.goal_reader(adapters), functools.partial)
    built_fold, record = handed(**reader.keywords)
    fold = narrowed(built_fold, functools.partial)
    assert (reader.func, fold.func, fold.keywords, record) == (
        gate.goal_achieved,
        gate.folded_records,
        dict(folds=adapters),
        adapters.record,
    )


def stopping(achieved_goal: bool) -> tuple[types.SimpleNamespace, FakeFiles]:
    bench, files = Bench(), FakeFiles()
    refused = gate.Refused(files=files, clock=lambda: bench.moment, record=dropped)
    decision = gate.Decision(
        files=files, refused=refused, quarantine=bench.place(), achieved=lambda path: achieved_goal
    )
    root = folder(word())
    stop = types.SimpleNamespace(
        session_id=bench.session,
        quarantine_root=None,
        transcript_path=bench.transcript_path,
        state_root=root,
        safe_id=gate.safe_session_id(bench.session, bench.transcript_path),
        decision=decision,
        adapters=None,
        facts=gate.fresh_facts(),
    )
    return stop, files


def test_must_end_the_stop_once_the_decision_reads_the_goal_achieved() -> None:
    stop, _ = stopping(True)
    assert gate.early_verdict(stop) == (gate.GOAL_ACHIEVED_SIGNAL, None)


def test_must_log_the_achieved_goal_as_the_stop_s_decision() -> None:
    stop, files = stopping(True)
    gate.early_verdict(stop)
    logged = files.read_text(os.path.join(stop.state_root, claude_temp.DECISIONS_LOG))
    assert gate.GOAL_ACHIEVED_SIGNAL in logged


def test_control_a_goal_the_decision_reads_unmet_leaves_the_stop_to_be_judged() -> None:
    stop, _ = stopping(False)
    assert gate.early_verdict(stop) is None


def agent_launch(agent: str) -> Record:
    result = {protocol.IS_ASYNC: True, protocol.RESULT_STATUS: protocol.ASYNC_LAUNCHED, protocol.RESULT_AGENT_ID: agent}
    return {protocol.TYPE: protocol.USER, protocol.TOOL_USE_RESULT: result}


def agent_resume(agent: str) -> Record:
    result = {protocol.RESULT_SUCCESS: True, protocol.RESUMED_AGENT_ID: agent}
    return {protocol.TYPE: protocol.USER, protocol.TOOL_USE_RESULT: result}


def agent_finished(agent: str) -> Record:
    text = protocol.NOTIFICATION_OPEN + protocol.NOTIFICATION_TASK_ID.format(agent) + protocol.NOTIFICATION_COMPLETED
    message = {protocol.ROLE: protocol.USER, protocol.CONTENT: text + protocol.NOTIFICATION_CLOSE}
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: message}


class ReplayLines:
    def __init__(self, records: Sequence[Record]) -> None:
        self.lines = [raw(record) for record in records]
        self.asked: list[tuple[Any, ...]] = []

    def __call__(self, path: str, kind: str, initial: Callable[[], Any], step: Callable[..., Any], groups: Any) -> Any:
        self.asked.append((path, kind, groups))
        state = initial()
        for offset, line in enumerate(self.lines):
            state = step(state, line, offset)
        return state


def running(*records: Record) -> list[str]:
    return gate.running_agents(folder(word()), fold_lines=ReplayLines(records))


def test_must_count_an_agent_launched_with_no_completion_notice_as_running() -> None:
    launched = generated.hex_token()
    assert running(agent_launch(launched)) == [launched]


def test_control_an_agent_whose_completion_notice_arrived_is_not_running() -> None:
    launched = generated.hex_token()
    assert running(agent_launch(launched), agent_finished(launched)) == []


def test_must_count_an_agent_resumed_after_it_finished_as_running_again() -> None:
    launched = generated.hex_token()
    assert running(agent_launch(launched), agent_finished(launched), agent_resume(launched)) == [launched]


def test_must_ask_the_line_fold_for_the_agent_lines_of_the_transcript() -> None:
    lines, path = ReplayLines(()), folder(word())
    gate.running_agents(path, fold_lines=lines)
    assert lines.asked == [(path, gate.AGENTS_KIND, gate.AGENT_NEEDLES)]


def test_control_no_transcript_asks_the_line_fold_nothing() -> None:
    lines = ReplayLines([agent_launch(generated.hex_token())])
    assert (gate.running_agents(None, fold_lines=lines), lines.asked) == ([], [])


def refusal(*sentences: str) -> str:
    return stop_tokens.STOP_HOOK_MARK + " " + SENTENCE_END.join(sentences) + SENTENCE_END.strip()


def routine() -> str:
    return gate.block_signal(gate.DONE_OPEN_TAG, gate.ONE_REFUSAL)


class Met:
    def __init__(self, met: bool) -> None:
        self.met, self.asked = met, list[bool]()

    def __call__(self) -> bool:
        self.asked.append(self.met)
        return self.met


def test_must_defer_a_routine_refusal_to_a_goal_met_on_this_stop() -> None:
    assert gate.deferred_to_goal(routine(), refusal(word()), Met(True)) is True


def test_control_a_routine_refusal_under_a_goal_not_met_is_not_deferred() -> None:
    assert gate.deferred_to_goal(routine(), refusal(word()), Met(False)) is False


def test_control_an_earned_stop_never_asks_for_the_goal_s_verdict() -> None:
    met = Met(True)
    assert (gate.deferred_to_goal(gate.OWN_GATE_SIGNAL, None, met), met.asked) == (False, [])


def test_must_end_a_deferred_refusal_with_a_message_and_no_hold() -> None:
    out = written(gate.envelope(routine(), refusal(word()), deferred=True))
    assert (list(out), out[protocol.SYSTEM_MESSAGE].endswith(gate.said(gate.DEFERRED_TO_GOAL))) == (
        [protocol.SYSTEM_MESSAGE],
        True,
    )


def test_control_a_refusal_not_deferred_holds_the_turn() -> None:
    out = written(gate.envelope(routine(), refusal(word())))
    assert list(out) == [protocol.HOOK_SPECIFIC_OUTPUT]


def test_must_show_the_operator_only_the_first_sentence_of_a_deferred_refusal() -> None:
    first, step = word(), word()
    out = written(gate.envelope(routine(), refusal(first, step), reason_file=folder(word()), deferred=True))
    shown = out[protocol.SYSTEM_MESSAGE]
    assert (first in shown, step in shown) == (True, False)


def test_must_carry_the_whole_deferred_refusal_past_its_first_sentence() -> None:
    first, step = word(), word()
    notice = gate.deferred_notice(refusal(first, step), phrase())
    assert (first in notice, step in notice) == (True, True)


class Kept:
    def __init__(self) -> None:
        self.files, self.root, self.session = FakeFiles(), folder(word()), generated.session_id()
        self.transcript, self.marker = folder(word()), word()
        self.asked: list[str] = []

    def defer(self, notice: str) -> None:
        safe = gate.safe_session_id(self.session, self.transcript)
        gate.defer_refusal(self.root, safe, self.marker, notice, self.files, list[BaseException]().append)

    def newest(self, transcript: str) -> str:
        self.asked.append(transcript)
        return self.marker

    def deferred(self) -> reminder.Deferred:
        return reminder.Deferred(files=self.files, marker=self.newest, state_root=lambda: self.root)

    def carried(self, session: str | None = None) -> str | None:
        payload = {protocol.TRANSCRIPT_PATH: self.transcript, protocol.SESSION_ID: session or self.session}
        return reminder.after_tool(payload, deferred=self.deferred())


def test_must_carry_a_deferred_refusal_to_the_next_tool_result_once() -> None:
    kept, notice = Kept(), phrase()
    kept.defer(notice)
    assert (kept.carried(), kept.carried()) == (reminder.PREFIX.format(notice=notice), None)


def test_control_an_operator_message_since_the_stop_retires_the_deferred_refusal() -> None:
    kept = Kept()
    kept.defer(phrase())
    kept.marker = word()
    assert kept.carried() is None


def test_must_read_the_operator_s_newest_message_from_the_payload_s_transcript() -> None:
    kept = Kept()
    kept.carried()
    assert kept.asked == [kept.transcript]


def test_control_a_payload_naming_no_session_carries_nothing_and_reads_nothing() -> None:
    kept = Kept()
    kept.defer(phrase())
    payload = {protocol.TRANSCRIPT_PATH: kept.transcript}
    found = reminder.after_tool(payload, deferred=kept.deferred())
    assert (found, kept.asked) == (None, [])


def test_must_build_the_live_reminder_reads_from_the_handed_adapters() -> None:
    adapters = fake_adapters()
    deferred = reminder.process_deferred(adapters)
    marker, root = deferred.marker, deferred.state_root
    assert isinstance(marker, functools.partial)
    assert isinstance(root, functools.partial)
    shapes = (deferred.files, marker.keywords, root.func, root.args)
    assert shapes == (adapters.files, dict(adapters=adapters), gate.live_state_root, (adapters,))


def test_must_read_the_live_state_root_under_the_adapters_account_root() -> None:
    adapters = fake_adapters()
    assert gate.live_state_root(adapters) == claude_temp.stop_gate_state_root_of(adapters)
