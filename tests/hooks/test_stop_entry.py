import dataclasses
import json
import types
from typing import Any

import pytest

from harness.hooks import answer_owed, transcript_index
from harness.hooks import stop_check as gate
from harness.shared import claude_code_protocol as protocol
from harness.shared import gate_status, plain_words, text_lines
from harness.testing import generated
from tests import picks
from tests.fakes import bound, fake_adapters, narrowed
from tests.words import word


@dataclasses.dataclass(frozen=True)
class Judged:
    payload: dict[str, Any]
    path: str | None
    root: str
    blocks: int
    started: float | None


Failed = tuple[BaseException, dict[str, Any] | None, str | None, str | None]


class Entry:
    def __init__(self, stdin: bytes = b"") -> None:
        self.stdin = stdin
        self.reads: list[bytes] = []
        self.root = word()
        self.out = generated.text()
        self.raises: Exception | None = None
        self.judged: list[Judged] = []
        self.failed: list[Failed] = []
        self.swept: list[tuple[str | None, str | None]] = []

    def read(self) -> bytes:
        self.reads.append(self.stdin)
        return self.stdin

    def judge(self, payload: dict[str, Any], path: str | None, root: str, blocks: int, started: float | None) -> str:
        self.judged.append(Judged(payload, path, root, blocks, started))
        if self.raises is not None:
            raise self.raises
        return self.out

    def fail(self, error: BaseException, payload: dict[str, Any] | None, path: str | None, root: str | None) -> str:
        self.failed.append((error, payload, path, root))
        return self.out

    def live(self) -> str:
        return self.root

    def sweep(self, session: str | None, path: str | None) -> None:
        self.swept.append((session, path))

    def entry(self) -> gate.StopEntry:
        return gate.StopEntry(
            read_stdin=self.read, judge=self.judge, fail=self.fail, live_root=self.live, sweep=self.sweep
        )

    def run(self, argv: list[str]) -> tuple[int, str | None, str | None]:
        return gate.run(argv, self.entry())


class Statuses:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def begin_decision(self) -> None:
        self.calls.append(gate.DecisionStatuses.begin_decision.__name__)

    def end_decision(self) -> None:
        self.calls.append(gate.DecisionStatuses.end_decision.__name__)


def test_must_end_the_decision_memo_when_the_decision_raises() -> None:
    statuses, failure = Statuses(), LookupError(word())
    with pytest.raises(LookupError), gate.decision_statuses(statuses):
        raise failure
    assert statuses.calls == [
        gate.DecisionStatuses.begin_decision.__name__,
        gate.DecisionStatuses.end_decision.__name__,
    ]


def test_must_hold_the_decision_memo_open_while_the_decision_runs() -> None:
    statuses = Statuses()
    with gate.decision_statuses(statuses):
        held = list(statuses.calls)
    assert (held, statuses.calls) == (
        [gate.DecisionStatuses.begin_decision.__name__],
        [gate.DecisionStatuses.begin_decision.__name__, gate.DecisionStatuses.end_decision.__name__],
    )


class Stop:
    def __init__(self) -> None:
        self.log: list[object] = []
        self.out = generated.text()
        self.signal = word()
        self.signals: list[str] = []
        self.raises: Exception | None = None
        self.deciding: Any = None
        self.handed_loader: Any = None
        self.handed_decision: Any = None
        self.token_answer = False
        self.handed_token_answer: bool | None = None
        self.answer = False
        self.handed_answer: bool | None = None
        self.cadence = types.ModuleType(word())
        setattr(self.cadence, gate.DecisionStatuses.begin_decision.__name__, self.begin_cadence)

    def load(self) -> types.ModuleType | None:
        self.log.append(self.load)
        return self.cadence

    def begin_cadence(self) -> None:
        self.log.append(self.begin_cadence)

    def begin_decision(self) -> None:
        self.log.append(self.begin_decision)

    def end_decision(self) -> None:
        self.log.append(self.end_decision)

    def reset(self) -> None:
        self.log.append(self.reset)

    def answering(self, *_: Any) -> bool:
        self.log.append(self.answering)
        return self.answer

    def answering_token(self, *_: Any) -> bool:
        self.log.append(self.answering_token)
        return self.token_answer

    def mark(self, *_: Any) -> None:
        self.log.append(self.mark)

    def envelope(
        self,
        payload: Any,
        path: Any,
        state_root: Any,
        max_blocks: Any,
        load_started: Any,
        answered: bool,
        final: list[str],
        *,
        deciding: Any = None,
        load_cadence: Any = None,
        decision: Any = None,
        token_answer: bool = False,
    ) -> str:
        self.log.append(self.envelope)
        self.handed_answer = answered
        self.deciding = deciding
        self.handed_loader, self.handed_decision = load_cadence, decision
        self.handed_token_answer = token_answer
        if self.raises is not None:
            raise self.raises
        final[:] = [self.signal]
        return self.out

    def decide(self, *_: Any, **__: Any) -> tuple[str, str]:
        return self.signal, self.out

    def facts(self, root: str, session: str, signal: str, *_: Any) -> None:
        self.log.append(self.facts)
        self.signals.append(signal)

    def judging(self) -> gate.Judging:
        return gate.Judging(
            load_cadence=self.load,
            statuses=self,
            reset_timings=self.reset,
            answering=self.answering,
            answering_token=self.answering_token,
            mark_stopped=self.mark,
            envelope=self.envelope,
            facts_row=self.facts,
            decide=self.decide,
        )

    def judge(self) -> str | None:
        return gate.judged_stop({}, None, word(), gate.DEFAULT_MAX_BLOCKS, stop=self.judging())


def order(stop: Stop) -> list[object]:
    return [
        stop.load,
        stop.begin_cadence,
        stop.begin_decision,
        stop.reset,
        stop.answering,
        stop.answering_token,
        stop.mark,
        stop.envelope,
        stop.end_decision,
        stop.facts,
    ]


def test_must_judge_a_stop_in_its_one_order() -> None:
    stop = Stop()
    out = stop.judge()
    assert (out, stop.log) == (stop.out, order(stop))


def test_must_record_the_signal_the_envelope_settled_on() -> None:
    stop = Stop()
    stop.judge()
    assert stop.signals == [stop.signal]


def test_must_end_the_memo_and_record_an_error_when_judging_raises() -> None:
    stop = Stop()
    stop.raises = LookupError(word())
    with pytest.raises(LookupError):
        stop.judge()
    assert (stop.log, stop.signals) == (order(stop), [gate.ERROR_SIGNAL])


class BehindStop(Stop):
    def __init__(self) -> None:
        super().__init__()
        self.kind = word()

    def answering(self, *_: Any) -> bool:
        transcript_index.mark_behind(self.kind)
        return super().answering()


def test_must_keep_the_answer_marker_still_while_the_answer_read_is_catching_up() -> None:
    stop = BehindStop()
    stop.judge()
    unmarked = [
        stop.load,
        stop.begin_cadence,
        stop.begin_decision,
        stop.reset,
        stop.answering,
        stop.answering_token,
        stop.envelope,
        stop.end_decision,
        stop.facts,
    ]
    assert stop.log == unmarked


def behind_watch() -> transcript_index.Watch:
    with transcript_index.watched() as watch:
        transcript_index.mark_behind(word())
    return watch


def test_must_refuse_a_stop_whose_reads_are_catching_up() -> None:
    signal, _ = narrowed(gate.ruled_before_verdict(None, word(), behind_watch()), tuple)
    assert signal == gate.CATCHING_UP_SIGNAL


def test_must_let_an_early_verdict_stand_while_the_reads_are_catching_up() -> None:
    early = (gate.GOAL_ACHIEVED_SIGNAL, None)
    assert gate.ruled_before_verdict(early, None, behind_watch()) == early


def test_must_let_the_operators_grant_stand_while_the_reads_are_catching_up() -> None:
    assert gate.ruled_before_verdict(None, gate.GRANT_SIGNAL, behind_watch()) is None


def test_control_a_stop_whose_reads_reached_the_end_is_judged_on() -> None:
    with transcript_index.watched() as watch:
        pass
    assert gate.ruled_before_verdict(None, word(), watch) is None


def test_must_refuse_a_stop_whose_refusal_reasons_read_a_tail_still_catching_up() -> None:
    with transcript_index.watched():
        transcript_index.mark_behind(word())
        signal, _ = narrowed(gate.catching_up_now(word()), tuple)
    assert signal == gate.CATCHING_UP_SIGNAL


def test_control_a_stop_whose_refusal_reasons_read_to_the_end_is_refused_on_them() -> None:
    with transcript_index.watched():
        assert gate.catching_up_now(word()) is None


def test_control_the_operators_grant_is_never_held_by_a_tail_catching_up() -> None:
    with transcript_index.watched():
        transcript_index.mark_behind(word())
        assert gate.catching_up_now(gate.GRANT_SIGNAL) is None


def test_must_name_each_behind_reader_once_in_a_catching_up_refusal() -> None:
    kind = word()
    with transcript_index.watched() as once:
        transcript_index.mark_behind(kind)
    with transcript_index.watched() as twice:
        transcript_index.mark_behind(kind)
        transcript_index.mark_behind(kind)
    _, once_reason = gate.catching_up_verdict(once)
    signal, reason = gate.catching_up_verdict(twice)
    assert (signal, kind in str(reason), str(reason)) == (gate.CATCHING_UP_SIGNAL, True, str(once_reason))


def test_must_hand_the_envelope_the_judgings_decision() -> None:
    stop = Stop()
    stop.judge()
    assert stop.deciding == stop.decide


def test_must_hand_the_envelope_the_loader_and_decision_the_stop_was_given() -> None:
    stop, decision = Stop(), gate.Decision()
    gate.judged_stop(
        {}, None, word(), gate.DEFAULT_MAX_BLOCKS, load_cadence=stop.load, decision=decision, stop=stop.judging()
    )
    assert (stop.handed_loader, stop.handed_decision) == (stop.load, decision)


def test_must_hand_the_envelope_the_answer_read_before_the_marker_moves() -> None:
    stop = Stop()
    stop.answer = True
    stop.judge()
    assert stop.handed_answer is True


def test_must_hand_the_envelope_the_token_check_read_before_the_marker_moves() -> None:
    stop = Stop()
    stop.token_answer = True
    stop.judge()
    assert stop.handed_token_answer is True


def test_must_build_the_live_judging_from_the_modules_own_functions() -> None:
    assert gate.process_judging(fake_adapters()).statuses == gate_status


def test_must_bind_the_handed_adapters_to_every_judging_step_that_reads() -> None:
    adapters = fake_adapters()
    live = gate.process_judging(adapters)
    steps = (live.load_cadence, live.envelope, live.facts_row, live.decide, live.answering, live.answering_token)
    functions = (
        gate.cadence_module,
        gate.stop_envelope,
        gate.stop_facts_row,
        gate.decide,
        gate.answered_ask,
        gate.answered_token,
    )
    assert [bound(step) for step in steps] == [(function, dict(adapters=adapters)) for function in functions]


def test_must_bind_the_handed_adapters_to_marking_the_stop() -> None:
    adapters = fake_adapters()
    marking = gate.process_judging(adapters).mark_stopped
    assert bound(marking) == (answer_owed.mark_stopped, dict(owed=adapters))


def test_must_owe_a_checkpoint_for_an_answer_refused_as_routine() -> None:
    assert gate.checkpoint_owed(True, True, False) is True


def test_control_a_refusal_deferred_to_a_met_goal_owes_no_checkpoint() -> None:
    assert gate.checkpoint_owed(True, True, True) is False


def test_control_a_stop_that_answered_nothing_owes_no_checkpoint() -> None:
    assert gate.checkpoint_owed(False, True, False) is False


def sent(payload: Any) -> bytes:
    return json.dumps(payload).encode(text_lines.UTF8)


def test_must_exit_with_the_usage_on_an_unknown_flag() -> None:
    entry = Entry()
    usage = (gate.USAGE_EXIT, None, gate.STOP_ARGUMENT_USAGE + text_lines.LINE_END)
    assert (entry.run([gate.INLINE_VALUE + word()]), entry.reads) == (usage, [])


def test_must_exit_with_the_usage_on_a_flag_with_no_value() -> None:
    entry = Entry()
    assert picks.first(entry.run([gate.TRANSCRIPT_PATH])) == gate.USAGE_EXIT


def test_must_exit_with_the_usage_on_a_block_limit_that_is_no_number() -> None:
    entry = Entry()
    assert picks.first(entry.run([gate.MAX_BLOCKS, word()])) == gate.USAGE_EXIT


def test_must_exit_with_the_usage_on_a_load_time_that_is_no_number() -> None:
    entry = Entry()
    assert picks.first(entry.run([gate.LOAD_STARTED, word()])) == gate.USAGE_EXIT


def test_must_read_a_value_given_inline() -> None:
    entry, blocks = Entry(), generated.number()
    entry.run([gate.MAX_BLOCKS + gate.INLINE_VALUE + str(blocks)])
    assert picks.first(entry.judged).blocks == blocks


def test_must_read_a_value_given_after_its_flag() -> None:
    entry, blocks = Entry(), generated.number()
    entry.run([gate.MAX_BLOCKS, str(blocks)])
    assert picks.first(entry.judged).blocks == blocks


def test_must_judge_with_the_default_block_limit_when_none_is_given() -> None:
    entry = Entry()
    entry.run([])
    assert picks.first(entry.judged).blocks == gate.DEFAULT_MAX_BLOCKS


def test_must_hand_the_judge_the_time_the_launcher_started_loading() -> None:
    entry, started = Entry(), float(generated.number())
    entry.run([gate.LOAD_STARTED, str(started)])
    assert picks.first(entry.judged).started == started


def test_must_never_read_stdin_when_told_to_skip_it() -> None:
    entry = Entry(sent({word(): word()}))
    entry.run([gate.SKIP_STDIN])
    assert (entry.reads, picks.first(entry.judged).payload) == ([], {})


def test_must_judge_the_payload_read_from_stdin() -> None:
    payload = {word(): word()}
    entry = Entry(sent(payload))
    entry.run([])
    assert picks.first(entry.judged).payload == payload


def test_must_read_a_payload_that_is_no_mapping_as_empty() -> None:
    entry = Entry(sent([word()]))
    entry.run([])
    assert picks.first(entry.judged).payload == {}


def test_must_judge_a_payload_holding_bytes_that_are_no_utf8() -> None:
    _, *continuation = plain_words.CURLY_OPEN.encode(text_lines.UTF8)
    broken = bytes(continuation)
    key, value = word(), word().encode(text_lines.UTF8)
    entry = Entry(sent({key: value.decode(text_lines.UTF8)}).replace(value, value + broken))
    entry.run([])
    assert (entry.failed, key in picks.first(entry.judged).payload) == ([], True)


def test_must_judge_the_transcript_the_payload_names() -> None:
    path = word()
    entry = Entry(sent({protocol.TRANSCRIPT_PATH: path}))
    entry.run([])
    assert picks.first(entry.judged).path == path


def test_must_judge_the_transcript_the_flag_names_over_the_payloads() -> None:
    path = word()
    entry = Entry(sent({protocol.TRANSCRIPT_PATH: word()}))
    entry.run([gate.TRANSCRIPT_PATH, path])
    assert picks.first(entry.judged).path == path


def test_must_judge_under_a_handed_state_directory_and_sweep_nothing() -> None:
    entry, root = Entry(), word()
    entry.run([gate.STATE_DIRECTORY, root])
    assert (picks.first(entry.judged).root, entry.swept) == (root, [])


def test_must_judge_under_the_live_root_and_sweep_the_cleared_goal() -> None:
    session, path = word(), word()
    entry = Entry(sent({protocol.SESSION_ID: session, protocol.TRANSCRIPT_PATH: path}))
    entry.run([])
    assert (picks.first(entry.judged).root, entry.swept) == (entry.root, [(session, path)])


def test_must_write_the_judged_envelope_and_allow_the_stop() -> None:
    entry = Entry()
    assert entry.run([]) == (gate.ALLOW_STOP, entry.out, None)


def test_must_answer_a_raise_while_judging_with_the_failed_stops_envelope() -> None:
    root, path = word(), word()
    entry = Entry(sent({protocol.TRANSCRIPT_PATH: path}))
    entry.raises = OSError(word())
    outcome = entry.run([gate.STATE_DIRECTORY, root])
    failure = (entry.raises, {protocol.TRANSCRIPT_PATH: path}, path, root)
    assert (outcome, entry.failed) == ((gate.ALLOW_STOP, entry.out, None), [failure])


def test_must_answer_stdin_that_is_no_json_with_the_failed_stops_envelope() -> None:
    entry = Entry(word().encode(text_lines.UTF8))
    entry.run([])
    raised, *handed = picks.first(entry.failed)
    assert (entry.judged, type(raised), handed) == ([], json.JSONDecodeError, [None, None, None])
