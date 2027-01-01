import os

import pytest

from harness.hooks import command_history
from harness.hooks import gate_cadence_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import messages, workspace_names
from harness.testing import generated
from harness.transcripts import handle, session
from tests.hooks.cadence_bench import Bench, powershell_command
from tests.hooks.test_cadence_polls import measuring, output_file, polled_twice, refusal, shell_input
from tests.words import line, word


class Evaluations:
    def __init__(self, decision: check.Decision, error: Exception | None = None) -> None:
        self.decision = decision
        self.error = error
        self.commands: list[str] = []

    def __call__(self, command: str, transcript: handle.Session, tool_use_id: str | None) -> check.Decision:
        self.commands.append(command)
        if self.error is not None:
            raise self.error
        return self.decision


def decided(
    bench: Bench, command: str, evaluations: Evaluations, transcript: handle.Session = handle.EMPTY
) -> check.Decision:
    return check.decide(
        command, transcript, None, evaluator=evaluations, cadence=bench.cadence, workspace=bench.workspace
    )


def workspace_gate(bench: Bench) -> str:
    command, checkout = bench.workspace_gate(generated.repo_name())
    bench.files.write_bytes(os.path.join(checkout, workspace_names.GATE_PS1), generated.text().encode())
    return command


def named_script(bench: Bench, name: str) -> str:
    return powershell_command(bench.script(name, line(word(), word())))


def test_must_deny_an_evaluation_that_raises_naming_the_error() -> None:
    bench = Bench()
    error = LookupError(word())
    command = workspace_gate(bench)
    evaluations = Evaluations((check.ASK, messages.Text(word())), error)
    decision = decided(bench, command, evaluations)
    assert decision == (
        check.DENY,
        check.GATE_PROTOCOL_HEAD + check.FAILED_REASON.format(error=check.failure_text(error)),
    )


def test_must_never_hand_a_command_that_runs_no_gate_to_the_evaluator() -> None:
    bench = Bench()
    evaluations = Evaluations((check.ASK, messages.Text(word())))
    assert (decided(bench, line(word(), word()), evaluations), evaluations.commands) == ((check.DEFER, None), [])


def test_must_pass_an_evaluation_s_decision_through() -> None:
    bench = Bench()
    command = workspace_gate(bench)
    evaluations = Evaluations((check.ASK, messages.Text(word())))
    assert (decided(bench, command, evaluations), evaluations.commands) == (evaluations.decision, [command])


def test_must_read_a_gate_ps1_as_a_gate_by_its_name() -> None:
    bench = Bench()
    command = named_script(bench, workspace_names.GATE_PS1)
    evaluations = Evaluations((check.ASK, messages.Text(word())))
    assert (decided(bench, command, evaluations), evaluations.commands) == (evaluations.decision, [command])


def test_must_read_a_test_script_as_a_harness_by_its_name() -> None:
    bench = Bench()
    command = named_script(bench, check.HARNESS_PS_PREFIX + word() + workspace_names.POWERSHELL_SUFFIX)
    evaluations = Evaluations((check.ASK, messages.Text(word())))
    assert (decided(bench, command, evaluations), evaluations.commands) == (evaluations.decision, [command])


def test_control_a_script_named_neither_way_is_no_gate() -> None:
    bench = Bench()
    command = named_script(bench, word() + workspace_names.POWERSHELL_SUFFIX)
    evaluations = Evaluations((check.ASK, messages.Text(word())))
    assert (decided(bench, command, evaluations), evaluations.commands) == ((check.DEFER, None), [])


def test_must_refuse_a_third_poll_of_a_running_task_before_classifying_the_command() -> None:
    bench = Bench()
    transcript = polled_twice(bench)
    item = word()
    bench.open_item(transcript, item)
    bench.running_task(transcript, output_file())
    command = measuring()
    evaluations = Evaluations((check.ASK, messages.Text(word())))
    decision = check.decide(
        command,
        transcript,
        word(),
        tool_name=protocol.POWERSHELL,
        tool_input=shell_input(command),
        evaluator=evaluations,
        cadence=bench.cadence,
        workspace=bench.workspace,
    )
    assert (decision, evaluations.commands) == ((check.DENY, refusal(item)), [])


def ran(bench: Bench, tool: str, command: str, transcript: handle.Session) -> check.Decision:
    evaluations = Evaluations((check.ASK, messages.Text(word())))
    return check.decide(
        command,
        transcript,
        None,
        tool_name=tool,
        tool_input=shell_input(command),
        evaluator=evaluations,
        cadence=bench.cadence,
        workspace=bench.workspace,
    )


def test_must_have_the_commands_before_an_ordinary_one_judged_as_it_runs() -> None:
    bench = Bench()
    transcript = bench.transcript()
    ran(bench, protocol.POWERSHELL, line(word(), word()), transcript)
    assert [(held, tuple(edits)) for held, _, _, edits in bench.kept_judged] == [(transcript, check.KEPT_EDITS)]


@pytest.mark.parametrize(
    "judging", [command_history.EDIT_JUDGING, check.CHECKOUT_CHANGES, check.PACKAGE_INSTALLS, *check.RUFF_RUNS]
)
def test_must_judge_them_for_every_edit_question_a_stop_or_launch_asks(judging: session.EditJudging) -> None:
    bench = Bench()
    ran(bench, protocol.POWERSHELL, line(word(), word()), bench.transcript())
    assert [judging in edits for *_, edits in bench.kept_judged] == [True]


def test_must_judge_them_under_the_names_a_gate_launch_asks_for() -> None:
    bench = Bench()
    ran(bench, protocol.POWERSHELL, line(word(), word()), bench.transcript())
    launch = check.scan_judges(check.caching_classifier(cadence=bench.cadence), bench.cadence)
    asked = [(judges.gate_name, judges.history_name) for _, judges, _, _ in bench.kept_judged]
    assert asked == [(launch.gate_name, launch.history_name)]


def test_must_judge_them_for_no_one_checkout() -> None:
    bench = Bench()
    ran(bench, protocol.POWERSHELL, line(word(), word()), bench.transcript())
    assert [(ask.checkout, ask.before) for _, _, ask, _ in bench.kept_judged] == [(None, None)]


def test_control_a_gate_launch_judges_nothing_ahead_of_its_own_reading() -> None:
    bench = Bench()
    ran(bench, protocol.POWERSHELL, workspace_gate(bench), bench.transcript())
    assert bench.kept_judged == []


def test_control_a_tool_that_runs_no_command_judges_nothing() -> None:
    bench = Bench()
    ran(bench, protocol.READ, line(word(), word()), bench.transcript())
    assert bench.kept_judged == []


def test_control_a_call_with_no_transcript_judges_nothing() -> None:
    bench = Bench()
    ran(bench, protocol.POWERSHELL, line(word(), word()), handle.EMPTY)
    assert bench.kept_judged == []


def test_must_record_a_judging_that_fails_and_let_the_command_run() -> None:
    bench = Bench()
    bench.keep_error = LookupError(word())
    decision = ran(bench, protocol.POWERSHELL, line(word(), word()), bench.transcript())
    assert (decision, bench.errors) == ((check.DEFER, None), [bench.keep_error])


def test_must_hand_a_gate_after_a_compaction_to_the_evaluator_with_nothing_read() -> None:
    bench = Bench()
    command = workspace_gate(bench)
    transcript = bench.transcript()
    summary = {
        protocol.TYPE: protocol.USER,
        protocol.IS_COMPACT_SUMMARY: True,
        protocol.MESSAGE: {protocol.CONTENT: word()},
    }
    bench.lines.setdefault(transcript, []).append(summary)
    evaluations = Evaluations((check.ASK, messages.Text(word())))
    assert (decided(bench, command, evaluations, transcript), evaluations.commands) == (evaluations.decision, [command])
