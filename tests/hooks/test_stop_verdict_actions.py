import dataclasses
import types
from typing import Any

from harness.hooks import stop_check as check
from harness.shared import plain_words, stop_tokens
from harness.transcripts import handle
from tests.fakes import fake_adapters
from tests.hooks.stop_bench import Recorder
from tests.words import word


@dataclasses.dataclass
class Debts:
    owed: list[str] = dataclasses.field(default_factory=list)
    parked: Recorder = dataclasses.field(default_factory=lambda: Recorder([]))
    merged: Recorder = dataclasses.field(default_factory=lambda: Recorder([]))

    def obligations(self) -> check.LandingObligations:
        return check.LandingObligations(
            parked_commit_problems=self.parked,
            master_write_held=Recorder(False),
            verdict_actions_owed=Recorder(self.owed),
            merged_branch_problems=self.merged,
        )


def stop_view(debts: Debts, text: str) -> types.SimpleNamespace:
    return types.SimpleNamespace(
        claimed=check.OWN_GATE_SIGNAL,
        goal_ask=False,
        facts={check.ASSISTANT_TEXT: text},
        transcript=handle.named(word()),
        session_id=word(),
        state_root=word(),
        safe_id=word(),
        decision=check.Decision(landing=debts.obligations()),
    )


def waiting_line() -> str:
    return stop_tokens.WAITING + stop_tokens.TOKEN_COLON + plain_words.SPACE + word()


def found_for(debts: Debts) -> dict[str, Any]:
    return check.landing_obligations(stop_view(debts, waiting_line()))


def test_must_refuse_a_waiting_stop_while_a_verdict_action_is_owed() -> None:
    assert found_for(Debts(owed=[word()]))[check.SIGNAL] is None


def test_control_a_waiting_stop_with_no_verdict_action_owed_keeps_its_signal() -> None:
    assert found_for(Debts())[check.SIGNAL] == check.OWN_GATE_SIGNAL


def test_control_an_owed_verdict_action_reads_no_merged_branch() -> None:
    debts = Debts(owed=[word()])
    found_for(debts)
    assert debts.merged.asked is False


def test_must_name_a_verdict_debt_as_one_not_as_a_missing_commit_message() -> None:
    owed = word()
    found = found_for(Debts(owed=[owed]))
    expected = (check.refused(check.VERDICT_ACTIONS_REASON, problems=owed), check.VERDICT_ACTIONS_TAG)
    assert check.landing_refusal(types.SimpleNamespace(**found)) == expected


def test_control_a_missing_commit_message_keeps_its_own_refusal() -> None:
    problem = word()
    view = types.SimpleNamespace(**{check.UNPARKED_COMMITS: [problem], check.VERDICT_OWED: False})
    expected = (check.refused(check.UNPARKED_COMMIT_REASON, problems=problem), check.UNPARKED_COMMIT_TAG)
    assert check.landing_refusal(view) == expected


def test_control_a_wait_that_asks_for_no_landing_reads_no_parked_message() -> None:
    debts = Debts()
    found_for(debts)
    assert debts.parked.asked is False


def test_must_build_the_live_landing_obligations_from_the_adapters() -> None:
    debts = check.process_landing_obligations(fake_adapters())
    assert debts.parked_commit_problems is check.parked_commit_problems
