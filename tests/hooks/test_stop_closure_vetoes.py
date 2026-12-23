from typing import Any

import pytest

from harness.hooks import landing_words, stop_tokens, work_product_checks
from harness.hooks import stop_check as gate
from harness.shared import plain_words
from harness.transcripts import handle
from tests import picks
from tests.fakes import FakeFiles, bound, fake_adapters, original
from tests.hooks.stop_bench import Recorder
from tests.words import folder, line, word


def landing_ask() -> str:
    return stop_tokens.NEEDED + stop_tokens.TOKEN_COLON + plain_words.SPACE + line(landing_words.COMMIT, word())


class Bench:
    def __init__(self) -> None:
        self.text = line(word(), word())
        self.transcript, self.workspace = handle.named(folder(word())), folder(word())
        self.gate_workspace: str | None = folder(word())
        self.home, self.temp_root = folder(word()), folder(word())
        self.settled = Recorder(set())
        self.runner = Recorder()
        self.files = FakeFiles()
        self.files.make_dirs(self.workspace)
        self.items = gate.process_items(fake_adapters())
        self.unworked: Any = Recorder([])
        self.unblocked: Any = Recorder(gate.NO_COUNT)
        self.handoff: Any = Recorder()
        self.first_open: Any = Recorder()
        self.first_workable: Any = Recorder((None, None))
        self.worked: Any = Recorder(False)
        self.done_open: Any = Recorder()
        self.acceptance: Any = Recorder()
        self.basis: Any = Recorder()
        self.claim: Any = Recorder()
        self.told: Any = Recorder(False)
        self.advice: Any = Recorder()
        self.findings: Any = Recorder()
        self.goal: str | None = None

    @property
    def vetoes(self) -> gate.ClosureVetoes:
        return gate.ClosureVetoes(
            unworked_open_items=self.unworked,
            unblocked_open_items=self.unblocked,
            handoff_problem=self.handoff,
            first_open_item=self.first_open,
            first_workable_item=self.first_workable,
            worked_newest_request=self.worked,
            completion_work_product_problem=self.done_open,
            acceptance_problem=self.acceptance,
            refusal_basis_problem=self.basis,
            operator_claim_problem=self.claim,
            files=self.files,
            told_to_end_on_needed=self.told,
            unquoted_advice=self.advice,
            unnamed_findings=self.findings,
        )

    def judged(self, signal: str | None, waiting: bool = False, goal_ask: bool = False) -> tuple[Any, Any]:
        return gate.work_product_vetoes(
            self.text,
            signal,
            self.transcript,
            self.workspace,
            self.gate_workspace,
            waiting,
            goal_ask,
            self.settled,
            self.runner,
            self.home,
            self.goal,
            items=self.items,
            vetoes=self.vetoes,
        )


def refusal() -> str:
    return gate.REFUSAL_PREFIX + word()


def test_must_name_both_an_open_item_and_the_hand_off_problem_beside_it() -> None:
    bench = Bench()
    bench.unworked.answer, bench.handoff.answer = [word()], word()
    signal, found = bench.judged(gate.BLOCKER_SIGNAL)
    assert (signal, found.undone, found.handoff_left) == (None, bench.unworked.answer, bench.handoff.answer)


def test_must_ask_the_open_items_of_the_stop_text_and_transcript() -> None:
    bench = Bench()
    bench.judged(gate.BLOCKER_SIGNAL)
    assert bench.unworked.args == (bench.text, bench.transcript)


def test_control_a_recorded_wait_asks_for_no_open_items() -> None:
    bench = Bench()
    bench.judged(gate.BLOCKER_SIGNAL, waiting=True)
    assert (bench.unworked.asked, bench.handoff.asked) == (False, True)


def test_must_ask_no_open_items_of_a_needed_a_crashed_check_ordered() -> None:
    bench = Bench()
    bench.told.answer = True
    bench.judged(gate.BLOCKER_SIGNAL)
    assert (bench.unworked.asked, bench.told.args) == (False, (bench.transcript,))


def test_must_judge_no_hand_off_of_a_needed_a_crashed_check_ordered() -> None:
    bench = Bench()
    bench.told.answer = True
    bench.judged(gate.BLOCKER_SIGNAL)
    assert bench.handoff.asked is False


def test_control_a_needed_no_check_ordered_asks_the_open_items() -> None:
    bench = Bench()
    bench.judged(gate.BLOCKER_SIGNAL)
    assert (bench.unworked.asked, bench.handoff.asked, bench.told.args) == (True, True, (bench.transcript,))


def test_control_a_closing_question_after_a_crashed_check_asks_the_open_items() -> None:
    bench = Bench()
    bench.told.answer = True
    bench.judged(gate.QUESTION_SIGNAL)
    assert (bench.unworked.asked, bench.told.asked) == (True, False)


def test_control_an_ask_for_the_goal_judges_no_hand_off() -> None:
    bench = Bench()
    bench.judged(gate.QUESTION_SIGNAL, goal_ask=True)
    assert (bench.unworked.asked, bench.handoff.asked) == (False, False)


def test_control_a_stop_that_hands_nothing_off_judges_no_hand_off() -> None:
    bench = Bench()
    bench.judged(gate.GRANT_SIGNAL)
    assert (bench.unworked.asked, bench.handoff.asked) == (False, False)


def test_must_ask_the_hand_off_of_the_text_transcript_gate_workspace_and_settled_reader() -> None:
    bench = Bench()
    bench.judged(gate.BLOCKER_SIGNAL)
    assert bench.handoff.args == (bench.text, bench.transcript, bench.gate_workspace, bench.settled)


def test_must_refuse_a_landing_ask_leaving_open_items_naming_the_first_without_the_hand_off() -> None:
    bench = Bench()
    bench.text, bench.unblocked.answer, bench.first_open.answer = landing_ask(), word(), word()
    signal, found = bench.judged(gate.BLOCKER_SIGNAL)
    expected = (None, bench.unblocked.answer, bench.first_open.answer, None, False)
    actual = (signal, found.landing_left, found.landing_first, found.handoff_left, bench.handoff.asked)
    assert actual == expected


def test_must_count_a_landing_asks_open_items_in_the_gate_workspace() -> None:
    bench = Bench()
    bench.text = landing_ask()
    bench.judged(gate.BLOCKER_SIGNAL)
    assert bench.unblocked.args == (bench.transcript, bench.gate_workspace, bench.text, bench.settled)


def test_must_count_a_landing_asks_open_items_in_the_workspace_with_no_gate_workspace() -> None:
    bench = Bench()
    bench.text, bench.gate_workspace = landing_ask(), None
    bench.judged(gate.BLOCKER_SIGNAL)
    assert picks.second(bench.unblocked.args) == bench.workspace


def test_must_ask_for_the_first_open_item_with_the_items_the_decision_handed() -> None:
    bench = Bench()
    bench.text, bench.unblocked.answer = landing_ask(), word()
    bench.judged(gate.BLOCKER_SIGNAL)
    assert (bench.first_open.args, bench.first_open.kwargs) == (
        (bench.transcript,),
        dict(items=bench.items),
    )


def test_must_name_a_landing_asks_first_item_unreadable_when_none_is_found() -> None:
    bench = Bench()
    bench.text, bench.unblocked.answer = landing_ask(), word()
    assert picks.second(bench.judged(gate.BLOCKER_SIGNAL)).landing_first == gate.UNREADABLE


def test_control_a_landing_ask_leaving_nothing_open_judges_the_hand_off() -> None:
    bench = Bench()
    bench.text, bench.handoff.answer = landing_ask(), word()
    signal, found = bench.judged(gate.BLOCKER_SIGNAL)
    assert (signal, found.landing_left, found.landing_first, found.handoff_left) == (
        None,
        gate.NO_COUNT,
        None,
        bench.handoff.answer,
    )


def test_control_a_stop_judges_no_refusal_basis() -> None:
    bench = Bench()
    bench.judged(gate.BLOCKER_SIGNAL)
    assert bench.basis.asked is False


def test_must_refuse_a_refusal_whose_basis_the_check_refuses() -> None:
    bench = Bench()
    bench.basis.answer = word()
    signal, found = bench.judged(refusal())
    assert (signal, found.refusal_problem) == (None, bench.basis.answer)


def test_must_judge_a_refusal_basis_with_the_worked_request_in_an_existing_workspace() -> None:
    bench = Bench()
    bench.judged(refusal())
    *handed, worked = bench.basis.args
    assert (tuple(handed), worked(), bench.worked.args) == (
        (bench.text, bench.transcript, bench.workspace, bench.home),
        bench.worked.answer,
        (bench.transcript,),
    )


def test_control_a_refusal_in_a_missing_workspace_judges_no_worked_request() -> None:
    bench = Bench()
    bench.files = FakeFiles()
    bench.judged(refusal())
    assert picks.last(bench.basis.args) is None


def test_must_refuse_a_refusal_while_an_item_is_workable() -> None:
    bench = Bench()
    item = word()
    bench.first_workable.answer = (item, None)
    assert picks.second(bench.judged(refusal())).refusal_problem == work_product_checks.WORK_LEFT.format(item=item)


def test_must_ask_for_the_workable_item_with_the_items_the_decision_handed() -> None:
    bench = Bench()
    bench.judged(refusal())
    expected = ((bench.transcript,), dict(items=bench.items))
    actual = (bench.first_workable.args, bench.first_workable.kwargs)
    assert actual == expected


def test_control_a_refusal_with_no_basis_problem_and_no_work_left_keeps_its_signal() -> None:
    signal = refusal()
    assert picks.first(Bench().judged(signal)) == signal


def test_must_refuse_a_stop_claiming_unquoted_operator_words() -> None:
    bench = Bench()
    bench.claim.answer = word()
    signal, found = bench.judged(gate.BLOCKER_SIGNAL)
    assert (signal, found.claim_problem, bench.claim.args) == (None, bench.claim.answer, (bench.text, bench.transcript))


def test_must_refuse_a_done_with_an_open_declaration_and_judge_no_acceptance() -> None:
    bench = Bench()
    bench.done_open.answer = word()
    signal, found = bench.judged(gate.WORK_COMPLETE_SIGNAL)
    assert (signal, found.done_open, bench.acceptance.asked) == (None, bench.done_open.answer, False)


def test_must_ask_the_declaration_of_the_transcript_and_gate_workspace() -> None:
    bench = Bench()
    bench.judged(gate.WORK_COMPLETE_SIGNAL)
    assert bench.done_open.args == (bench.transcript, bench.gate_workspace)


def test_must_refuse_a_done_whose_acceptance_fails_with_the_runner_handed() -> None:
    bench = Bench()
    bench.acceptance.answer = word()
    signal, found = bench.judged(gate.WORK_COMPLETE_SIGNAL)
    expected = (None, bench.acceptance.answer, (bench.transcript, bench.runner))
    actual = (signal, found.unaccepted, bench.acceptance.args)
    assert actual == expected


def test_control_a_closed_work_product_keeps_the_done_signal() -> None:
    assert picks.first(Bench().judged(gate.WORK_COMPLETE_SIGNAL)) == gate.WORK_COMPLETE_SIGNAL


def test_control_a_stop_that_is_no_done_judges_no_completion() -> None:
    bench = Bench()
    bench.judged(gate.BLOCKER_SIGNAL)
    assert (bench.done_open.asked, bench.acceptance.asked) == (False, False)


REPORTING = [
    gate.BLOCKER_SIGNAL,
    gate.QUESTION_SIGNAL,
    gate.QUEUED_GATE_SIGNAL,
    gate.QUEUED_PEER_SIGNAL,
    gate.OWN_GATE_SIGNAL,
    gate.MASTER_IDLE_SIGNAL,
    gate.WORK_COMPLETE_SIGNAL,
    gate.QUIET_WAKE_SIGNAL,
]


@pytest.mark.parametrize("signal", REPORTING)
def test_must_refuse_a_reporting_stop_after_an_advisor_call_that_left_an_item_unquoted(signal: str) -> None:
    bench = Bench()
    bench.advice.answer = word()
    judged, found = bench.judged(signal)
    assert (judged, found.advice_unquoted, bench.advice.args) == (None, bench.advice.answer, (bench.transcript,))


@pytest.mark.parametrize("signal", REPORTING)
def test_must_refuse_a_reporting_stop_naming_a_finding_no_item_names(signal: str) -> None:
    bench = Bench()
    bench.findings.answer = word()
    judged, found = bench.judged(signal)
    vetoed = (judged, found.finding_unnamed, bench.findings.args)
    assert vetoed == (None, bench.findings.answer, (bench.text, bench.transcript))


@pytest.mark.parametrize("signal", [None, gate.GRANT_SIGNAL, gate.REFUSAL_PREFIX, gate.BUGGED_SIGNAL])
def test_control_no_token_the_grant_a_refusal_and_bugged_judge_no_advisor_call_and_no_finding(
    signal: str | None,
) -> None:
    bench = Bench()
    bench.judged(signal)
    assert (bench.advice.asked, bench.findings.asked) == (False, False)


def test_control_a_needed_a_crashed_check_ordered_judges_no_advisor_call_and_no_finding() -> None:
    bench = Bench()
    bench.told.answer = True
    bench.judged(gate.BLOCKER_SIGNAL)
    assert (bench.advice.asked, bench.findings.asked) == (False, False)


def test_control_an_ask_for_the_goal_judges_no_advisor_call_and_no_finding() -> None:
    bench = Bench()
    bench.judged(gate.QUESTION_SIGNAL, goal_ask=True)
    assert (bench.advice.asked, bench.findings.asked) == (False, False)


def test_must_judge_findings_without_the_pinned_goals_words() -> None:
    bench = Bench()
    bench.goal, kept = line(word(), word(), word()), word()
    bench.text = line(bench.goal, kept)
    bench.judged(gate.WORK_COMPLETE_SIGNAL)
    judged_text = picks.first(bench.findings.args)
    assert (bench.goal in judged_text, kept in judged_text) == (False, True)


def test_control_an_advisor_call_quoting_every_item_and_no_unnamed_finding_keep_the_signal() -> None:
    assert picks.first(Bench().judged(gate.BLOCKER_SIGNAL)) == gate.BLOCKER_SIGNAL


def test_must_bind_the_handed_adapters_to_the_advice_and_finding_checks() -> None:
    adapters = fake_adapters()
    reads = gate.process_closure_vetoes(adapters)
    assert (bound(reads.unquoted_advice), bound(reads.unnamed_findings)) == (
        (gate.unquoted_advice, dict(items=adapters, transcripts=adapters)),
        (gate.unnamed_findings, dict(items=adapters)),
    )


def test_must_build_the_live_bundle_from_the_module_checks() -> None:
    adapters = fake_adapters()
    reads = gate.process_closure_vetoes(adapters)
    worked, basis, claim = reads.worked_newest_request, reads.refusal_basis_problem, reads.operator_claim_problem
    built = (*bound(worked), *original(basis), *original(claim), reads.files)
    assert built == (
        gate.worked_newest_request,
        dict(adapters=adapters),
        work_product_checks.refusal_basis_problem,
        dict(checks=adapters),
        work_product_checks.operator_claim_problem,
        dict(checks=adapters),
        adapters.files,
    )


def test_must_bind_the_handed_adapters_to_every_closure_check_that_reads() -> None:
    adapters = fake_adapters()
    reads = gate.process_closure_vetoes(adapters)
    unworked, unblocked, handoff = reads.unworked_open_items, reads.unblocked_open_items, reads.handoff_problem
    first, workable = reads.first_open_item, reads.first_workable_item
    completion, acceptance = reads.completion_work_product_problem, reads.acceptance_problem
    assert (
        bound(unworked),
        bound(unblocked),
        bound(handoff),
        bound(first),
        bound(workable),
        bound(completion),
        bound(acceptance),
    ) == (
        (gate.unworked_open_items, dict(items=adapters)),
        (gate.unblocked_open_items, dict(items=adapters)),
        (gate.handoff_problem, dict(handoffs=adapters)),
        (gate.first_open_item, dict(items=adapters)),
        (gate.first_workable_item, dict(items=adapters)),
        (gate.completion_work_product_problem, dict(completion=adapters)),
        (gate.acceptance_problem, dict(acceptance=adapters)),
    )
