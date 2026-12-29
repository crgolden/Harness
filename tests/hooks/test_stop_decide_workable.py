import functools
import json
import os
from datetime import UTC, datetime
from typing import Any

import pytest

from harness.hooks import answer_owed, workable_now
from harness.hooks import stop_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import claude_temp, hook_marks, plain_words
from harness.testing import generated
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles, bound, dropped, fake_adapters
from tests.hooks.stop_bench import written
from tests.words import folder, phrase, word


class Out:
    def __init__(self, items: list[str] | None = None, yields: str | None = None, ends: bool = False) -> None:
        self.files, self.items, self.yields, self.ended = FakeFiles(), list(items or []), yields, ends
        self.mark: workable_now.Work = [generated.number()]
        self.marker = word()
        self.root, self.session, self.transcript = folder(word()), generated.session_id(), handle.named(folder(word()))
        self.moment = datetime.fromtimestamp(generated.number(), UTC)
        self.final = [check.ERROR_SIGNAL]

    def output(self) -> check.Output:
        return check.Output(
            files=self.files,
            workable=lambda transcript, session: list(self.items),
            work_mark=lambda transcript: self.mark,
            operator_marker=lambda transcript: self.marker,
            goal_yields=lambda *handed: self.yields,
            ends=lambda *handed: self.ended,
            refused=check.Refused(files=self.files, clock=lambda: self.moment, record=dropped, deferred={}),
        )

    def judged(self, decided: check.Verdict, answered: bool = False, said: str | None = None) -> dict[str, Any]:
        payload = {protocol.LAST_ASSISTANT_MESSAGE: said or phrase(generated.count())}
        signal, reason = decided
        out = check.stop_output(
            payload,
            self.transcript,
            self.root,
            signal,
            reason,
            self.session,
            answered,
            self.final,
            output=self.output(),
        )
        return dict(written(out))


def refused() -> tuple[str, str]:
    reason = hook_marks.STOP_HOOK_MARK + plain_words.SPACE + phrase(generated.count()) + plain_words.FULL_STOP
    return check.block_signal(check.DONE_OPEN_TAG, check.ONE_REFUSAL), reason


def context(out: dict[str, Any]) -> str:
    return str(out[protocol.HOOK_SPECIFIC_OUTPUT][protocol.ADDITIONAL_CONTEXT])


def test_must_build_the_live_output_s_operator_marker_over_the_handed_adapters() -> None:
    adapters = fake_adapters()
    marker = check.process_output(adapters).operator_marker
    assert isinstance(marker, functools.partial)
    assert bound(marker) == (check.last_operator_marker, dict(adapters=adapters))


def test_must_deliver_a_refusal_with_the_workable_list() -> None:
    item = word()
    assert item in context(Out([item]).judged(refused()))


def test_control_a_refusal_with_nothing_workable_carries_no_listing() -> None:
    assert check.opening(workable_now.LISTING) not in context(Out().judged(refused()))


def test_must_end_the_turn_when_the_same_list_repeats_with_no_work_between() -> None:
    item = word()
    bench = Out([item])
    bench.judged(refused())
    out = bench.judged(refused())
    assert (out[check.CONTINUE], item in out[protocol.STOP_REASON]) == (False, True)


def test_must_settle_a_repeated_list_under_its_own_signal() -> None:
    bench = Out([word()])
    bench.judged(refused())
    bench.judged(refused())
    assert bench.final == [check.WORKABLE_REPEAT_SIGNAL]


def logged(bench: Out, signal: str) -> bool:
    path = os.path.join(bench.root, claude_temp.DECISIONS_LOG)
    lines = bench.files.read_text(path).splitlines() if bench.files.exists(path) else []
    return any(line.endswith(signal) for line in lines)


def test_must_log_a_repeated_list_s_ending_under_its_own_signal() -> None:
    bench = Out([word()])
    bench.judged(refused())
    bench.judged(refused())
    assert logged(bench, check.WORKABLE_REPEAT_SIGNAL)


def test_must_log_an_answer_checkpoint_under_its_own_signal() -> None:
    bench = Out([word()])
    bench.judged(refused(), answered=True)
    assert logged(bench, check.ANSWER_CHECKPOINT_SIGNAL)


def test_control_a_refusal_with_its_listing_logs_no_settled_signal() -> None:
    bench = Out([word()])
    bench.judged(refused())
    assert (logged(bench, check.WORKABLE_REPEAT_SIGNAL), logged(bench, check.ANSWER_CHECKPOINT_SIGNAL)) == (
        False,
        False,
    )


def test_control_a_working_call_between_two_stops_is_no_repeat() -> None:
    bench = Out([word()])
    bench.judged(refused())
    bench.mark = [*bench.mark, word()]
    assert protocol.HOOK_SPECIFIC_OUTPUT in bench.judged(refused())


def test_control_an_operator_message_between_two_stops_is_no_repeat() -> None:
    bench = Out([word()])
    bench.judged(refused())
    bench.marker = word()
    assert protocol.HOOK_SPECIFIC_OUTPUT in bench.judged(refused())


def test_must_continue_an_answer_to_the_operator_as_a_checkpoint_not_a_refusal() -> None:
    item = word()
    bench = Out([item])
    shown = context(bench.judged(refused(), answered=True))
    assert (shown.startswith(answer_owed.CHECKPOINT), item in shown, check.UNEARNED_MARK in shown) == (
        True,
        True,
        False,
    )


def test_must_settle_an_answer_checkpoint_under_its_own_signal() -> None:
    bench = Out([word()])
    bench.judged(refused(), answered=True)
    assert bench.final == [check.ANSWER_CHECKPOINT_SIGNAL]


def test_must_continue_an_answer_after_a_refusal_listing_the_same_work_with_none_between() -> None:
    item = word()
    bench = Out([item])
    bench.judged(refused())
    out = bench.judged(refused(), answered=True)
    assert (out.get(check.CONTINUE, True), context(out).startswith(answer_owed.CHECKPOINT)) == (True, True)


def test_control_a_refusal_after_an_answer_listing_the_same_work_with_none_between_ends_the_turn() -> None:
    bench = Out([word()])
    bench.judged(refused(), answered=True)
    bench.judged(refused())
    assert bench.final == [check.WORKABLE_REPEAT_SIGNAL]


def test_must_refuse_an_answer_with_nothing_workable_as_the_decision_refused_it() -> None:
    shown = context(Out().judged(refused(), answered=True))
    assert (check.UNEARNED_MARK in shown, check.said(check.ANSWER_DELIVERED_NOTE) in shown) == (True, True)


def test_control_an_answer_the_decision_allows_ends_the_turn_with_no_note() -> None:
    out = Out([word()]).judged((check.QUESTION_SIGNAL, None), answered=True)
    assert (protocol.HOOK_SPECIFIC_OUTPUT in out, check.said(check.ANSWER_DELIVERED_NOTE) in json.dumps(out)) == (
        False,
        False,
    )


def test_must_save_the_full_reason_of_a_routine_refusal() -> None:
    bench = Out()
    bench.judged(refused())
    assert bench.files.is_file(os.path.join(bench.root, bench.session + check.REFUSAL_FILE_SUFFIX))


YIELDS = [check.GOAL_MET_SIGNAL_PREFIX, check.GOAL_JUDGING_SIGNAL_PREFIX]


@pytest.mark.parametrize("yields", YIELDS)
def test_must_not_hold_the_turn_on_a_refusal_the_goal_decides_over(yields: str) -> None:
    assert list(Out([word()], yields=yields).judged(refused())) == [protocol.SYSTEM_MESSAGE]


@pytest.mark.parametrize("yields", YIELDS)
def test_must_not_hold_the_turn_on_an_answer_the_goal_decides_over(yields: str) -> None:
    assert list(Out([word()], yields=yields).judged(refused(), answered=True)) == [protocol.SYSTEM_MESSAGE]


def test_must_keep_the_workable_list_with_a_refusal_the_goal_is_judging() -> None:
    item = word()
    bench = Out([item], yields=check.GOAL_JUDGING_SIGNAL_PREFIX)
    bench.judged(refused())
    kept = check.take_deferred_refusal(bench.root, bench.session, bench.marker, bench.files)
    assert kept is not None
    assert item in kept


@pytest.mark.parametrize("yields", YIELDS)
def test_must_keep_a_refusal_the_goal_decides_over_for_the_next_tool_result(yields: str) -> None:
    bench = Out(yields=yields)
    bench.judged(refused())
    kept = check.take_deferred_refusal(bench.root, bench.session, bench.marker, bench.files)
    assert kept is not None
    assert kept.startswith(hook_marks.STOP_HOOK_MARK)


@pytest.mark.parametrize("yields", YIELDS)
def test_must_settle_a_refusal_the_goal_decides_over_under_a_signal_that_is_no_block(yields: str) -> None:
    bench = Out(yields=yields)
    bench.judged(refused())
    settled = picks.first(bench.final)
    assert (settled.startswith(yields), logged(bench, settled)) == (True, True)


def test_control_a_refusal_the_goal_did_not_decide_over_settles_nothing_else() -> None:
    bench = Out()
    bench.judged(refused())
    assert bench.final == [check.ERROR_SIGNAL]


def test_control_a_refusal_the_goal_did_not_decide_over_keeps_nothing() -> None:
    bench = Out()
    bench.judged(refused())
    assert check.take_deferred_refusal(bench.root, bench.session, bench.marker, bench.files) is None


def test_must_end_the_turn_on_an_earned_stop_the_goal_still_holds() -> None:
    out = Out(ends=True).judged((check.OWN_GATE_SIGNAL, None))
    assert out[check.CONTINUE] is False


NOTHING_RUNS: dict[str, Any] = {protocol.BACKGROUND_TASKS: []}


def yielded(payload: dict[str, Any], met: bool | None, goal: str | None) -> str | None:
    return check.goal_yield(
        payload,
        handle.named(folder(word())),
        folder(word()),
        goal=lambda *handed: goal,
        verdict=lambda transcript: met,
        record=dropped,
    )


def test_must_yield_to_a_goal_already_judged_met_on_this_stop() -> None:
    assert yielded(NOTHING_RUNS, True, None) == check.GOAL_MET_SIGNAL_PREFIX


def test_must_yield_to_a_goal_whose_verdict_on_this_stop_is_still_to_come() -> None:
    assert yielded(NOTHING_RUNS, None, phrase()) == check.GOAL_JUDGING_SIGNAL_PREFIX


def test_control_a_goal_already_judged_unmet_on_this_stop_yields_nothing() -> None:
    assert yielded(NOTHING_RUNS, False, phrase()) is None


def test_control_a_stop_under_no_goal_yields_nothing() -> None:
    assert yielded(NOTHING_RUNS, None, None) is None


def test_control_a_running_task_leaves_the_goal_unjudged_and_yields_nothing() -> None:
    running = {protocol.BACKGROUND_TASKS: [{protocol.BLOCK_ID: word()}]}
    assert yielded(running, None, phrase()) is None


def test_control_a_payload_that_lists_no_tasks_field_yields_nothing() -> None:
    assert yielded({}, None, phrase()) is None


def test_must_see_a_met_verdict_that_lands_between_the_two_reads() -> None:
    landed: list[bool] = []

    def goal(*handed: object) -> str | None:
        landed.append(True)
        return phrase()

    found = check.goal_yield(
        NOTHING_RUNS,
        handle.named(folder(word())),
        folder(word()),
        goal=goal,
        verdict=lambda transcript: bool(landed) or None,
        record=dropped,
    )
    assert found == check.GOAL_MET_SIGNAL_PREFIX


def unreadable_verdict(transcript: handle.Session) -> bool | None:
    raise OSError(word())


def test_must_yield_nothing_to_a_verdict_that_cannot_be_read_and_record_why() -> None:
    errors: list[BaseException] = []
    found = check.goal_yield(
        NOTHING_RUNS,
        handle.named(folder(word())),
        folder(word()),
        goal=lambda *handed: phrase(),
        verdict=unreadable_verdict,
        record=errors.append,
    )
    assert (found, [type(error) for error in errors]) == (None, [OSError])


def facts_store(files: FakeFiles, deferred: dict[str, Any]) -> check.Refused:
    return check.Refused(files=files, clock=lambda: datetime.now(UTC), record=dropped, deferred=deferred)


def test_must_hold_the_facts_row_while_a_stop_is_judged() -> None:
    files, root, facts = FakeFiles(), folder(word()), check.fresh_facts()
    deferred: dict[str, object] = {check.DEFER_FACTS: True}
    check.write_facts(root, generated.session_id(), word(), facts, handle.EMPTY, refused=facts_store(files, deferred))
    assert (deferred[check.FACTS_ROW], files.is_file(os.path.join(root, check.FACTS_LOG))) == (facts, False)


def test_control_with_no_stop_being_judged_the_facts_row_is_written() -> None:
    files, root, deferred = FakeFiles(), folder(word()), dict[str, Any]()
    check.write_facts(
        root, generated.session_id(), word(), check.fresh_facts(), handle.EMPTY, refused=facts_store(files, deferred)
    )
    assert (deferred, files.is_file(os.path.join(root, check.FACTS_LOG))) == ({}, True)


def test_must_write_the_held_facts_row_once_under_the_settled_signal() -> None:
    files, root, signal = FakeFiles(), folder(word()), word()
    deferred: dict[str, Any] = {check.FACTS_ROW: check.fresh_facts()}
    store = facts_store(files, deferred)
    facts_adapters = fake_adapters(files)
    check.stop_facts_row(root, generated.session_id(), signal, {}, handle.EMPTY, adapters=facts_adapters, refused=store)
    rows = files.read_text(os.path.join(root, check.FACTS_LOG)).splitlines()
    assert (rows, signal in picks.first(rows), deferred) == ([picks.first(rows)], True, {})


def test_must_hand_the_live_store_the_shared_deferred_facts() -> None:
    assert check.process_refused(fake_adapters()).deferred is check.DEFERRED_FACTS
