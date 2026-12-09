from coverage.config import CoverageConfig

from harness.shared import env_names
from tests.plugins import coverage_children
from tests.words import folder, word


def serialized(data_file: str) -> str:
    config = CoverageConfig()
    config.data_file = data_file
    return config.serialize()


def test_must_move_the_child_configuration_out_of_an_interpreters_reach() -> None:
    value = word()
    environ = {env_names.COVERAGE_PROCESS_CONFIG: value}
    coverage_children.hold_child_config(environ)
    assert environ == {env_names.GATE_CHILD_COVERAGE_CONFIG: value}


def test_control_an_environment_with_no_child_configuration_is_left_as_it_is() -> None:
    environ: dict[str, str] = {}
    coverage_children.hold_child_config(environ)
    assert environ == {}


def test_must_hand_back_the_held_configuration_set_to_write_parallel_files() -> None:
    data_file = folder(word(), word())
    environ = {env_names.GATE_CHILD_COVERAGE_CONFIG: serialized(data_file)}
    coverage_children.hand_child_config(environ)
    handed = CoverageConfig.deserialize(environ[env_names.COVERAGE_PROCESS_CONFIG])
    assert (handed.data_file, handed.parallel) == (data_file, True)


def test_control_with_nothing_held_nothing_is_handed() -> None:
    environ: dict[str, str] = {}
    coverage_children.hand_child_config(environ)
    assert environ == {}
