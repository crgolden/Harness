import ast
import os
from datetime import UTC, datetime

from harness.hooks import command_history
from harness.hooks import gate_cadence_check as gate
from harness.shared import exit_codes, git_args, plain_words, pytest_args, workspace_names
from harness.testing import generated
from harness.transcripts import handle
from tests.hooks.cadence_bench import CLOSE_CALL, COMMA, OPEN_CALL, Bench, powershell_command, printed, single_quoted
from tests.words import folder, line, quoted, word


def param_block(*names: str) -> str:
    return gate.PARAM_KEYWORD + OPEN_CALL + COMMA.join(gate.PARAMETER_SIGIL + name for name in names) + CLOSE_CALL


def gate_declaring(bench: Bench, *names: str) -> tuple[str, str]:
    checkout = bench.workspace_gate(generated.repo_name()).checkout
    bench.files.write_text(os.path.join(checkout, workspace_names.GATE_PS1), param_block(*names))
    return os.path.join(checkout, workspace_names.GATE_PS1), checkout


def launched(path: str, *arguments: str) -> str:
    return powershell_command(path, *arguments)


def client_launched(client: str, path: str, *arguments: str) -> str:
    return plain_words.SPACE.join((gate.PYTHON, quoted(client), quoted(path), *arguments))


def option(name: str) -> str:
    return gate.PARAMETER_DASH + name


def iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def classified_a_gate(text: object) -> str:
    return gate.SCRIPT


class Probe:
    def __init__(self, bench: Bench) -> None:
        self.bench = bench
        self.gate_path, self.checkout = gate_declaring(bench, word())
        self.name = pytest_args.TEST_PREFIX + word()
        self.file = os.path.join(self.checkout, word() + workspace_names.PYTHON_SUFFIX)
        function = ast.FunctionDef(name=self.name, args=ast.arguments(), body=[ast.Pass()])
        bench.files.write_text(self.file, ast.unparse(ast.fix_missing_locations(ast.Module(body=[function]))))
        self.test = os.path.basename(self.file) + gate.TEST_SEPARATOR + self.name
        self.command = launched(self.gate_path, gate.ONLY_OPTION, single_quoted(self.test))
        self.transcript = bench.transcript()
        self.now = float(generated.number())
        bench.replies[git_args.STATUS] = (
            exit_codes.SUCCEEDED,
            generated.uppercase_token(git_args.STATUS_PATH_START) + word(),
        )

    def edited(self) -> None:
        self.bench.edit(self.transcript, iso(self.now), self.file)

    def judged(self, transcript: handle.Session | None = None) -> gate.Decision:
        return gate.evaluate_probe(
            self.command,
            self.test,
            self.bench.workspace,
            self.transcript if transcript is None else transcript,
            None,
            self.now,
            folder(word()),
            classified_a_gate,
            cadence=self.bench.cadence,
        )


def test_must_read_a_launch_given_probe_as_a_probe_parameter_launch() -> None:
    bench = Bench()
    path, _ = gate_declaring(bench, word())
    command = launched(path, gate.PROBE_OPTION, single_quoted(word()), gate.ONLY_OPTION, single_quoted(word()))
    assert gate.probe_parameter_launch(command, bench.workspace, cadence=bench.cadence)


def test_control_a_launch_given_only_alone_is_no_probe_parameter_launch() -> None:
    bench = Bench()
    path, _ = gate_declaring(bench, word())
    command = launched(path, gate.ONLY_OPTION, single_quoted(word()))
    assert not gate.probe_parameter_launch(command, bench.workspace, cadence=bench.cadence)


def test_control_probe_given_to_a_script_outside_the_workspace_is_no_probe_parameter_launch() -> None:
    bench = Bench()
    command = launched(folder(word(), workspace_names.GATE_PS1), gate.PROBE_OPTION, single_quoted(word()))
    assert not gate.probe_parameter_launch(command, bench.workspace, cadence=bench.cadence)


def test_must_read_every_name_a_param_block_declares_lowercased() -> None:
    first, second = word().upper(), word()
    assert gate.declared_gate_parameters(param_block(first, second)) == {first.lower(), second.lower()}


def test_must_stop_at_the_param_block_s_closing_parenthesis() -> None:
    declared = word()
    code = line(param_block(declared), gate.PARAMETER_SIGIL + word())
    assert gate.declared_gate_parameters(code) == {declared}


def test_control_a_script_with_no_param_block_declares_nothing() -> None:
    assert gate.declared_gate_parameters(gate.PARAMETER_SIGIL + word()) == set()


def test_must_name_a_parameter_the_gate_does_not_declare_as_the_launch_spelled_it() -> None:
    bench = Bench()
    path, _ = gate_declaring(bench, word())
    passed = word().upper()
    command = launched(path, option(passed), single_quoted(word()))
    assert gate.undeclared_gate_parameters(command, bench.workspace, cadence=bench.cadence) == [passed]


def test_control_a_parameter_the_gate_declares_is_not_undeclared() -> None:
    bench = Bench()
    declared = word()
    path, _ = gate_declaring(bench, declared)
    command = launched(path, option(declared), single_quoted(word()))
    assert gate.undeclared_gate_parameters(command, bench.workspace, cadence=bench.cadence) == []


def test_control_a_prefix_of_a_declared_parameter_binds_as_pwsh_binds_it() -> None:
    bench = Bench()
    declared = word() + word()
    path, _ = gate_declaring(bench, declared)
    prefix = declared[: generated.positive_below(len(declared))]
    command = launched(path, option(prefix.upper()), single_quoted(word()))
    assert gate.undeclared_gate_parameters(command, bench.workspace, cadence=bench.cadence) == []


def test_control_a_dash_inside_a_quoted_value_is_no_parameter() -> None:
    bench = Bench()
    declared = word()
    path, _ = gate_declaring(bench, declared)
    command = launched(path, option(declared), single_quoted(line(word(), option(word()))), option(declared))
    assert gate.undeclared_gate_parameters(command, bench.workspace, cadence=bench.cadence) == []


def test_must_read_a_gate_whose_script_cannot_be_read_as_declaring_nothing() -> None:
    bench = Bench()
    command = bench.workspace_gate(generated.repo_name()).command
    passed = word()
    assert gate.undeclared_gate_parameters(line(command, option(passed)), bench.workspace, cadence=bench.cadence) == [
        passed
    ]


def test_control_a_script_outside_the_workspace_has_no_undeclared_parameter() -> None:
    bench = Bench()
    command = launched(folder(word(), workspace_names.GATE_PS1), option(word()))
    assert gate.undeclared_gate_parameters(command, bench.workspace, cadence=bench.cadence) == []


def test_must_name_each_undeclared_parameter_with_its_dash() -> None:
    first, second = word(), word()
    joined = gate.PARAMETER_SEPARATOR.join([option(first), option(second)])
    expected = gate.GATE_PROTOCOL_HEAD + gate.UNDECLARED_PARAMETER_REASON.format(parameters=joined)
    assert gate.undeclared_reason([first, second]) == expected


def test_must_read_a_single_quoted_only_as_the_probed_test() -> None:
    bench = Bench()
    path, _ = gate_declaring(bench, word())
    test = word() + gate.TEST_SEPARATOR + word()
    command = launched(path, gate.ONLY_OPTION, single_quoted(test))
    assert gate.only_probe_test(command, bench.workspace, cadence=bench.cadence) == test


def test_must_read_a_double_quoted_only_as_the_probed_test() -> None:
    bench = Bench()
    path, _ = gate_declaring(bench, word())
    test = word() + gate.TEST_SEPARATOR + word()
    assert (
        gate.only_probe_test(launched(path, gate.ONLY_OPTION, quoted(test)), bench.workspace, cadence=bench.cadence)
        == test
    )


def test_must_read_a_bare_only_as_the_probed_test() -> None:
    bench = Bench()
    path, _ = gate_declaring(bench, word())
    test = word() + gate.TEST_SEPARATOR + word()
    assert gate.only_probe_test(launched(path, gate.ONLY_OPTION, test), bench.workspace, cadence=bench.cadence) == test


def test_control_a_gate_launch_with_no_only_is_no_probe() -> None:
    bench = Bench()
    path, _ = gate_declaring(bench, word())
    command = launched(path, option(word()), single_quoted(word()))
    assert gate.only_probe_test(command, bench.workspace, cadence=bench.cadence) is None


def test_control_only_given_to_a_script_outside_the_workspace_is_no_probe() -> None:
    bench = Bench()
    command = launched(folder(word(), workspace_names.GATE_PS1), gate.ONLY_OPTION, single_quoted(word()))
    assert gate.only_probe_test(command, bench.workspace, cadence=bench.cadence) is None


def client() -> str:
    return gate.PROBE_CLIENT


def test_must_read_the_probe_client_s_only_as_the_probed_test_of_the_gate_it_names() -> None:
    bench = Bench()
    path, _ = gate_declaring(bench, word())
    test = word() + gate.TEST_SEPARATOR + word()
    command = client_launched(client(), path, gate.ONLY_OPTION, single_quoted(test))
    assert gate.only_probe_test(command, bench.workspace, cadence=bench.cadence) == test


def test_must_read_the_probe_client_named_with_forward_slashes_in_another_case_as_the_probe_of_its_gate() -> None:
    bench = Bench()
    path, _ = gate_declaring(bench, word())
    test = word() + gate.TEST_SEPARATOR + word()
    spelled = client().replace(os.sep, os.altsep or os.sep).upper()
    command = client_launched(spelled, path, gate.ONLY_OPTION, single_quoted(test))
    assert gate.only_probe_test(command, bench.workspace, cadence=bench.cadence) == test


def test_control_a_script_of_the_client_s_name_elsewhere_is_judged_as_itself_never_as_a_probe() -> None:
    bench = Bench()
    path, _ = gate_declaring(bench, word())
    elsewhere = folder(word(), gate.PROBE_CLIENT_FILE)
    command = client_launched(elsewhere, path, gate.ONLY_OPTION, single_quoted(word() + gate.TEST_SEPARATOR + word()))
    assert gate.only_probe_test(command, bench.workspace, cadence=bench.cadence) is None
    assert gate.called_script(command) == elsewhere


def test_control_a_python_script_of_another_name_is_no_probe_of_the_gate_it_names() -> None:
    bench = Bench()
    path, _ = gate_declaring(bench, word())
    other = folder(word(), generated.file_name(workspace_names.PYTHON_SUFFIX))
    command = client_launched(other, path, gate.ONLY_OPTION, single_quoted(word() + gate.TEST_SEPARATOR + word()))
    assert gate.only_probe_test(command, bench.workspace, cadence=bench.cadence) is None


def test_must_let_the_probe_client_run_a_probe_of_an_edited_test() -> None:
    probe = Probe(Bench())
    probe.command = client_launched(client(), probe.gate_path, gate.ONLY_OPTION, single_quoted(probe.test))
    probe.edited()
    assert probe.judged() == (gate.DEFER, None)


def test_must_refuse_the_probe_client_s_probe_of_a_file_this_session_never_edited() -> None:
    probe = Probe(Bench())
    probe.command = client_launched(client(), probe.gate_path, gate.ONLY_OPTION, single_quoted(probe.test))
    never = gate.NEVER_EDITED.format(relative=os.path.basename(probe.file))
    assert probe.judged() == (gate.DENY, gate.GATE_PROTOCOL_HEAD + gate.ONLY_PROBE_REASON.format(problem=never))


def test_must_let_a_probe_of_an_edited_test_on_a_free_machine_run() -> None:
    probe = Probe(Bench())
    probe.edited()
    assert probe.judged() == (gate.DEFER, None)


def test_must_ask_when_this_session_s_transcript_cannot_be_read() -> None:
    probe = Probe(Bench())
    reason = gate.GATE_PROTOCOL_HEAD + gate.ONLY_PROBE_REASON.format(problem=gate.TRANSCRIPT_UNREADABLE)
    assert probe.judged(handle.named(folder(word()))) == (gate.ASK, reason)


def test_must_refuse_a_probe_of_a_clean_checkout_naming_it_and_the_reader() -> None:
    bench = Bench()
    probe = Probe(bench)
    probe.edited()
    bench.replies[git_args.STATUS] = (exit_codes.SUCCEEDED, printed())
    reason = gate.GATE_PROTOCOL_HEAD + gate.CLEAN_PROBE_REASON.format(checkout=probe.checkout, cli=bench.reader)
    assert probe.judged() == (gate.DENY, reason)


def test_must_refuse_a_probe_of_a_file_this_session_never_edited() -> None:
    probe = Probe(Bench())
    never = gate.NEVER_EDITED.format(relative=os.path.basename(probe.file))
    assert probe.judged() == (gate.DENY, gate.GATE_PROTOCOL_HEAD + gate.ONLY_PROBE_REASON.format(problem=never))


def test_must_refuse_a_probe_beside_this_session_s_own_live_gate_of_the_checkout() -> None:
    bench = Bench()
    probe = Probe(bench)
    probe.edited()
    full = launched(probe.gate_path)
    call = bench.launch(probe.transcript, full)
    bench.scans[probe.transcript][command_history.GATES][call][command_history.LAUNCHED_AT] = iso(probe.now)
    assert probe.judged() == (gate.DENY, gate.GATE_PROTOCOL_HEAD + gate.IN_FLIGHT_REASON.format(command=full))


def test_control_this_session_s_own_live_gate_of_another_checkout_holds_no_probe() -> None:
    bench = Bench()
    probe = Probe(bench)
    probe.edited()
    other, _ = gate_declaring(bench, word())
    call = bench.launch(probe.transcript, launched(other))
    bench.scans[probe.transcript][command_history.GATES][call][command_history.LAUNCHED_AT] = iso(probe.now)
    assert probe.judged() == (gate.DEFER, None)


def test_control_a_probe_never_waits_on_the_held_gate_slot() -> None:
    bench = Bench()
    probe = Probe(bench)
    probe.edited()
    bench.hold_slot()
    assert probe.judged() == (gate.DEFER, None)


def test_must_ask_this_session_s_runs_for_its_unfinished_calls_only() -> None:
    bench = Bench()
    probe = Probe(bench)
    probe.edited()
    finished = bench.launch(probe.transcript, launched(probe.gate_path))
    task = bench.background(probe.transcript, finished)
    bench.finish(probe.transcript, task)
    assert probe.judged() == (gate.DEFER, None)


def test_must_read_the_probed_test_without_the_spaces_around_it() -> None:
    bench = Bench()
    path, _ = gate_declaring(bench, word())
    test = word()
    command = launched(path, gate.ONLY_OPTION, single_quoted(plain_words.SPACE + test + plain_words.SPACE))
    assert gate.only_probe_test(command, bench.workspace, cadence=bench.cadence) == test
