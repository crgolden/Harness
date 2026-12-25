import os

from harness.hooks import gate_cadence_check as check
from harness.shared import claude_code_protocol as protocol
from harness.shared import env_names, messages, workspace_names
from harness.testing import generated
from harness.transcripts import handle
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


def test_must_refuse_a_gate_before_this_session_read_the_gate_protocol() -> None:
    bench = Bench()
    command = workspace_gate(bench)
    relative = generated.lowercase_token()
    bench.environ[env_names.HARNESS_GATE_PROTOCOL_DOC] = relative
    doc = os.path.normpath(os.path.join(bench.workspace, relative))
    bench.files.write_text(doc, word())
    transcript = bench.transcript()
    evaluations = Evaluations((check.ASK, messages.Text(word())))
    decision = decided(bench, command, evaluations, transcript)
    assert (decision, evaluations.commands) == (
        (check.DENY, check.GATE_PROTOCOL_HEAD + check.GATES_DOC_UNREAD_REASON.format(doc=doc)),
        [],
    )


def test_must_owe_no_page_read_for_a_gate_after_a_compaction() -> None:
    bench = Bench()
    command = workspace_gate(bench)
    relative = generated.lowercase_token()
    bench.environ[env_names.HARNESS_GATE_PROTOCOL_DOC] = relative
    doc = os.path.normpath(os.path.join(bench.workspace, relative))
    bench.files.write_text(doc, word())
    transcript = bench.transcript()
    summary = {
        protocol.TYPE: protocol.USER,
        protocol.IS_COMPACT_SUMMARY: True,
        protocol.MESSAGE: {protocol.CONTENT: word()},
    }
    bench.lines.setdefault(transcript, []).append(summary)
    bench.full_reads.add((transcript, doc))
    evaluations = Evaluations((check.ASK, messages.Text(word())))
    assert (decided(bench, command, evaluations, transcript), evaluations.commands) == (evaluations.decision, [command])
