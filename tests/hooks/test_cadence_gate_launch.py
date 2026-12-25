import os

from harness.hooks import gate_cadence_check as check
from harness.shared import workspace_names
from harness.testing import generated
from tests.hooks.cadence_bench import Bench, powershell_command, single_quoted
from tests.hooks.test_cadence_evaluate import param_block
from tests.words import folder, word


class Gate:
    def __init__(self, *declared: str) -> None:
        self.bench = Bench()
        self.command, self.checkout = self.bench.workspace_gate(generated.repo_name())
        self.bench.repo(self.checkout)
        self.script = os.path.join(self.checkout, workspace_names.GATE_PS1)
        self.bench.files.write_text(self.script, param_block(*declared))

    def undeclared(self, *arguments: str) -> list[str]:
        command = powershell_command(self.script, *arguments)
        return check.undeclared_gate_parameters(command, self.bench.workspace, cadence=self.bench.cadence)


def test_must_name_a_parameter_the_gate_does_not_declare() -> None:
    passed = word()
    assert Gate(word()).undeclared(check.PARAMETER_DASH + passed, single_quoted(word())) == [passed]


def test_control_a_parameter_the_gate_declares_is_not_named() -> None:
    declared = word()
    assert Gate(declared).undeclared(check.PARAMETER_DASH + declared, single_quoted(word())) == []


def test_control_a_prefix_of_a_declared_parameter_is_not_named() -> None:
    declared = word()
    prefix = declared[: generated.positive_below(len(declared))]
    assert Gate(declared).undeclared(check.PARAMETER_DASH + prefix) == []


def test_control_a_parameter_in_other_capitals_is_not_named() -> None:
    declared = word()
    assert Gate(declared).undeclared(check.PARAMETER_DASH + declared.upper()) == []


def test_control_a_dash_inside_a_quoted_value_is_no_parameter() -> None:
    declared = word()
    value = single_quoted(check.PARAMETER_DASH + word())
    assert Gate(declared).undeclared(check.PARAMETER_DASH + declared, value) == []


def test_must_name_every_undeclared_parameter_in_order() -> None:
    first, second = word(), word()
    found = Gate(word()).undeclared(check.PARAMETER_DASH + first, check.PARAMETER_DASH + second)
    assert found == [first, second]


def test_control_a_command_outside_every_checkout_names_nothing() -> None:
    launch = Gate(word())
    command = powershell_command(folder(word(), workspace_names.GATE_PS1), check.PARAMETER_DASH + word())
    assert check.undeclared_gate_parameters(command, launch.bench.workspace, cadence=launch.bench.cadence) == []


def test_control_no_command_names_nothing() -> None:
    launch = Gate(word())
    assert check.undeclared_gate_parameters(None, launch.bench.workspace, cadence=launch.bench.cadence) == []
