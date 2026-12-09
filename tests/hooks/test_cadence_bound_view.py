import functools
import types
from typing import Any

from harness.hooks import gate_cadence_check as gate
from harness.shared import claude_temp, session_home
from harness.testing import generated
from tests.fakes import FakeFiles, fake_adapters, generated_environ
from tests.hooks.cadence_bench import Bench
from tests.words import folder


def module_with(function: Any) -> types.ModuleType:
    module = types.ModuleType(generated.lowercase_token())
    setattr(module, function.__name__, function)
    return module


def handed(value: object, *, cadence: object) -> tuple[object, object]:
    return value, cadence


def unbound(value: object) -> object:
    return value


def workspace_adapters() -> Any:
    files = FakeFiles()
    return fake_adapters(
        files,
        environ={**generated_environ(files), session_home.WORKSPACE_VARIABLE: folder(generated.lowercase_token())},
    )


def test_must_hand_a_call_through_the_view_the_cadence_it_holds() -> None:
    cadence = Bench().cadence
    value = generated.lowercase_token()
    assert gate.BoundCadence(module_with(handed), cadence).handed(value) == (value, cadence)


def test_control_a_function_taking_no_cadence_passes_through_unbound() -> None:
    assert gate.BoundCadence(module_with(unbound), Bench().cadence).unbound is unbound


def test_control_a_constant_passes_through_unchanged() -> None:
    assert gate.BoundCadence(gate, Bench().cadence).SCRIPT is gate.SCRIPT


def test_must_open_the_decision_memo_on_the_cadence_the_view_holds() -> None:
    cadence = Bench().cadence
    gate.BoundCadence(gate, cadence).begin_decision()
    assert cadence.readings.memo == {}


def test_must_bind_a_function_a_timing_wrapper_wraps() -> None:
    @functools.wraps(handed)
    def wrapped(*arguments: Any, **keywords: Any) -> Any:
        return handed(*arguments, **keywords)

    cadence = Bench().cadence
    value = generated.lowercase_token()
    assert gate.BoundCadence(module_with(wrapped), cadence).handed(value) == (value, cadence)


def test_must_build_one_cadence_for_one_set_of_adapters() -> None:
    adapters = workspace_adapters()
    assert gate.process_cadence(adapters) is gate.process_cadence(adapters)


def test_control_another_set_of_adapters_gets_its_own_cadence() -> None:
    assert gate.process_cadence(workspace_adapters()) is not gate.process_cadence(workspace_adapters())


def test_must_read_the_hook_state_root_through_the_view_from_the_cadence_it_holds() -> None:
    bench = Bench()
    assert gate.BoundCadence(gate, bench.cadence).hook_state_root() == bench.state_root


def test_must_build_the_state_root_and_slot_root_from_the_handed_adapters() -> None:
    adapters = workspace_adapters()
    cadence = gate.process_cadence(adapters)
    roots = (cadence.state_root, cadence.slot_root())
    assert roots == (claude_temp.account_root_of(adapters), claude_temp.gate_slot_root_of(adapters))


def test_must_share_one_decision_memo_between_two_views_of_one_set_of_adapters() -> None:
    adapters = workspace_adapters()
    gate.bound_view(gate, adapters).begin_decision()
    assert gate.bound_view(gate, adapters).cadence.readings.memo == {}
