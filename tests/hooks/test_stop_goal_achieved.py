import functools
import json
import os
import types
from collections.abc import Sequence
from typing import Any

from harness.hooks import goal_pin
from harness.hooks import invoke_deferred_refusal_reminder as reminder
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, hook_marks, text_lines
from harness.shared.adapter_set import Adapters
from harness.testing import generated
from harness.transcripts import handle, session
from tests.fakes import FakeFiles, FakeStores, dropped, fake_adapters, narrowed
from tests.hooks.stop_bench import written
from tests.hooks.test_session_quarantine import Bench
from tests.transcript_records import assistant, compact_lines, tool_result, tool_use
from tests.transcripts import transcript_fixtures
from tests.words import folder, phrase, word

type Record = dict[str, Any]

SENTENCE_END = ". "


def status(goal: str, met: bool = False, sentinel: bool = False) -> Record:
    attachment: Record = {protocol.TYPE: protocol.GOAL_STATUS, protocol.GOAL_MET: met, protocol.GOAL_CONDITION: goal}
    if sentinel:
        attachment[protocol.GOAL_SENTINEL] = True
    return {protocol.TYPE: protocol.ATTACHMENT, protocol.ATTACHMENT: attachment}


def transcript_lines(files: FakeFiles, lines: Sequence[str]) -> handle.Session:
    transcript = transcript_fixtures.placed(files.temp, word())
    return transcript_fixtures.write_text(files, transcript, text_lines.LINE_END.join(lines) + text_lines.LINE_END)


def transcript_of(files: FakeFiles, records: Sequence[Record]) -> handle.Session:
    return transcript_lines(files, [json.dumps(record) for record in records])


def live_pins(files: FakeFiles) -> goal_pin.Pins:
    return goal_pin.process_pins(fake_adapters(files=files))


def achieved(*records: Record) -> bool:
    files = FakeFiles()
    return check.goal_achieved(transcript_of(files, records), pins=live_pins(files), record=dropped)


def process_of(held: Adapters) -> goal_pin.Pins:
    files, stores = narrowed(held.files, FakeFiles), narrowed(held.stores, FakeStores)
    return goal_pin.process_pins(fake_adapters(files=files, stores=stores, environ=held.environ))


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


def test_must_read_a_transcript_that_cannot_be_read_as_unmet_and_record_why() -> None:
    errors: list[BaseException] = []
    found = check.goal_achieved(handle.named(folder(word())), pins=live_pins(FakeFiles()), record=errors.append)
    assert (found, [type(error) for error in errors]) == (False, [OSError])


def test_must_take_a_met_goal_past_a_cut_line_between_the_pin_and_the_met_record() -> None:
    files, goal = FakeFiles(), phrase()
    cut = json.dumps(status(phrase(), sentinel=True)) + json.dumps(status(phrase(), sentinel=True))
    path = transcript_lines(files, [json.dumps(status(goal, sentinel=True)), cut, json.dumps(status(goal, met=True))])
    assert check.goal_achieved(path, pins=live_pins(files), record=dropped) is True


def test_must_read_a_goal_pinned_after_an_earlier_read() -> None:
    files, goal = FakeFiles(), phrase()
    path = transcript_of(files, [status(goal, sentinel=True), status(goal, met=True)])
    held = live_pins(files)
    check.goal_achieved(path, pins=held, record=dropped)
    transcript_fixtures.append_text(files, path, json.dumps(status(phrase(), sentinel=True)) + text_lines.LINE_END)
    assert check.goal_achieved(path, pins=held, record=dropped) is False


def appended(files: FakeFiles, transcript: handle.Session, record: Record) -> None:
    transcript_fixtures.append_text(files, transcript, json.dumps(record) + text_lines.LINE_END)


def test_must_keep_a_later_pin_across_a_new_process() -> None:
    files, goal = FakeFiles(), phrase()
    path = transcript_of(files, [status(goal, sentinel=True), status(goal, met=True), status(phrase(), sentinel=True)])
    first = fake_adapters(files=files)
    check.goal_achieved(path, pins=goal_pin.process_pins(first), record=dropped)
    appended(files, path, status(phrase()))
    assert check.goal_achieved(path, pins=process_of(first), record=dropped) is False


def handed(*, pins: object, record: object) -> tuple[object, object]:
    return pins, record


def test_must_build_the_live_goal_reader_over_the_handed_adapters() -> None:
    adapters = fake_adapters()
    reader = narrowed(check.goal_reader(adapters), functools.partial)
    pins, record = handed(**reader.keywords)
    assert (reader.func, narrowed(pins, goal_pin.Pins).files, record) == (
        check.goal_achieved,
        adapters.files,
        adapters.record,
    )


def stopping(achieved_goal: bool) -> tuple[types.SimpleNamespace, FakeFiles]:
    bench, files = Bench(), FakeFiles()
    refused = check.Refused(files=files, clock=lambda: bench.moment, record=dropped, deferred={})
    decision = check.Decision(
        files=files,
        refused=refused,
        quarantine=bench.place(),
        achieved=lambda transcript: achieved_goal,
        auto_react=lambda transcript: False,
    )
    root = folder(word())
    stop = types.SimpleNamespace(
        session_id=bench.session,
        quarantine_root=None,
        transcript=bench.opened,
        state_root=root,
        safe_id=session.safe_id(bench.opened, bench.session),
        decision=decision,
        adapters=None,
        facts=check.fresh_facts(),
    )
    return stop, files


def test_must_end_the_stop_once_the_decision_reads_the_goal_achieved() -> None:
    stop, _ = stopping(True)
    assert check.early_verdict(stop) == (check.GOAL_ACHIEVED_SIGNAL, None)


def test_must_log_the_achieved_goal_as_the_stop_s_decision() -> None:
    stop, files = stopping(True)
    check.early_verdict(stop)
    logged = files.read_text(os.path.join(stop.state_root, claude_temp.DECISIONS_LOG))
    assert check.GOAL_ACHIEVED_SIGNAL in logged


def test_control_a_goal_the_decision_reads_unmet_leaves_the_stop_to_be_judged() -> None:
    stop, _ = stopping(False)
    assert check.early_verdict(stop) is None


def called(name: str, result: Record) -> list[Record]:
    call_id = generated.hex_token()
    return [tool_use(name, {}, call_id), tool_result(word(), call_id, **{protocol.TOOL_USE_RESULT: result})]


def agent_launch(agent: str) -> list[Record]:
    result = {protocol.IS_ASYNC: True, protocol.RESULT_STATUS: protocol.ASYNC_LAUNCHED, protocol.RESULT_AGENT_ID: agent}
    return called(protocol.AGENT, result)


def agent_resume(agent: str) -> list[Record]:
    return called(protocol.SEND_MESSAGE, {protocol.RESULT_SUCCESS: True, protocol.RESUMED_AGENT_ID: agent})


def agent_finished(agent: str) -> Record:
    text = protocol.NOTIFICATION_OPEN + protocol.NOTIFICATION_TASK_ID.format(agent) + protocol.NOTIFICATION_COMPLETED
    message = {protocol.ROLE: protocol.USER, protocol.CONTENT: text + protocol.NOTIFICATION_CLOSE}
    return {protocol.TYPE: protocol.USER, protocol.MESSAGE: message}


def running(*records: Record) -> list[str]:
    files = FakeFiles()
    path = transcript_fixtures.placed(files.temp, word())
    transcript_fixtures.write_bytes(files, path, compact_lines(*records))
    return check.running_agents(path, agents=fake_adapters(files))


def test_must_count_an_agent_launched_with_no_completion_notice_as_running() -> None:
    launched = generated.hex_token()
    assert running(*agent_launch(launched)) == [launched]


def test_control_an_agent_whose_completion_notice_arrived_is_not_running() -> None:
    launched = generated.hex_token()
    assert running(*agent_launch(launched), agent_finished(launched)) == []


def test_must_count_an_agent_resumed_after_it_finished_as_running_again() -> None:
    launched = generated.hex_token()
    assert running(*agent_launch(launched), agent_finished(launched), *agent_resume(launched)) == [launched]


def test_control_an_agent_resumed_then_finished_again_is_not_running() -> None:
    launched = generated.hex_token()
    records = [*agent_launch(launched), agent_finished(launched), *agent_resume(launched), agent_finished(launched)]
    assert running(*records) == []


def test_control_no_transcript_reads_no_agents() -> None:
    assert check.running_agents(handle.EMPTY, agents=fake_adapters(FakeFiles())) == []


def refusal(*sentences: str) -> str:
    return hook_marks.STOP_HOOK_MARK + " " + SENTENCE_END.join(sentences) + SENTENCE_END.strip()


def routine() -> str:
    return check.block_signal(check.DONE_OPEN_TAG, check.ONE_REFUSAL)


class Yields:
    def __init__(self, prefix: str | None) -> None:
        self.prefix, self.asked = prefix, list[str | None]()

    def __call__(self) -> str | None:
        self.asked.append(self.prefix)
        return self.prefix


def test_must_yield_a_routine_refusal_to_the_goal_deciding_this_stop() -> None:
    prefix = word()
    assert check.goal_yields_on(routine(), refusal(word()), Yields(prefix)) == prefix


def test_control_a_routine_refusal_no_goal_decides_over_yields_nothing() -> None:
    assert check.goal_yields_on(routine(), refusal(word()), Yields(None)) is None


def test_control_an_earned_stop_never_asks_for_the_goal_s_verdict() -> None:
    yields = Yields(word())
    assert (check.goal_yields_on(check.OWN_GATE_SIGNAL, None, yields), yields.asked) == (None, [])


def live_yield(*records: Record) -> str | None:
    files = FakeFiles()
    transcript = transcript_of(files, records)
    yields = check.process_output(fake_adapters(files=files)).goal_yields
    return yields({protocol.BACKGROUND_TASKS: []}, transcript, folder(word()))


def test_must_yield_live_while_the_active_goal_has_no_verdict_on_the_stop() -> None:
    assert live_yield(status(phrase(), sentinel=True), assistant(phrase())) == check.GOAL_JUDGING_SIGNAL_PREFIX


def test_must_yield_live_to_the_verdict_written_after_the_stop_s_reply() -> None:
    goal = phrase()
    records = [status(goal, sentinel=True), assistant(phrase()), status(goal, met=True)]
    assert live_yield(*records) == check.GOAL_MET_SIGNAL_PREFIX


def test_control_an_unmet_verdict_on_the_stop_yields_nothing_live() -> None:
    goal = phrase()
    assert live_yield(status(goal, sentinel=True), assistant(phrase()), status(goal)) is None


def test_control_a_session_with_no_goal_yields_nothing_live() -> None:
    assert live_yield(assistant(phrase())) is None


def test_must_end_a_deferred_refusal_with_a_message_and_no_hold() -> None:
    out = written(check.envelope(routine(), refusal(word()), deferred=True))
    assert (list(out), out[protocol.SYSTEM_MESSAGE].endswith(check.said(check.DEFERRED_TO_GOAL))) == (
        [protocol.SYSTEM_MESSAGE],
        True,
    )


def test_control_a_refusal_not_deferred_holds_the_turn() -> None:
    out = written(check.envelope(routine(), refusal(word())))
    assert list(out) == [protocol.HOOK_SPECIFIC_OUTPUT]


def test_must_show_the_operator_only_the_first_sentence_of_a_deferred_refusal() -> None:
    first, step = word(), word()
    out = written(check.envelope(routine(), refusal(first, step), reason_file=folder(word()), deferred=True))
    shown = out[protocol.SYSTEM_MESSAGE]
    assert (first in shown, step in shown) == (True, False)


def test_must_carry_the_whole_deferred_refusal_past_its_first_sentence() -> None:
    first, step = word(), word()
    notice = check.deferred_notice(refusal(first, step), phrase())
    assert (first in notice, step in notice) == (True, True)


class Kept:
    def __init__(self) -> None:
        self.files, self.root, self.session = FakeFiles(), folder(word()), generated.session_id()
        self.transcript, self.marker = handle.named(folder(word())), word()
        self.asked: list[handle.Session] = []

    def defer(self, notice: str) -> None:
        safe = session.safe_id(self.transcript, self.session)
        check.defer_refusal(self.root, safe, self.marker, notice, self.files, list[BaseException]().append)

    def newest(self, transcript: handle.Session) -> str:
        self.asked.append(transcript)
        return self.marker

    def deferred(self) -> reminder.Deferred:
        return reminder.Deferred(files=self.files, marker=self.newest, state_root=lambda: self.root)

    def carried(self, session_id: str | None = None) -> str | None:
        payload = {protocol.SESSION_ID: session_id or self.session}
        return reminder.after_tool(payload, self.transcript, deferred=self.deferred())


def test_must_carry_a_deferred_refusal_to_the_next_tool_result_once() -> None:
    kept, notice = Kept(), phrase()
    kept.defer(notice)
    assert (kept.carried(), kept.carried()) == (reminder.PREFIX.format(notice=notice), None)


def test_control_an_operator_message_since_the_stop_retires_the_deferred_refusal() -> None:
    kept = Kept()
    kept.defer(phrase())
    kept.marker = word()
    assert kept.carried() is None


def test_must_read_the_operator_s_newest_message_from_the_handed_transcript() -> None:
    kept = Kept()
    kept.carried()
    assert kept.asked == [kept.transcript]


def test_control_a_payload_naming_no_session_carries_nothing_and_reads_nothing() -> None:
    kept = Kept()
    kept.defer(phrase())
    found = reminder.after_tool({}, kept.transcript, deferred=kept.deferred())
    assert (found, kept.asked) == (None, [])


def test_must_build_the_live_reminder_reads_from_the_handed_adapters() -> None:
    adapters = fake_adapters()
    deferred = reminder.process_deferred(adapters)
    marker, root = deferred.marker, deferred.state_root
    assert isinstance(marker, functools.partial)
    assert isinstance(root, functools.partial)
    shapes = (deferred.files, marker.keywords, root.func, root.args)
    assert shapes == (adapters.files, dict(adapters=adapters), check.live_state_root, (adapters,))


def test_must_read_the_live_state_root_under_the_adapters_account_root() -> None:
    adapters = fake_adapters()
    assert check.live_state_root(adapters) == claude_temp.stop_hook_state_root_of(adapters)
