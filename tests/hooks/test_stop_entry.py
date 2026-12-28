import dataclasses
import json
import types
from typing import Any

import pytest

from harness.hooks import answer_owed, stop_timings
from harness.hooks import stop_check as check
from harness.shared import checkout_status, cli_paths, gate_status, plain_words, text_lines
from harness.shared import claude_code_protocol as protocol
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import bound, fake_adapters
from tests.hooks.stop_bench import Recorder
from tests.transcripts import transcript_fixtures
from tests.words import folder, word


@dataclasses.dataclass(frozen=True)
class Judged:
    payload: dict[str, Any]
    transcript: handle.Session
    root: str
    blocks: int


Failed = tuple[BaseException, dict[str, Any] | None, handle.Session, str | None]


class Entry:
    def __init__(self, stdin: bytes = b"") -> None:
        self.stdin = stdin
        self.reads: list[bytes] = []
        self.root = word()
        self.out = generated.text()
        self.raises: Exception | None = None
        self.judged: list[Judged] = []
        self.failed: list[Failed] = []
        self.swept: list[tuple[str | None, handle.Session]] = []
        self.loads: list[float] = []

    def read(self) -> bytes:
        self.reads.append(self.stdin)
        return self.stdin

    def judge(self, payload: dict[str, Any], transcript: handle.Session, root: str, blocks: int) -> str:
        self.judged.append(Judged(payload, transcript, root, blocks))
        if self.raises is not None:
            raise self.raises
        return self.out

    def fail(
        self, error: BaseException, payload: dict[str, Any] | None, transcript: handle.Session, root: str | None
    ) -> str:
        self.failed.append((error, payload, transcript, root))
        return self.out

    def live(self) -> str:
        return self.root

    def sweep(self, session: str | None, transcript: handle.Session) -> None:
        self.swept.append((session, transcript))

    def entry(self) -> check.StopEntry:
        return check.StopEntry(
            read_stdin=self.read,
            judge=self.judge,
            fail=self.fail,
            live_root=self.live,
            sweep=self.sweep,
            loaded=self.loads.append,
        )

    def run(self, argv: list[str]) -> tuple[int, str | None, str | None]:
        return check.run(argv, self.entry())


class Statuses:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def begin_decision(self) -> None:
        self.calls.append(check.DecisionStatuses.begin_decision.__name__)

    def end_decision(self) -> None:
        self.calls.append(check.DecisionStatuses.end_decision.__name__)


def test_must_end_the_decision_memo_when_the_decision_raises() -> None:
    statuses, failure = Statuses(), LookupError(word())
    with pytest.raises(LookupError), check.decision_statuses(statuses):
        raise failure
    assert statuses.calls == [
        check.DecisionStatuses.begin_decision.__name__,
        check.DecisionStatuses.end_decision.__name__,
    ]


def test_must_hold_the_decision_memo_open_while_the_decision_runs() -> None:
    statuses = Statuses()
    with check.decision_statuses(statuses):
        held = list(statuses.calls)
    assert (held, statuses.calls) == (
        [check.DecisionStatuses.begin_decision.__name__],
        [check.DecisionStatuses.begin_decision.__name__, check.DecisionStatuses.end_decision.__name__],
    )


class Stop:
    def __init__(self) -> None:
        self.log: list[object] = []
        self.out = generated.text()
        self.signal = word()
        self.signals: list[str] = []
        self.noted: list[str] = []
        self.raises: Exception | None = None
        self.deciding: Any = None
        self.handed_loader: Any = None
        self.handed_decision: Any = None
        self.token_answer = False
        self.handed_token_answer: bool | None = None
        self.answer = False
        self.handed_answer: bool | None = None
        self.cadence = types.ModuleType(word())
        setattr(self.cadence, check.DecisionStatuses.begin_decision.__name__, self.begin_cadence)

    def load(self) -> types.ModuleType | None:
        self.log.append(self.load)
        return self.cadence

    def begin_cadence(self) -> None:
        self.log.append(self.begin_cadence)

    def begin_decision(self) -> None:
        self.log.append(self.begin_decision)

    def end_decision(self) -> None:
        self.log.append(self.end_decision)

    def read_ahead(self, *_: Any) -> None:
        self.log.append(self.read_ahead)

    def keep_read(self, *_: Any) -> None:
        self.log.append(self.keep_read)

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

    def note_wait(self, session: str, signal: str, *_: Any) -> None:
        self.log.append(self.note_wait)
        self.noted.append(signal)

    def judging(self) -> check.Judging:
        return check.Judging(
            load_cadence=self.load,
            statuses=self,
            read_ahead=self.read_ahead,
            keep_read=self.keep_read,
            answering=self.answering,
            answering_token=self.answering_token,
            mark_stopped=self.mark,
            envelope=self.envelope,
            facts_row=self.facts,
            note_wait=self.note_wait,
            decide=self.decide,
        )

    def judge(self) -> str | None:
        return check.judged_stop({}, handle.EMPTY, word(), check.DEFAULT_MAX_BLOCKS, stop=self.judging())


def order(stop: Stop) -> list[object]:
    return [
        stop.load,
        stop.begin_cadence,
        stop.begin_decision,
        stop.read_ahead,
        stop.answering,
        stop.answering_token,
        stop.mark,
        stop.envelope,
        stop.keep_read,
        stop.end_decision,
        stop.facts,
        stop.note_wait,
    ]


def test_must_judge_a_stop_in_its_one_order() -> None:
    stop = Stop()
    out = stop.judge()
    assert (out, stop.log) == (stop.out, order(stop))


def test_must_time_every_step_around_the_decision() -> None:
    stop_timings.reset()
    Stop().judge()
    assert stop_timings.TIMINGS.keys() >= {
        check.LOAD_CADENCE_SPAN,
        check.READ_AHEAD_SPAN,
        check.ANSWERING_SPAN,
        check.MARK_STOPPED_SPAN,
        check.KEEP_READ_SPAN,
        check.FACTS_ROW_SPAN,
        check.NOTE_WAIT_SPAN,
    }


class ReadStops:
    def __init__(self) -> None:
        self.adapters = fake_adapters()
        self.place = (folder(word()), generated.session_id())

    def stop(self, *asked: str) -> None:
        checkout_status.begin_decision()
        check.read_kept_checkouts(*self.place, adapters=self.adapters)
        checkout_status.read_all(asked, self.adapters.git.git)
        check.keep_read_checkouts(*self.place, adapters=self.adapters)

    def ahead(self) -> set[str]:
        checkout_status.begin_decision()
        check.read_kept_checkouts(*self.place, adapters=self.adapters)
        checkout_status.start_planned()
        return set(checkout_status.AHEAD)


def test_must_read_ahead_every_checkout_the_last_stop_read() -> None:
    stops, first, second = ReadStops(), folder(word()), folder(word())
    stops.stop(first, second)
    assert stops.ahead() == {checkout_status.checkout_key(first), checkout_status.checkout_key(second)}


def test_must_drop_a_checkout_the_last_stop_no_longer_read() -> None:
    stops, dropped, kept = ReadStops(), folder(word()), folder(word())
    stops.stop(dropped, kept)
    stops.stop(kept)
    assert stops.ahead() == {checkout_status.checkout_key(kept)}


def test_control_a_stop_that_read_no_checkout_keeps_the_last_list() -> None:
    stops, checkout = ReadStops(), folder(word())
    stops.stop(checkout)
    stops.stop()
    assert stops.ahead() == {checkout_status.checkout_key(checkout)}


def test_must_finish_every_status_read_ahead_before_the_stop_is_timed() -> None:
    checkout_status.begin_decision()
    stops, finished = ReadStops(), Recorder()
    checkout_status.AHEAD[word()] = checkout_status.Ahead(word(), finished)
    check.keep_read_checkouts(*stops.place, adapters=stops.adapters)
    assert finished.asked


def test_control_a_first_stop_reads_nothing_ahead() -> None:
    assert ReadStops().ahead() == set()


def test_must_record_the_signal_the_envelope_settled_on() -> None:
    stop = Stop()
    stop.judge()
    assert stop.signals == [stop.signal]


def test_must_settle_the_stop_s_timing_on_the_signal_the_envelope_settled_on() -> None:
    stop = Stop()
    stop.judge()
    assert (stop_timings.SIGNAL_FIELD, stop.signal) in stop_timings.run_fields()


def test_must_note_the_wait_of_the_signal_the_envelope_settled_on() -> None:
    stop = Stop()
    stop.judge()
    assert stop.noted == [stop.signal]


def test_must_end_the_memo_and_record_an_error_when_judging_raises() -> None:
    stop = Stop()
    stop.raises = LookupError(word())
    with pytest.raises(LookupError):
        stop.judge()
    assert (stop.log, stop.signals) == (order(stop), [check.ERROR_SIGNAL])


def test_must_hand_the_envelope_the_judgings_decision() -> None:
    stop = Stop()
    stop.judge()
    assert stop.deciding == stop.decide


def test_must_hand_the_envelope_the_loader_and_decision_the_stop_was_given() -> None:
    stop, decision = Stop(), check.Decision()
    judging = stop.judging()
    check.judged_stop(
        {}, handle.EMPTY, word(), check.DEFAULT_MAX_BLOCKS, load_cadence=stop.load, decision=decision, stop=judging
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
    assert check.process_judging(fake_adapters()).statuses == gate_status


def test_must_bind_the_handed_adapters_to_every_judging_step_that_reads() -> None:
    adapters = fake_adapters()
    live = check.process_judging(adapters)
    steps = (live.load_cadence, live.envelope, live.facts_row, live.decide, live.answering, live.answering_token)
    functions = (
        check.cadence_module,
        check.stop_envelope,
        check.stop_facts_row,
        check.decide,
        check.answered_ask,
        check.answered_token,
    )
    assert [bound(step) for step in steps] == [(function, dict(adapters=adapters)) for function in functions]


def test_must_bind_the_handed_adapters_to_marking_the_stop() -> None:
    adapters = fake_adapters()
    marking = check.process_judging(adapters).mark_stopped
    assert bound(marking) == (answer_owed.mark_stopped, dict(owed=adapters))


def test_must_bind_the_handed_adapters_to_noting_the_wait() -> None:
    adapters = fake_adapters()
    assert bound(check.process_judging(adapters).note_wait) == (check.note_stop_wait, dict(waits=adapters))


def test_must_owe_a_checkpoint_for_an_answer_refused_as_routine() -> None:
    assert check.checkpoint_owed(True, True, False) is True


def test_control_a_refusal_deferred_to_a_met_goal_owes_no_checkpoint() -> None:
    assert check.checkpoint_owed(True, True, True) is False


def test_control_a_stop_that_answered_nothing_owes_no_checkpoint() -> None:
    assert check.checkpoint_owed(False, True, False) is False


def sent(payload: Any) -> bytes:
    return json.dumps(payload).encode(text_lines.UTF8)


def test_must_exit_with_the_usage_on_an_unknown_flag() -> None:
    entry = Entry()
    usage = (check.USAGE_EXIT, None, check.STOP_ARGUMENT_USAGE + text_lines.LINE_END)
    assert (entry.run([check.INLINE_VALUE + word()]), entry.reads) == (usage, [])


def test_must_exit_with_the_usage_on_a_flag_with_no_value() -> None:
    entry = Entry()
    assert picks.first(entry.run([cli_paths.TRANSCRIPT_FLAG])) == check.USAGE_EXIT


def test_must_exit_with_the_usage_on_a_block_limit_that_is_no_number() -> None:
    entry = Entry()
    assert picks.first(entry.run([check.MAX_BLOCKS, word()])) == check.USAGE_EXIT


def test_must_exit_with_the_usage_on_a_load_time_that_is_no_number() -> None:
    entry = Entry()
    assert picks.first(entry.run([check.LOAD_STARTED, word()])) == check.USAGE_EXIT


def test_must_read_a_value_given_inline() -> None:
    entry, blocks = Entry(), generated.number()
    entry.run([check.MAX_BLOCKS + check.INLINE_VALUE + str(blocks)])
    assert picks.first(entry.judged).blocks == blocks


def test_must_read_a_value_given_after_its_flag() -> None:
    entry, blocks = Entry(), generated.number()
    entry.run([check.MAX_BLOCKS, str(blocks)])
    assert picks.first(entry.judged).blocks == blocks


def test_must_judge_with_the_default_block_limit_when_none_is_given() -> None:
    entry = Entry()
    entry.run([])
    assert picks.first(entry.judged).blocks == check.DEFAULT_MAX_BLOCKS


def test_must_report_the_time_the_launcher_started_loading() -> None:
    entry, started = Entry(), float(generated.number())
    entry.run([check.LOAD_STARTED, str(started)])
    assert entry.loads == [started]


def test_control_a_run_with_no_launcher_time_reports_no_loading() -> None:
    entry = Entry()
    entry.run([])
    assert entry.loads == []


def test_must_never_read_stdin_when_told_to_skip_it() -> None:
    entry = Entry(sent({word(): word()}))
    entry.run([check.SKIP_STDIN])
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
    transcript = handle.named(word())
    entry = Entry(sent(transcript_fixtures.carrying(transcript)))
    entry.run([])
    assert picks.first(entry.judged).transcript == transcript


def test_must_judge_the_transcript_the_flag_names_over_the_payloads() -> None:
    flagged = handle.named(word())
    entry = Entry(sent(transcript_fixtures.carrying(handle.named(word()))))
    entry.run([cli_paths.TRANSCRIPT_FLAG, transcript_fixtures.cli_path(flagged)])
    assert picks.first(entry.judged).transcript == flagged


def test_must_judge_under_a_handed_state_directory_and_sweep_nothing() -> None:
    entry, root = Entry(), word()
    entry.run([check.STATE_DIRECTORY, root])
    assert (picks.first(entry.judged).root, entry.swept) == (root, [])


def test_must_judge_under_the_live_root_and_sweep_the_cleared_goal() -> None:
    session, transcript = word(), handle.named(word())
    entry = Entry(sent(transcript_fixtures.carrying(transcript, {protocol.SESSION_ID: session})))
    entry.run([])
    assert (picks.first(entry.judged).root, entry.swept) == (entry.root, [(session, transcript)])


def test_must_time_the_sweep_and_drop_the_times_an_earlier_stop_left() -> None:
    stop_timings.spanned(word(), word)
    Entry().run([])
    assert list(stop_timings.TIMINGS) == [check.SWEEP_SPAN]


def test_must_write_the_judged_envelope_and_allow_the_stop() -> None:
    entry = Entry()
    assert entry.run([]) == (check.ALLOW_STOP, entry.out, None)


def test_must_answer_a_raise_while_judging_with_the_failed_stops_envelope() -> None:
    root, transcript = word(), handle.named(word())
    entry = Entry(sent(transcript_fixtures.carrying(transcript)))
    entry.raises = OSError(word())
    outcome = entry.run([check.STATE_DIRECTORY, root])
    failure: Failed = (entry.raises, {}, transcript, root)
    assert (outcome, entry.failed) == ((check.ALLOW_STOP, entry.out, None), [failure])


def test_must_answer_stdin_that_is_no_json_with_the_failed_stops_envelope() -> None:
    entry = Entry(word().encode(text_lines.UTF8))
    entry.run([])
    raised, *handed = picks.first(entry.failed)
    assert (entry.judged, type(raised), handed) == ([], json.JSONDecodeError, [None, handle.EMPTY, None])
